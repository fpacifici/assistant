"""Reading list API routes. Everything but HTTP work is in `assistant.reading.service`."""

from __future__ import annotations

import uuid
from typing import TYPE_CHECKING, Annotated, cast

from fastapi import APIRouter, Depends, Query, Request

from assistant.api.dependencies import CurrentUser, SessionDep
from assistant.api.schemas.reading import (
    CategoryCount,
    LinkCreate,
    LinkListResponse,
    LinkResponse,
    LinkUpdate,
    NoteSuggestionResponse,
    PromoteRequest,
    PromoteResponse,
)
from assistant.api.schemas.tags import NoteTagAdd, TagResponse
from assistant.chat.exceptions import AIDisabledError
from assistant.models.schema import ReadingLink, ReadingLinkState, Tag
from assistant.reading.service import (
    LinkChanges,
    LinkFilters,
    add_link,
    add_tag_to_link,
    delete_link,
    discard_link,
    get_link,
    link_counts,
    list_links,
    promote_link,
    remove_tag_from_link,
    restore_link,
    retry_analysis,
    suggest_notes,
    tags_for_links,
    update_link,
)
from assistant.vectors.search import NoteSearcher

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

router = APIRouter()


def _link_response(link: ReadingLink, tags: list[Tag]) -> LinkResponse:
    response = LinkResponse.model_validate(link)
    if link.note is not None:
        response.note_notebook_id = link.note.notebook_id
    response.tags = [TagResponse.model_validate(tag) for tag in tags]
    return response


def _one_link_response(session: Session, link: ReadingLink) -> LinkResponse:
    """The response for a single link, loading its tags."""
    return _link_response(link, tags_for_links(session, [link.id]).get(link.id, []))


def get_note_searcher(request: Request) -> NoteSearcher:
    """The app's semantic search; 503 (`AIDisabledError`) when AI is disabled."""
    searcher: NoteSearcher | None = request.app.state.note_searcher
    if searcher is None:
        raise AIDisabledError
    return searcher


NoteSearcherDep = Annotated[NoteSearcher, Depends(get_note_searcher)]


@router.post("/link", status_code=201, response_model=LinkResponse)
def add_link_endpoint(
    body: LinkCreate, session: SessionDep, user: CurrentUser
) -> LinkResponse:
    """Save a link. It is analyzed in the background.

    409 with the existing link's `link_id` if the URL is already saved.
    """
    link = add_link(
        session, user, body.url, user_notes=body.user_notes, tag_names=body.tags
    )
    return _one_link_response(session, link)


@router.get("/link", response_model=LinkListResponse)
def list_links_endpoint(  # noqa: PLR0913
    session: SessionDep,
    user: CurrentUser,
    state: Annotated[ReadingLinkState, Query()] = ReadingLinkState.TO_READ,
    category_id: Annotated[uuid.UUID | None, Query()] = None,
    unfiled: Annotated[bool, Query()] = False,
    cursor: Annotated[str | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
) -> LinkListResponse:
    """List the links of one state. Pass `next_cursor` back as `cursor`."""
    page = list_links(
        session,
        user,
        state=state,
        filters=LinkFilters(category_id=category_id, unfiled=unfiled),
        cursor=cursor,
        limit=limit,
    )
    return LinkListResponse(
        links=[_link_response(link, page.tags.get(link.id, [])) for link in page.links],
        next_cursor=page.next_cursor,
    )


@router.get("/link/counts", response_model=list[CategoryCount])
def link_counts_endpoint(
    session: SessionDep,
    user: CurrentUser,
    state: Annotated[ReadingLinkState, Query()] = ReadingLinkState.TO_READ,
) -> list[CategoryCount]:
    """How many links of a state each category has. Empty categories are absent."""
    counts = link_counts(session, user, state)
    return [
        CategoryCount(category_id=category_id, count=count)
        for category_id, count in counts.items()
    ]


@router.get("/link/{link_id}", response_model=LinkResponse)
def get_link_endpoint(
    link_id: uuid.UUID, session: SessionDep, user: CurrentUser
) -> LinkResponse:
    """One of the caller's links, in any state."""
    return _one_link_response(session, get_link(session, user, link_id))


@router.patch("/link/{link_id}", response_model=LinkResponse)
def update_link_endpoint(
    link_id: uuid.UUID,
    body: LinkUpdate,
    session: SessionDep,
    user: CurrentUser,
) -> LinkResponse:
    """Edit the title, category or notes. What the user sets wins over the analysis."""
    changes = cast("LinkChanges", body.model_dump(exclude_unset=True))
    return _one_link_response(session, update_link(session, user, link_id, changes))


@router.post("/link/{link_id}/discard", response_model=LinkResponse)
def discard_link_endpoint(
    link_id: uuid.UUID, session: SessionDep, user: CurrentUser
) -> LinkResponse:
    """Move a link to the Archive. 409 unless it is to read."""
    return _one_link_response(session, discard_link(session, user, link_id))


@router.post("/link/{link_id}/restore", response_model=LinkResponse)
def restore_link_endpoint(
    link_id: uuid.UUID, session: SessionDep, user: CurrentUser
) -> LinkResponse:
    """Move a discarded link back to read. 409 unless it is discarded."""
    return _one_link_response(session, restore_link(session, user, link_id))


@router.post("/link/{link_id}/retry", response_model=LinkResponse)
def retry_link_endpoint(
    link_id: uuid.UUID, session: SessionDep, user: CurrentUser
) -> LinkResponse:
    """Analyze a link again. A title or category the user set is kept."""
    return _one_link_response(session, retry_analysis(session, user, link_id))


@router.get("/link/{link_id}/suggestions", response_model=list[NoteSuggestionResponse])
def suggestions_endpoint(
    link_id: uuid.UUID,
    session: SessionDep,
    user: CurrentUser,
    searcher: NoteSearcherDep,
) -> list[NoteSuggestionResponse]:
    """Up to 5 notes the caller can edit that talk about the link's topic."""
    suggestions = suggest_notes(session, user, link_id, searcher)
    return [NoteSuggestionResponse.model_validate(s) for s in suggestions]


@router.post("/link/{link_id}/promote", response_model=PromoteResponse)
def promote_endpoint(
    link_id: uuid.UUID,
    body: PromoteRequest,
    session: SessionDep,
    user: CurrentUser,
) -> PromoteResponse:
    """Promote a link to read to an existing note, or to a new one.

    Nothing is written into the note. 409 unless the link is to read; 404
    for a note or notebook the caller can't see, 403 if they can't edit it.
    """
    link, note = promote_link(session, user, link_id, body.target())
    return PromoteResponse(
        link=_one_link_response(session, link),
        note_id=note.id,
        notebook_id=note.notebook_id,
    )


@router.delete("/link/{link_id}", status_code=204)
def delete_link_endpoint(
    link_id: uuid.UUID, session: SessionDep, user: CurrentUser
) -> None:
    """Delete a discarded or promoted link. 409 while it is to read."""
    delete_link(session, user, link_id)


@router.post("/link/{link_id}/tag", response_model=list[TagResponse])
def add_link_tag_endpoint(
    link_id: uuid.UUID,
    body: NoteTagAdd,
    session: SessionDep,
    user: CurrentUser,
) -> list[TagResponse]:
    """Tag a link, in any state, by id or by name (creating the tag if needed).

    Returns the link's tags after the change.
    """
    add_tag_to_link(session, user, link_id, tag_id=body.tag_id, name=body.name)
    tags = tags_for_links(session, [link_id]).get(link_id, [])
    return [TagResponse.model_validate(tag) for tag in tags]


@router.delete("/link/{link_id}/tag/{tag_id}", status_code=204)
def remove_link_tag_endpoint(
    link_id: uuid.UUID,
    tag_id: uuid.UUID,
    session: SessionDep,
    user: CurrentUser,
) -> None:
    """Remove a tag from a link. The tag stays in the user's vocabulary."""
    remove_tag_from_link(session, user, link_id, tag_id)
