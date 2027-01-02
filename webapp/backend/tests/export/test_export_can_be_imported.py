"""An export its own server takes back (#1652).

Two ways it did not: two sessions or pages whose Markdown files got one name,
which an import refused as two files of one name, and a long campaign whose
``data.json`` was over what an import reads, mostly because each transcript was
in it twice.
"""

import io
import json
import warnings
import zipfile
from types import SimpleNamespace

import pytest
from sqlalchemy import select

from app.models.campaign import Campaign
from app.models.lore_entry import LoreEntry, LoreType
from app.models.session import SchedulingMode, Session, SessionStatus
from app.models.session_transcript_version import SessionTranscriptVersion
from app.services import archive_zip, transcript_versions, versions_archive
from app.services.archive_zip import Archive, Refused
from tests.export.test_export_bin import _export, _import, _rows, _zip
from tests.import_answer import import_answer

pytestmark = pytest.mark.filterwarnings("error:Duplicate name")


def _session(world, title, **kw):
    return Session(
        campaign_id=world.campaign.id,
        title=title,
        scheduling_mode=SchedulingMode.direct,
        status=SessionStatus.completed,
        created_by=world.id("dana"),
        **kw,
    )


@pytest.mark.parametrize(
    "titles",
    [
        ("Guard", "Guard"),
        ("The King's Road", "The Kings Road"),
        ("Harbour", "harbour"),
        ("Guard", "Guard 2", "Guard"),
    ],
)
async def test_pages_that_share_a_file_name_each_get_a_file(api, world, db, titles):
    db.add_all(
        LoreEntry(
            campaign_id=world.campaign.id,
            title=title,
            entry_type=LoreType.npc,
            body=f"body {n}",
        )
        for n, title in enumerate(titles)
    )
    await db.flush()
    content, archive, _data = await _export(api, world)
    names = [n.casefold() for n in archive.namelist()]
    assert len(names) == len(set(names))
    written = "".join(
        archive.read(n).decode() for n in archive.namelist() if n.startswith("wiki/")
    )
    assert all(f"body {n}" in written for n in range(len(titles)))
    new = await _import(api, content)
    kept = [e.title for e in await _rows(db, LoreEntry, new) if e.title in titles]
    assert sorted(kept) == sorted(titles)


async def test_two_untitled_sessions_export_and_import(api, world, db):
    db.add_all([_session(world, None), _session(world, None)])
    await db.flush()
    content, _archive, data = await _export(api, world)
    new = await _import(api, content)
    assert len(await _rows(db, Session, new)) == len(data["sessions"])


def _with_repeat(name: str) -> bytes:
    buf = io.BytesIO()
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        with zipfile.ZipFile(buf, "w") as zf:
            zf.writestr("data.json", "{}")
            for n in range(3):
                zf.writestr(name, f"text {n}")
    return buf.getvalue()


@pytest.mark.parametrize("name", ["wiki/npc_Guard.md", "sessions/undated_untitled.md"])
def test_an_older_export_with_a_repeated_reading_copy_opens(name):
    """Files made before the fix are out there, and may be all that is left of
    a campaign. The repeated name can be read by nobody: which of the files it
    means is not a question an archive may leave open."""
    archive = Archive.from_bytes(_with_repeat(name))
    assert archive.read_json("data.json", 100) == {}
    assert not archive.has(name)


@pytest.mark.parametrize(
    "name", ["media/files/3_0.md", "README.md", "wiki/../data.md", "wiki/a.png"]
)
def test_any_other_repeated_name_is_still_refused(name):
    with pytest.raises(Refused, match="two files named"):
        Archive.from_bytes(_with_repeat(name))


async def _takes(db, world, title: str, count: int, size: int) -> Session:
    session = _session(world, title)
    db.add(session)
    await db.flush()
    for n in range(count):
        session.transcript = f"{title} take {n} " + "x" * size
        await transcript_versions.record(db, session, source="pipeline")
        await db.flush()
    return session


async def test_the_oldest_versions_make_way_and_the_readme_says_so(
    api, world, db, monkeypatch
):
    monkeypatch.setattr(versions_archive, "_MARKS_ROOM", 1024)
    await _takes(db, world, "The Bridge", 4, 40_000)
    monkeypatch.setattr(archive_zip, "DATA_JSON_MAX_BYTES", 130_000)

    content, archive, data = await _export(api, world)
    assert archive.getinfo("data.json").file_size <= 130_000
    (row,) = [s for s in data["sessions"] if s["title"] == "The Bridge"]
    assert row["transcript"].startswith("The Bridge take 3 ")
    kept = [v.get("text", "")[:17] for v in row["transcript_versions"]]
    assert kept == ["The Bridge take 2", ""]  # the newest; the last is the text showing
    readme = archive.read("README.md").decode()
    assert "The Bridge: 2 older transcript versions" in readme
    assert "can be imported back into Wayside Table" in readme

    new = await _import(api, content)
    moved = await db.scalar(
        select(Session).where(Session.campaign_id == new, Session.title == "The Bridge")
    )
    texts = (
        await db.scalars(
            select(SessionTranscriptVersion.text)
            .where(SessionTranscriptVersion.session_id == moved.id)
            .order_by(SessionTranscriptVersion.created_at)
        )
    ).all()
    assert [t[:17] for t in texts] == ["The Bridge take 2", "The Bridge take 3"]


async def test_an_archive_too_large_whatever_is_left_out_says_it_cannot_be_imported(
    api, world, db, monkeypatch
):
    await _takes(db, world, "The Bridge", 2, 40_000)
    monkeypatch.setattr(archive_zip, "DATA_JSON_MAX_BYTES", 30_000)
    content, archive, data = await _export(api, world)
    readme = archive.read("README.md").decode()
    assert "## This archive can't be imported" in readme
    assert "can be imported back" not in readme
    assert "The Bridge take 1" in json.dumps(data)  # nothing showing is lost
    refused = import_answer(
        await api(
            "dana",
            "POST",
            "/api/campaigns/import",
            files={"file": ("e.zip", content, "application/zip")},
        )
    )
    assert refused.status_code != 201


def test_a_version_marked_current_reads_as_the_text_showing():
    rows = [{"text": "old"}, {"current": True, "source": "gm_edit"}, {"current": 1}, 3]
    assert [v["text"] for v in versions_archive.read(rows, "now")] == ["old", "now"]
    assert [v["text"] for v in versions_archive.read(rows, None)] == ["old"]
    assert versions_archive.read(None, "now") == []


def test_only_the_last_mark_is_read_so_a_small_file_stays_small():
    rows = [{"current": True, "n": n} for n in range(5000)] + [{"text": "later"}]
    read = versions_archive.read(rows, "x" * 1000)
    assert [v.get("n") for v in read] == [4999, None]


def test_a_text_put_back_is_marked_once_and_reads_back_whole():
    def version(text):
        return SimpleNamespace(
            text=text, source="gm_edit", created_at=None, created_by=None
        )

    history = [version("now"), version("other"), version("now")]
    rows = versions_archive.as_dicts(history, "now", {})
    assert [("current" in r, r.get("text")) for r in rows] == [
        (False, "now"),
        (False, "other"),
        (True, None),
    ]
    assert [v["text"] for v in versions_archive.read(rows, "now")] == [
        "now",
        "other",
        "now",
    ]


def test_versions_go_oldest_first_and_transcripts_before_summaries():
    def version(day, text):
        return {"text": text, "created_at": f"2026-01-0{day}T00:00:00+00:00"}

    data = {
        "sessions": [
            {
                "title": "A",
                "transcript_versions": [version(3, "a" * 9000), {"current": True}],
                "summary_versions": [version(1, "s" * 9000)],
            },
            {"title": "B", "transcript_versions": [version(2, "b" * 9000)]},
        ]
    }
    full = versions_archive.json_size(data)
    room = versions_archive._MARKS_ROOM
    left_out = versions_archive.fit(data, full + room - 8000)
    assert [(s["title"], name, n) for s, name, n in left_out] == [
        ("B", "transcript", 1)
    ]
    left_out = versions_archive.fit(data, room)
    assert [(s["title"], name, n) for s, name, n in left_out] == [
        ("A", "transcript", 1),
        ("A", "summary", 1),
    ]
    assert data["sessions"][0]["transcript_versions"] == [{"current": True}]


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("timezone", "Nowhere/Land"),
        ("timezone", 5),
        ("reminder_offsets_minutes", ["x"]),
        ("reminder_offsets_minutes", [1440, -5, 10**12]),
        ("vote_auto_close_hours", "soon"),
        ("vote_auto_close_hours", 10**12),
        ("vote_notification_mode", "z"),
        ("description", 5),
    ],
)
async def test_a_setting_the_form_would_refuse_is_left_at_its_default(
    api, world, db, key, value
):
    """A file is not checked by the settings form, and one bad value used to be
    stored as it was or fail the whole import (#1654)."""

    async def stored(campaign: dict):
        new = await _import(api, _zip({"schema_version": "21", "campaign": campaign}))
        return getattr(await db.get(Campaign, new), key)

    assert await stored({"name": "X", key: value}) == await stored({"name": "Y"})


@pytest.mark.parametrize(
    ("given", "kept"),
    [
        # A file from before #1869: its Voice becomes the instructions.
        (
            {"narrative_style": " A bard "},
            ("standard", "Write in this style: A bard"),
        ),
        (
            {"setup_settings": {"narrative_style": "A bard"}},
            ("standard", "Write in this style: A bard"),
        ),
        ({"narrative_style": {"a": 1}}, ("standard", None)),
        ({"narrative_style": "  "}, ("standard", None)),
        (
            {
                "setup_settings": {
                    "summary_length": "long",
                    "summary_instructions": "Present tense.",
                }
            },
            ("long", "Present tense."),
        ),
        (
            {
                "setup_settings": {
                    "summary_length": "epic",
                    "summary_instructions": "x" * 501,
                }
            },
            ("standard", None),
        ),
    ],
)
async def test_how_summaries_are_written_comes_back(api, world, db, given, kept):
    data = {"schema_version": "21", "campaign": {"name": "X", **given}}
    campaign = await db.get(Campaign, await _import(api, _zip(data)))
    assert (campaign.summary_length, campaign.summary_instructions) == kept


async def test_good_settings_are_kept(api, world, db):
    settings = {
        "timezone": "Europe/Oslo",
        "reminder_offsets_minutes": [120, 30],
        "vote_auto_close_hours": 48,
        "description": "A long road.",
    }
    data = {"schema_version": "21", "campaign": {"name": "X", **settings}}
    campaign = await db.get(Campaign, await _import(api, _zip(data)))
    assert {key: getattr(campaign, key) for key in settings} == settings


@pytest.mark.parametrize("text", ["a\x00b", "a\ud800b"])
async def test_settings_the_database_cannot_hold_refuse_the_file(api, world, text):
    """With a reason. It used to answer a server error that said to try again."""
    data = {"schema_version": "21", "campaign": {"name": "X", "description": text}}
    response = import_answer(
        await api(
            "dana",
            "POST",
            "/api/campaigns/import",
            files={"file": ("export.zip", _zip(data), "application/zip")},
        )
    )
    assert response.status_code == 422, response.text
    assert "The campaign's settings" in response.json()["detail"]
