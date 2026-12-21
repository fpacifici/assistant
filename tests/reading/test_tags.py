"""Tests for tags on reading links."""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from assistant.models.schema import (
    ReadingLink,
    ReadingLinkState,
    ReadingLinkTag,
    Tag,
    User,
)
from assistant.notes.exceptions import InvalidTagNameError, TagNotFoundError
from assistant.notes.tags import find_or_create_tag, list_tags
from assistant.reading.exceptions import LinkNotFoundError
from assistant.reading.service import (
    add_link,
    add_tag_to_link,
    delete_link,
    list_links,
    remove_tag_from_link,
    tags_for_links,
)

if TYPE_CHECKING:
    from sqlalchemy.orm import Session


@pytest.fixture
def owner(db_session: Session) -> User:
    user = User(email="reader@example.com", firstname="R", lastname="R")
    db_session.add(user)
    db_session.flush()
    return user


@pytest.fixture
def other(db_session: Session) -> User:
    user = User(email="other@example.com", firstname="O", lastname="O")
    db_session.add(user)
    db_session.flush()
    return user


def _names(session: Session, link: ReadingLink) -> list[str]:
    return [tag.name for tag in tags_for_links(session, [link.id]).get(link.id, [])]


# --- Tagging on add ---


def test_add_link_with_tags_creates_and_reuses_them(
    db_session: Session, owner: User
) -> None:
    existing, _ = find_or_create_tag(db_session, owner, "Databases")
    link = add_link(
        db_session, owner, "https://example.com/a", tag_names=["databases", "AI"]
    )
    tags = tags_for_links(db_session, [link.id])[link.id]
    assert [tag.name for tag in tags] == ["AI", "Databases"]
    assert existing in tags
    assert len(list_tags(db_session, owner)) == 2


def test_add_link_counts_a_name_once(db_session: Session, owner: User) -> None:
    link = add_link(db_session, owner, "https://example.com/a", tag_names=["AI", " ai "])
    assert _names(db_session, link) == ["AI"]


def test_add_link_with_an_invalid_tag_adds_nothing(
    db_session: Session, owner: User
) -> None:
    with pytest.raises(InvalidTagNameError):
        add_link(db_session, owner, "https://example.com/a", tag_names=["ok", " "])
    assert db_session.query(ReadingLink).count() == 0
    assert db_session.query(Tag).count() == 0


def test_add_link_without_tags_has_none(db_session: Session, owner: User) -> None:
    link = add_link(db_session, owner, "https://example.com/a")
    assert tags_for_links(db_session, [link.id]) == {}


# --- Tagging and untagging ---


def test_tag_by_id_and_by_name(db_session: Session, owner: User) -> None:
    link = add_link(db_session, owner, "https://example.com/a")
    tag, _ = find_or_create_tag(db_session, owner, "Reading")
    add_tag_to_link(db_session, owner, link.id, tag_id=tag.id)
    created = add_tag_to_link(db_session, owner, link.id, name="New")
    assert created.owner_id == owner.uid
    assert _names(db_session, link) == ["New", "Reading"]


def test_tagging_is_idempotent(db_session: Session, owner: User) -> None:
    link = add_link(db_session, owner, "https://example.com/a")
    add_tag_to_link(db_session, owner, link.id, name="AI")
    add_tag_to_link(db_session, owner, link.id, name="ai")
    assert _names(db_session, link) == ["AI"]


def test_tag_needs_exactly_one_of_id_or_name(db_session: Session, owner: User) -> None:
    link = add_link(db_session, owner, "https://example.com/a")
    with pytest.raises(ValueError, match="Exactly one"):
        add_tag_to_link(db_session, owner, link.id)


@pytest.mark.parametrize("state", [ReadingLinkState.DISCARDED, ReadingLinkState.PROMOTED])
def test_links_can_be_tagged_in_any_state(
    db_session: Session, owner: User, state: ReadingLinkState
) -> None:
    link = add_link(db_session, owner, "https://example.com/a")
    link.state = state.value
    db_session.flush()
    add_tag_to_link(db_session, owner, link.id, name="AI")
    assert _names(db_session, link) == ["AI"]


def test_another_users_link_cannot_be_tagged(
    db_session: Session, owner: User, other: User
) -> None:
    link = add_link(db_session, owner, "https://example.com/a")
    with pytest.raises(LinkNotFoundError):
        add_tag_to_link(db_session, other, link.id, name="AI")


def test_another_users_tag_cannot_be_used(
    db_session: Session, owner: User, other: User
) -> None:
    link = add_link(db_session, owner, "https://example.com/a")
    theirs, _ = find_or_create_tag(db_session, other, "Theirs")
    with pytest.raises(TagNotFoundError):
        add_tag_to_link(db_session, owner, link.id, tag_id=theirs.id)


def test_untag_keeps_the_tag_and_is_idempotent(db_session: Session, owner: User) -> None:
    link = add_link(db_session, owner, "https://example.com/a")
    tag = add_tag_to_link(db_session, owner, link.id, name="AI")
    remove_tag_from_link(db_session, owner, link.id, tag.id)
    remove_tag_from_link(db_session, owner, link.id, tag.id)
    assert _names(db_session, link) == []
    assert list_tags(db_session, owner) == [tag]


def test_another_user_cannot_untag(db_session: Session, owner: User, other: User) -> None:
    link = add_link(db_session, owner, "https://example.com/a")
    tag = add_tag_to_link(db_session, owner, link.id, name="AI")
    with pytest.raises(LinkNotFoundError):
        remove_tag_from_link(db_session, other, link.id, tag.id)


# --- Lists and deletion ---


@pytest.mark.parametrize("state", list(ReadingLinkState))
def test_list_returns_the_tags_of_each_link(
    db_session: Session, owner: User, state: ReadingLinkState
) -> None:
    tagged = add_link(db_session, owner, "https://example.com/a", tag_names=["b", "A"])
    untagged = add_link(db_session, owner, "https://example.com/b")
    for link in (tagged, untagged):
        link.state = state.value
    db_session.flush()
    page = list_links(db_session, owner, state=state)
    assert {link.id for link in page.links} == {tagged.id, untagged.id}
    assert [tag.name for tag in page.tags[tagged.id]] == ["A", "b"]
    assert untagged.id not in page.tags


def test_deleting_a_link_keeps_its_tags(db_session: Session, owner: User) -> None:
    link = add_link(db_session, owner, "https://example.com/a", tag_names=["AI"])
    link.state = ReadingLinkState.DISCARDED.value
    db_session.flush()
    delete_link(db_session, owner, link.id)
    assert db_session.query(ReadingLinkTag).count() == 0
    assert [tag.name for tag in list_tags(db_session, owner)] == ["AI"]
