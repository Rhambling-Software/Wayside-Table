"""Shared plumbing for the starter-pack build scripts (#553).

The two build scripts (`build_5e_starter.py`, `build_pf2e_starter.py`) write
the native `.qbpack` format described in `docs/design/content-packs-spec.md`
section 7: a zip holding `manifest.json` and `records.jsonl`, one
`NormalizedRecord` per line. They deliberately do *not* go through the import
pipeline — a build script's job is to produce the file an admin later imports,
so the only shared vocabulary is the adapter contract's dataclasses.

**Importing this module puts `webapp/backend` on `sys.path`** so that
`app.reference.adapters.*` resolves when the scripts are run from anywhere.
That side effect lives here rather than in each script so the scripts contain
only ordinary top-of-file imports (no `sys.path` juggling between them, which
would trip E402).

Dependencies: the standard library, `httpx` (imported lazily, and only when a
source is a URL, so the tests never need it), and — through the adapters the
scripts call — `nh3` and `markdownify`. All three are already in
`webapp/backend/requirements.txt`, so a release build runs in the backend's own
environment.
"""

from __future__ import annotations

import argparse
import dataclasses
import json
import os
import sys
import zipfile
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Sequence

REPO_ROOT = Path(__file__).resolve().parents[2]
BACKEND_ROOT = REPO_ROOT / "webapp" / "backend"
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

#: `manifest.json` → `format` / `format_version`, per spec section 7.
PACK_FORMAT = "questboard-pack"
PACK_FORMAT_VERSION = 1

#: Fixed member timestamp. 1980-01-01 is the earliest a zip can express, so it
#: is the conventional "no timestamp" value; without it, two runs of the same
#: script over the same input produce different bytes.
ZIP_TIMESTAMP = (1980, 1, 1, 0, 0, 0)

#: 0o644, in the high half of `external_attr` the way a Unix zip writes it.
ZIP_MODE = 0o644 << 16

_DOWNLOAD_TIMEOUT = 60.0
_MAX_DOWNLOAD_BYTES = 512 * 1024 * 1024


# ── Arguments ─────────────────────────────────────────────────────────────────


def add_common_args(parser: argparse.ArgumentParser) -> argparse.ArgumentParser:
    """The flags both build scripts share."""
    parser.add_argument(
        "--source",
        required=True,
        help="Path to the upstream data (file, directory or zip), or a URL to "
        "download it from.",
    )
    parser.add_argument(
        "--out",
        required=True,
        type=Path,
        help="Where to write the .qbpack file.",
    )
    parser.add_argument(
        "--pin",
        default=None,
        help="The upstream commit or tag the source was taken at. Recorded in "
        "the manifest as the pack version.",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=None,
        help="Keep only the first N records (after sorting) — for smoke runs.",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Print the counts that would be written and write nothing.",
    )
    parser.add_argument(
        "--created-at",
        default=None,
        help="Override the manifest's created_at. Defaults to today at "
        "midnight UTC (or SOURCE_DATE_EPOCH), so re-runs are byte-identical.",
    )
    parser.add_argument(
        "--sources-out",
        type=Path,
        default=None,
        help="Where to write SOURCES.md. Defaults to SOURCES.md beside --out.",
    )
    parser.add_argument(
        "--key",
        default=None,
        help="Override the pack key recorded in the manifest.",
    )
    parser.add_argument(
        "--name",
        default=None,
        help="Override the pack name recorded in the manifest.",
    )
    return parser


def resolve_created_at(value: str | None) -> str:
    """A deterministic `created_at`: explicit, SOURCE_DATE_EPOCH, or today.

    Day granularity is the point. A wall-clock timestamp would make every run
    of the script produce a different file, which defeats the "re-runs diff
    cleanly" property the whole zip is arranged for.
    """
    if value:
        return value
    epoch = (os.environ.get("SOURCE_DATE_EPOCH") or "").strip()
    if epoch.isdigit():
        stamp = datetime.fromtimestamp(int(epoch), tz=timezone.utc)
        return stamp.replace(microsecond=0).isoformat().replace("+00:00", "Z")
    return f"{date.today().isoformat()}T00:00:00Z"


# ── Source resolution ─────────────────────────────────────────────────────────


def resolve_source(source: str, workdir: Path) -> Path:
    """A local path for `--source`, downloading it first when it is a URL."""
    if source.startswith(("http://", "https://")):
        return download(source, workdir)
    path = Path(source).expanduser()
    if not path.exists():
        raise SystemExit(f"error: --source does not exist: {path}")
    return path


def download(url: str, workdir: Path) -> Path:
    """Stream a URL to a file in `workdir`. The one place httpx is used."""
    import httpx  # imported here so the scripts run offline without it

    workdir.mkdir(parents=True, exist_ok=True)
    name = url.rstrip("/").rsplit("/", 1)[-1] or "download"
    target = workdir / name
    written = 0
    with httpx.stream(
        "GET", url, timeout=_DOWNLOAD_TIMEOUT, follow_redirects=True
    ) as response:
        response.raise_for_status()
        with target.open("wb") as handle:
            for chunk in response.iter_bytes():
                written += len(chunk)
                if written > _MAX_DOWNLOAD_BYTES:
                    raise SystemExit(
                        f"error: {url} is larger than "
                        f"{_MAX_DOWNLOAD_BYTES // (1024 * 1024)} MiB"
                    )
                handle.write(chunk)
    return target


def extract_zip(path: Path, workdir: Path) -> Path:
    """Extract `path` into `workdir/<stem>` and return that directory.

    Members that would escape the destination are refused rather than skipped:
    a build script that silently drops half an archive is worse than one that
    stops.
    """
    dest = workdir / f"{path.stem}-extracted"
    dest.mkdir(parents=True, exist_ok=True)
    resolved_dest = dest.resolve()
    with zipfile.ZipFile(path) as archive:
        for info in archive.infolist():
            target = (dest / info.filename).resolve()
            if not str(target).startswith(str(resolved_dest)):
                raise SystemExit(
                    f"error: {path.name} contains an unsafe path: " f"{info.filename}"
                )
        archive.extractall(dest)
    return dest


# ── Writing the pack ──────────────────────────────────────────────────────────


def record_sort_key(record: Any) -> tuple[str, str, str]:
    return (record.kind, record.slug, record.name)


def sort_records(records: Iterable[Any]) -> list[Any]:
    return sorted(records, key=record_sort_key)


def count_by_kind(records: Sequence[Any]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for record in records:
        counts[record.kind] = counts.get(record.kind, 0) + 1
    return dict(sorted(counts.items()))


def build_manifest(
    *,
    key: str,
    name: str,
    version: str | None,
    system_key: str,
    publisher: str | None,
    description: str,
    licence: Any,
    created_at: str,
    generator: str,
    records: Sequence[Any],
    withheld: Sequence[dict],
    warnings: Sequence[str] = (),
    source: dict | None = None,
) -> dict:
    """The `manifest.json` body: the spec's keys, plus `source`.

    Checked against the reader that has to accept it,
    `app/reference/adapters/questboard.py`. `_meta_from_manifest` there
    validates `format` and `format_version`, copies `created_at`, `generator`,
    `counts` and `withheld` into `PackMeta.extra` verbatim, and ignores every
    other key. So:

    - `withheld` may stay aggregate — `{"reason", "count"}` — rather than the
      per-record form the export endpoint writes. A starter build drops
      thousands of records for two reasons; naming each one would bloat the
      manifest without telling a reader anything the counts do not.
    - `source` is safe to include but is *dropped* on import, so the pin and
      the upstream are also folded into `description` by
      :func:`provenance_line`, which does survive onto the pack row.
    - `warnings` is a *count* in `counts.warnings`, which is where the spec
      puts it and the only place the reader looks. The messages themselves go
      in SOURCES.md, where a release engineer will actually read them.
    """
    manifest = {
        "format": PACK_FORMAT,
        "format_version": PACK_FORMAT_VERSION,
        "key": key,
        "name": name,
        "version": version,
        "system_key": system_key,
        "publisher": publisher,
        "description": description,
        "language": "en",
        "licence": dataclasses.asdict(licence)
        if dataclasses.is_dataclass(licence)
        else licence,
        "created_at": created_at,
        "generator": generator,
        "counts": {
            "records": len(records),
            "by_kind": count_by_kind(records),
            "warnings": len(warnings),
        },
        "withheld": list(withheld),
    }
    if source is not None:
        manifest["source"] = source
    return manifest


def provenance_line(upstream: str, pin: str | None) -> str:
    """A sentence naming the upstream and pin, for the pack `description`.

    The manifest's `source` block is richer but the importer discards unknown
    manifest keys, and "which commit is this pack from" is the first question
    anyone asks of a pack they did not build.
    """
    at = f" at {pin}" if pin else " (unpinned)"
    return f"Built from {upstream}{at}."


def _write_member(archive: zipfile.ZipFile, name: str, data: bytes) -> None:
    info = zipfile.ZipInfo(name, date_time=ZIP_TIMESTAMP)
    info.compress_type = zipfile.ZIP_DEFLATED
    info.external_attr = ZIP_MODE
    info.create_system = 3  # Unix, so the mode above means something
    archive.writestr(info, data)


def write_qbpack(out_path: Path, manifest: dict, records: Sequence[Any]) -> Path:
    """Write a deterministic `.qbpack`: fixed order, fixed member timestamps."""
    out_path.parent.mkdir(parents=True, exist_ok=True)
    manifest_bytes = (
        json.dumps(manifest, indent=2, sort_keys=True, ensure_ascii=False) + "\n"
    ).encode("utf-8")
    lines = [
        json.dumps(dataclasses.asdict(record), sort_keys=True, ensure_ascii=False)
        for record in records
    ]
    records_bytes = ("".join(f"{line}\n" for line in lines)).encode("utf-8")

    with zipfile.ZipFile(
        out_path, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9
    ) as archive:
        _write_member(archive, "manifest.json", manifest_bytes)
        _write_member(archive, "records.jsonl", records_bytes)
    return out_path


# ── SOURCES.md ────────────────────────────────────────────────────────────────


def md_table(headers: Sequence[str], rows: Sequence[Sequence[Any]]) -> str:
    lines = [
        "| " + " | ".join(headers) + " |",
        "|" + "|".join("---" for _ in headers) + "|",
    ]
    for row in rows:
        lines.append("| " + " | ".join(str(cell) for cell in row) + " |")
    return "\n".join(lines)


def render_sources_md(
    *,
    title: str,
    generator: str,
    source: str,
    pin: str | None,
    created_at: str,
    pack_key: str,
    licence: Any,
    sections: Sequence[tuple[str, str]],
) -> str:
    licence_dict = (
        dataclasses.asdict(licence) if dataclasses.is_dataclass(licence) else licence
    )
    parts = [
        f"# {title}",
        "",
        "Generated by `"
        + generator
        + "`. Do not edit by hand — re-run the script instead.",
        "",
        md_table(
            ["field", "value"],
            [
                ["pack key", f"`{pack_key}`"],
                ["source", f"`{source}`"],
                ["pin", f"`{pin}`" if pin else "_(unpinned)_"],
                ["built", created_at],
                ["licence", licence_dict.get("id") or "unknown"],
            ],
        ),
        "",
        "## Notice",
        "",
    ]
    notice = licence_dict.get("notice") or "_(none)_"
    parts += [f"> {line}" if line else ">" for line in notice.split("\n")]
    for heading, body in sections:
        parts += ["", f"## {heading}", "", body]
    parts.append("")
    return "\n".join(parts)


def write_sources_md(path: Path, body: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(body, encoding="utf-8", newline="\n")
    return path


def sources_path(args: argparse.Namespace) -> Path:
    return args.sources_out or args.out.parent / "SOURCES.md"


def report(message: str) -> None:
    print(message, file=sys.stderr)
