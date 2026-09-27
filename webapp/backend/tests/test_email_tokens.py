"""Stateless email tokens (lane 10 PR 3, #736, D154/D155).

No database is touched by any of this — the whole point of the design (see
the module docstring) is that nothing is stored when a token is issued.
"""

import uuid

from app.services import email_tokens


def test_a_stop_token_round_trips():
    user_id = uuid.uuid4()
    token = email_tokens.make_stop_token(user_id, email_tokens.stop_what("sessions"))

    read = email_tokens.read_stop_token(token)

    assert read == (user_id, "sessions:email")


def test_an_answer_token_round_trips():
    user_id = uuid.uuid4()
    session_id = uuid.uuid4()
    token = email_tokens.make_answer_token(user_id, session_id)

    read = email_tokens.read_answer_token(token)

    assert read == (user_id, session_id)


def test_a_tampered_token_is_rejected():
    token = email_tokens.make_stop_token(uuid.uuid4(), "sessions:email")
    body, _, sig = token.partition(".")
    tampered = f"{body}.{sig[:-1]}{'a' if sig[-1] != 'a' else 'b'}"

    assert email_tokens.read_stop_token(tampered) is None


def test_garbage_is_rejected_not_raised():
    assert email_tokens.read_stop_token("") is None
    assert email_tokens.read_stop_token("not-a-token-at-all") is None
    assert email_tokens.read_stop_token("bm90.anVzdA==") is None
    assert email_tokens.read_answer_token("") is None


def test_a_stop_token_is_not_read_as_an_answer_token_or_the_reverse():
    """The two kinds must never be interchangeable — a stop link opened where
    an answer was expected must not silently answer something."""
    stop = email_tokens.make_stop_token(uuid.uuid4(), "sessions:email")
    answer = email_tokens.make_answer_token(uuid.uuid4(), uuid.uuid4())

    assert email_tokens.read_answer_token(stop) is None
    assert email_tokens.read_stop_token(answer) is None


def test_stop_what_shapes_a_grid_cell():
    assert email_tokens.stop_what("recaps") == "recaps:email"
    assert email_tokens.stop_what("session_feedback") == "session_feedback:email"


def test_calendar_invites_is_its_own_what_not_a_grid_cell():
    assert email_tokens.CALENDAR_INVITES_WHAT == "calendar_invites"
    assert ":" not in email_tokens.CALENDAR_INVITES_WHAT
