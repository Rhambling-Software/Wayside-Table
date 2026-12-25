"""Checks that several request models share."""

from typing import Any

from pydantic import field_validator

# The largest number an INTEGER column holds: past it Postgres refuses the
# write, which is a server error rather than an answer about the number.
INT_MAX = 2_147_483_647


def _given(cls, value: Any) -> Any:
    # Runs only for a value the request sent, so None is an explicit null.
    if value is None:
        raise ValueError("Give this a value, or leave it out.")
    return value


def never_null(*fields: str):
    """A validator for a partial update: leaving one of *fields* out keeps what
    is stored, and an explicit null is refused, because its column holds none."""
    return field_validator(*fields, mode="before")(classmethod(_given))
