"""Tests for scripts/changelog.py (#851).

CHANGELOG.md's `[Unreleased]` section used to be edited directly by every PR,
which clashed constantly. This script instead gathers small fragment files
from `changelog.d/` into `CHANGELOG.md` — `check` validates them (run by CI),
`assemble` folds them in at release time.

Lives in the backend suite for the same reason `test_version_sync.py` does:
the script is repo-level and imported by path, but this is where the rest of
the repo-tooling tests already live.
"""

import importlib.util
from pathlib import Path

import pytest

_SCRIPT = Path(__file__).resolve().parents[3] / "scripts" / "changelog.py"


def _load_changelog_script():
    spec = importlib.util.spec_from_file_location("changelog_script", _SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def clog():
    return _load_changelog_script()


# A minimal but representative CHANGELOG.md, CRLF throughout like the real
# one: an [Unreleased] section with only Added and Fixed present (out of
# canonical order relative to the missing Changed/Security so insertion order
# is actually exercised), and a released version below it that must come out
# byte-identical no matter what happens above.
_FIXTURE = (
    "# Changelog\r\n"
    "\r\n"
    "Preamble text.\r\n"
    "\r\n"
    "---\r\n"
    "\r\n"
    "## [Unreleased]\r\n"
    "\r\n"
    "**Added**\r\n"
    "\r\n"
    "- **[webapp] existing added bullet.**\r\n"
    "\r\n"
    "**Fixed**\r\n"
    "\r\n"
    "- **[bot] existing fixed bullet** with\r\n"
    "  a continuation line.\r\n"
    "\r\n"
    "## [1.0.0] — 2020-01-01\r\n"
    "\r\n"
    "**Added**\r\n"
    "\r\n"
    "- **[webapp] a released bullet, never touched.**\r\n"
)


def _write_changelog(tmp_path: Path) -> Path:
    path = tmp_path / "CHANGELOG.md"
    path.write_bytes(_FIXTURE.encode("utf-8"))
    return path


def _write_fragment(fragments_dir: Path, name: str, content: str) -> Path:
    path = fragments_dir / name
    path.write_text(content, encoding="utf-8")
    return path


@pytest.fixture
def fragments_dir(tmp_path: Path) -> Path:
    d = tmp_path / "changelog.d"
    d.mkdir()
    return d


# ---------------------------------------------------------------------------
# check
# ---------------------------------------------------------------------------


def test_check_passes_on_a_good_name(clog, fragments_dir, capsys):
    _write_fragment(
        fragments_dir, "851-fragments.added.md", "- **[repo] a fine bullet.**\n"
    )
    assert clog.check(fragments_dir) == 0
    assert "OK" in capsys.readouterr().out


def test_check_fails_on_a_bad_section(clog, fragments_dir, capsys):
    _write_fragment(fragments_dir, "851-fragments.nope.md", "- a bullet.\n")
    assert clog.check(fragments_dir) == 1
    err = capsys.readouterr().err
    assert "unknown section" in err


def test_check_fails_on_a_bad_extension(clog, fragments_dir, capsys):
    _write_fragment(fragments_dir, "851-fragments.added.txt", "- a bullet.\n")
    assert clog.check(fragments_dir) == 1
    err = capsys.readouterr().err
    assert "851-fragments.added.txt" in err


def test_check_fails_on_empty_content(clog, fragments_dir, capsys):
    _write_fragment(fragments_dir, "851-fragments.added.md", "   \n")
    assert clog.check(fragments_dir) == 1
    err = capsys.readouterr().err
    assert "empty content" in err


def test_check_fails_when_content_does_not_start_with_bullet(
    clog, fragments_dir, capsys
):
    _write_fragment(fragments_dir, "851-fragments.added.md", "just text, no bullet\n")
    assert clog.check(fragments_dir) == 1
    err = capsys.readouterr().err
    assert "must start with" in err


def test_check_ignores_readme(clog, fragments_dir, capsys):
    _write_fragment(fragments_dir, "README.md", "not a fragment at all")
    assert clog.check(fragments_dir) == 0
    assert "0 fragment(s)" in capsys.readouterr().out


def test_check_reports_all_bad_fragments_at_once(clog, fragments_dir, capsys):
    _write_fragment(fragments_dir, "one.bad-section.md", "- ok content\n")
    _write_fragment(fragments_dir, "two.added.md", "no bullet here\n")
    assert clog.check(fragments_dir) == 1
    err = capsys.readouterr().err
    assert "one.bad-section.md" in err
    assert "two.added.md" in err


# ---------------------------------------------------------------------------
# assemble
# ---------------------------------------------------------------------------


def test_assemble_appends_after_existing_bullets_in_the_right_section(
    clog, tmp_path, fragments_dir
):
    changelog_path = _write_changelog(tmp_path)
    _write_fragment(
        fragments_dir, "900-new-thing.added.md", "- **[webapp] a brand new bullet.**\n"
    )

    assert (
        clog.assemble(changelog_path=changelog_path, fragments_dir=fragments_dir) == 0
    )

    result = changelog_path.read_bytes().decode("utf-8")
    added_start = result.index("**Added**")
    fixed_start = result.index("**Fixed**")
    added_section = result[added_start:fixed_start]
    assert "existing added bullet" in added_section
    assert "a brand new bullet" in added_section
    # New bullet lands after the existing one.
    assert added_section.index("existing added bullet") < added_section.index(
        "a brand new bullet"
    )


def test_assemble_creates_a_missing_heading_in_canonical_order(
    clog, tmp_path, fragments_dir
):
    changelog_path = _write_changelog(tmp_path)
    _write_fragment(
        fragments_dir, "900-refactor.changed.md", "- **[repo] something changed.**\n"
    )

    clog.assemble(changelog_path=changelog_path, fragments_dir=fragments_dir)

    result = changelog_path.read_bytes().decode("utf-8")
    unreleased = result[result.index("## [Unreleased]") : result.index("## [1.0.0]")]
    assert (
        unreleased.index("**Added**")
        < unreleased.index("**Changed**")
        < unreleased.index("**Fixed**")
    )
    assert "something changed" in unreleased


def test_assemble_keeps_multi_line_bullets_intact(clog, tmp_path, fragments_dir):
    changelog_path = _write_changelog(tmp_path)
    _write_fragment(
        fragments_dir,
        "900-multi.security.md",
        "- **[webapp] a bullet with continuation.**\n"
        "  Second line of the same bullet.\n",
    )

    clog.assemble(changelog_path=changelog_path, fragments_dir=fragments_dir)

    result = changelog_path.read_bytes().decode("utf-8")
    assert "- **[webapp] a bullet with continuation.**\r\n" in result
    assert "  Second line of the same bullet.\r\n" in result


def test_assemble_preserves_crlf(clog, tmp_path, fragments_dir):
    changelog_path = _write_changelog(tmp_path)
    _write_fragment(
        fragments_dir, "900-thing.added.md", "- **[webapp] a crlf-checked bullet.**\n"
    )

    clog.assemble(changelog_path=changelog_path, fragments_dir=fragments_dir)

    raw = changelog_path.read_bytes()
    assert b"\r\n" in raw
    # No lone LF anywhere: every \n is preceded by \r.
    assert raw.replace(b"\r\n", b"").count(b"\n") == 0


def test_assemble_deletes_fragments(clog, tmp_path, fragments_dir):
    changelog_path = _write_changelog(tmp_path)
    fragment = _write_fragment(
        fragments_dir, "900-thing.added.md", "- **[webapp] gone after assembly.**\n"
    )

    clog.assemble(changelog_path=changelog_path, fragments_dir=fragments_dir)

    assert not fragment.exists()


def test_assemble_leaves_released_versions_byte_identical(
    clog, tmp_path, fragments_dir
):
    changelog_path = _write_changelog(tmp_path)
    before = _FIXTURE[_FIXTURE.index("## [1.0.0]") :]
    _write_fragment(
        fragments_dir, "900-thing.security.md", "- **[webapp] a security fix.**\n"
    )

    clog.assemble(changelog_path=changelog_path, fragments_dir=fragments_dir)

    result = changelog_path.read_bytes().decode("utf-8")
    after = result[result.index("## [1.0.0]") :]
    assert after == before


def test_assemble_dry_run_writes_nothing(clog, tmp_path, fragments_dir, capsys):
    changelog_path = _write_changelog(tmp_path)
    fragment = _write_fragment(
        fragments_dir, "900-thing.added.md", "- **[webapp] never actually written.**\n"
    )
    before = changelog_path.read_bytes()

    result = clog.assemble(
        dry_run=True, changelog_path=changelog_path, fragments_dir=fragments_dir
    )

    assert result == 0
    assert changelog_path.read_bytes() == before
    assert fragment.exists()
    printed = capsys.readouterr().out
    assert "never actually written" in printed


def test_assemble_check_fails_before_touching_the_changelog(
    clog, tmp_path, fragments_dir
):
    changelog_path = _write_changelog(tmp_path)
    before = changelog_path.read_bytes()
    _write_fragment(fragments_dir, "bad.not-a-section.md", "- a bullet.\n")

    assert (
        clog.assemble(changelog_path=changelog_path, fragments_dir=fragments_dir) == 1
    )
    assert changelog_path.read_bytes() == before


# ---------------------------------------------------------------------------
# render (#1043)
# ---------------------------------------------------------------------------


def test_render_prints_fragments_grouped_in_canonical_order(
    clog, fragments_dir, capsys
):
    _write_fragment(fragments_dir, "2-fix.fixed.md", "- **[bot] a fix.**\n")
    _write_fragment(fragments_dir, "1-new.added.md", "- **[webapp] a feature.**\n")
    _write_fragment(fragments_dir, "3-b.added.md", "- **[docs] second feature.**\n")

    assert clog.render(fragments_dir=fragments_dir) == 0

    assert capsys.readouterr().out == (
        "**Added**\n\n"
        "- **[webapp] a feature.**\n"
        "- **[docs] second feature.**\n\n"
        "**Fixed**\n\n"
        "- **[bot] a fix.**\n"
    )


def test_render_matches_what_assemble_inserts(clog, tmp_path, fragments_dir, capsys):
    """One formatter: render's text is the block assemble puts under Unreleased."""
    _write_fragment(fragments_dir, "1-a.added.md", "- **[repo] one,** with\n  more.\n")
    _write_fragment(fragments_dir, "2-c.changed.md", "- **[repo] two.**\n")
    _write_fragment(fragments_dir, "3-s.security.md", "- **[repo] three.**\n")
    target = tmp_path / "CHANGELOG.md"
    target.write_text(
        "# Changelog\n\n## [Unreleased]\n\n## [1.0.0]\n", encoding="utf-8"
    )

    assert clog.render(fragments_dir=fragments_dir) == 0
    rendered = capsys.readouterr().out
    assert clog.assemble(changelog_path=target, fragments_dir=fragments_dir) == 0

    assert rendered.strip("\n") in target.read_text(encoding="utf-8")


def test_render_writes_and_deletes_nothing(clog, fragments_dir, tmp_path):
    fragment = _write_fragment(
        fragments_dir, "900-thing.added.md", "- **[webapp] still here.**\n"
    )
    before = fragment.read_bytes()

    assert clog.render(fragments_dir=fragments_dir) == 0

    assert fragment.read_bytes() == before
    assert sorted(p.name for p in tmp_path.iterdir()) == ["changelog.d"]


def test_render_with_no_fragments_says_so(clog, fragments_dir, capsys):
    _write_fragment(fragments_dir, "README.md", "How to write a fragment.\n")

    assert clog.render(fragments_dir=fragments_dir) == 0
    assert capsys.readouterr().out == "No changes recorded.\n"


def test_render_fails_on_an_invalid_fragment_like_check(clog, fragments_dir, capsys):
    _write_fragment(fragments_dir, "bad.not-a-section.md", "- a bullet.\n")

    assert clog.render(fragments_dir=fragments_dir) == 1
    captured = capsys.readouterr()
    assert "changelog.d check FAILED" in captured.err
    assert "unknown section" in captured.err
    assert captured.out == ""


# --- release-notes (#1154) ---------------------------------------------------

_BASE = "https://forge.example/o/r/src/tag/v1.0.0"


def _release_changelog(tmp_path, bullets_per_heading):
    lines = ["# Changelog", "", "## [Unreleased]", "", "## [1.0.0] — 2026-01-01", ""]
    lines += ["Intro line.", "", "**Upgrading**", "", "- Back up first.", ""]
    for name, count in bullets_per_heading.items():
        lines += [f"**{name}**", ""]
        lines += [f"- **[x] entry {i}.** Detail.\n  more detail." for i in range(count)]
        lines.append("")
    lines += ["## [0.9.0] — 2025-01-01", "", "**Added**", "", "- old.", ""]
    path = tmp_path / "CHANGELOG.md"
    path.write_text("\n".join(lines), encoding="utf-8")
    return path


def test_release_notes_under_the_cap_is_the_full_section(clog, tmp_path):
    changelog = _release_changelog(tmp_path, {"Added": 2})
    out = tmp_path / "notes.md"

    assert clog.release_notes("v1.0.0", 10_000, out, changelog_path=changelog) == 0

    text = out.read_text(encoding="utf-8")
    assert text.startswith("Intro line.")
    assert "entry 1." in text
    assert "old." not in text


def test_release_notes_over_the_cap_is_preamble_counts_and_link(clog, tmp_path):
    changelog = _release_changelog(tmp_path, {"Added": 30, "Security": 1, "Fixed": 5})
    out = tmp_path / "notes.md"

    assert (
        clog.release_notes("v1.0.0", 500, out, base_url=_BASE, changelog_path=changelog)
        == 0
    )

    text = out.read_text(encoding="utf-8")
    assert len(text) <= 500
    assert text.startswith("Intro line.")
    assert "- Back up first." in text
    assert "- **Added**: 30 entries" in text
    assert "- **Security**: 1 entry" in text
    assert "- **Fixed**: 5 entries" in text
    assert f"({_BASE}/CHANGELOG.md)" in text
    assert "entry 1." not in text


def test_release_notes_missing_section_is_an_error(clog, tmp_path, capsys):
    """#1674: it used to publish a release that said it had no changelog."""
    changelog = _release_changelog(tmp_path, {"Added": 1})
    out = tmp_path / "notes.md"

    assert clog.release_notes("v9.9.9", 10_000, out, changelog_path=changelog) == 1
    assert "[9.9.9]" in capsys.readouterr().err
    assert not out.exists()


def test_release_notes_empty_section_is_an_error(clog, tmp_path):
    changelog = tmp_path / "CHANGELOG.md"
    changelog.write_text("## [2.0.0] — 2026-01-02\n\n## [1.0.0] — 2026-01-01\n\n- x\n")
    out = tmp_path / "notes.md"

    assert clog.release_notes("v2.0.0", 10_000, out, changelog_path=changelog) == 1
    assert not out.exists()


def test_release_notes_prerelease_renders_fragments_under_a_first_line(
    clog, tmp_path, fragments_dir
):
    _write_fragment(fragments_dir, "1-a.added.md", "- **[x] new thing.**\n")
    out = tmp_path / "notes.md"

    assert (
        clog.release_notes("v1.0.0-rc2", 10_000, out, fragments_dir=fragments_dir) == 0
    )

    text = out.read_text(encoding="utf-8")
    assert text.splitlines()[0] == (
        "Prerelease of 1.0.0 for testing on the dev server; not for production."
    )
    assert "- **[x] new thing.**" in text


def test_release_notes_prerelease_over_the_cap_links_changelog_d(
    clog, tmp_path, fragments_dir
):
    for i in range(20):
        _write_fragment(fragments_dir, f"{i}-a.added.md", f"- **[x] thing {i}.**\n")
    _write_fragment(fragments_dir, "z.fixed.md", "- **[x] a fix.**\n")
    out = tmp_path / "notes.md"
    base = "https://forge.example/o/r/src/tag/v1.0.0-rc2"

    assert (
        clog.release_notes(
            "v1.0.0-rc2", 400, out, base_url=base, fragments_dir=fragments_dir
        )
        == 0
    )

    text = out.read_text(encoding="utf-8")
    assert text.startswith("Prerelease of 1.0.0")
    assert "- **Added**: 20 entries" in text
    assert "- **Fixed**: 1 entry" in text
    assert f"({base}/changelog.d)" in text
    assert "thing 3." not in text


def test_release_notes_cli(clog, tmp_path, monkeypatch):
    changelog = _release_changelog(tmp_path, {"Added": 1})
    monkeypatch.setattr(clog, "CHANGELOG_PATH", changelog)
    out = tmp_path / "notes.md"

    rc = clog.main(["release-notes", "--tag", "v1.0.0", "--out", str(out)])

    assert rc == 0
    assert "entry 0." in out.read_text(encoding="utf-8")
