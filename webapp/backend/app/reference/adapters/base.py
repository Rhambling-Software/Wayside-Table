"""Adapter contract for content packs (#553)."""

from __future__ import annotations

import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterator, Protocol

from app.reference import sanitize

KINDS = (
    "creature",
    "spell",
    "item",
    "condition",
    "action",
    "rule",
    "feat",
    "hazard",
    "class",
    "background",
    "other",
    # Lane 11 (#737, contract §3.3): PF2e ancestries and heritages; a 5e
    # species is an ``ancestry``.
    "ancestry",
    "heritage",
)


@dataclass(frozen=True)
class Licence:
    id: (
        str | None
    )  # "orc", "cc-by-4.0", "ogl-1.0a", "proprietary", "custom", None if unknown
    name: str | None  # human name, e.g. "ORC License"
    url: str | None
    notice: str | None  # the attribution / notice text to display, verbatim
    redistributable: (
        bool | None
    )  # True only when the licence itself permits onward sharing


@dataclass(frozen=True)
class PackMeta:
    key: str  # stable slug for the pack; adapters derive it from the source
    name: str
    version: str | None
    system_key: str | None  # a game_systems.key ("pf2e", "dnd5e") or None when unknown
    publisher: str | None
    description: str | None
    language: str  # BCP 47, default "en"
    licence: Licence
    source_format: str  # the adapter's format_id
    extra: dict = field(
        default_factory=dict
    )  # anything the adapter wants to keep for export


@dataclass
class NormalizedRecord:
    kind: str  # one of KINDS
    slug: str  # stable within the pack and kind; ASCII, lowercase, dashes
    name: str
    level: float | None  # PF2e level, 5e CR as a number, or None
    traits: list[str] = field(default_factory=list)
    summary: str = ""  # one line, plain text, <= 200 chars
    body_md: str = ""  # Markdown, already sanitised, <= 64 KiB
    stats: dict | None = (
        None  # a Wayside Table stat envelope {"system","schema_version","values"} when a schema exists
    )
    extra: dict = field(
        default_factory=dict
    )  # unmapped source fields, kept for export and round-trip
    visibility: str = "members"  # "members" | "gm"
    source_ref: dict = field(
        default_factory=dict
    )  # {"format","id","path"} pointing back into the source
    licence: Licence | None = (
        None  # a per-record licence when the source carries one (Foundry does)
    )
    #: Structured per kind (lane 11, contract §3.3): what the sheet
    #: definitions read — an item's bulk and weapon damage, a class's hit
    #: die… Validated by the pipeline (``app/reference/fields.py``); a record
    #: whose fields do not fit keeps them in ``extra`` with a warning.
    fields: dict = field(default_factory=dict)


class AdapterError(ValueError):
    """The file is not readable as this format; the message is shown to the importer."""


#: What one archive may unpack to and hold in all. An upload is capped at
#: 50 MiB; without these a small zip of many large members, each under its own
#: limit, unpacks without bound (#1738).
MAX_ARCHIVE_BYTES = 256 * 1024 * 1024
MAX_ARCHIVE_MEMBERS = 25_000
_BOUNDED = (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED)


def check_archive(archive: zipfile.ZipFile, name: str) -> None:
    """Refuse *archive* before anything in it is unpacked.

    The sizes are the ones the archive declares, which holds only for a member
    read through :func:`read_member`. Even that can't bound bzip2 and LZMA, which
    ``zipfile`` unpacks without a limit, so those are refused.
    """
    members = archive.infolist()
    if any(info.compress_type not in _BOUNDED for info in members):
        raise AdapterError(
            f"'{name}' uses a kind of compression Wayside Table doesn't read. "
            "Zip it again with the standard compression (Deflate)."
        )
    if len(members) > MAX_ARCHIVE_MEMBERS:
        raise AdapterError(
            f"'{name}' holds {len(members):,} files, over the limit of "
            f"{MAX_ARCHIVE_MEMBERS:,}. Split it into smaller archives."
        )
    if sum(info.file_size for info in members) > MAX_ARCHIVE_BYTES:
        raise AdapterError(
            f"'{name}' unpacks to more than {MAX_ARCHIVE_BYTES // (1024 * 1024)} "
            "MiB. Split it into smaller archives."
        )


def read_member(archive: zipfile.ZipFile, info: zipfile.ZipInfo) -> bytes:
    """One member, never unpacked past the size it declares.

    ``read()`` with no size unpacks the whole member before it is cut to the
    declared size, so a false size would get round :func:`check_archive`.
    """
    with archive.open(info) as handle:
        return handle.read(info.file_size + 1)


class Adapter(Protocol):
    format_id: str  # "questboard" | "foundry" | "fivetools" | "orcbrew" | "open5e"
    display_name: str
    extensions: tuple[str, ...]

    def sniff(self, filename: str, head: bytes) -> bool:
        """Cheap: does this look like my format? Never raises."""

    def read(
        self, path: Path, *, system_hint: str | None
    ) -> tuple[PackMeta, Iterator[NormalizedRecord]]:
        """Parse the file at `path` (a single file or a zip). Raise AdapterError with a
        message a person can act on. Records are yielded lazily; the pipeline enforces
        limits, sanitises, validates stats and de-duplicates slugs."""


def clean_markdown(value: object) -> str:
    """Source text → safe Markdown, through the pipeline's own sanitiser.

    ``sanitize_markdown`` and not ``sanitize.to_markdown``: the latter is only
    the markdownify half, so on its own it would run a converter over
    unsanitised HTML — the exact hole ``nh3.clean`` is there to close — and
    would mangle the plain prose that most source text is.

    An adapter cleans each fragment it builds a body from. The pipeline
    sanitises the finished body again on the way to the database, which is
    then a no-op instead of an HTML converter running over Markdown the
    adapter wrote.
    """
    if value is None:
        return ""
    return sanitize.sanitize_markdown(value if isinstance(value, str) else str(value))


def clean_line(value: object) -> str:
    """*value* as one line of safe plain text — names, keywords, short scalars.

    At most 200 characters, the cap that comes with ``sanitize_summary``: a
    long list of senses or languages arrives elided. That is the right trade
    for a facet; the complete text is still in ``extra``.
    """
    if value is None:
        return ""
    return sanitize.sanitize_summary(value if isinstance(value, str) else str(value))
