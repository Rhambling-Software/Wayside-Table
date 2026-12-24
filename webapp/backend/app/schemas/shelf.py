"""Pydantic schemas for the Session Reference Shelf (#239)."""

import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.models.shelf_card import (
    SHELF_CARD_KIND_GENERATION,
    SHELF_CARD_KIND_LORE,
    SHELF_CARD_KIND_NOTE,
    SHELF_CARD_KIND_RULE,
    SHELF_CARD_KINDS,
)
from app.schemas.visible_link import VisibleLink
from app.models.shelf_reveal import REVEAL_TARGET_PLAYERS, REVEAL_TARGETS


#: A written note's title and text (D119). Generous: the text is the GM's own.
NOTE_TITLE_MAX = 200
NOTE_TEXT_MAX = 10_000


class ShelfCardCreate(BaseModel):
    """Add a card to a session's shelf. The server captures the snapshot.

    * ``generation`` needs ``generation_result_id``, or ``generation_tool_id``
      + ``generation_output`` for a draw-pool item.
    * ``lore`` needs ``lore_entry_id``; ``rule`` needs ``reference_entry_id``
      (a content pack's record, from Find's rules lookup). Both are one card
      per session: adding one already on the shelf returns that card.
    * ``note`` is written by the GM (D119): ``title`` and ``text``, both
      optional. They are for notes only.

    ``scene_id`` files the new card in one of the campaign's live scenes (the
    scene the GM added it from); leave it out for Unfiled.
    """

    card_kind: str
    generation_result_id: uuid.UUID | None = None
    lore_entry_id: uuid.UUID | None = None
    reference_entry_id: uuid.UUID | None = None
    # Inline generation content for #155 draw-pool items (e.g. Instant NPC),
    # which have no persisted GenerationResult — added by raw output instead.
    generation_tool_id: str | None = None
    generation_output: dict | None = None
    position: dict | None = None
    title: str | None = Field(default=None, max_length=NOTE_TITLE_MAX)
    text: str | None = Field(default=None, max_length=NOTE_TEXT_MAX)
    scene_id: uuid.UUID | None = None
    # A rule card only (D318): add another copy even when the rule is already
    # on the shelf. Without it, the card already there comes back.
    another: bool = False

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
        if self.card_kind == SHELF_CARD_KIND_RULE and not self.reference_entry_id:
            raise ValueError("rule cards require reference_entry_id")
        if self.card_kind != SHELF_CARD_KIND_NOTE and (
            self.title is not None or self.text is not None
        ):
            raise ValueError("Only a note card is written with a title and text.")
        return self


class ShelfCardUpdate(BaseModel):
    """Reposition a card, edit its tonight-notes, or file it in a scene.

    Every field is optional and ``None`` means "leave unchanged" — except
    ``scene_id``, where an explicit ``null`` takes the card out of its scene
    (Unfiled) and leaving the key out leaves the filing alone (#689).

    ``scene`` is the old way to file a card, by name, kept while the old page
    uses it: a name files the card in the campaign's scene of that name (made
    if there is none), and an empty string unfiles it (#244).

    ``title`` and ``text`` rewrite a note card (D119); blank clears either.
    Any other kind of card refuses them (422).

    ``tonight_notes_was`` is the text the notes were written over: when the
    card says something else by now, the save is refused with a 409 that
    carries the card (#1659). Without it the notes are simply replaced.
    """

    position: dict | None = None
    tonight_notes: str | None = None
    tonight_notes_was: str | None = None
    scene_id: uuid.UUID | None = None
    scene: str | None = None
    player_text: str | None = None
    title: str | None = Field(default=None, max_length=NOTE_TITLE_MAX)
    text: str | None = Field(default=None, max_length=NOTE_TEXT_MAX)

    @model_validator(mode="after")
    def _one_way_to_file(self) -> "ShelfCardUpdate":
        if "scene_id" in self.model_fields_set and self.scene is not None:
            raise ValueError("Send scene_id or scene, not both.")
        return self


class ShelfPromoteOut(BaseModel):
    """Result of promoting a shelf card to a wiki entry (#247).

    ``entry_id`` is the target entry (an existing match, or a freshly created
    stub); ``draft_id`` is the AI clean/merge draft awaiting GM review at
    ``/lore/{entry_id}/draft``.
    """

    entry_id: uuid.UUID
    draft_id: uuid.UUID


class ShelfPromoteBlocked(BaseModel):
    """The 422 when a card cannot be promoted: the sentence, and the entry it
    is about — the one whose open draft is in the way — so the sweep can offer
    to open it. ``entry_id`` is null when there is no entry to point at."""

    detail: str
    entry_id: uuid.UUID | None = None


class ShelfRevealCreate(BaseModel):
    """Show a card to the players (#245).

    ``player_text`` overrides (and is saved back onto) the card's player-safe
    layer; omit it to reveal what the GM wrote on the card, else its default. ``targets`` names
    the surfaces to dispatch to — see ``REVEAL_TARGETS``.
    """

    player_text: str | None = None
    targets: list[str] = Field(default_factory=lambda: [REVEAL_TARGET_PLAYERS])

    @model_validator(mode="after")
    def _check_targets(self) -> "ShelfRevealCreate":
        if not self.targets:
            raise ValueError("At least one reveal target is required.")
        unknown = [t for t in self.targets if t not in REVEAL_TARGETS]
        if unknown:
            raise ValueError(
                f"Unknown reveal target(s): {', '.join(sorted(unknown))}. "
                f"Known targets: {', '.join(sorted(REVEAL_TARGETS))}."
            )
        return self


class ShelfRevealOut(BaseModel):
    """A showing of a card to the table. Readable by every campaign member."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    session_id: uuid.UUID
    shelf_card_id: uuid.UUID | None
    # A page shown from its own page (Show the table, D206): which page, and
    # that it is a stat block's showing (additive, lane 11 PR 12).
    lore_entry_id: uuid.UUID | None = None
    kind: str = "handout"
    title: str
    player_text: str
    targets: list[str]
    revealed_at: datetime
    revoked_at: datetime | None


class ColdOpenRecap(BaseModel):
    """The last session that actually has something to recap."""

    session_id: uuid.UUID
    # "Session 13" (#760, D86).
    number: int | None = None
    title: str | None
    confirmed_time: datetime | None
    summary: str
    truncated: bool
    # The recap's last two paragraphs, whole (lane 4, #730). The session page
    # leads "Previously on" with where the story stopped, which is the *end* of
    # the recap — and ``summary`` above is its first 1,200 characters, so on a
    # long recap the ending is exactly the part that was cut.
    closing_paragraphs: list[str] = Field(default_factory=list)
    # The wiki links in ``summary`` and ``closing_paragraphs`` that THIS reader
    # may open (#1135, D296). A cut summary arrives as plain words.
    links: list[VisibleLink] = Field(default_factory=list)


class ColdOpenLoop(BaseModel):
    """A plot thread still open going into this session."""

    id: uuid.UUID
    title: str
    status: str
    player_visible: bool
    # True when the thread was opened since the last played session began —
    # the session page's "New last time" chip (lane 4, #730). False when there
    # is no last session to be new since.
    new_last_time: bool = False


class ColdOpenOut(BaseModel):
    """What makes session N+1 start warm instead of cold (#248).

    Entirely derived on read — nothing here is materialized, so resolving a
    thread or editing a summary between sessions is reflected immediately.
    """

    previously_on: ColdOpenRecap | None
    open_loops: list[ColdOpenLoop]
    carried_count: int


class ShelfCardOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    session_id: uuid.UUID
    card_kind: str
    generation_result_id: uuid.UUID | None
    lore_entry_id: uuid.UUID | None
    # A rule card's record; null once the pack is re-imported or removed (the
    # snapshot keeps the card readable).
    reference_entry_id: uuid.UUID | None = None
    # Which copy of its rule this is on the shelf (D318); 1 for a first card
    # and for every card that is not a rule's.
    copy_number: int = 1
    # A rule card: how many cards of that rule the session has, removed ones
    # not counted. Null on any other card.
    copies: int | None = None
    # For lore cards this is the *live* entry content (with the entry's
    # ``pronouns`` and ``stats``); generated and rule cards stay frozen to the
    # snapshot captured at add time (#254). A note's is ``{kind, title?,
    # summary?}``: its text is ``summary``, the key a wiki card's text has.
    snapshot: dict
    position: dict
    tonight_notes: str | None
    # The scene the card is filed in (#689); null when Unfiled, including when
    # its scene has been deleted (the undo files it back).
    scene_id: uuid.UUID | None = None
    # That scene's name, for the old page, which files by name.
    scene: str | None = None
    # The player-safe layer (#245); null until the GM authors one. `revealed` is
    # true while this card has a live (un-revoked) reveal on this session.
    player_text: str | None = None
    # What a reveal shows when the GM has written nothing: a wiki page's
    # summary as it is now, or a generated card's read-aloud text (#1658).
    default_player_text: str | None = None
    # A rules card's own hit points and conditions (D207, lane 11 PR 12):
    # ``{"hp": {"current", "temp"}, "conditions": {slug: {"value", "until"}}}``.
    resources: dict | None = None
    revealed: bool = False
    # Carry-forward state (#254): `pinned` is true while an open-ended pin is
    # riding this card forward; `pin_origin_session_id` is the session it was
    # pinned from (differs from this card's session when it was carried here).
    pinned: bool = False
    pin_origin_session_id: uuid.UUID | None = None
    # The wiki links in the card's face text (``snapshot.summary``) that the
    # reader may open (D296). The shelf is a GM's.
    links: list[VisibleLink] = Field(default_factory=list)
    created_at: datetime
    updated_at: datetime


class ShelfCardConflict(BaseModel):
    """The 409 for notes somebody else has changed: the card as it is now."""

    detail: str
    card: ShelfCardOut
