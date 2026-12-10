from uuid import UUID

import pytest

from app.api.guest_session.service import (
    GUEST_SESSION_TTL_SECONDS,
    sign_guest_session,
    verify_guest_session,
)

_GUEST_ID = UUID("85bcd003-f028-4e51-9079-c317c81b27ad")
_KEY = b"synthetic-key-for-unit-tests-only"
_NOW = 1_800_000_000


def test_guest_token_expires_at_the_signed_deadline() -> None:
    token = sign_guest_session(_GUEST_ID, key=_KEY, now=_NOW)
    deadline = _NOW + GUEST_SESSION_TTL_SECONDS

    assert verify_guest_session(token, key=_KEY, now=deadline - 1) == _GUEST_ID
    assert verify_guest_session(token, key=_KEY, now=deadline) is None


@pytest.mark.parametrize("part", [0, 1, 2], ids=["guest-id", "expiry", "signature"])
def test_guest_token_rejects_modified_fields(part: int) -> None:
    parts = sign_guest_session(_GUEST_ID, key=_KEY, now=_NOW).split(".")
    value = parts[part]
    parts[part] = ("2" if value[0] != "2" else "3") + value[1:]

    assert verify_guest_session(".".join(parts), key=_KEY, now=_NOW) is None


def test_guest_token_rejects_a_different_key() -> None:
    token = sign_guest_session(_GUEST_ID, key=_KEY, now=_NOW)

    assert verify_guest_session(token, key=b"another-synthetic-key", now=_NOW) is None


@pytest.mark.parametrize("token", ["", "not-a-token", "не токен", "0" * 256])
def test_guest_token_rejects_malformed_values(token: str) -> None:
    assert verify_guest_session(token, key=_KEY, now=_NOW) is None
