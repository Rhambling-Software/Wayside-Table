"""Request and response bodies for starting a campaign from another (#125)."""

import uuid

from pydantic import BaseModel, Field, field_validator


class SetupPage(BaseModel):
    id: uuid.UUID
    title: str
    kind: str
    # The page's audience kind: "table", "party", "gm" and so on.
    audience: str
    # Whether the dialog starts with the page ticked (Q189 a).
    default_ticked: bool


class SetupPageGroup(BaseModel):
    kind: str
    pages: list[SetupPage]


class SetupPack(BaseModel):
    id: uuid.UUID
    name: str


class SetupMembers(BaseModel):
    """The people "Invite the same people" would invite: everyone but the
    caller."""

    players: int
    gms: int


class SetupOverview(BaseModel):
    """What the dialog needs to draw itself, in one read."""

    source_name: str
    groups: list[SetupPageGroup]
    # Whether the campaign has maps (the atlas) to offer as one tick.
    has_maps: bool
    map_count: int
    # The table's lines and veils on file; the tick is offered when there are any.
    safety_entries: int
    # The campaign's own content packs. Instance packs need nothing.
    packs: list[SetupPack]
    # The wording to show beside the packs tick, and its version, which the
    # request must echo back (the same text the pack import asks for).
    affirmation: dict
    members: SetupMembers


class SetupChoices(BaseModel):
    """What to copy. Shared by "Save the setup as a file" and the clone."""

    # The lore pages to copy, by id. Anything not a live page of this campaign
    # is refused (422); a page not named is not copied.
    pages: list[uuid.UUID] = Field(default_factory=list, max_length=20000)
    maps: bool = False
    # The table's lines and veils (T6). In a clone it is honoured only with
    # ``invite_same_people`` (they belong to a table, not a world).
    include_safety: bool = False


class SetupFileRequest(SetupChoices):
    pass


class CloneRequest(SetupChoices):
    name: str = Field(min_length=1, max_length=200)
    include_packs: bool = False
    # The current affirmation, required with ``include_packs`` (T5).
    affirmed: bool | None = None
    affirmation_version: str | None = None
    invite_same_people: bool = False

    @field_validator("name")
    @classmethod
    def _named(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("Give the new campaign a name")
        return v
