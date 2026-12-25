"""The versions of a session's summary and transcript in a campaign export.

An export carries every version of both texts (Q286, #1491), and the last one is
nearly always the text the session shows now. Writing it out again doubled
``data.json``, and a long campaign then made a file its own server refused to
import (#1652). So:

* the newest version that is the text showing says so (``"current": true``) in
  place of the text. An import honours one mark for each text, so a small file
  cannot ask for a long text many times over. An older Wayside Table does not
  read such a version, and records the text showing as it does for a file
  without versions;
* if ``data.json`` would still be larger than an import reads, the oldest
  versions are left out until it is not, transcripts before summaries, and the
  README lists them. What a session shows now is never left out.
"""

from __future__ import annotations

from typing import Any

from app.services import archive_zip
from app.services.files_archive import json_size, megabytes

#: ``data.json`` is measured before the files with no room are marked in it.
#: Each mark is about as long as the path it replaces; this covers the rest.
_MARKS_ROOM = 256 * 1024

_KINDS = (
    ("transcript_versions", "transcript"),
    ("summary_versions", "summary"),
)


def as_dicts(versions: Any, showing: str | None, member_key: dict) -> list[dict]:
    """*versions*, oldest first, as an export carries them. *showing* is the
    session's own text, which the same archive has already."""
    rows: list[dict] = []
    marked = False
    for version in reversed(list(versions)):
        is_showing = not marked and version.text == showing
        marked = marked or is_showing
        row: dict[str, Any] = (
            {"current": True} if is_showing else {"text": version.text}
        )
        row["source"] = version.source
        row["created_at"] = (
            version.created_at.isoformat() if version.created_at else None
        )
        row["author_member_key"] = (
            member_key.get(version.created_by) if version.created_by else None
        )
        rows.append(row)
    return rows[::-1]


def read(rows: Any, showing: Any) -> list[dict]:
    """The versions in *rows*, oldest first, each with its ``text``. One marked
    ``current`` gets *showing*; only the last such mark counts, so what this
    returns is never more than the file held and one text again. Anything else
    is left unread."""
    if not isinstance(rows, list):
        return []
    versions = []
    marked = False
    for row in reversed(rows):
        if not isinstance(row, dict):
            continue
        if isinstance(row.get("text"), str):
            versions.append(row)
        elif row.get("current") is True and isinstance(showing, str) and not marked:
            marked = True
            versions.append({**row, "text": showing})
    return versions[::-1]


def fit(data: dict, limit_bytes: int | None = None) -> list[tuple[dict, str, int]]:
    """Leave the oldest versions out of *data* until ``data.json`` is one an
    import reads. Returns what was left out: the session's object, which text,
    and how many. *data* is changed in place."""
    limit = archive_zip.DATA_JSON_MAX_BYTES if limit_bytes is None else limit_bytes
    over = json_size(data) + _MARKS_ROOM - limit
    left_out: list[tuple[dict, str, int]] = []
    for key, name in _KINDS:
        if over <= 0:
            break
        written = [
            (version.get("created_at") or "", at, session, version)
            for at, session in enumerate(data.get("sessions") or [])
            for version in session.get(key) or []
            if "text" in version
        ]
        written.sort(key=lambda item: item[:2])
        dropped: dict[int, set[int]] = {}
        for _created, at, _session, version in written:
            if over <= 0:
                break
            over -= json_size(version)
            dropped.setdefault(at, set()).add(id(version))
        for at, gone in sorted(dropped.items()):
            session = data["sessions"][at]
            session[key] = [v for v in session[key] if id(v) not in gone]
            left_out.append((session, name, len(gone)))
    return left_out


def too_large(data: dict) -> bool:
    """Whether ``data.json`` is more than an import reads, as it stands."""
    return json_size(data) > archive_zip.DATA_JSON_MAX_BYTES


def readme_left_out(left_out: list[tuple[dict, str, int]]) -> list[str]:
    """The README's account of the versions :func:`fit` left out."""
    if not left_out:
        return []
    lines = [
        "",
        "## Older versions left out",
        "",
        "An import reads up to "
        f"{megabytes(archive_zip.DATA_JSON_MAX_BYTES)} of campaign data. With "
        "every older version this archive would be larger than that, so the "
        "oldest were left out. The summary and transcript each session shows "
        "now are here.",
        "",
    ]
    for session, name, count in left_out:
        number = session.get("number")
        title = session.get("title")
        where = f"Session {number}" if number else "A session"
        if title:
            where += f", {title}"
        noun = f"{name} version" if count == 1 else f"{name} versions"
        lines.append(f"- {where}: {count} older {noun}")
    return lines


def readme_too_large(data: dict) -> list[str]:
    """The README's warning when the archive cannot be imported at all."""
    if not too_large(data):
        return []
    return [
        "",
        "## This archive can't be imported",
        "",
        f"Its `data.json` is {megabytes(json_size(data))}, and an import reads up "
        f"to {megabytes(archive_zip.DATA_JSON_MAX_BYTES)}. Everything in the "
        "campaign is here to read and keep, but Wayside Table will refuse the "
        "file.",
    ]
