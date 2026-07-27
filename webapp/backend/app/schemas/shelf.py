"""Pydantic schemas for the Session Reference Shelf (#239)."""

import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, model_validator

from app.models.shelf_card import (
    SHELF_CARD_KIND_GENERATION,
    SHELF_CARD_KIND_LORE,
    SHELF_CARD_KINDS,
)


class ShelfCardCreate(BaseModel):
    """Add a card to a session's shelf. The server captures the snapshot."""

    card_kind: str
    generation_result_id: uuid.UUID | None = None
    lore_entry_id: uuid.UUID | None = None
    # Inline generation content for #155 draw-pool items (e.g. Instant NPC),
    # which have no persisted GenerationResult — added by raw output instead.
    generation_tool_id: str | None = None
    generation_output: dict | None = None
    position: dict | None = None

    @model_validator(mode="after")
    def _require_source(self) -> "ShelfCardCreate":
        if self.card_kind not in SHELF_CARD_KINDS:
            raise ValueError(f"card_kind must be one of {sorted(SHELF_CARD_KINDS)}")
        if self.card_kind == SHELF_CARD_KIND_GENERATION and not (
            self.generation_result_id
            or (self.generation_tool_id and self.generation_output is not None)
        ):
            raise ValueError(
                "generation cards require generation_result_id, or "
                "generation_tool_id + generation_output"
            )
        if self.card_kind == SHELF_CARD_KIND_LORE and not self.lore_entry_id:
            raise ValueError("lore cards require lore_entry_id")
        return self


class ShelfCardUpdate(BaseModel):
    """Reposition a card, edit its tonight-notes, or set its scene.

    Every field is optional and ``None`` means "leave unchanged". Scene packs
    (#244) therefore clear a card's scene by sending an empty string, not null.
    """

    position: dict | None = None
    tonight_notes: str | None = None
    scene: str | None = None


class ShelfPromoteOut(BaseModel):
    """Result of promoting a shelf card to a wiki entry (#247).

    ``entry_id`` is the target entry (an existing match, or a freshly created
    stub); ``draft_id`` is the AI clean/merge draft awaiting GM review at
    ``/lore/{entry_id}/draft``.
    """

    entry_id: uuid.UUID
    draft_id: uuid.UUID


class ShelfCardOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    session_id: uuid.UUID
    card_kind: str
    generation_result_id: uuid.UUID | None
    lore_entry_id: uuid.UUID | None
    # For lore cards this is the *live* entry content; generated cards stay
    # frozen to the snapshot captured at add time (#254).
    snapshot: dict
    position: dict
    tonight_notes: str | None
    scene: str | None
    # Carry-forward state (#254): `pinned` is true while an open-ended pin is
    # riding this card forward; `pin_origin_session_id` is the session it was
    # pinned from (differs from this card's session when it was carried here).
    pinned: bool = False
    pin_origin_session_id: uuid.UUID | None = None
    created_at: datetime
    updated_at: datetime
