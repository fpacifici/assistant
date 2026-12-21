# Implementation plan: Tags on reading links

Users can tag a reading link with one or more of their tags, the same
per-user vocabulary as notes and blog posts. A link can be tagged as it is
added, before the analysis has run, and at any time after. Tags show on the
link card in every view: To read, Archive and Promoted.

## Context

- Tags are per user (`assistant.tags`, `notes/tags.py`). Names are matched
  trimmed and case-insensitive. `find_or_create_tag` and `get_tag` are the
  shared entry points.
- Blog posts already use this vocabulary through `post_tags`
  (`PostTag` in `models/schema.py`, `add_tag_to_post`, `remove_tag_from_post`
  and `tags_for_posts` in `blogs/service.py`, `POST /blogs/post/{id}/tag` and
  `DELETE /blogs/post/{id}/tag/{tag_id}`). Reading links have one owner, as
  posts do, so this plan **copies the post pattern** and does not invent a new
  one.
- The frontend already has `TagChips` (`components/TagChips.tsx`), the
  autocomplete chip input `PostCard` uses. It knows nothing about what is
  tagged.
- Links are loaded only through owner-filtered service functions
  (`reading/service.py: get_link`). Another user's link is a 404.
- The Alembic head is `a4c8e1f3b672`. Check again before generating the
  migration: CI has needed merge fixes after parallel PRs (#101, #104).

## Decisions

- **Same vocabulary, owner's tags only.** A link carries only its owner's
  tags, as a post does. Tagging a link with someone else's tag id is a 404
  (`TagNotFoundError`).
- **Tagging at add time.** `POST /reading/link` takes optional tag `names`.
  Each one is found or created by name in the same transaction as the link. Names
  are enough here: the add box has no link to attach ids to yet, and
  tagging by name already covers existing tags. One invalid name refuses the
  whole add (422), so no half-tagged link is left behind.
- **Tagging in any state and any analysis status.** Tags are the user's own
  data, like `user_notes`: `pending`, `failed`, `discarded` and `promoted`
  links can all be tagged and untagged.
- **The model never sees tags.** The analysis, retry and the worker don't
  change. This matches the blogs spec ("The model never sees them").
  *Open question*: if "before being summarized" meant the tags should guide
  the summary or the category, that is a change to the prompt in
  `reading/analysis.py` and needs its own decision about untrusted input.
- **Promotion does not copy tags to the note.** The reading spec says the
  system writes nothing into the note, and tags on a note are a separate
  decision. Listed as a follow-up.
- **Deleting a link cascades its tag links**, and deleting a tag would
  cascade too. Tags can't be deleted today.
- **Out of scope** (possible follow-ups): filtering the reading list by tag,
  counts per tag in the sidebar, copying tags to the note on promote, AI
  suggested tags.

## 1. Data model

`models/schema.py`: a `ReadingLinkTag` next to `PostTag`, a copy of it.

```python
class ReadingLinkTag(Base):
    """Links a ReadingLink to a Tag (m:n), from the same vocabulary as notes.

    A link has one owner, so all its tags are its owner's.
    """

    __tablename__ = "reading_link_tags"
    __table_args__ = (
        Index("ix_reading_link_tags_tag_id", "tag_id"),
        {"schema": "assistant"},
    )

    link_id  -> assistant.reading_links.id, ondelete CASCADE, PK
    tag_id   -> assistant.tags.id, ondelete CASCADE, PK
    created_at
```

Add `tag_links` on `ReadingLink` and `reading_link_tags` on `Tag` (next to
`note_links` and `post_links`), with `back_populates` and
`cascade="all, delete-orphan"` like the post relationships.

**Migration**: `alembic revision -m "add reading link tags"` on the current
head. It creates the table and the index, and `downgrade` drops them. The
model has to stay SQLite compatible for the tests (`create_all`).

## 2. Service (`reading/service.py`)

Under a `# --- Tags ---` section, mirroring `blogs/service.py`:

- `tags_for_links(session, link_ids) -> dict[UUID, list[Tag]]`: one query,
  ordered by `Tag.normalized_name`. Links without tags are absent. It doesn't
  check ownership: callers pass links they loaded for the owner.
- `add_tag_to_link(session, owner, link_id, *, tag_id=None, name=None) -> Tag`:
  exactly one of the two, `get_link` for ownership (`LinkNotFoundError`),
  `get_tag` or `find_or_create_tag`, then insert if missing. Idempotent.
- `remove_tag_from_link(session, owner, link_id, tag_id) -> None`: checks
  the link and the tag, deletes the row if there is one. Idempotent.
- `add_link(..., tag_names: Sequence[str] = ())`: after the flush, find or
  create each name (deduplicated on the normalized key) and link it. Do this
  before `queue_for_analysis`. Order doesn't matter to the worker, but a
  `InvalidTagNameError` then aborts before anything is queued.

Pull the shared "insert the link row if missing" into a small `_link_tag`
helper. Don't generalize across posts and links: two small copies are
clearer than a polymorphic helper over two association tables.

`list_links` already returns `LinkPage`. Add `tags: dict[UUID, list[Tag]]`
to it, filled with `tags_for_links` over the page, as `PostPage` does. One
extra query per page, no N+1.

## 3. API

`api/schemas/reading.py`:

- `LinkCreate.tags: list[TagName] = []`, where `TagName` is a stripped
  string of 1–64 characters (`MAX_TAG_NAME_LENGTH`), with at most ~20 items,
  so a bad request is a 422 from the schema and not from the service.
- `LinkResponse.tags: list[TagResponse] = []`.

`api/routes/reading.py`:

- `_link_response(link, tags)` takes the tags like `_post_response`. Every
  route that returns a link passes `tags_for_links(session, [link.id])`. The
  list route uses `page.tags`. `PromoteResponse.link` too.
- `POST /reading/link/{link_id}/tag` with the existing `NoteTagAdd` body
  (`tag_id` or `name`). It returns the link's tags after the change, like
  the post route.
- `DELETE /reading/link/{link_id}/tag/{tag_id}`, 204.
- Errors map as they already do: `LinkNotFoundError` and `TagNotFoundError`
  are 404, `InvalidTagNameError` is 422 (check `api/exceptions.py` handles
  all three for this router).

`cli/api_client.py`: `add-link --tag NAME` (repeatable), and the tags
printed in `list-links`. Also update the example in `AGENTS.md`.

## 4. Frontend

- `types`: `ReadingLink.tags: Tag[]`.
- `api/reading.ts`: `addLink(url, notes, tagNames)` sends `tags`;
  `addLinkTag(id, choice: TagChoice): Promise<Tag[]>` and
  `removeLinkTag(id, tagId)`, copied from `addPostTag` and `removePostTag`.
- `LinkCard`: render `TagChips` in every state, under the summary and next
  to the notes field. Add and remove go through their own mutations. On
  success, invalidate `READING_KEY`, and `['tags']` too when a tag was
  created by name, as `PostCard` does. Tag errors show inline through
  `TagChips`' `error` prop, not in the card's action error. Keep the chips
  active while the link is `pending`.
- `AddLinkBox`: a `TagChips` under the notes field, holding local state of
  chosen names. An existing tag picked from the list is stored by its name.
  The chips render as `{ id: normalizedName, name }` until the link exists.
  Cleared on success with the URL and the notes. Invalidate `['tags']` after
  an add that sent tags.
- Styling: reuse the post card's chip styles. Check the card on mobile
  (`0006-mobile-layout.md`): the chip input must wrap and not widen the card.

## 5. Tests

Python (`tests/reading/`, module-level functions):

- `add_link` with tag names: creates missing tags, reuses existing ones
  case-insensitively, deduplicates `"AI"` and `" ai "`, and an invalid name
  adds nothing.
- `add_tag_to_link` by id and by name. Idempotent. Another user's link is
  a `LinkNotFoundError` and another user's tag a `TagNotFoundError`. Works on
  `pending`, `discarded` and `promoted` links.
- `remove_tag_from_link`: idempotent, the tag stays in the vocabulary.
- `list_links` returns tags for each state's page, ordered by name.
- Deleting a link removes its tag links but not the tags.
- Routes: `POST /reading/link` with `tags`, the tag and untag routes,
  `tags` present in the list, get, patch, discard, restore, retry and promote
  responses, 404 across users, 422 for a 65 character name.
- The analysis processor leaves tags unchanged (one test, so a future prompt
  change notices).

Frontend (Vitest):

- `LinkCard.test.tsx`: chips render in all three states, add and remove call
  the API, and an error shows inline.
- `AddLinkBox`: chosen tags are sent with the URL and cleared after success.

Checks: `make check`, `make frontend-check`, `make frontend-test`.

## 6. Documentation

- `docs/specs/0009-reading-list.md`: add a **Tags** row to the Links table
  ("user, optional, same vocabulary as notes"), tags on the Add link box, and
  tag chips on the card in every view. Move "filter by tag" to Out of scope.
- `docs/architecture/reading.md`: `reading_link_tags` in Storage, the two
  routes, and "the model never sees tags" in Analysis.
- `docs/architecture/frontend.md` (Reading list): chips on the card and in
  the add box.

## Order of work

1. Model and migration, then service with tests.
2. Schemas, routes, API client CLI, with route tests.
3. Frontend types, API, `LinkCard`, then `AddLinkBox`, with tests.
4. Docs and spec.

Each step passes its checks on its own. Steps 1–2 and 3 can be separate PRs
if the review is easier that way.
