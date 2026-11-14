"""The session's Foundry play record, as the session page reads it (#1382)."""

import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel


class PlayEventResponse(BaseModel):
    id: uuid.UUID
    kind: str
    at: datetime
    # Seconds into the recording (from recording_t0, else started_at); null when
    # the session has neither.
    offset_s: float | None
    actor_name: str | None
    user_name: str | None
    summary: str
    data: dict[str, Any]
    audience: Literal["public", "gm"]
