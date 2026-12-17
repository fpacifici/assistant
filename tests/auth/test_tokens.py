"""Tests for the refresh token lifecycle: rotation, replay detection, logout."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from assistant.auth.exceptions import AuthError
from assistant.auth.service import (
    REFRESH_REUSE_GRACE,
    _hash_token,
    issue_tokens,
    logout_user,
    rotate_refresh_token,
)
from assistant.models.schema import RefreshToken, User, UserStatus


@pytest.fixture(autouse=True)
def _jwt_secret(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("JWT_SECRET", "test-jwt-secret-do-not-use-in-production")


def _make_user(session: Session, email: str = "tokens@example.com") -> User:
    user = User(email=email, firstname="T", lastname="U", status=UserStatus.ACTIVE.value)
    session.add(user)
    session.flush()
    return user


def _row(session: Session, raw: str) -> RefreshToken | None:
    return session.scalar(
        select(RefreshToken).where(RefreshToken.token_hash == _hash_token(raw))
    )


def _family_size(session: Session, family_id: object) -> int:
    return len(
        session.scalars(
            select(RefreshToken).where(RefreshToken.family_id == family_id)
        ).all()
    )


# --- Rotation ---


def test_rotate_keeps_old_token_and_links_new_one(db_session: Session) -> None:
    user = _make_user(db_session)
    _access, first = issue_tokens(db_session, user.uid)

    user_id, access, second = rotate_refresh_token(db_session, first)

    assert user_id == user.uid
    assert access
    old, new = _row(db_session, first), _row(db_session, second)
    assert old is not None
    assert new is not None
    assert new.parent_id == old.id
    assert new.family_id == old.family_id
    assert old.retired_at is None


def test_old_token_still_works_while_its_child_is_unused(db_session: Session) -> None:
    """A rotation whose response never reached the browser doesn't log it out."""
    user = _make_user(db_session)
    _access, first = issue_tokens(db_session, user.uid)
    rotate_refresh_token(db_session, first)  # response lost

    _user_id, _access, retry = rotate_refresh_token(db_session, first)

    assert _row(db_session, retry) is not None


def test_using_child_retires_parent(db_session: Session) -> None:
    user = _make_user(db_session)
    _access, first = issue_tokens(db_session, user.uid)
    _user_id, _access, second = rotate_refresh_token(db_session, first)

    rotate_refresh_token(db_session, second)

    old = _row(db_session, first)
    assert old is not None
    assert old.retired_at is not None


def test_retired_token_accepted_within_grace(db_session: Session) -> None:
    """Two tabs refreshing with the same cookie at once both succeed."""
    user = _make_user(db_session)
    _access, first = issue_tokens(db_session, user.uid)
    _user_id, _access, second = rotate_refresh_token(db_session, first)
    rotate_refresh_token(db_session, second)

    _user_id, _access, other_tab = rotate_refresh_token(db_session, first)

    assert _row(db_session, other_tab) is not None


def test_retired_token_after_grace_revokes_family(db_session: Session) -> None:
    user = _make_user(db_session)
    _access, first = issue_tokens(db_session, user.uid)
    _user_id, _access, second = rotate_refresh_token(db_session, first)
    _user_id, _access, third = rotate_refresh_token(db_session, second)
    old = _row(db_session, first)
    assert old is not None
    family_id = old.family_id
    old.retired_at = datetime.now(UTC) - REFRESH_REUSE_GRACE - timedelta(seconds=1)
    db_session.flush()

    with pytest.raises(AuthError):
        rotate_refresh_token(db_session, first)

    assert _family_size(db_session, family_id) == 0
    with pytest.raises(AuthError):
        rotate_refresh_token(db_session, third)


def test_replay_leaves_other_families_alone(db_session: Session) -> None:
    user = _make_user(db_session)
    _access, first = issue_tokens(db_session, user.uid)
    _access, other_session = issue_tokens(db_session, user.uid)
    _user_id, _access, second = rotate_refresh_token(db_session, first)
    rotate_refresh_token(db_session, second)
    old = _row(db_session, first)
    assert old is not None
    old.retired_at = datetime.now(UTC) - REFRESH_REUSE_GRACE - timedelta(seconds=1)
    db_session.flush()

    with pytest.raises(AuthError):
        rotate_refresh_token(db_session, first)

    rotate_refresh_token(db_session, other_session)


def test_rotate_unknown_token_raises(db_session: Session) -> None:
    with pytest.raises(AuthError):
        rotate_refresh_token(db_session, "not-a-token")


def test_rotate_expired_token_raises_and_deletes_it(db_session: Session) -> None:
    user = _make_user(db_session)
    _access, first = issue_tokens(db_session, user.uid)
    row = _row(db_session, first)
    assert row is not None
    row.expires_at = datetime.now(UTC) - timedelta(seconds=1)
    db_session.flush()

    with pytest.raises(AuthError):
        rotate_refresh_token(db_session, first)

    assert _row(db_session, first) is None


def test_rotate_purges_expired_tokens_of_the_user(db_session: Session) -> None:
    user = _make_user(db_session)
    _access, stale = issue_tokens(db_session, user.uid)
    _access, live = issue_tokens(db_session, user.uid)
    row = _row(db_session, stale)
    assert row is not None
    row.expires_at = datetime.now(UTC) - timedelta(days=1)
    db_session.flush()

    rotate_refresh_token(db_session, live)

    db_session.expire_all()
    assert _row(db_session, stale) is None


# --- Logout ---


def test_logout_deletes_the_whole_family(db_session: Session) -> None:
    user = _make_user(db_session)
    _access, first = issue_tokens(db_session, user.uid)
    _user_id, _access, second = rotate_refresh_token(db_session, first)
    new = _row(db_session, second)
    assert new is not None
    family_id = new.family_id

    logout_user(db_session, second)

    assert _family_size(db_session, family_id) == 0
