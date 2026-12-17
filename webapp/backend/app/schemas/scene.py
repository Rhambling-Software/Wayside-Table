"""Pydantic schemas for a campaign's scenes (#689, D33, lane 5)."""

import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, field_validator

#: Long enough for "The drowned chapel under Sallow Reach"; short enough for a
#: tab in the scene bar.
SCENE_NAME_MAX = 120


def clean_scene_name(value: str) -> str:
    """A scene name as stored: surrounding space trimmed, inner runs of
    whitespace collapsed to one space (D114's "ignoring spacing")."""
    return " ".join(value.split())


def _checked_name(value: str) -> str:
    name = clean_scene_name(value)
    if not name:
        raise ValueError("A scene needs a name.")
    if len(name) > SCENE_NAME_MAX:
        raise ValueError(f"A scene's name can be at most {SCENE_NAME_MAX} characters.")
    return name


class SceneCreate(BaseModel):
    """Make a scene. ``sort`` defaults to the end of the scene bar.
    ``session_id`` is the session it is made for, when it is made from that
    session's prep sheet (lane 6: "Made for Session 14")."""

    name: str
    sort: int | None = Field(default=None, ge=0)
    session_id: uuid.UUID | None = None

    @field_validator("name")
    @classmethod
    def _name(cls, value: str) -> str:
        return _checked_name(value)


class SceneUpdate(BaseModel):
    """Rename a scene, or move it in the bar. ``None`` leaves a field alone."""

    name: str | None = None
    sort: int | None = Field(default=None, ge=0)

    @field_validator("name")
    @classmethod
    def _name(cls, value: str | None) -> str | None:
        return None if value is None else _checked_name(value)


class SceneMapPair(BaseModel):
    """Pair a scene with one of the connected world's maps (#689)."""

    map_id: str = Field(min_length=1, max_length=64)


class SceneOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    campaign_id: uuid.UUID
    name: str
    sort: int
    # Cards filed here on the session named by ``?session_id=`` ("3 cards
    # tonight", or "empty"); null when no session was asked about.
    card_count: int | None = None
    # The session it was made for, from that session's prep sheet (lane 6).
    made_for_session_id: uuid.UUID | None = None
    # The Foundry map it is paired with (#689): its id, and its name as last
    # seen. Both null when unpaired.
    foundry_scene_id: str | None = None
    foundry_scene_name: str | None = None
    # Set on a deleted scene: what DELETE returns, for the undo.
    deleted_at: datetime | None = None
    created_at: datetime
    updated_at: datetime


class SceneConflictResponse(BaseModel):
    """The 409 when a name is taken: the sentence, and the scene that has it,
    so a page can offer "use that one" instead of an error."""

    detail: str
    scene: SceneOut
