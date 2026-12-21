"""Tests for the reading list endpoints.

An error response rolls the test session back, users included, so a test that
goes on after one commits first (to the test's savepoint).
"""

from __future__ import annotations

import base64
import uuid
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING
from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient as FastAPITestClient

from assistant.api.app import create_app
from assistant.api.dependencies import get_session
from assistant.models.schema import (
    Category,
    Note,
    ReadingLink,
    ReadingLinkState,
    RoleName,
)
from assistant.notes.entitlements import grant_entitlement
from assistant.notes.service import create_note, create_notebook
from assistant.notes.user_service import delete_user
from assistant.vectors.search import ChunkHit

if TYPE_CHECKING:
    from fastapi.testclient import TestClient
    from sqlalchemy.orm import Session

    from assistant.models.schema import User

Headers = dict[str, str]
URL = "https://example.com/article"


def _add(client: TestClient, headers: Headers, url: str = URL) -> dict:
    response = client.post("/reading/link", json={"url": url}, headers=headers)
    assert response.status_code == 201, response.text
    return response.json()


def _category(session: Session, owner: User, name: str = "Tech") -> Category:
    category = Category(owner_id=owner.uid, name=name)
    session.add(category)
    session.flush()
    return category


def _link(  # noqa: PLR0913
    session: Session,
    owner: User,
    key: str,
    *,
    state: ReadingLinkState = ReadingLinkState.TO_READ,
    category: Category | None = None,
    created_at: datetime | None = None,
    decided_at: datetime | None = None,
) -> ReadingLink:
    link = ReadingLink(
        owner_id=owner.uid,
        url=f"https://example.com/{key}",
        url_key=key,
        state=state.value,
        category_id=category.id if category else None,
        created_at=created_at or datetime.now(UTC),
        decided_at=decided_at,
    )
    session.add(link)
    session.flush()
    return link


def _ids(client: TestClient, headers: Headers, **params: object) -> list[str]:
    response = client.get("/reading/link", params=params, headers=headers)
    assert response.status_code == 200, response.text
    return [link["id"] for link in response.json()["links"]]


# --- Adding ---


def test_add_link_is_pending_and_to_read(
    client: TestClient, auth_headers: Headers
) -> None:
    link = _add(client, auth_headers, "https://example.com/article?utm_source=feed")
    assert link["url"] == URL
    assert link["analysis_status"] == "pending"
    assert link["state"] == "to_read"
    assert link["title"] is None
    assert link["category_id"] is None
    assert link["link_type"] is None
    assert link["user_notes"] is None


def test_add_link_with_notes(client: TestClient, auth_headers: Headers) -> None:
    response = client.post(
        "/reading/link",
        json={"url": URL, "user_notes": "Read section 3"},
        headers=auth_headers,
    )
    assert response.status_code == 201, response.text
    assert response.json()["user_notes"] == "Read section 3"


def test_blank_notes_on_add_are_none(client: TestClient, auth_headers: Headers) -> None:
    response = client.post(
        "/reading/link", json={"url": URL, "user_notes": "   "}, headers=auth_headers
    )
    assert response.status_code == 201, response.text
    assert response.json()["user_notes"] is None


def test_notes_on_add_are_limited(client: TestClient, auth_headers: Headers) -> None:
    response = client.post(
        "/reading/link",
        json={"url": URL, "user_notes": "x" * 10_001},
        headers=auth_headers,
    )
    assert response.status_code == 422


def test_duplicate_points_to_the_existing_link(
    client: TestClient, auth_headers: Headers, db_session: Session
) -> None:
    first = _add(client, auth_headers)
    db_session.commit()
    again = client.post(
        "/reading/link", json={"url": "http://EXAMPLE.com/article/"}, headers=auth_headers
    )
    assert again.status_code == 409
    assert again.json()["link_id"] == first["id"]


def test_duplicate_counts_in_any_state(
    client: TestClient, auth_headers: Headers, db_session: Session
) -> None:
    first = _add(client, auth_headers)
    client.post(f"/reading/link/{first['id']}/discard", headers=auth_headers)
    db_session.commit()
    again = client.post("/reading/link", json={"url": URL}, headers=auth_headers)
    assert again.status_code == 409


def test_two_users_can_save_the_same_url(
    client: TestClient, auth_headers: Headers, other_auth_headers: Headers
) -> None:
    _add(client, auth_headers)
    _add(client, other_auth_headers)


def test_invalid_url_is_refused(client: TestClient, auth_headers: Headers) -> None:
    response = client.post(
        "/reading/link", json={"url": "ftp://example.com/x"}, headers=auth_headers
    )
    assert response.status_code == 422
    assert "http" in response.json()["detail"]


# --- Listing ---


def test_to_read_is_oldest_first_and_paged(
    client: TestClient, auth_headers: Headers, db_session: Session, test_user: User
) -> None:
    now = datetime.now(UTC)
    links = [
        _link(db_session, test_user, f"k{i}", created_at=now - timedelta(minutes=10 - i))
        for i in range(5)
    ]
    first = client.get("/reading/link", params={"limit": 2}, headers=auth_headers).json()
    assert [link["id"] for link in first["links"]] == [str(links[0].id), str(links[1].id)]
    rest = _ids(client, auth_headers, limit=10, cursor=first["next_cursor"])
    assert rest == [str(link.id) for link in links[2:]]


def test_archive_is_most_recently_discarded_first(
    client: TestClient, auth_headers: Headers, db_session: Session, test_user: User
) -> None:
    now = datetime.now(UTC)
    old = _link(
        db_session,
        test_user,
        "old",
        state=ReadingLinkState.DISCARDED,
        decided_at=now - timedelta(days=1),
    )
    recent = _link(
        db_session, test_user, "recent", state=ReadingLinkState.DISCARDED, decided_at=now
    )
    _link(db_session, test_user, "unread")
    page = client.get(
        "/reading/link", params={"state": "discarded", "limit": 1}, headers=auth_headers
    ).json()
    assert [link["id"] for link in page["links"]] == [str(recent.id)]
    rest = _ids(client, auth_headers, state="discarded", cursor=page["next_cursor"])
    assert rest == [str(old.id)]


def test_filter_by_category_and_unfiled(
    client: TestClient, auth_headers: Headers, db_session: Session, test_user: User
) -> None:
    category = _category(db_session, test_user)
    filed = _link(db_session, test_user, "filed", category=category)
    unfiled = _link(db_session, test_user, "unfiled")
    assert _ids(client, auth_headers, category_id=category.id) == [str(filed.id)]
    assert _ids(client, auth_headers, unfiled=True) == [str(unfiled.id)]


def test_category_and_unfiled_together_are_refused(
    client: TestClient, auth_headers: Headers, db_session: Session, test_user: User
) -> None:
    category = _category(db_session, test_user)
    response = client.get(
        "/reading/link",
        params={"category_id": category.id, "unfiled": True},
        headers=auth_headers,
    )
    assert response.status_code == 422


@pytest.mark.parametrize(
    "cursor",
    [
        "not-a-cursor",
        base64.urlsafe_b64encode(b'["yesterday", 1]').decode(),
        base64.urlsafe_b64encode(b'{"a": 1}').decode(),
    ],
)
def test_bad_cursor_is_refused(
    client: TestClient, auth_headers: Headers, cursor: str
) -> None:
    response = client.get(
        "/reading/link", params={"cursor": cursor}, headers=auth_headers
    )
    assert response.status_code == 422


def test_counts_per_category(
    client: TestClient, auth_headers: Headers, db_session: Session, test_user: User
) -> None:
    category = _category(db_session, test_user)
    _link(db_session, test_user, "a", category=category)
    _link(db_session, test_user, "b", category=category)
    _link(db_session, test_user, "c")
    _link(db_session, test_user, "d", state=ReadingLinkState.DISCARDED)
    counts = client.get("/reading/link/counts", headers=auth_headers).json()
    assert {(c["category_id"], c["count"]) for c in counts} == {
        (str(category.id), 2),
        (None, 1),
    }
    archived = client.get(
        "/reading/link/counts", params={"state": "discarded"}, headers=auth_headers
    ).json()
    assert archived == [{"category_id": None, "count": 1}]


# --- Editing ---


def test_edit_title_category_and_notes(
    client: TestClient, auth_headers: Headers, db_session: Session, test_user: User
) -> None:
    category = _category(db_session, test_user)
    link = _add(client, auth_headers)
    url = f"/reading/link/{link['id']}"
    edited = client.patch(
        url,
        json={
            "title": "  My title ",
            "category_id": str(category.id),
            "user_notes": "Read section 3",
        },
        headers=auth_headers,
    ).json()
    assert edited["title"] == "My title"
    assert edited["category_id"] == str(category.id)
    assert edited["user_notes"] == "Read section 3"
    row = db_session.get(ReadingLink, uuid.UUID(link["id"]))
    assert row is not None
    assert row.title_edited
    assert row.category_set_by_user

    cleared = client.patch(
        url, json={"title": "", "category_id": None}, headers=auth_headers
    ).json()
    assert cleared["title"] is None
    assert cleared["category_id"] is None
    assert cleared["user_notes"] == "Read section 3"
    db_session.refresh(row)
    assert not row.title_edited
    assert row.category_set_by_user


def test_cannot_move_into_another_users_category(
    client: TestClient, auth_headers: Headers, db_session: Session, other_user: User
) -> None:
    category = _category(db_session, other_user)
    link = _add(client, auth_headers)
    response = client.patch(
        f"/reading/link/{link['id']}",
        json={"category_id": str(category.id)},
        headers=auth_headers,
    )
    assert response.status_code == 404


# --- States ---


def test_discard_restore_and_delete(client: TestClient, auth_headers: Headers) -> None:
    link = _add(client, auth_headers)
    url = f"/reading/link/{link['id']}"
    discarded = client.post(f"{url}/discard", headers=auth_headers).json()
    assert discarded["state"] == "discarded"
    assert discarded["decided_at"] is not None
    restored = client.post(f"{url}/restore", headers=auth_headers).json()
    assert restored["state"] == "to_read"
    assert restored["decided_at"] is None
    client.post(f"{url}/discard", headers=auth_headers)
    assert client.delete(url, headers=auth_headers).status_code == 204
    assert client.get(url, headers=auth_headers).status_code == 404


def test_a_link_to_read_cannot_be_deleted_or_restored(
    client: TestClient, auth_headers: Headers, db_session: Session
) -> None:
    link = _add(client, auth_headers)
    db_session.commit()
    url = f"/reading/link/{link['id']}"
    deleted = client.delete(url, headers=auth_headers)
    assert deleted.status_code == 409
    assert "still to read" in deleted.json()["detail"]
    assert client.post(f"{url}/restore", headers=auth_headers).status_code == 409


def test_a_promoted_link_is_final_but_can_be_deleted(
    client: TestClient, auth_headers: Headers, db_session: Session, test_user: User
) -> None:
    link = _link(db_session, test_user, "p", state=ReadingLinkState.PROMOTED)
    db_session.commit()
    url = f"/reading/link/{link.id}"
    assert client.post(f"{url}/discard", headers=auth_headers).status_code == 409
    assert client.post(f"{url}/restore", headers=auth_headers).status_code == 409
    assert client.delete(url, headers=auth_headers).status_code == 204


# --- Categories and users ---


def test_deleting_a_category_moves_links_to_unfiled(
    client: TestClient, auth_headers: Headers, db_session: Session, test_user: User
) -> None:
    category = _category(db_session, test_user)
    link = _link(db_session, test_user, "a", category=category)
    assert client.delete(
        f"/category/{category.id}", headers=auth_headers
    ).status_code == (204)
    read = client.get(f"/reading/link/{link.id}", headers=auth_headers).json()
    assert read["category_id"] is None


def test_deleting_a_user_deletes_their_links(
    client: TestClient, auth_headers: Headers, db_session: Session, test_user: User
) -> None:
    _add(client, auth_headers)
    delete_user(db_session, test_user.uid)
    assert db_session.query(ReadingLink).count() == 0


# --- Ownership ---


def test_another_users_link_is_not_found(
    client: TestClient,
    auth_headers: Headers,
    other_auth_headers: Headers,
    db_session: Session,
) -> None:
    link = _add(client, auth_headers)
    db_session.commit()
    url = f"/reading/link/{link['id']}"
    other = other_auth_headers
    assert client.get(url, headers=other).status_code == 404
    assert client.patch(url, json={"title": "x"}, headers=other).status_code == 404
    assert client.post(f"{url}/discard", headers=other).status_code == 404
    assert client.delete(url, headers=other).status_code == 404
    assert _ids(client, other) == []


def test_requires_authentication(client: TestClient) -> None:
    assert client.get("/reading/link").status_code == 401
    assert client.post("/reading/link", json={"url": URL}).status_code == 401


# --- Retry ---


def test_retry_starts_the_analysis_over(
    client: TestClient, auth_headers: Headers, db_session: Session, test_user: User
) -> None:
    category = _category(db_session, test_user)
    link = _link(db_session, test_user, "f", category=category)
    link.analysis_status = "failed"
    link.attempts = 3
    link.last_error = "The server answered HTTP 500"
    link.title = "Mine"
    link.title_edited = True
    link.category_set_by_user = True
    db_session.flush()

    retried = client.post(f"/reading/link/{link.id}/retry", headers=auth_headers).json()
    assert retried["analysis_status"] == "pending"
    assert retried["last_error"] is None
    assert retried["title"] == "Mine"
    db_session.refresh(link)
    assert link.attempts == 0
    assert link.title_edited
    assert link.category_set_by_user
    assert link.category_id == category.id


def test_retry_of_another_users_link_is_not_found(
    client: TestClient, other_auth_headers: Headers, db_session: Session, test_user: User
) -> None:
    link = _link(db_session, test_user, "f")
    db_session.commit()
    response = client.post(f"/reading/link/{link.id}/retry", headers=other_auth_headers)
    assert response.status_code == 404


# --- Promotion ---


def test_promote_to_a_new_note(
    client: TestClient, auth_headers: Headers, db_session: Session, test_user: User
) -> None:
    notebook = create_notebook(db_session, "Reading", test_user)
    link = _add(client, auth_headers)
    response = client.post(
        f"/reading/link/{link['id']}/promote",
        json={"notebook_id": str(notebook.id), "title": "  B-trees "},
        headers=auth_headers,
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["notebook_id"] == str(notebook.id)
    assert body["link"]["state"] == "promoted"
    assert body["link"]["note_id"] == body["note_id"]
    assert body["link"]["note_notebook_id"] == str(notebook.id)
    assert body["link"]["decided_at"] is not None
    note = db_session.get(Note, uuid.UUID(body["note_id"]))
    assert note is not None
    assert note.title == "B-trees"
    assert note.nodes == []

    promoted = client.get(
        "/reading/link", params={"state": "promoted"}, headers=auth_headers
    ).json()["links"]
    assert [(p["id"], p["note_notebook_id"]) for p in promoted] == [
        (link["id"], str(notebook.id))
    ]


def test_promote_to_an_existing_note_leaves_it_unchanged(
    client: TestClient, auth_headers: Headers, db_session: Session, test_user: User
) -> None:
    notebook = create_notebook(db_session, "Reading", test_user)
    note = create_note(db_session, notebook.id, test_user, "Databases")
    link = _add(client, auth_headers)
    response = client.post(
        f"/reading/link/{link['id']}/promote",
        json={"note_id": str(note.id)},
        headers=auth_headers,
    )
    assert response.status_code == 200, response.text
    assert response.json()["note_id"] == str(note.id)
    db_session.refresh(note)
    assert note.title == "Databases"


def test_promotion_is_final(
    client: TestClient, auth_headers: Headers, db_session: Session, test_user: User
) -> None:
    notebook = create_notebook(db_session, "Reading", test_user)
    note = create_note(db_session, notebook.id, test_user, "Databases")
    link = _add(client, auth_headers)
    url = f"/reading/link/{link['id']}"
    client.post(f"{url}/promote", json={"note_id": str(note.id)}, headers=auth_headers)
    db_session.commit()
    again = client.post(
        f"{url}/promote", json={"note_id": str(note.id)}, headers=auth_headers
    )
    assert again.status_code == 409
    assert client.post(f"{url}/discard", headers=auth_headers).status_code == 409


def test_a_discarded_link_cannot_be_promoted(
    client: TestClient, auth_headers: Headers, db_session: Session, test_user: User
) -> None:
    notebook = create_notebook(db_session, "Reading", test_user)
    link = _add(client, auth_headers)
    client.post(f"/reading/link/{link['id']}/discard", headers=auth_headers)
    db_session.commit()
    response = client.post(
        f"/reading/link/{link['id']}/promote",
        json={"notebook_id": str(notebook.id), "title": "x"},
        headers=auth_headers,
    )
    assert response.status_code == 409


def test_promote_to_a_note_the_user_cannot_see_is_not_found(
    client: TestClient,
    auth_headers: Headers,
    db_session: Session,
    other_user: User,
) -> None:
    notebook = create_notebook(db_session, "Theirs", other_user)
    note = create_note(db_session, notebook.id, other_user, "Private")
    link = _add(client, auth_headers)
    db_session.commit()
    response = client.post(
        f"/reading/link/{link['id']}/promote",
        json={"note_id": str(note.id)},
        headers=auth_headers,
    )
    assert response.status_code == 404
    read = client.get(f"/reading/link/{link['id']}", headers=auth_headers).json()
    assert read["state"] == "to_read"


def test_promote_to_a_note_the_user_can_only_view_is_forbidden(
    client: TestClient,
    auth_headers: Headers,
    db_session: Session,
    other_user: User,
    test_user: User,
) -> None:
    notebook = create_notebook(db_session, "Theirs", other_user)
    note = create_note(db_session, notebook.id, other_user, "Shared")
    grant_entitlement(
        db_session,
        other_user,
        note_id=note.id,
        grantee_email=test_user.email,
        role_name=RoleName.NOTE_VIEWER,
    )
    link = _add(client, auth_headers)
    db_session.commit()
    response = client.post(
        f"/reading/link/{link['id']}/promote",
        json={"note_id": str(note.id)},
        headers=auth_headers,
    )
    assert response.status_code == 403


def test_promote_into_a_notebook_without_create_rights_is_refused(
    client: TestClient,
    auth_headers: Headers,
    db_session: Session,
    other_user: User,
) -> None:
    notebook = create_notebook(db_session, "Theirs", other_user)
    link = _add(client, auth_headers)
    db_session.commit()
    response = client.post(
        f"/reading/link/{link['id']}/promote",
        json={"notebook_id": str(notebook.id), "title": "x"},
        headers=auth_headers,
    )
    assert response.status_code == 404


@pytest.mark.parametrize(
    "body",
    [
        {},
        {"title": "x"},
        {"notebook_id": str(uuid.uuid4())},
        {"note_id": str(uuid.uuid4()), "notebook_id": str(uuid.uuid4()), "title": "x"},
        {"notebook_id": str(uuid.uuid4()), "title": "  "},
    ],
)
def test_promote_needs_one_target(
    client: TestClient, auth_headers: Headers, body: dict[str, str]
) -> None:
    link = _add(client, auth_headers)
    response = client.post(
        f"/reading/link/{link['id']}/promote", json=body, headers=auth_headers
    )
    assert response.status_code == 422


# --- Suggestions ---


def test_suggestions_need_ai(client: TestClient, auth_headers: Headers) -> None:
    link = _add(client, auth_headers)
    response = client.get(f"/reading/link/{link['id']}/suggestions", headers=auth_headers)
    assert response.status_code == 503


@pytest.fixture
def searcher() -> MagicMock:
    return MagicMock()


@pytest.fixture
def ai_client(db_session: Session, searcher: MagicMock) -> Iterator[TestClient]:
    def override_get_session() -> Iterator[Session]:
        yield db_session

    app = create_app(note_searcher=searcher)
    app.dependency_overrides[get_session] = override_get_session
    with FastAPITestClient(app) as tc:
        yield tc


def _hit(note_id: uuid.UUID, title: str, content: str = "Some text") -> ChunkHit:
    return ChunkHit(
        note_id=note_id,
        notebook_id=uuid.uuid4(),
        title=title,
        notebook_name="Notebook",
        content=content,
        score=0.1,
    )


def test_suggestions_group_chunks_by_note_and_keep_five(
    ai_client: TestClient,
    auth_headers: Headers,
    db_session: Session,
    test_user: User,
    searcher: MagicMock,
) -> None:
    create_notebook(db_session, "Mine", test_user)
    link = _link(db_session, test_user, "s")
    link.summary = "About B-trees"
    db_session.flush()
    first = uuid.uuid4()
    others = [uuid.uuid4() for _ in range(6)]
    searcher.search.return_value = [
        _hit(first, "First", "x " * 400),
        _hit(first, "First again"),
        *[_hit(note_id, f"Note {i}") for i, note_id in enumerate(others)],
    ]
    response = ai_client.get(f"/reading/link/{link.id}/suggestions", headers=auth_headers)
    assert response.status_code == 200, response.text
    suggestions = response.json()
    assert [s["title"] for s in suggestions] == [
        "First",
        "Note 0",
        "Note 1",
        "Note 2",
        "Note 3",
    ]
    assert len(suggestions[0]["passage"]) <= 300
    query = searcher.search.call_args.args[2]
    assert query == "About B-trees"
    scope = searcher.search.call_args.kwargs["scope"]
    assert scope.notebook_ids


def test_suggestions_use_the_title_without_a_summary(
    ai_client: TestClient,
    auth_headers: Headers,
    db_session: Session,
    test_user: User,
    searcher: MagicMock,
) -> None:
    create_notebook(db_session, "Mine", test_user)
    link = _link(db_session, test_user, "s")
    link.title = "A video"
    db_session.flush()
    searcher.search.return_value = []
    ai_client.get(f"/reading/link/{link.id}/suggestions", headers=auth_headers)
    assert searcher.search.call_args.args[2] == "A video"


def test_no_suggestions_without_editable_notes(
    ai_client: TestClient,
    auth_headers: Headers,
    db_session: Session,
    test_user: User,
    searcher: MagicMock,
) -> None:
    link = _link(db_session, test_user, "s")
    response = ai_client.get(f"/reading/link/{link.id}/suggestions", headers=auth_headers)
    assert response.json() == []
    searcher.search.assert_not_called()


# --- Tags ---


def _tag_names(link: dict) -> list[str]:
    return [tag["name"] for tag in link["tags"]]


def test_add_link_with_tags(client: TestClient, auth_headers: Headers) -> None:
    response = client.post(
        "/reading/link",
        json={"url": URL, "tags": ["Databases", " ai "]},
        headers=auth_headers,
    )
    assert response.status_code == 201, response.text
    assert _tag_names(response.json()) == ["ai", "Databases"]
    vocabulary = client.get("/tag", headers=auth_headers).json()
    assert sorted(tag["name"] for tag in vocabulary) == ["Databases", "ai"]


def test_a_link_added_without_tags_has_none(
    client: TestClient, auth_headers: Headers
) -> None:
    assert _add(client, auth_headers)["tags"] == []


@pytest.mark.parametrize("name", ["", "   ", "x" * 65])
def test_add_link_refuses_an_invalid_tag(
    client: TestClient, auth_headers: Headers, name: str
) -> None:
    response = client.post(
        "/reading/link", json={"url": URL, "tags": [name]}, headers=auth_headers
    )
    assert response.status_code == 422


def test_add_link_limits_the_number_of_tags(
    client: TestClient, auth_headers: Headers
) -> None:
    tags = [f"t{i}" for i in range(21)]
    response = client.post(
        "/reading/link", json={"url": URL, "tags": tags}, headers=auth_headers
    )
    assert response.status_code == 422


def test_tag_and_untag_a_link(client: TestClient, auth_headers: Headers) -> None:
    link = _add(client, auth_headers)
    url = f"/reading/link/{link['id']}"
    tags = client.post(f"{url}/tag", json={"name": "AI"}, headers=auth_headers)
    assert tags.status_code == 200, tags.text
    [tag] = tags.json()
    assert tag["name"] == "AI"
    again = client.post(f"{url}/tag", json={"tag_id": tag["id"]}, headers=auth_headers)
    assert again.json() == [tag]
    assert client.get(url, headers=auth_headers).json()["tags"] == [tag]

    removed = client.delete(f"{url}/tag/{tag['id']}", headers=auth_headers)
    assert removed.status_code == 204
    assert client.get(url, headers=auth_headers).json()["tags"] == []


def test_tag_needs_an_id_or_a_name(client: TestClient, auth_headers: Headers) -> None:
    link = _add(client, auth_headers)
    response = client.post(
        f"/reading/link/{link['id']}/tag", json={}, headers=auth_headers
    )
    assert response.status_code == 422


def test_tags_are_in_every_link_response(
    client: TestClient, auth_headers: Headers, db_session: Session, test_user: User
) -> None:
    link = client.post(
        "/reading/link", json={"url": URL, "tags": ["AI"]}, headers=auth_headers
    ).json()
    url = f"/reading/link/{link['id']}"
    responses = [
        client.patch(url, json={"title": "T"}, headers=auth_headers).json(),
        client.post(f"{url}/retry", headers=auth_headers).json(),
        client.post(f"{url}/discard", headers=auth_headers).json(),
    ]
    listed = client.get(
        "/reading/link", params={"state": "discarded"}, headers=auth_headers
    ).json()["links"]
    responses.append(listed[0])
    responses.append(client.post(f"{url}/restore", headers=auth_headers).json())
    notebook = create_notebook(db_session, "Reading", test_user)
    db_session.commit()
    promoted = client.post(
        f"{url}/promote",
        json={"notebook_id": str(notebook.id), "title": "From a link"},
        headers=auth_headers,
    )
    assert promoted.status_code == 200, promoted.text
    responses.append(promoted.json()["link"])
    listed = client.get(
        "/reading/link", params={"state": "promoted"}, headers=auth_headers
    ).json()["links"]
    responses.append(listed[0])
    assert all(_tag_names(r) == ["AI"] for r in responses)


def test_another_users_link_cannot_be_tagged(
    client: TestClient,
    auth_headers: Headers,
    other_auth_headers: Headers,
    db_session: Session,
) -> None:
    link = client.post(
        "/reading/link", json={"url": URL, "tags": ["AI"]}, headers=auth_headers
    ).json()
    db_session.commit()
    url = f"/reading/link/{link['id']}"
    tag_id = link["tags"][0]["id"]
    added = client.post(f"{url}/tag", json={"name": "x"}, headers=other_auth_headers)
    assert added.status_code == 404
    removed = client.delete(f"{url}/tag/{tag_id}", headers=other_auth_headers)
    assert removed.status_code == 404


def test_another_users_tag_cannot_be_applied(
    client: TestClient,
    auth_headers: Headers,
    other_auth_headers: Headers,
    db_session: Session,
) -> None:
    link = _add(client, auth_headers)
    theirs = client.post("/tag", json={"name": "Theirs"}, headers=other_auth_headers)
    assert theirs.status_code in (200, 201), theirs.text
    db_session.commit()
    response = client.post(
        f"/reading/link/{link['id']}/tag",
        json={"tag_id": theirs.json()["id"]},
        headers=auth_headers,
    )
    assert response.status_code == 404
