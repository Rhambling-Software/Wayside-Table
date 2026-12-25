"""The content-pack import pipeline (#553 §4).

Receive → affirm → detect → read → normalise → write, in that order, and every
one of those steps can refuse with a message a person can act on.

Two properties are worth stating plainly because everything else follows from
them.

**Nothing is half-imported.** The pack row, its records and the audit entry are
written in one transaction. A failure part-way through leaves either the
previous contents of that pack (on a re-import) or no pack at all — never a
bestiary missing its second half with nothing saying so. On the asynchronous
path a new pack's row exists with ``status = 'importing'`` before the work
starts, so a failure has somewhere to be recorded, as ``status = 'failed'``
with the reason. A pack already in use is left as it is until the worker writes
the new records: ``pending_update`` says that a file is being read, or that it
failed, and people keep the records they had (#1740).

**A record keeps its id.** A re-import updates the record with the same kind and
slug, so a wiki page made from it still points at it.

**An import never turns a pack back on.** One an administrator disabled stays
disabled, and only an administrator may replace it.

**The uploaded file is not kept.** ``source`` records the filename or URL, the
sha256 and the byte count and nothing else. A large upload is staged on the
volume the worker shares with the backend only for as long as the import runs,
and is deleted whether it succeeded or failed. Wayside Table is not a file host,
and holding a copy of everyone's licensed PDF-adjacent JSON is exactly the
liability the affirmation model exists to avoid.

The sync/async split is by size: at or below :data:`SYNC_IMPORT_BYTES` the
import happens in the request, because a GM uploading forty homebrew monsters
should see the result, not a spinner and a poll loop. Above it the request only
reads the *metadata* — which is cheap for all three native shapes, since a zip's
central directory is indexed and the other two shapes carry no manifest at all —
so the pack row can be created with its real key before the records are handed
to Celery.
"""

from __future__ import annotations

import asyncio
import hashlib
import logging
import socket
import tempfile
import uuid
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable, Iterator
from urllib.parse import urlsplit

import httpx
from sqlalchemy import delete, insert, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.enqueue import enqueue
from app.config import settings
from app.models.content_pack import ContentPack, utcnow
from app.models.game_system import GameSystem
from app.models.reference_entry import ReferenceEntry
from app.models.user import User
from app.reference import adapters as adapter_registry
from app.reference import affirmation as affirmation_module
from app.reference import browse_defs
from app.reference import clean
from app.reference import fields as reference_fields
from app.reference import pack_sheets
from app.reference import pack_state
from app.reference import sanitize
from app.reference.adapters.base import (
    KINDS,
    Adapter,
    AdapterError,
    NormalizedRecord,
    PackMeta,
)
from app.reference.slugs import slugify, suffixed
from app.services import audit_service, game_system_service
from app.services.guarded_http import (
    GuardedBackend,
    guarded_transport,
    is_blocked_ip,
)

logger = logging.getLogger(__name__)

#: Hard cap on an upload or a fetched body.
MAX_UPLOAD_BYTES = 50 * 1024 * 1024

#: At or below this, the import runs inside the request.
SYNC_IMPORT_BYTES = 2 * 1024 * 1024

#: Records per pack. A full 5e bestiary is a few thousand.
MAX_RECORDS = 20_000

#: Warnings kept on the pack row. The count in ``counts.warnings`` is the true
#: total; this bounds what is stored and shown.
MAX_WARNINGS = 200

FETCH_TIMEOUT_SECONDS = 30.0
MAX_REDIRECTS = 3

#: Content types a fetched pack may declare (#553 §4). Deliberately narrow: an
#: HTML error page served with a 200 is the single most common way a "URL
#: import" turns into a confusing parse failure, and refusing it by type gives
#: a better message than any adapter could.
ALLOWED_CONTENT_TYPES = frozenset(
    {
        "application/json",
        "application/zip",
        "application/octet-stream",
        "application/x-zip-compressed",
        "text/json",
    }
)

#: Where a large upload waits for the worker. Under the audio volume because
#: that is the one filesystem the backend and the worker both mount; the name
#: is deliberately not a UUID, which is what keeps the orphan-directory sweep
#: (#406) from ever considering it — that task ignores any directory whose name
#: does not parse as a session id, and says so.
STAGING_DIRNAME = "_content_pack_staging"


class PackImportError(Exception):
    """The import cannot proceed; the message is shown to the importer."""


class PackClash(PackImportError):
    """Another import of the same pack got there first."""


class PackGone(PackImportError):
    """The pack was removed while the import was reading its file."""


class PackFetchError(PackImportError):
    """The URL could not be fetched, or is not one we are willing to fetch."""


@dataclass
class NormalisedPack:
    """The outcome of reading and normalising a source file."""

    meta: PackMeta
    rows: list[dict] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    warning_count: int = 0
    by_kind: dict[str, int] = field(default_factory=dict)

    @property
    def counts(self) -> dict:
        return {
            "records": len(self.rows),
            "by_kind": dict(sorted(self.by_kind.items())),
            "warnings": self.warning_count,
        }


# ── 1. Receive ────────────────────────────────────────────────────────────────


def _is_private_host(hostname: str) -> bool:
    """True when *hostname* resolves anywhere we refuse to send a request.

    This is the check that can say so in a sentence before anything is sent. It
    looks a name up, so call it off the event loop. The connection is judged
    again where it is made (:mod:`app.services.guarded_http`), because a DNS
    server may answer the two lookups differently.
    """
    try:
        resolved = socket.getaddrinfo(hostname, None)
    except (socket.gaierror, ValueError):
        # ValueError: a name that can't be looked up at all, such as one with a
        # part over 63 characters or a NUL in it.
        raise PackFetchError(f"Could not resolve {hostname}.")
    return any(is_blocked_ip(answer[4][0]) for answer in resolved)


def _refused_address() -> PackFetchError:
    return PackFetchError(
        "That address is on this server's own network, so it is refused."
    )


def _check_fetch_target(url: str) -> str:
    """Validate one URL in a redirect chain; return its hostname."""
    try:
        parsed = urlsplit(url)
        _ = parsed.port  # raises for one that isn't a port number
    except ValueError as exc:
        raise PackFetchError(
            "That isn't a web address. Check it and try again."
        ) from exc
    if parsed.scheme not in ("http", "https"):
        raise PackFetchError("A content pack URL must use http or https.")
    if parsed.username or parsed.password:
        raise PackFetchError("A content pack URL must not embed credentials.")
    hostname = (parsed.hostname or "").lower()
    if not hostname:
        raise PackFetchError("A content pack URL must include a hostname.")
    if hostname == "localhost" or hostname.endswith(".localhost"):
        raise _refused_address()
    if _is_private_host(hostname):
        raise _refused_address()
    return hostname


def _filename_from_url(url: str) -> str:
    path = urlsplit(url).path
    name = path.rsplit("/", 1)[-1] if path else ""
    return name or "content-pack"


async def fetch_pack(
    url: str, *, client: httpx.AsyncClient | None = None
) -> tuple[bytes, str]:
    """Fetch a pack from *url*, returning ``(data, filename)``.

    Redirects are followed by hand rather than by httpx so every hop is checked
    against :func:`_check_fetch_target`; letting the client follow them would
    mean a public URL that 302s to ``127.0.0.1`` is fetched anyway, which is
    the whole of the SSRF here.
    """
    owns_client = client is None
    if client is None:
        client = httpx.AsyncClient(
            timeout=FETCH_TIMEOUT_SECONDS,
            follow_redirects=False,
            # No proxy from the environment: a proxy would make the connection,
            # and the check on the address would judge the proxy's.
            trust_env=False,
            transport=guarded_transport(
                GuardedBackend(lambda _host, ip: is_blocked_ip(ip), _refused_address)
            ),
        )
    try:
        current = url
        for _hop in range(MAX_REDIRECTS + 1):
            await asyncio.to_thread(_check_fetch_target, current)
            try:
                async with client.stream("GET", current) as response:
                    if response.is_redirect:
                        location = response.headers.get("location")
                        if not location:
                            raise PackFetchError(
                                "That URL redirected without saying where to."
                            )
                        current = str(response.url.join(location))
                        continue
                    if response.status_code >= 400:
                        raise PackFetchError(
                            f"That URL answered {response.status_code}."
                        )
                    content_type = (
                        response.headers.get("content-type", "")
                        .split(";")[0]
                        .strip()
                        .lower()
                    )
                    if content_type and content_type not in ALLOWED_CONTENT_TYPES:
                        raise PackFetchError(
                            f"That URL served {content_type}; a content pack must "
                            "be JSON, a zip, or an octet-stream."
                        )
                    declared = response.headers.get("content-length")
                    if (
                        declared
                        and declared.isdigit()
                        and int(declared) > MAX_UPLOAD_BYTES
                    ):
                        raise PackFetchError(
                            f"That file is {int(declared)} bytes; the limit is "
                            f"{MAX_UPLOAD_BYTES}."
                        )
                    chunks: list[bytes] = []
                    total = 0
                    async for chunk in response.aiter_bytes():
                        total += len(chunk)
                        if total > MAX_UPLOAD_BYTES:
                            raise PackFetchError(
                                f"That file is larger than {MAX_UPLOAD_BYTES} "
                                "bytes, so the download was stopped."
                            )
                        chunks.append(chunk)
                    return b"".join(chunks), _filename_from_url(current)
            except httpx.InvalidURL as exc:
                raise PackFetchError(
                    "That isn't a web address. Check it and try again."
                ) from exc
            except httpx.HTTPError as exc:
                # #781: httpx's own message (a connection/timeout library
                # detail) must not reach the importer — say what happened to
                # the request, not which library or how it failed inside.
                logger.warning("Content pack fetch failed for %s: %s", current, exc)
                raise PackFetchError(
                    "Could not fetch that URL — the server did not respond, or "
                    "the connection was interrupted. Check the link works in a "
                    "browser, or upload the file directly instead."
                ) from exc
        raise PackFetchError(f"That URL redirected more than {MAX_REDIRECTS} times.")
    finally:
        if owns_client:
            await client.aclose()


def staging_root() -> Path:
    """The directory a large upload waits in. Created on first use."""
    root = Path(settings.audio_temp_dir).resolve() / STAGING_DIRNAME
    root.mkdir(parents=True, exist_ok=True)
    return root


def stage(data: bytes, filename: str) -> Path:
    """Write *data* to the shared staging directory; return its path."""
    # Under its own name in a directory of its own: a file that doesn't say what
    # pack it holds is named after the file, here as in a small upload.
    folder = staging_root() / str(uuid.uuid4())
    folder.mkdir()
    path = folder / clean.filename(filename)
    path.write_bytes(data)
    return path


def unstage(path: str | Path | None) -> None:
    """Delete a staged file, tolerating one that is already gone."""
    if not path:
        return
    try:
        path = Path(path)
        path.unlink(missing_ok=True)
        if path.parent.parent == staging_root() and path.parent.is_dir():
            path.parent.rmdir()
    except OSError:  # pragma: no cover - a staging volume that will not delete
        logger.warning("Could not remove staged content pack %s", path)


def delete_staged_before(when: float) -> int:
    """Delete staged files last written before *when* (a POSIX time)."""
    deleted = 0
    for found in staging_root().rglob("*"):
        try:
            if found.is_file() and found.stat().st_mtime < when:
                unstage(found)
                deleted += 1
        except FileNotFoundError:  # its import has just finished
            continue
    return deleted


def source_record(*, filename: str | None, url: str | None, data: bytes) -> dict:
    """The ``source`` JSON: where it came from, its hash, its size. Not the bytes."""
    record: dict = {
        "sha256": hashlib.sha256(data).hexdigest(),
        "bytes": len(data),
    }
    if url:
        record["url"] = url
    if filename:
        record["filename"] = filename
    return record


# ── 3. Detect and read ────────────────────────────────────────────────────────


def resolve_adapter(*, filename: str, head: bytes, format_hint: str | None) -> Adapter:
    """Return the adapter to read with, honouring an explicit *format_hint*."""
    if format_hint:
        adapter = adapter_registry.get_adapter(format_hint)
        if adapter is None:
            known = ", ".join(adapter_registry.ADAPTERS) or "none"
            raise PackImportError(
                f"There is no importer for format {format_hint!r}. "
                f"Known formats: {known}."
            )
        return adapter
    adapter = adapter_registry.detect(filename, head)
    if adapter is None:
        raise PackImportError(
            "Could not tell what format this file is. Choose one explicitly, "
            "or check the file is what you meant to upload."
        )
    return adapter


def read_pack(
    path: Path, *, filename: str, format_hint: str | None, system_hint: str | None
) -> tuple[Adapter, PackMeta, Iterator[NormalizedRecord]]:
    """Detect the format and open the pack. Raises :class:`PackImportError`."""
    with path.open("rb") as f:
        head = f.read(512)
    adapter = resolve_adapter(filename=filename, head=head, format_hint=format_hint)
    try:
        with clean.readable(filename):
            meta, records = adapter.read(path, system_hint=system_hint)
            # The adapter goes on adding to its list of warnings while the
            # records are read, so that list has to stay the same object.
            noted = (meta.extra or {}).get("warnings")
            meta = clean.cleaned(meta)
            if noted is not None:
                meta.extra["warnings"] = noted
    except AdapterError as exc:
        # AdapterError's own message is written for the importer (see its
        # docstring) and is passed through as-is — "Record 1 has no name." is
        # exactly what a GM needs to fix their file. Logged too, so the exact
        # exception is on record for whoever has to debug the pack (#781).
        logger.warning(
            "Content pack %r could not be opened as %s: %s",
            filename,
            adapter.format_id,
            exc,
        )
        raise PackImportError(str(exc)) from exc
    return adapter, meta, records


def read_meta(
    path: Path, *, filename: str, format_hint: str | None, system_hint: str | None
) -> tuple[Adapter, PackMeta]:
    """Read only the pack's metadata, discarding the record iterator."""
    adapter, meta, _records = read_pack(
        path,
        filename=filename,
        format_hint=format_hint,
        system_hint=system_hint,
    )
    return adapter, meta


# ── 4. Normalise ──────────────────────────────────────────────────────────────


def _licence_dict(licence) -> dict | None:
    if licence is None:
        return None
    return {
        "id": licence.id,
        "name": licence.name,
        "url": licence.url,
        "notice": licence.notice,
        "redistributable": licence.redistributable,
    }


async def normalise(
    db: AsyncSession,
    meta: PackMeta,
    records: Iterable[NormalizedRecord],
    *,
    system: GameSystem,
    default_visibility: str,
) -> NormalisedPack:
    """Sanitise, validate, de-duplicate and count what the adapter produced.

    Nothing here rejects a record. A bad kind becomes ``other``, numbers that
    fail the system's schema are kept verbatim in ``extra`` and the record
    imports as text, a duplicate slug is suffixed. Every one of those produces
    a warning, and the warnings are what the importer is shown. Losing a
    creature because one of its fields was odd is a worse outcome than
    importing it with a note.
    """
    creature = await _creature_fields(db, system)
    schema = await game_system_service.get_active_schema(db, system.id)
    schema_version = schema.version if schema is not None else 1

    # The walk below is pure CPU (the adapter parses lazily as it is iterated,
    # and every record is sanitised) and touches no session, so it runs in a
    # thread: on the event loop it starved the healthcheck (#1239).
    # The records are read as they are walked, so a damaged one is met here.
    with clean.readable(meta.name):
        return await asyncio.to_thread(
            _normalise_records,
            meta,
            records,
            system=system,
            default_visibility=default_visibility,
            creature=creature,
            schema_version=schema_version,
        )


def _normalise_records(
    meta: PackMeta,
    records: Iterable[NormalizedRecord],
    *,
    system: GameSystem,
    default_visibility: str,
    creature,
    schema_version: int,
) -> NormalisedPack:
    """The synchronous, database-free body of :func:`normalise`."""
    outcome = NormalisedPack(meta=meta)
    seen: set[tuple[str, str]] = set()
    browse = browse_defs.definition_for(system.key)

    for record in records:
        if len(outcome.rows) >= MAX_RECORDS:
            _warn(
                outcome,
                f"This pack has more than {MAX_RECORDS} records; the rest were "
                "not imported.",
            )
            break

        record = clean.cleaned(record)
        kind = (record.kind or "other").strip().lower()
        if kind not in KINDS:
            _warn(
                outcome,
                f"{record.name}: unknown kind {record.kind!r}, imported as 'other'.",
            )
            kind = "other"

        slug = slugify(record.slug or record.name)
        if (kind, slug) in seen:
            base = slug
            counter = 2
            while (kind, slug) in seen:
                slug = suffixed(base, counter)
                counter += 1
            _warn(
                outcome,
                f"{record.name}: another {kind} already used the name "
                f"{base!r}; stored as {slug!r}.",
            )
        seen.add((kind, slug))

        body, truncated = sanitize.sanitize_body(record.body_md)
        if truncated:
            _warn(outcome, f"{record.name}: description shortened to fit.")

        stats, stats_warning = _validate_stats(
            record,
            kind=kind,
            system=system,
            creature=creature,
            schema_version=schema_version,
        )
        extra = dict(record.extra or {})
        if stats_warning:
            extra["unvalidated_stats"] = (record.stats or {}).get("values") or (
                record.stats or {}
            )
            _warn(outcome, f"{record.name}: {stats_warning}")

        fields, fields_problem = reference_fields.check(
            kind, getattr(record, "fields", None)
        )
        if fields_problem:
            extra["unvalidated_fields"] = record.fields
            _warn(
                outcome,
                f"{record.name}: {fields_problem}, so its fields were kept "
                "as data only",
            )

        visibility = "gm" if record.visibility == "gm" else default_visibility

        row = {
            "kind": kind,
            "slug": slug,
            "name": sanitize.sanitize_summary(record.name) or record.name[:200],
            "level": record.level,
            "traits": [
                trait
                for trait in (sanitize.sanitize_trait(t) for t in (record.traits or []))
                if trait
            ],
            "summary": sanitize.sanitize_summary(record.summary),
            "body_md": body,
            "stats": stats,
            "fields": fields,
            "extra": extra,
            "visibility": visibility,
            "source_ref": record.source_ref or {},
            "licence": _licence_dict(record.licence),
        }
        # The values the rules browser's filters query (#1242), from the same
        # definition that reads them, so stored values and filters cannot drift.
        row["facets"] = browse_defs.facets_for(browse, kind, row)
        outcome.rows.append(row)
        outcome.by_kind[kind] = outcome.by_kind.get(kind, 0) + 1

    _collect_adapter_warnings(outcome, meta)

    if not outcome.rows:
        raise PackImportError(
            "This file was read successfully but contains no records."
        )
    return outcome


def _collect_adapter_warnings(outcome: NormalisedPack, meta: PackMeta) -> None:
    """Fold the adapter's own warnings into *outcome*'s.

    An adapter reports what it could not map — a 5etools array it has no kind
    for, an ``.orcbrew`` monster whose armour class is a sentence — by appending
    to ``meta.extra["warnings"]``. That list is the *same object* the record
    iterator appends to as it is consumed, which is why this runs after the walk
    above and not before: called earlier it would collect whatever the adapter
    had noticed while reading the header, which is usually nothing.

    De-duplicated because the interesting adapter warnings are per-content-type
    rather than per-record, and a file with the same defect in two arrays should
    say so once. The de-duplication is best-effort: past
    :data:`MAX_WARNINGS` the stored list is no longer the full set, so a
    repeat of a message that was counted but not kept will be stored again.
    That is the harmless direction to be wrong in.
    """
    reported = meta.extra.get("warnings") if isinstance(meta.extra, dict) else None
    if not isinstance(reported, (list, tuple)):
        return
    seen = set(outcome.warnings)
    for message in reported:
        text = clean.cleaned(str(message)).strip()
        if not text or text in seen:
            continue
        seen.add(text)
        _warn(outcome, text)


async def _creature_fields(
    db: AsyncSession, system: GameSystem
) -> tuple[dict, dict] | None:
    """``(fields, legacy_map)`` of *system*'s own creature sheet definition,
    or None when it has none with a ``legacy_map`` (it reads the generic
    one, which has nowhere to put a stat block's numbers)."""
    from app.services import sheet_definitions_service

    ref = await sheet_definitions_service.active_definition(db, system.id, "creature")
    if ref.system_id != system.id:
        return None
    cd = await sheet_definitions_service.compiled(db, ref)
    legacy_map = cd.definition.get("legacy_map") or {}
    if not legacy_map:
        return None
    return {path: f.spec for path, f in cd.fields.items()}, dict(legacy_map)


def _warn(outcome: NormalisedPack, message: str) -> None:
    outcome.warning_count += 1
    if len(outcome.warnings) < MAX_WARNINGS:
        outcome.warnings.append(message)


def _validate_stats(
    record: NormalizedRecord,
    *,
    kind: str,
    system: GameSystem,
    creature: tuple[dict, dict] | None,
    schema_version: int = 1,
) -> tuple[dict | None, str | None]:
    """Return ``(envelope, warning)``. A failure is never a rejection (§2).

    Lane 11 PR 7: a creature's numbers are checked against the system's
    **creature sheet definition** (``creature`` is the one record kind with a
    stat block), each through the definition's ``legacy_map`` to the field it
    becomes — so what imports is what a page's sheet could hold. *creature*
    is ``(fields, legacy_map)`` of that definition, or None when the system
    has no stat block of its own (it reads the generic one)."""
    from app.services.sheet_values import check
    from app.sheets import legacy

    if not isinstance(record.stats, dict):
        return None, None
    if creature is None or kind != "creature":
        return None, (
            f"the {system.key} stat block has no fields for '{kind}' entries, "
            "so its numbers were kept as data only"
        )
    fields, legacy_map = creature
    values = record.stats.get("values")
    if not isinstance(values, dict):
        values = record.stats
    for key, value in values.items():
        path = legacy_map.get(key)
        spec = legacy.spec_for(fields, path) if path else None
        if spec is None:
            return (
                None,
                f"Unknown stat field '{key}'; its numbers were kept as data only",
            )
        if value is None:
            continue
        fits, clean = legacy.coerce(spec, value)
        problems = check(spec, clean, key)[1] if fits else [(key, "doesn't fit")]
        if isinstance(value, bool) and spec.get("type") != "bool":
            problems = [(key, "doesn't fit")]
        if problems:
            label = spec.get("label") or key
            return None, (
                f"'{label}' {problems[0][1]}; its numbers were kept as data only"
            )
    return {
        "system": system.key,
        "schema_version": schema_version,
        "values": values,
    }, None


# ── 5. Write ──────────────────────────────────────────────────────────────────


async def find_pack(
    db: AsyncSession, *, scope: str, campaign_id: uuid.UUID | None, key: str
) -> ContentPack | None:
    """Return the pack occupying (*scope*, *campaign_id*, *key*), if any."""
    stmt = select(ContentPack).where(ContentPack.scope == scope, ContentPack.key == key)
    if scope == "campaign":
        stmt = stmt.where(ContentPack.campaign_id == campaign_id)
    else:
        stmt = stmt.where(ContentPack.campaign_id.is_(None))
    return (await db.execute(stmt)).scalar_one_or_none()


def _apply_meta(
    pack: ContentPack,
    meta: PackMeta,
    *,
    system: GameSystem,
    source: dict,
    default_visibility: str,
    user: User | None,
) -> None:
    pack.system_id = system.id
    pack.name = meta.name
    pack.version = meta.version
    pack.publisher = meta.publisher
    pack.description = meta.description
    pack.language = meta.language or "en"
    pack.format = meta.source_format
    pack.source = source
    pack.licence = _licence_dict(meta.licence) or {}
    pack.default_visibility = default_visibility
    pack.affirmation = affirmation_module.record(user.id if user else None)
    pack.imported_by = user.id if user else None
    pack.imported_at = utcnow()


#: Rows per INSERT. A full bestiary is 20 000 rows and a unit-of-work flush of
#: 20 000 ORM objects is measured in seconds; an executemany is measured in
#: hundreds of milliseconds, and nothing here needs the objects afterwards.
_INSERT_CHUNK = 500


async def write_records(db: AsyncSession, pack: ContentPack, rows: list[dict]) -> None:
    """Make *pack*'s records exactly *rows*, in the caller's transaction.

    A record the pack already had, by kind and slug, keeps its id: a wiki page,
    a sheet or a shelf item may point at it.
    """
    held = {
        (kind, slug): entry_id
        for entry_id, kind, slug in await db.execute(
            select(ReferenceEntry.id, ReferenceEntry.kind, ReferenceEntry.slug).where(
                ReferenceEntry.pack_id == pack.id
            )
        )
    }
    changed: list[dict] = []
    added: list[dict] = []
    for row in rows:
        entry_id = held.pop((row["kind"], row["slug"]), None)
        record = {"pack_id": pack.id, "system_id": pack.system_id, **row}
        if entry_id is None:
            added.append({"id": uuid.uuid4(), **record})
        else:
            changed.append({"id": entry_id, **record})

    gone = list(held.values())
    for start in range(0, len(gone), _INSERT_CHUNK):
        await db.execute(
            delete(ReferenceEntry).where(
                ReferenceEntry.id.in_(gone[start : start + _INSERT_CHUNK])
            )
        )
    for start in range(0, len(changed), _INSERT_CHUNK):
        await db.execute(update(ReferenceEntry), changed[start : start + _INSERT_CHUNK])
    for start in range(0, len(added), _INSERT_CHUNK):
        await db.execute(insert(ReferenceEntry), added[start : start + _INSERT_CHUNK])
    await db.flush()


def _refuse_if_blocked(pack: ContentPack | None, user: User | None) -> None:
    if pack is not None and pack_state.is_blocked_for(pack, user):
        raise PackImportError(
            "An administrator turned this pack off, so it can't be replaced. "
            "Ask them to turn it back on first."
        )


async def _system_change(
    db: AsyncSession, pack: ContentPack | None, system: GameSystem
) -> list[str]:
    """A warning when *pack* is about to move to another game system."""
    if pack is None or pack.system_id == system.id:
        return []
    before = await db.get(GameSystem, pack.system_id)
    return [
        f"This pack was for {before.name if before else 'another game system'} "
        f"and is now for {system.name}. Campaigns that play the old one no "
        "longer see it."
    ]


async def persist(
    db: AsyncSession,
    *,
    normalised: NormalisedPack,
    scope: str,
    campaign_id: uuid.UUID | None,
    system: GameSystem,
    source: dict,
    default_visibility: str,
    user: User | None,
    pack: ContentPack | None = None,
) -> ContentPack:
    """Create or replace the pack and its records. One transaction, one audit row.

    *pack* is the worker's: the request that queued it already decided that this
    person may replace it.
    """
    meta = normalised.meta
    existing = pack or await find_pack(
        db, scope=scope, campaign_id=campaign_id, key=meta.key
    )
    if existing is not None:
        # As it is now, not as it was when the reading started: it may have been
        # turned off or removed since, and it can't be until this has written.
        existing = await pack_state.locked(db, existing.id)
        if existing is None:
            raise PackGone("This pack was removed while its file was being read.")
        if pack is None:
            _refuse_if_blocked(existing, user)
    reimport = existing is not None and existing.status != "importing"
    if reimport:
        moved = await _system_change(db, existing, system)
        normalised.warnings[:0] = moved
        normalised.warning_count += len(moved)

    if existing is None:
        existing = ContentPack(
            scope=scope,
            campaign_id=campaign_id,
            key=meta.key,
            system_id=system.id,
            name=meta.name,
            format=meta.source_format,
        )
        db.add(existing)
        await db.flush()

    _apply_meta(
        existing,
        meta,
        system=system,
        source=source,
        default_visibility=default_visibility,
        user=user,
    )
    existing.counts = normalised.counts
    existing.pending_update = None
    if existing.status != "disabled":
        existing.status = "active"
        existing.status_detail = None
    _adopt(db, system, existing)
    await write_records(db, existing, normalised.rows)

    await audit_service.log_event(
        db,
        event="content_pack.reimport" if reimport else "content_pack.import",
        description=(
            f"{'Re-imported' if reimport else 'Imported'} content pack "
            f"'{existing.name}' ({normalised.counts['records']} records, "
            f"{normalised.counts['warnings']} warnings)"
        ),
        actor_id=user.id if user else None,
        campaign_id=campaign_id,
        target_type="content_pack",
        target_id=str(existing.id),
        context={
            "scope": scope,
            "key": existing.key,
            "format": existing.format,
            "system": system.key,
            "counts": normalised.counts,
            "source": source,
            "licence": existing.licence,
        },
    )
    return existing


# ── The pipeline, end to end ──────────────────────────────────────────────────


async def resolve_system(
    db: AsyncSession, *, system_key: str | None, meta_key: str | None = None
) -> GameSystem:
    """Resolve the game system a pack is for. ``generic`` is a valid answer."""
    await game_system_service.ensure_builtin_systems(db)
    key = (system_key or meta_key or "").strip().lower()
    if not key:
        raise PackImportError(
            "This pack does not say which game system it is for. Choose one."
        )
    system = (
        await db.execute(select(GameSystem).where(GameSystem.key == key))
    ).scalar_one_or_none()
    if system is None or not system.is_active:
        raise PackImportError(f"There is no active game system with the key {key!r}.")
    return system


async def import_from_path(
    db: AsyncSession,
    path: Path,
    *,
    filename: str,
    scope: str,
    campaign_id: uuid.UUID | None,
    system: GameSystem,
    source: dict,
    format_hint: str | None,
    default_visibility: str,
    user: User | None,
    pack: ContentPack | None = None,
) -> tuple[ContentPack, list[str]]:
    """Read, normalise and write the pack at *path*. Does not commit."""
    _adapter, meta, records = await asyncio.to_thread(
        read_pack,
        path,
        filename=filename,
        format_hint=format_hint,
        system_hint=system.key,
    )
    try:
        normalised = await normalise(
            db,
            meta,
            records,
            system=system,
            default_visibility=default_visibility,
        )
    except AdapterError as exc:
        # Raised lazily, from inside the record iterator, once reading has
        # already started — a malformed line halfway down records.jsonl.
        # As at read_pack: the adapter's own message is written for the
        # importer and passes through; logged for the exact exception (#781).
        logger.warning(
            "Content pack %r failed partway through its records: %s",
            filename,
            exc,
        )
        raise PackImportError(str(exc)) from exc

    written = await persist(
        db,
        normalised=normalised,
        scope=scope,
        campaign_id=campaign_id,
        system=system,
        source=source,
        default_visibility=default_visibility,
        user=user,
        pack=pack,
    )
    # Pack format v2: validate and activate the definitions. A refused one
    # never stops the content above from importing.
    sheet_report, sheet_warnings = await pack_sheets.apply(
        db, written, system, meta.extra, scope=scope
    )
    if sheet_report:
        written.counts = {**(written.counts or {}), "sheet_definitions": sheet_report}
    warnings = normalised.warnings + sheet_warnings
    if written.status == "disabled":
        await pack_sheets.deprecate_for_pack(db, written)
    return written, warnings


async def import_pack(
    db: AsyncSession,
    *,
    data: bytes,
    filename: str,
    url: str | None,
    scope: str,
    campaign_id: uuid.UUID | None,
    system_key: str | None,
    format_hint: str | None,
    default_visibility: str,
    user: User | None,
    affirmed: bool | None,
    affirmation_version: str | None,
) -> tuple[ContentPack, list[str], str]:
    """Import *data*, synchronously or via Celery. Returns (pack, warnings, mode).

    Raises :class:`app.reference.affirmation.AffirmationRequired` before it
    looks at the file at all: nothing is parsed, hashed or written on behalf of
    a request that has not been affirmed.
    """
    affirmation_module.check(affirmed, affirmation_version)

    if not data:
        raise PackImportError("That file is empty.")
    if len(data) > MAX_UPLOAD_BYTES:
        raise PackImportError(
            f"That file is {len(data)} bytes; the limit is {MAX_UPLOAD_BYTES}."
        )

    filename = clean.filename(filename)
    source = await asyncio.to_thread(
        source_record, filename=filename, url=url, data=data
    )

    if len(data) <= SYNC_IMPORT_BYTES:
        with tempfile.TemporaryDirectory(prefix="qb-pack-") as tmp:
            path = Path(tmp) / filename
            await asyncio.to_thread(path.write_bytes, data)
            system, system_warnings = await _prepare_system(
                db,
                path,
                filename=filename,
                format_hint=format_hint,
                system_key=system_key,
                scope=scope,
                user=user,
            )
            pack, warnings = await import_from_path(
                db,
                path,
                filename=filename,
                scope=scope,
                campaign_id=campaign_id,
                system=system,
                source=source,
                format_hint=format_hint,
                default_visibility=default_visibility,
                user=user,
            )
        return pack, system_warnings + warnings, "sync"

    staged = await asyncio.to_thread(stage, data, filename)
    try:
        system, system_warnings = await _prepare_system(
            db,
            staged,
            filename=filename,
            format_hint=format_hint,
            system_key=system_key,
            scope=scope,
            user=user,
        )
        _adapter, meta = await asyncio.to_thread(
            read_meta,
            staged,
            filename=filename,
            format_hint=format_hint,
            system_hint=system.key,
        )
        pack = await find_pack(db, scope=scope, campaign_id=campaign_id, key=meta.key)
        if pack is not None:
            pack = await pack_state.locked(db, pack.id)
        _refuse_if_blocked(pack, user)
        in_use = pack is not None and pack.status in ("active", "disabled")
        if in_use:
            system_warnings = system_warnings + await _system_change(db, pack, system)
        if pack is None:
            pack = ContentPack(
                scope=scope,
                campaign_id=campaign_id,
                key=meta.key,
                system_id=system.id,
                name=meta.name,
                format=meta.source_format,
            )
            db.add(pack)
        if in_use:
            pack.pending_update = {
                "state": "reading",
                "version": meta.version,
                "at": utcnow().isoformat(),
                "detail": None,
            }
        else:
            _apply_meta(
                pack,
                meta,
                system=system,
                source=source,
                default_visibility=default_visibility,
                user=user,
            )
            pack.status = "importing"
            pack.status_detail = "Reading the pack…"
        await db.flush()
        _adopt(db, system, pack)
    except Exception:
        unstage(staged)
        raise

    from app.tasks import content_pack_tasks

    pack_id = str(pack.id)
    await db.commit()
    try:
        await enqueue(
            content_pack_tasks.import_content_pack,
            pack_id=pack_id,
            staged_path=str(staged),
            filename=filename,
            format_hint=format_hint,
            default_visibility=default_visibility,
            user_id=str(user.id) if user else None,
            source=source,
            system_id=str(system.id),
        )
    except Exception:
        logger.exception("Could not queue content pack import %s", pack_id)
        unstage(staged)
        await record_failure(db, pack, NOT_QUEUED)
        await db.commit()
        if in_use:
            raise PackImportError(NOT_QUEUED)
    return pack, system_warnings, "queued"


NOT_QUEUED = (
    "Wayside Table couldn't start reading this file. Try again in a few minutes."
)

#: What a person is told when the failure is not one the importer wrote for
#: them. The exception itself is in the server's log: a database error carries
#: the statement and the row it was writing (#1737).
UNEXPECTED = (
    "Something went wrong while reading this file. Try again, and if it "
    "happens again, ask whoever runs this server to check its log."
)


#: The indexes that let a scope hold a pack key once.
_ONE_PER_KEY = ("uq_content_packs_instance_key", "uq_content_packs_campaign_key")


@contextmanager
def first_import_alone() -> Iterator[None]:
    """Two first imports of one pack both find no pack and both add it. The
    second is refused by the database, and is told so."""
    try:
        yield
    except IntegrityError as exc:
        if not any(name in str(exc.orig) for name in _ONE_PER_KEY):
            raise
        raise PackClash(
            "This pack is already being added by someone else. Wait a minute, "
            "then load the page again."
        ) from exc


def failure_message(exc: Exception) -> str:
    """What may be said about *exc* to the person who loaded the file."""
    if isinstance(exc, (PackImportError, AdapterError)):
        return str(exc)[:2000]
    return UNEXPECTED


async def record_failure(db: AsyncSession, pack: ContentPack, message: str) -> None:
    """Say on *pack* that its import failed. One already in use keeps its
    records and its status; one that never had any is ``failed``."""
    if pack.status in ("active", "disabled"):
        pack.pending_update = {
            "version": None,
            **(pack.pending_update or {}),
            "state": "failed",
            "at": utcnow().isoformat(),
            "detail": message,
        }
    else:
        pack.status = "failed"
        pack.status_detail = message
        pack.counts = {"records": 0, "by_kind": {}, "warnings": 0}
    await db.flush()


async def _prepare_system(
    db: AsyncSession,
    path: Path,
    *,
    filename: str,
    format_hint: str | None,
    system_key: str | None,
    scope: str,
    user: User | None,
) -> tuple[GameSystem, list[str]]:
    """Resolve the system a pack is for, honouring a bundled ``system.json``.

    The metadata pass is deliberately unconditional even when the caller named
    a system: reading it is cheap for every native shape, and it is the only
    chance a pack has to declare the system it needs before the system is
    looked up.
    """
    _adapter, meta = await asyncio.to_thread(
        read_meta, path, filename=filename, format_hint=format_hint, system_hint=None
    )
    warnings = await _apply_system_json(db, meta, scope=scope, user=user)
    system = await resolve_system(db, system_key=system_key, meta_key=meta.system_key)
    return system, warnings


async def _apply_system_json(
    db: AsyncSession, meta: PackMeta, *, scope: str, user: User | None
) -> list[str]:
    """Create the game system a ``.qbpack``'s ``system.json`` describes (§7).

    Admin scope only. An uploaded file may bring a system Wayside Table has never
    heard of, and — from pack format v2 — may **update** one *that same pack*
    introduced (``game_systems.created_by_pack_id``, spec 4.5). It may not
    rewrite any other: the stat schema of a built-in or hand-made system is
    shared by every campaign on the instance and every wiki stat block already
    validated against it, and a file the importer merely affirmed they may
    *use* silently redefining that is a far larger authority than the import
    flow asks for. Any other existing key is left alone, with a warning that
    says so.
    """
    declared = (meta.extra or {}).get("system")
    if not isinstance(declared, dict):
        return []
    key = slugify(declared.get("key") or "", fallback="")
    if not key:
        return ["This pack's system.json has no usable key, so it was ignored."]
    if scope != "instance":
        return [
            f"This pack describes a game system ({key}), which only an "
            "administrator may add. It was ignored."
        ]

    await game_system_service.ensure_builtin_systems(db)
    existing = (
        await db.execute(select(GameSystem).where(GameSystem.key == key))
    ).scalar_one_or_none()
    if existing is not None:
        owner = await find_pack(db, scope="instance", campaign_id=None, key=meta.key)
        if (
            owner is not None
            and existing.created_by_pack_id is not None
            and existing.created_by_pack_id == owner.id
        ):
            return await _update_system(db, existing, declared)
        return [
            f"The game system {key!r} already exists; the pack's own definition "
            "of it was not applied."
        ]

    aliases = declared.get("aliases")
    system = GameSystem(
        key=key,
        name=str(declared.get("name") or key),
        short_name=str(declared.get("short_name") or declared.get("name") or key),
        publisher=(str(declared["publisher"]) if declared.get("publisher") else None),
        aliases=[str(alias) for alias in aliases] if isinstance(aliases, list) else [],
        is_builtin=False,
        is_active=True,
        created_by=user.id if user else None,
    )
    db.add(system)
    await db.flush()
    # The pack row may not exist yet; whoever writes it (``persist``, or the
    # queued path) records it as this system's introducer.
    db.info.setdefault(_ADOPT_KEY, set()).add(system.id)

    warnings = [f"Added the game system {key!r} from this pack's system.json."]
    schema = declared.get("schema")
    if isinstance(schema, dict) and schema:
        from app.models.game_system_schema import GameSystemSchema

        db.add(
            GameSystemSchema(
                system_id=system.id, version=1, status="active", definition=schema
            )
        )
        await db.flush()
        warnings.append(f"Added a v1 stat schema for {key!r}.")
        # Lane 11 PR 7 (D205): its creature stat block is a sheet definition
        # now — exploded from the schema, as the upgrade did for older ones.
        from app.services import sheet_definitions_service

        await sheet_definitions_service.ensure_generated(db, system.id)
    return warnings


async def _update_system(
    db: AsyncSession, system: GameSystem, declared: dict
) -> list[str]:
    """Apply a re-imported ``system.json`` to a system its own pack introduced.

    Only the pack that introduced a system (``created_by_pack_id``) may do
    this — the character-sheets spec's "create or update" (4.5), and no wider.
    The name, short name, publisher and aliases follow the file; a stat
    schema that differs from the active one is added as the next version and
    the old one is deprecated, never edited in place, because stat blocks
    already validated against it.
    """
    if declared.get("name"):
        system.name = str(declared["name"])
    if declared.get("short_name") or declared.get("name"):
        system.short_name = str(declared.get("short_name") or declared["name"])
    if "publisher" in declared:
        system.publisher = (
            str(declared["publisher"]) if declared.get("publisher") else None
        )
    aliases = declared.get("aliases")
    if isinstance(aliases, list):
        system.aliases = [str(alias) for alias in aliases]
    warnings = [f"Updated the game system {system.key!r} from this pack's system.json."]

    schema = declared.get("schema")
    if isinstance(schema, dict) and schema:
        from app.models.game_system_schema import GameSystemSchema

        rows = list(
            (
                await db.execute(
                    select(GameSystemSchema).where(
                        GameSystemSchema.system_id == system.id
                    )
                )
            ).scalars()
        )
        active = max(
            (r for r in rows if r.status == "active"),
            key=lambda r: r.version,
            default=None,
        )
        if active is None or active.definition != schema:
            for row in rows:
                if row.status == "active":
                    row.status = "deprecated"
            db.add(
                GameSystemSchema(
                    system_id=system.id,
                    version=max((r.version for r in rows), default=0) + 1,
                    status="active",
                    definition=schema,
                )
            )
            warnings.append(
                f"Added a new version of the stat schema for {system.key!r}."
            )
    await db.flush()
    return warnings


#: ``AsyncSession.info`` key: ids of systems this import just created and whose
#: introducing pack row is not written yet. On the session rather than on the
#: ORM object because the identity map only holds clean objects weakly.
_ADOPT_KEY = "qb_adopt_pack_systems"


def _adopt(db: AsyncSession, system: GameSystem, pack: ContentPack) -> None:
    """Record *pack* as the introducer of a system this import just created."""
    pending = db.info.get(_ADOPT_KEY)
    if pending and system.id in pending:
        pending.discard(system.id)
        system.created_by_pack_id = pack.id
