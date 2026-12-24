#!/usr/bin/env python3
"""Gather `changelog.d/` fragments into `CHANGELOG.md`.

Every PR used to add its bullet directly at the top of the same
`**Added**`/`**Changed**`/`**Fixed**` list under `## [Unreleased]` in
`CHANGELOG.md`. Two PRs merged close together clashed there nearly every
time, and each clash cost a merge and a fresh CI run.

Instead, each PR adds one small file under `changelog.d/` — see
`changelog.d/README.md` for the format contributors write. This script has
four subcommands:

* ``check`` — validate every fragment's filename and content. Run by CI.
* ``assemble`` — move every fragment's bullets into `CHANGELOG.md` under
  `## [Unreleased]`, then delete the fragments. Run at release time via
  ``make changelog``.
* ``render`` — print the pending fragments as Markdown, grouped and formatted
  exactly as ``assemble`` would insert them under `## [Unreleased]`, writing
  and deleting nothing. A prerelease's release notes come from this, since a
  prerelease does not gather the fragments that belong to the final (#1043).

* ``release-notes`` — write the body of a tag's Forgejo release to a file,
  shortened to a summary with a link when it is too long for a release page
  (#1154). ``release.yml`` passes the file on; the notes never travel through
  an argument list or environment value, whose size the kernel limits.

Deliberately dependency-free (stdlib only), so it needs no install step, in
the spirit of ``scripts/check_version_sync.py``.
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
CHANGELOG_PATH = REPO_ROOT / "CHANGELOG.md"
FRAGMENTS_DIR = REPO_ROOT / "changelog.d"

# Section key (used in filenames) -> the heading text as it appears in
# CHANGELOG.md, e.g. "**Added**". Order here is the canonical order new
# headings are created in; it mirrors Keep a Changelog's own ordering.
SECTION_HEADINGS: dict[str, str] = {
    "added": "Added",
    "changed": "Changed",
    "deprecated": "Deprecated",
    "removed": "Removed",
    "fixed": "Fixed",
    "security": "Security",
}
CANONICAL_ORDER: list[str] = list(SECTION_HEADINGS)
_NAME_TO_KEY: dict[str, str] = {v: k for k, v in SECTION_HEADINGS.items()}

_IGNORED_NAMES = {"README.md", ".gitkeep"}

_UNRELEASED_RE = re.compile(r"(?m)^## \[Unreleased\][ \t]*\r?\n")
_NEXT_VERSION_RE = re.compile(r"(?m)^## \[")
_HEADING_RE = re.compile(
    r"(?m)^\*\*("
    + "|".join(re.escape(name) for name in SECTION_HEADINGS.values())
    + r")\*\*[ \t]*\r?\n"
)


class FragmentError(ValueError):
    """One or more fragment files in `changelog.d/` fail validation."""


def _parse_fragment_name(name: str) -> str:
    """Return *name*'s section key, e.g. "added". Raises FragmentError."""
    parts = name.rsplit(".", 2)
    if len(parts) != 3 or parts[2] != "md":
        raise FragmentError(f"{name}: expected a <slug>.<section>.md filename")
    slug, section = parts[0], parts[1]
    if not slug:
        raise FragmentError(f"{name}: empty slug")
    if section not in SECTION_HEADINGS:
        raise FragmentError(
            f"{name}: unknown section '{section}' "
            f"(expected one of {', '.join(sorted(SECTION_HEADINGS))})"
        )
    return section


def iter_fragments(fragments_dir: Path = FRAGMENTS_DIR) -> list[Path]:
    """Fragment files in *fragments_dir*, sorted by filename.

    Sorted so ``assemble`` is deterministic: fragments land in a section in
    filename order. Ignores README.md and .gitkeep, which document/anchor
    the directory rather than contributing a bullet.
    """
    if not fragments_dir.exists():
        return []
    return sorted(
        path
        for path in fragments_dir.iterdir()
        if path.is_file() and path.name not in _IGNORED_NAMES
    )


def _validated_fragments(fragments_dir: Path = FRAGMENTS_DIR) -> list[Path]:
    """Fragments in *fragments_dir*, validated. Raises FragmentError if not."""
    fragments = iter_fragments(fragments_dir)
    errors: list[str] = []
    for path in fragments:
        try:
            _parse_fragment_name(path.name)
        except FragmentError as exc:
            errors.append(str(exc))
            continue
        content = path.read_text(encoding="utf-8")
        if not content.strip():
            errors.append(f"{path.name}: empty content")
        elif not content.lstrip().startswith("- "):
            errors.append(f"{path.name}: content must start with '- '")
    if errors:
        raise FragmentError("\n".join(errors))
    return fragments


def check(fragments_dir: Path = FRAGMENTS_DIR) -> int:
    """Validate every fragment. Returns 0/1, printing errors to stderr."""
    try:
        fragments = _validated_fragments(fragments_dir)
    except FragmentError as exc:
        print("changelog.d check FAILED\n", file=sys.stderr)
        for line in str(exc).splitlines():
            print(f"  - {line}", file=sys.stderr)
        return 1
    print(f"changelog.d check OK ({len(fragments)} fragment(s)).")
    return 0


def _assemble_text(raw: str, fragments: list[Path]) -> str:
    """Return *raw* (CHANGELOG.md's full text) with *fragments* folded in.

    Only the text between the `## [Unreleased]` heading and the next
    `## [` heading (or end of file) is touched; everything else — including
    every already-released version's section — is returned byte-for-byte
    unchanged.
    """
    unreleased_heading = _UNRELEASED_RE.search(raw)
    if not unreleased_heading:
        raise SystemExit("error: CHANGELOG.md has no '## [Unreleased]' heading")

    section_start = unreleased_heading.end()
    next_version = _NEXT_VERSION_RE.search(raw, section_start)
    section_end = next_version.start() if next_version else len(raw)
    unreleased = raw[section_start:section_end]

    newline_seq = "\r\n" if "\r\n" in raw else "\n"

    fragments_by_section: dict[str, list[str]] = {}
    for path in fragments:
        section = _parse_fragment_name(path.name)
        content = path.read_text(encoding="utf-8").rstrip("\n")
        if newline_seq != "\n":
            content = content.replace("\n", newline_seq)
        fragments_by_section.setdefault(section, []).append(content)

    heading_matches = list(_HEADING_RE.finditer(unreleased))
    preamble = (
        unreleased[: heading_matches[0].start()] if heading_matches else unreleased
    )

    combined: list[dict[str, str]] = []
    for i, heading_match in enumerate(heading_matches):
        body_start = heading_match.end()
        body_end = (
            heading_matches[i + 1].start()
            if i + 1 < len(heading_matches)
            else len(unreleased)
        )
        combined.append(
            {
                "key": _NAME_TO_KEY[heading_match.group(1)],
                "heading_line": heading_match.group(0),
                "body": unreleased[body_start:body_end],
            }
        )

    # Create any missing headings the fragments need, in canonical order,
    # slotted in relative to the headings that already exist (whose own
    # relative order is never disturbed).
    existing_keys = {entry["key"] for entry in combined}
    needed = [
        key
        for key in CANONICAL_ORDER
        if key in fragments_by_section and key not in existing_keys
    ]
    for key in needed:
        rank = CANONICAL_ORDER.index(key)
        insert_at = len(combined)
        for i, entry in enumerate(combined):
            if CANONICAL_ORDER.index(entry["key"]) > rank:
                insert_at = i
                break
        combined.insert(
            insert_at,
            {
                "key": key,
                "heading_line": f"**{SECTION_HEADINGS[key]}**{newline_seq}",
                "body": "",
            },
        )

    for entry in combined:
        frag_list = fragments_by_section.get(entry["key"])
        if not frag_list:
            continue
        fragment_block = newline_seq.join(frag_list)
        original_body = entry["body"]
        if original_body.strip("\r\n") == "":
            # A brand-new heading, or an existing one with no bullets yet.
            entry["body"] = newline_seq + fragment_block + newline_seq + newline_seq
        else:
            existing_core = original_body.rstrip("\r\n")
            entry["body"] = (
                existing_core + newline_seq + fragment_block + newline_seq + newline_seq
            )

    new_unreleased = preamble + "".join(
        entry["heading_line"] + entry["body"] for entry in combined
    )
    return raw[:section_start] + new_unreleased + raw[section_end:]


def assemble(
    *,
    dry_run: bool = False,
    changelog_path: Path = CHANGELOG_PATH,
    fragments_dir: Path = FRAGMENTS_DIR,
) -> int:
    """Fold every fragment in *fragments_dir* into *changelog_path*.

    Deletes the fragments afterwards, unless *dry_run* — which prints the
    resulting file to stdout and writes/deletes nothing.
    """
    try:
        fragments = _validated_fragments(fragments_dir)
    except FragmentError as exc:
        print("changelog.d check FAILED\n", file=sys.stderr)
        for line in str(exc).splitlines():
            print(f"  - {line}", file=sys.stderr)
        return 1

    if not fragments:
        print("No changelog fragments in changelog.d/ — nothing to assemble.")
        return 0

    with open(changelog_path, encoding="utf-8", newline="") as f:
        raw = f.read()

    new_raw = _assemble_text(raw, fragments)

    if dry_run:
        sys.stdout.write(new_raw)
        return 0

    with open(changelog_path, "w", encoding="utf-8", newline="") as f:
        f.write(new_raw)

    for path in fragments:
        path.unlink()

    print(f"Assembled {len(fragments)} fragment(s) into {changelog_path.name}.")
    return 0


def _render_text(fragments_dir: Path = FRAGMENTS_DIR) -> str:
    """The pending fragments as Markdown. Raises FragmentError if invalid.

    Reuses ``_assemble_text`` on an empty `[Unreleased]` section, so the
    grouping, ordering and spacing are ``assemble``'s own rather than a copy.
    """
    fragments = _validated_fragments(fragments_dir)
    if not fragments:
        return "No changes recorded."
    skeleton = "## [Unreleased]\n"
    rendered = _assemble_text(skeleton, fragments)[len(skeleton) :]
    return rendered.strip("\n")


def render(fragments_dir: Path = FRAGMENTS_DIR) -> int:
    """Print the pending fragments as Markdown. Writes and deletes nothing."""
    try:
        text = _render_text(fragments_dir)
    except FragmentError as exc:
        print("changelog.d check FAILED\n", file=sys.stderr)
        for line in str(exc).splitlines():
            print(f"  - {line}", file=sys.stderr)
        return 1
    print(text)
    return 0


# A Forgejo release page struggles well before any hard limit, and the notes
# used to be passed as one argument/env value (128 KB per string on Linux),
# which the 4.5.0 section (344,457 characters) overran (#1154).
RELEASE_NOTES_MAX_CHARS = 60_000


def _final_notes(version: str, changelog_path: Path) -> str | None:
    """The `## [version]` section of *changelog_path*, without its heading.

    None when there is no such section, or nothing in it."""
    with open(changelog_path, encoding="utf-8") as f:
        text = f.read()
    pattern = rf"## \[{re.escape(version)}\][^\n]*\n(.*?)(?=\n## \[|\Z)"
    match = re.search(pattern, text, re.DOTALL)
    return (match.group(1).strip() or None) if match else None


def _summarise(notes: str, preamble: str, link: str, link_label: str) -> str:
    """*preamble*, a line per heading with its entry count, then the link."""
    headings = list(_HEADING_RE.finditer(notes))
    lines = [preamble.strip(), ""]
    if headings:
        lines.append(
            "These notes are too long for a release page. "
            "Entries per section (the full list is linked below):"
        )
        lines.append("")
    for i, match in enumerate(headings):
        end = headings[i + 1].start() if i + 1 < len(headings) else len(notes)
        count = len(re.findall(r"(?m)^- ", notes[match.end() : end]))
        noun = "entry" if count == 1 else "entries"
        lines.append(f"- **{match.group(1)}**: {count} {noun}")
    lines.append("")
    lines.append(f"Full notes: [{link_label}]({link})")
    return "\n".join(lines).strip() + "\n"


def release_notes(
    tag: str,
    max_chars: int,
    out: Path,
    *,
    base_url: str = "",
    changelog_path: Path = CHANGELOG_PATH,
    fragments_dir: Path = FRAGMENTS_DIR,
) -> int:
    """Write the release body for *tag* to *out*.

    A final (`vX.Y.Z`) takes its `CHANGELOG.md` section; a prerelease
    (`vX.Y.Z-rcN`, any tag with a hyphen) takes the pending fragments under a
    first line saying it is for the dev server. Over *max_chars*, the body is
    the preamble, a count per heading and a link to the full text at
    *base_url* (`<server>/<repo>/src/tag/<tag>`).
    """
    version = tag.lstrip("v")
    if "-" in version:
        base = version.split("-", 1)[0]
        try:
            pending = _render_text(fragments_dir)
        except FragmentError as exc:
            print(f"changelog.d check FAILED\n{exc}", file=sys.stderr)
            return 1
        preamble = (
            f"Prerelease of {base} for testing on the dev server; not for production."
        )
        notes = f"{preamble}\n\n{pending}"
        link, label = f"{base_url}/changelog.d", "changelog.d at this tag"
        body_for_counts = pending
    else:
        notes = _final_notes(version, changelog_path)
        if notes is None:
            print(
                f"error: {changelog_path.name} has no entries under "
                f"## [{version}]. Gather the fragments (make changelog) and add "
                "the heading before tagging.",
                file=sys.stderr,
            )
            return 1
        first = _HEADING_RE.search(notes)
        preamble = notes[: first.start()] if first else notes
        link, label = f"{base_url}/CHANGELOG.md", f"CHANGELOG.md, section {version}"
        body_for_counts = notes

    if len(notes) > max_chars:
        print(
            f"release notes are {len(notes)} characters (limit {max_chars}); "
            "writing the summary",
            file=sys.stderr,
        )
        notes = _summarise(body_for_counts, preamble, link, label)
        if len(notes) > max_chars:
            # A preamble alone over the limit: keep the cap honest.
            notes = notes[: max_chars - 1].rstrip() + "\n"
    out.write_text(notes.rstrip("\n") + "\n", encoding="utf-8")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="changelog.py", description="Manage changelog.d/ fragments."
    )
    subparsers = parser.add_subparsers(dest="command", required=True)
    subparsers.add_parser("check", help="Validate changelog.d/ fragment files.")
    subparsers.add_parser(
        "render",
        help="Print the pending fragments as Markdown; writes nothing.",
    )
    notes_parser = subparsers.add_parser(
        "release-notes",
        help="Write a tag's release body to a file, capped in size.",
    )
    notes_parser.add_argument("--tag", required=True, help="e.g. v4.5.0 or v4.5.0-rc1")
    notes_parser.add_argument("--max-chars", type=int, default=RELEASE_NOTES_MAX_CHARS)
    notes_parser.add_argument("--out", required=True, type=Path)
    notes_parser.add_argument(
        "--base-url",
        default="",
        help="<server>/<repo>/src/tag/<tag>, for the link in a capped body.",
    )
    assemble_parser = subparsers.add_parser(
        "assemble", help="Gather fragments into CHANGELOG.md."
    )
    assemble_parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Print the resulting CHANGELOG.md without writing it.",
    )

    args = parser.parse_args(argv)

    if args.command == "check":
        return check()
    if args.command == "render":
        return render()
    if args.command == "release-notes":
        return release_notes(
            args.tag,
            args.max_chars,
            args.out,
            base_url=args.base_url.rstrip("/"),
            changelog_path=CHANGELOG_PATH,
        )
    return assemble(dry_run=args.dry_run)


if __name__ == "__main__":
    raise SystemExit(main())
