"""What a campaign import answers (#991, #1054).

``ImportResponse`` is the import's own answer: the new campaign and what did
not come with it. Since #1054 the worker reads the file, so the route answers
with the job (``ImportJobResponse``) and the import's answer is the job's
``result`` once it is done. The worker builds it, which is why these live
here and not beside the route.
"""

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field


class ImportLeftOut(BaseModel):
    """A sheet the import could not bring (#991): the page it is on, and the
    rules it was made under, which this server does not have."""

    page: str
    rules: str


class ImportFileLeftOut(BaseModel):
    """A file the import did not bring (#991 part 2): a page's picture, an
    attachment on a page, or a map's picture. Its page or its map came."""

    kind: Literal["picture", "attachment", "map"]
    # The page's title, or the map's name.
    name: str
    # ``export``: the export left it out, to stay within the limit of the
    # server that made it. ``limit``: with it this import would have unpacked
    # to more than this server's limit. ``pixels``: the picture has more
    # pixels than this server checks.
    # ``too_large``: it is larger than this server, or the one that made the
    # export, takes for one file of its kind. ``count``: the file holds more
    # files of its kind than an import brings.
    reason: Literal["export", "limit", "pixels", "too_large", "count"]
    size_bytes: int | None = None


class ImportRuleLinks(BaseModel):
    """How many of the file's rules (shelf cards, pins and prep items of a
    rule, and pages made from one) found their rules pack on this server."""

    # Linked to the pack's record again.
    relinked: int = 0
    # Of those, the ones whose pack here is not known to be the version the
    # file was made with: the record is found by name, and may read otherwise.
    other_version: int = 0
    # Brought in with their own copy and no link.
    left_alone: int = 0
    # Of those: this server has no such pack in use.
    no_pack: int = 0
    # Of those: the pack is here and has no record of that name.
    no_entry: int = 0


class CloneLeftOut(BaseModel):
    """What did not come to a campaign started from another (#1655). The
    campaign itself is there."""

    # The names of the source's own content packs that could not be copied.
    packs_left_out: list[str] = Field(default_factory=list)
    # "Invite the same people" was asked for, and no invitation was made.
    invitations_failed: bool = False


class ImportResponse(BaseModel):
    id: uuid.UUID
    name: str
    unlinked_member_count: int
    # The sheets whose definition is not on this server (#991). Their pages
    # came in, with the block they printed; loading the rules and importing
    # again brings the sheets. See ``sheet_archive``.
    sheets_left_out: list[ImportLeftOut] = Field(default_factory=list)
    # What became of the links to rules packs (#1070, export schema 19). All
    # zero for a file that carries none. See ``rules_archive``.
    rule_links: ImportRuleLinks = Field(default_factory=ImportRuleLinks)
    # The files that did not come (#991 part 2, export schema 18), each with
    # the page or the map it belongs to. See ``files_archive``.
    files_left_out: list[ImportFileLeftOut] = Field(default_factory=list)
    # A clone's only (#125); null for an import, and for a clone whose worker
    # stopped before it could say.
    clone: CloneLeftOut | None = None


class ImportJobResponse(BaseModel):
    """An import the worker is reading, or has read (#1054).

    ``waiting`` for the worker, ``working`` while it reads, then ``done`` with
    ``result`` (what the import route answered before #1054), or ``failed``
    with ``detail`` (the sentence for the person importing) and
    ``status_code`` (the HTTP status the import would have been refused
    with: 422 for a file that cannot be read, 507 for a full disk, and so
    on).
    """

    id: uuid.UUID
    # "import" for a posted file, "clone" for "Start a new campaign from this
    # one" (#125). Both follow the same states and the same answer.
    kind: Literal["import", "clone"] = "import"
    status: Literal["waiting", "working", "done", "failed"]
    created_at: datetime
    result: ImportResponse | None = None
    status_code: int | None = None
    detail: str | None = None
