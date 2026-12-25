"""Every text a summary has been, and any of them put back (IS-379, D51).

``sessions.summary`` stays the one text every reader uses; these tests are about
the history kept beside it:

* every writer of ``sessions.summary`` records exactly one version, in the same
  transaction — process_audio, the regenerate, ``restore-previous-summary``,
  the hand edit (only when the words change), and an import;
* the list is newest first, and only the newest is "showing";
* putting a version back writes the summary and a ``put_back`` row, stamps the
  concurrency token and fires what a hand edit fires — and refuses while a
  regenerate runs or when the page's copy is stale, and does nothing at all
  for a version that already reads as the summary does.

The backfill is ``test_review_tables_migration``'s.
"""

import types
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select

from app.models.session_summary_version import SessionSummaryVersion
from app.services import (
    session_beat_service,
    summary_recompose_service,
    summary_versions,
    text_versions,
)
from tests.conformance.stubs import LlmFake, install_transport
from tests.test_summary_recompose import (
    LLAMACPP,
    PROSE,
    _corrections,
    _run_job,
    _seed,
    _three_events,
)
from tests.import_answer import import_answer

ORIGINAL = "The model's own summary."
EDITED = (
    "Priya's Ossian Vale signed the Amberwake Accord at the river crossing, "
    "and Dana Whitlock's harbourmaster watched him do it from the toll house. "
    "Nobody at the table believed the ink would hold past the first thaw, and "
    "the session ended with the ferry burning."
)


async def _versions(db, session) -> list[SessionSummaryVersion]:
    return await summary_versions.list_for_session(db, session.id)


async def _seed_recorded(db, session, **kw):
    """A pipeline run, with the version process_audio now records beside it."""
    run = await _seed(db, session, _three_events(), **kw)
    summary_versions.record(db, session, source="pipeline", run_id=run.id)
    await db.commit()
    return run


def _url(session, suffix=""):
    return f"/api/sessions/{session.id}/summary-versions{suffix}"


@pytest.fixture
def llm(monkeypatch):
    async def _config(db, campaign_id=None):
        return LLAMACPP

    monkeypatch.setattr("app.services.settings_service.get_llm_config", _config)
    return LLAMACPP


@pytest.fixture
def fanout(monkeypatch):
    """The hand-edit fan-out, recorded instead of sent to a broker."""
    calls = []

    def _fake(session_id, campaign_id, *, first_time):
        calls.append(first_time)
        return set()

    monkeypatch.setattr(
        "app.services.summary_events.on_session_summary_available", _fake
    )
    return calls


@pytest.fixture
def wire(monkeypatch):
    fake = LlmFake(provider="llamacpp", text=PROSE)
    install_transport(monkeypatch, fake.handler)
    return fake


# ── 1. Every writer records exactly one version ──────────────────────────────


@pytest.fixture
def pipeline(monkeypatch, tmp_path):
    """``process_audio`` on the hallucination filter's seam, with the version
    helper spied on: the seam's database is a stand-in, so what reaches the
    helper is what is asserted."""
    from app.tasks import recording_tasks
    from tests.test_hallucination_filter import build_seam

    seam = build_seam(monkeypatch, tmp_path)
    run = types.SimpleNamespace(id=uuid.uuid4())

    async def _persist(db, session, *, record, identities, model):
        return run

    monkeypatch.setattr(recording_tasks, "_persist_summarisation_run", _persist)
    calls = []
    real = summary_versions.record

    def _spy(db, session, **kw):
        calls.append({"text": session.summary, **kw})
        return real(db, session, **kw)

    monkeypatch.setattr(summary_versions, "record", _spy)
    seam["versions"] = calls
    seam["run"] = run
    return seam


def test_process_audio_records_one_pipeline_version(pipeline):
    from app.tasks.recording_tasks import process_audio

    process_audio.run(pipeline["session_id"], "/audio/session", "", "", 300)

    assert pipeline["versions"] == [
        {
            "text": "They rode at first light.",
            "source": "pipeline",
            "run_id": pipeline["run"].id,
        }
    ]


def test_a_reprocess_records_a_new_version_rather_than_replacing_one(pipeline):
    from app.tasks.recording_tasks import process_audio

    pipeline["session"].transcript_updated_at = datetime.now(timezone.utc)
    process_audio.run(
        pipeline["session_id"], "/audio/session", "", "", 300, replace_existing=True
    )

    assert [v["source"] for v in pipeline["versions"]] == ["pipeline"]


def test_a_failed_run_records_none(pipeline, monkeypatch):
    from app.services import audio_service
    from app.tasks.recording_tasks import process_audio

    async def _only_junk(tracks, *a, **k):
        return (
            [{"start": 1.0, "end": 1.4, "text": "Thank you.", "speaker": "Kira"}],
            None,
            None,
        )

    monkeypatch.setattr(audio_service, "transcribe_with_optional_vad", _only_junk)

    with pytest.raises(RuntimeError):
        process_audio.run(pipeline["session_id"], "/audio/session", "", "", 300)

    assert pipeline["versions"] == []


async def test_a_regenerate_records_one_rewrite_version(
    db, confirmed_session, gm_user, llm, fanout, wire
):
    run = await _seed_recorded(db, confirmed_session)

    await _run_job(db, confirmed_session, run, _corrections(run), gm_user=gm_user)

    new = await session_beat_service.latest_run(db, confirmed_session.id)
    newest, pipeline_row = await _versions(db, confirmed_session)
    assert (newest.source, newest.text) == ("rewrite", PROSE)
    assert newest.run_id == new.id
    assert newest.correction_count == 2
    assert newest.created_by == gm_user.id
    assert pipeline_row.source == "pipeline"


async def test_a_failed_regenerate_records_none(
    db, confirmed_session, gm_user, llm, fanout, monkeypatch
):
    fake = LlmFake(provider="llamacpp", status_code=500, error_body="model crashed")
    install_transport(monkeypatch, fake.handler)
    run = await _seed_recorded(db, confirmed_session)

    await _run_job(db, confirmed_session, run, _corrections(run), gm_user=gm_user)

    assert [v.source for v in await _versions(db, confirmed_session)] == ["pipeline"]


async def test_restore_previous_summary_records_a_put_back_naming_its_original(
    gm_client, db, confirmed_session, gm_user, llm, fanout, wire
):
    run = await _seed_recorded(db, confirmed_session)
    (original,) = await _versions(db, confirmed_session)
    await _run_job(db, confirmed_session, run, _corrections(run), gm_user=gm_user)
    new = await session_beat_service.latest_run(db, confirmed_session.id)

    r = await gm_client.post(
        f"/api/sessions/{confirmed_session.id}/summarisation-runs/{new.id}"
        "/restore-previous-summary"
    )

    assert r.status_code == 200, r.text
    versions = await _versions(db, confirmed_session)
    assert [v.source for v in versions] == ["put_back", "rewrite", "pipeline"]
    assert versions[0].text == ORIGINAL == confirmed_session.summary
    assert versions[0].restored_from_id == original.id
    assert versions[0].created_by == gm_user.id


async def test_a_hand_edit_records_a_gm_edit_only_when_the_words_change(
    gm_client, db, confirmed_session, gm_user, fanout
):
    await _seed_recorded(db, confirmed_session)

    edited = await gm_client.patch(
        f"/api/sessions/{confirmed_session.id}", json={"summary": EDITED}
    )
    same = await gm_client.patch(
        f"/api/sessions/{confirmed_session.id}", json={"summary": EDITED}
    )
    title = await gm_client.patch(
        f"/api/sessions/{confirmed_session.id}", json={"title": "The river crossing"}
    )

    assert edited.status_code == same.status_code == title.status_code == 200
    versions = await _versions(db, confirmed_session)
    assert [v.source for v in versions] == ["gm_edit", "pipeline"]
    assert versions[0].text == EDITED
    assert versions[0].created_by == gm_user.id


async def test_an_import_records_an_import_version_for_each_summary(
    gm_client, db, campaign, ready_audio_session, confirmed_session, gm_user
):
    exported = await gm_client.get(f"/api/campaigns/{campaign.id}/export")
    assert exported.status_code == 200

    r = import_answer(
        await gm_client.post(
            "/api/campaigns/import",
            files={"file": ("export.zip", exported.content, "application/zip")},
        )
    )

    assert r.status_code == 201, r.text
    from app.models.session import Session

    imported = (
        await db.scalars(
            select(Session).where(Session.campaign_id == uuid.UUID(r.json()["id"]))
        )
    ).all()
    by_title = {s.title: s for s in imported}
    (version,) = await _versions(db, by_title["Audio Ready Session"])
    assert (version.source, version.text) == ("import", "AI-generated summary.")
    assert version.created_by == gm_user.id
    assert await _versions(db, by_title["Confirmed Session"]) == []


# ── 2. The list ───────────────────────────────────────────────────────────────


async def _three_versions(db, session, gm_user):
    """pipeline → gm_edit → rewrite, each its own statement, as in life."""
    session.summary = ORIGINAL
    summary_versions.record(db, session, source="pipeline")
    await db.commit()
    session.summary = EDITED
    summary_versions.record(db, session, source="gm_edit", created_by_id=gm_user.id)
    await db.commit()
    session.summary = PROSE
    summary_versions.record(
        db, session, source="rewrite", created_by_id=gm_user.id, correction_count=0
    )
    await db.commit()
    # updated_at's onupdate expired it at each flush; read it back once.
    await db.refresh(session)
    return await _versions(db, session)


async def test_the_list_is_newest_first_and_only_the_newest_is_showing(
    gm_client, db, confirmed_session, gm_user
):
    rewrite, edit, first = await _three_versions(db, confirmed_session, gm_user)

    r = await gm_client.get(_url(confirmed_session))

    assert r.status_code == 200
    body = r.json()
    assert [v["id"] for v in body] == [str(rewrite.id), str(edit.id), str(first.id)]
    assert [v["showing"] for v in body] == [True, False, False]
    assert [v["source"] for v in body] == ["rewrite", "gm_edit", "pipeline"]
    assert body[0]["correction_count"] == 0
    assert body[1]["created_by"] == {"id": str(gm_user.id), "name": "Test GM"}
    assert body[2]["created_by"] is None
    # A preview, not the text: cut near 160 characters at a word, and marked.
    assert "text" not in body[1]
    assert body[1]["preview"].endswith("…")
    assert len(body[1]["preview"]) <= text_versions.PREVIEW_CHARS + 1
    assert EDITED.startswith(body[1]["preview"][:-1])
    assert body[0]["preview"] == PROSE


async def test_a_session_never_summarised_has_no_versions(
    gm_client, db, confirmed_session
):
    r = await gm_client.get(_url(confirmed_session))

    assert r.status_code == 200
    assert r.json() == []


async def test_one_version_carries_its_whole_text(
    gm_client, db, confirmed_session, gm_user
):
    rewrite, edit, _ = await _three_versions(db, confirmed_session, gm_user)

    older = await gm_client.get(_url(confirmed_session, f"/{edit.id}"))
    newest = await gm_client.get(_url(confirmed_session, f"/{rewrite.id}"))

    assert older.status_code == 200
    assert older.json()["text"] == EDITED
    assert older.json()["showing"] is False
    assert newest.json()["showing"] is True


async def test_another_sessions_version_is_not_found(
    gm_client, db, confirmed_session, ready_audio_session, gm_user
):
    summary_versions.record(db, ready_audio_session, source="pipeline")
    await db.commit()
    (foreign,) = await _versions(db, ready_audio_session)
    confirmed_session.summary = ORIGINAL
    await db.commit()

    got = await gm_client.get(_url(confirmed_session, f"/{foreign.id}"))
    put = await gm_client.post(
        _url(confirmed_session, f"/{foreign.id}/put-back"),
        json=await _token(db, confirmed_session),
    )

    assert got.status_code == 404
    assert put.status_code == 404
    assert confirmed_session.summary == ORIGINAL


# ── 3. Putting one back ──────────────────────────────────────────────────────


async def _token(db, session) -> dict:
    """What the page last saw. Refreshed first: ``updated_at``'s ``onupdate``
    expires it on every flush, and an async session cannot lazy-load it."""
    await db.refresh(session)
    return {"expected_updated_at": session.updated_at.isoformat()}


async def test_putting_a_version_back_shows_it_again_and_says_so(
    gm_client, db, confirmed_session, gm_user, fanout
):
    rewrite, edit, _ = await _three_versions(db, confirmed_session, gm_user)
    before = confirmed_session.updated_at

    r = await gm_client.post(
        _url(confirmed_session, f"/{edit.id}/put-back"),
        json=await _token(db, confirmed_session),
    )

    assert r.status_code == 200, r.text
    body = r.json()
    assert body["changed"] is True
    assert confirmed_session.summary == EDITED
    assert confirmed_session.updated_at > before
    # The token for the page's next write.
    assert (
        datetime.fromisoformat(body["updated_at"].replace("Z", "+00:00"))
        == confirmed_session.updated_at
    )
    assert body["version"]["source"] == "put_back"
    assert body["version"]["restored_from_id"] == str(edit.id)
    assert body["version"]["showing"] is True
    # Exactly what a hand edit fires.
    assert fanout == [False]

    listed = (await gm_client.get(_url(confirmed_session))).json()
    assert [v["source"] for v in listed] == [
        "put_back",
        "rewrite",
        "gm_edit",
        "pipeline",
    ]
    assert listed[0]["id"] == body["version"]["id"]
    assert listed[0]["created_by"] == {"id": str(gm_user.id), "name": "Test GM"}


async def test_putting_back_the_version_showing_does_nothing(
    gm_client, db, confirmed_session, gm_user, fanout
):
    rewrite, _, _ = await _three_versions(db, confirmed_session, gm_user)
    before = confirmed_session.updated_at

    r = await gm_client.post(
        _url(confirmed_session, f"/{rewrite.id}/put-back"),
        json=await _token(db, confirmed_session),
    )

    assert r.status_code == 200
    assert r.json()["changed"] is False
    assert r.json()["version"] is None
    assert len(await _versions(db, confirmed_session)) == 3
    assert confirmed_session.updated_at == before
    assert fanout == []


async def test_putting_back_an_older_copy_of_the_same_words_does_nothing(
    gm_client, db, confirmed_session, gm_user, fanout
):
    """Nothing a reader sees would change, so nothing is written or fired."""
    confirmed_session.summary = ORIGINAL
    summary_versions.record(db, confirmed_session, source="pipeline")
    await db.commit()
    summary_versions.record(db, confirmed_session, source="gm_edit")
    await db.commit()
    _, older = await _versions(db, confirmed_session)

    r = await gm_client.post(
        _url(confirmed_session, f"/{older.id}/put-back"),
        json=await _token(db, confirmed_session),
    )

    assert r.json()["changed"] is False
    assert fanout == []


async def test_putting_back_waits_for_a_running_regenerate(
    gm_client, db, confirmed_session, gm_user, fanout
):
    _, edit, _ = await _three_versions(db, confirmed_session, gm_user)
    summary_recompose_service.mark_pending(confirmed_session)
    await db.commit()

    r = await gm_client.post(
        _url(confirmed_session, f"/{edit.id}/put-back"),
        json=await _token(db, confirmed_session),
    )

    assert r.status_code == 409
    assert "is regenerating the summary" in r.json()["detail"]
    assert confirmed_session.summary == PROSE
    assert len(await _versions(db, confirmed_session)) == 3
    assert fanout == []


async def test_a_stale_page_cannot_put_a_version_back(
    gm_client, db, confirmed_session, gm_user, fanout
):
    """#403: someone changed the session since this page loaded it."""
    _, edit, _ = await _three_versions(db, confirmed_session, gm_user)
    loaded_at = confirmed_session.updated_at - timedelta(minutes=5)

    r = await gm_client.post(
        _url(confirmed_session, f"/{edit.id}/put-back"),
        json={"expected_updated_at": loaded_at.isoformat()},
    )

    assert r.status_code == 409
    assert "Someone changed this session after you opened it" in r.json()["detail"]
    assert confirmed_session.summary == PROSE
    assert fanout == []


async def test_the_token_is_required(gm_client, db, confirmed_session, gm_user):
    _, edit, _ = await _three_versions(db, confirmed_session, gm_user)

    r = await gm_client.post(_url(confirmed_session, f"/{edit.id}/put-back"), json={})

    assert r.status_code == 422
    assert confirmed_session.summary == PROSE


async def test_a_player_cannot_put_a_version_back(
    player_client, db, campaign, confirmed_session, player_user, gm_user
):
    from app.models.campaign import CampaignMember, MemberRole

    db.add(
        CampaignMember(
            campaign_id=campaign.id, user_id=player_user.id, role=MemberRole.player
        )
    )
    _, edit, _ = await _three_versions(db, confirmed_session, gm_user)

    one = await player_client.get(_url(confirmed_session, f"/{edit.id}"))
    put = await player_client.post(
        _url(confirmed_session, f"/{edit.id}/put-back"),
        json=await _token(db, confirmed_session),
    )

    assert one.status_code == 403
    assert put.status_code == 403
    assert confirmed_session.summary == PROSE


# ── 4. The shape a second kind reuses ────────────────────────────────────────


def test_the_preview_is_cut_at_a_word_and_flattened():
    assert text_versions.preview("  short\n\ntext  ") == "short text"
    long = "word " * 60
    cut = text_versions.preview(long)
    assert cut.endswith("…")
    assert not cut[:-1].endswith(" ")
    assert len(cut) <= text_versions.PREVIEW_CHARS + 1


async def test_a_cleared_summary_is_recorded_as_empty_text(
    gm_client, db, confirmed_session, gm_user, fanout
):
    """A version is never NULL: clearing is a state the summary was in."""
    await _seed_recorded(db, confirmed_session)

    r = await gm_client.patch(
        f"/api/sessions/{confirmed_session.id}", json={"summary": None}
    )

    assert r.status_code == 200
    newest, _ = await _versions(db, confirmed_session)
    assert (newest.source, newest.text) == ("gm_edit", "")
