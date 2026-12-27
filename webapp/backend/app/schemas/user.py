"""Pydantic schemas for the User resource."""

import uuid
from datetime import datetime

from pydantic import BaseModel, Field, field_validator

from app.name_text import has_control_char
from app.time_zones import known_zone_or_none


class UserResponse(BaseModel):
    """Returned by GET /api/me.

    Does not expose oidc_sub or oidc_issuer — those are internal identifiers
    that the frontend has no need to display.
    """

    id: uuid.UUID
    display_name: str
    display_name_override: str | None = None
    effective_display_name: str
    email: str | None = None
    # The address their sign-in codes go to (#1148). ``email`` above can be the
    # identity provider's, which signs nobody in.
    sign_in_email: str | None = None
    avatar_url: str | None = None
    # How this person is referred to, shown wherever they are named (#653).
    pronouns: str | None = None
    timezone: str | None = None
    is_admin: bool = False
    # The one account accountable for this server (D68, IS-397). At most one
    # user ever carries this; false for everyone on a server that has none.
    is_server_owner: bool = False
    # Kept for the old Profile page. It is now the ``(sessions, email)`` cell of
    # the notification grid seen through its old name — ``PATCH /api/me`` writes
    # both, so the two can never disagree (#655). It goes when that page does.
    recap_email_opt_in: bool = False
    calendar_invite_opt_in: bool = False
    last_login_at: datetime | None = None
    created_at: datetime

    model_config = {"from_attributes": True}


class UserUpdate(BaseModel):
    """PATCH /api/me — all fields optional."""

    display_name_override: str | None = Field(default=None, max_length=100)
    # 40 is the database's CHECK, not a guess: pronouns are rendered inline
    # beside a name, and the column refuses anything longer.
    pronouns: str | None = Field(default=None, max_length=40)
    timezone: str | None = Field(default=None, max_length=100)
    recap_email_opt_in: bool | None = None
    calendar_invite_opt_in: bool | None = None

    @field_validator("timezone")
    @classmethod
    def _known_zone(cls, v: str | None) -> str | None:
        return known_zone_or_none(v)

    @field_validator("display_name_override")
    @classmethod
    def _tidy_display_name(cls, value: str | None) -> str | None:
        if value is None:
            return value
        if has_control_char(value):
            raise ValueError(
                "The name can't contain line breaks or control characters."
            )
        return " ".join(value.split())
