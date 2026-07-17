"""Pydantic schemas for the User resource."""

import uuid
from datetime import datetime

from pydantic import BaseModel, Field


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
    avatar_url: str | None = None
    timezone: str | None = None
    is_admin: bool = False
    recap_email_opt_in: bool = False
    calendar_invite_opt_in: bool = False
    last_login_at: datetime | None = None
    created_at: datetime

    model_config = {"from_attributes": True}


class UserUpdate(BaseModel):
    """PATCH /api/me — all fields optional."""

    display_name_override: str | None = Field(default=None, max_length=100)
    timezone: str | None = Field(default=None, max_length=100)
    recap_email_opt_in: bool | None = None
    calendar_invite_opt_in: bool | None = None
