"""The retention preview: what a window a GM has typed would take (#778, IS-313).

The preview is the sentence in front of deleting people's recorded voices, so
the test that matters most here is the one that runs it and then runs the
sweep, on the same rows at the same instant, and checks they took the same
sessions. A preview that could disagree with the sweep would be worse than
none: it is believed.

**The clock is pinned.** ``app.retention.retention_now`` is the one clock both
the preview and ``enforce_retention`` read, and every test here fixes it to
``REF`` — a date in 2020 — and dates its sessions relative to that. Nothing
depends on when the suite runs.

The sweep is driven against this test's own transaction (``same_task_session``)
rather than by committing, so the rows it acts on are exactly the ones the
preview was shown and nothing is left behind.
"""

from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from httpx import AsyncClient

from app import retention
from app.config import settings
from app.models.campaign import Campaign
from app.models.session import (
    AudioProcessingStatus,
    SchedulingMode,
    Session,
    SessionStatus,
)
from app.models.user import User
from app.services import settings_service
from app.tasks.reminder_tasks import _enforce_retention_async

REF = datetime(2020, 6, 15, 12, 0, tzinfo=timezone.utc)

#: Sessions first processed when "old" was, whose transcript was touched since
#: — by a member erase, a reprocess, or a reprocess that failed (#791). Their
#: retention clock is the first processing, so they go exactly when "old" does.
OLD_CLOCK = {"erased", "reprocessed", "failed_reprocess"}


@pytest.fixture
def pinned(monkeypatch):
    """Fix the clock the preview and the sweep both read."""
    monkeypatch.setattr(retention, "retention_now", lambda: REF)


def _path(name: str) -> str:
    # Never created: neither the preview nor pass 2 of the sweep reads the
    # disk. The sweep selects on the column, and so does the preview.
    return str(Path(settings.audio_temp_dir) / f"preview-{name}")


async def _seed_sessions(db, campaign: Campaign, gm: User) -> dict[str, Session]:
    """One session per case the sweep's selection distinguishes."""

    def make(key, **kw):
        return Session(
            campaign_id=campaign.id,
            title=kw.pop("title", key),
            scheduling_mode=SchedulingMode.direct,
            status=SessionStatus.completed,
            created_by=gm.id,
            **kw,
        )

    rows = {
        # Old audio and an old transcript: every shortening reaches it.
        "old": make(
            "old",
            title="The drowned road",
            confirmed_time=REF - timedelta(days=101),
            audio_file_path=_path("old"),
            audio_processing_status=AudioProcessingStatus.ready,
            transcript="[00:00:01] Dana: Welcome back.",
            audio_processed_at=REF - timedelta(days=100),
            transcript_updated_at=REF - timedelta(days=100),
        ),
        # Ten days old: a 30-day window spares it, a 7-day one does not.
        "recent": make(
            "recent",
            title="Kettlebridge",
            confirmed_time=REF - timedelta(days=11),
            audio_file_path=_path("recent"),
            audio_processing_status=AudioProcessingStatus.ready,
            transcript="[00:00:01] Dana: Where were we?",
            audio_processed_at=REF - timedelta(days=10),
            transcript_updated_at=REF - timedelta(days=10),
        ),
        # Audio already in the trash belongs to the grace pass, never to a
        # window (#427) — but its transcript is still the window's.
        "binned": make(
            "binned",
            confirmed_time=REF - timedelta(days=102),
            audio_file_path=_path("binned"),
            audio_processing_status=AudioProcessingStatus.trashed,
            audio_trashed_at=REF - timedelta(days=1),
            transcript="[00:00:01] Dana: A quiet one.",
            audio_processed_at=REF - timedelta(days=100),
            transcript_updated_at=REF - timedelta(days=100),
        ),
        # Processed as long ago as "old", and a member erased from it
        # yesterday (#791). The erase rewrote transcript_updated_at; the
        # retention clock is the first processing, so it goes when "old" goes.
        "erased": make(
            "erased",
            confirmed_time=REF - timedelta(days=103),
            audio_file_path=_path("erased"),
            audio_processing_status=AudioProcessingStatus.ready,
            transcript="[00:00:01] Dana: [removed]",
            audio_processed_at=REF - timedelta(days=100),
            transcript_updated_at=REF - timedelta(days=1),
        ),
        # The same, reprocessed two days ago: a new transcript, the old clock.
        "reprocessed": make(
            "reprocessed",
            confirmed_time=REF - timedelta(days=104),
            audio_file_path=_path("reprocessed"),
            audio_processing_status=AudioProcessingStatus.ready,
            transcript="[00:00:01] Dana: Welcome back, again.",
            audio_processed_at=REF - timedelta(days=100),
            transcript_updated_at=REF - timedelta(days=2),
        ),
        # Being reprocessed right now, with every date past every window: never
        # caught, on either side, whatever the policy (#791).
        "reprocessing": make(
            "reprocessing",
            confirmed_time=REF - timedelta(days=401),
            audio_file_path=_path("reprocessing"),
            audio_processing_status=AudioProcessingStatus.processing,
            transcript="[00:00:01] Dana: Being read again.",
            audio_processed_at=REF - timedelta(days=400),
            transcript_updated_at=REF - timedelta(days=400),
            updated_at=REF - timedelta(days=400),
        ),
        # A reprocess of an old session that failed yesterday: the earlier
        # run's transcript is still there, and the clock is still that run's —
        # not the failure's updated_at, which it never was.
        "failed_reprocess": make(
            "failed_reprocess",
            confirmed_time=REF - timedelta(days=105),
            audio_file_path=_path("failed_reprocess"),
            audio_processing_status=AudioProcessingStatus.failed,
            transcript="[00:00:01] Dana: The first run's words.",
            audio_processed_at=REF - timedelta(days=100),
            transcript_updated_at=REF - timedelta(days=100),
            updated_at=REF - timedelta(days=1),
        ),
        # A failed run was never processed successfully: its window counts from
        # the last update, as it always did.
        "failed": make(
            "failed",
            confirmed_time=REF - timedelta(days=51),
            audio_file_path=_path("failed"),
            audio_processing_status=AudioProcessingStatus.failed,
            updated_at=REF - timedelta(days=50),
        ),
        # A failed run from two days ago, kept so it can be reprocessed: no
        # mode catches it inside its window — not even binning on success,
        # which never takes an untranscribed run at once (#778).
        "failed_recent": make(
            "failed_recent",
            confirmed_time=REF - timedelta(days=3),
            audio_file_path=_path("failed_recent"),
            audio_processing_status=AudioProcessingStatus.failed,
            updated_at=REF - timedelta(days=2),
        ),
        # A failed run an administrator restored from the bin: `ready`, but
        # never transcribed. "Ready" alone must not read as "transcribed".
        "restored": make(
            "restored",
            confirmed_time=REF - timedelta(days=3),
            audio_file_path=_path("restored"),
            audio_processing_status=AudioProcessingStatus.ready,
        ),
        # Still uploading: no anchor, so no window catches it however old.
        "uploading": make(
            "uploading",
            confirmed_time=REF - timedelta(days=400),
            audio_file_path=_path("uploading"),
            audio_processing_status=AudioProcessingStatus.processing,
        ),
        # Words only, long ago — imported from an export written before #791,
        # so never stamped: its clock falls back to transcript_updated_at.
        "words": make(
            "words",
            title="The assayer’s ledger",
            confirmed_time=REF - timedelta(days=401),
            transcript="[00:00:01] Dana: Long ago.",
            transcript_updated_at=REF - timedelta(days=400),
        ),
        # A transcript already in the bin (#680) belongs to the bin's grace,
        # never to a window: no preview lists it and no sweep re-stamps it.
        # As old as "old", binned yesterday.
        "transcript_binned": make(
            "transcript_binned",
            confirmed_time=REF - timedelta(days=106),
            transcript="[00:00:01] Dana: Already in the bin.",
            audio_processed_at=REF - timedelta(days=100),
            transcript_updated_at=REF - timedelta(days=100),
            transcript_trashed_at=REF - timedelta(days=1),
        ),
        # Nothing left to take: the transcript is already gone.
        "cleared": make(
            "cleared",
            confirmed_time=REF - timedelta(days=401),
            transcript=None,
            audio_processed_at=REF - timedelta(days=400),
            transcript_updated_at=REF - timedelta(days=400),
        ),
        # No confirmed time: the date falls back to when it was made.
        "untimed": make(
            "untimed",
            title=None,
            created_at=REF - timedelta(days=200),
            transcript="[00:00:01] Dana: Untimed.",
            audio_processed_at=REF - timedelta(days=200),
            transcript_updated_at=REF - timedelta(days=200),
        ),
    }
    db.add_all(rows.values())
    await db.flush()
    return rows


def _params(audio_mode, audio_days, transcript_mode, transcript_months) -> dict:
    params = {}
    if audio_mode is not None:
        params["audio_mode"] = audio_mode
    if audio_days is not None:
        params["audio_days"] = audio_days
    if transcript_mode is not None:
        params["transcript_mode"] = transcript_mode
    if transcript_months is not None:
        params["transcript_months"] = transcript_months
    return params


def _ids(side, rows) -> set:
    names = {str(s.id): k for k, s in rows.items()}
    return {names[item["id"]] for item in side}


# ── 1. What it answers ────────────────────────────────────────────────────────


async def test_it_names_the_sessions_each_side_would_take(
    db, gm_client: AsyncClient, campaign: Campaign, gm_user: User, pinned
):
    rows = await _seed_sessions(db, campaign, gm_user)

    resp = await gm_client.get(
        f"/api/campaigns/{campaign.id}/retention-preview",
        params=_params("retain_days", 30, "retain_months", 3),
    )

    assert resp.status_code == 200
    body = resp.json()
    assert set(body) == {"audio", "transcripts", "bin_days"}
    # How long the bin keeps either before it is deleted for good (#680):
    # the instance's one grace, floored at seven days.
    assert body["bin_days"] == 7
    assert _ids(body["audio"], rows) == {"old", "failed"} | OLD_CLOCK
    assert (
        _ids(body["transcripts"], rows)
        == {
            "old",
            "binned",
            "words",
            "untimed",
        }
        | OLD_CLOCK
    )
    first = body["audio"][0]
    assert set(first) == {"id", "title", "date"}


async def test_it_lists_newest_first_and_dates_an_untimed_session_by_its_making(
    db, gm_client: AsyncClient, campaign: Campaign, gm_user: User, pinned
):
    rows = await _seed_sessions(db, campaign, gm_user)

    body = (
        await gm_client.get(
            f"/api/campaigns/{campaign.id}/retention-preview",
            params=_params(None, None, "retain_months", 3),
        )
    ).json()

    order = [item["id"] for item in body["transcripts"]]
    assert order == [
        str(rows[k].id)
        for k in (
            "old",
            "binned",
            "erased",
            "reprocessed",
            "failed_reprocess",
            "untimed",
            "words",
        )
    ]
    untimed = next(i for i in body["transcripts"] if i["id"] == str(rows["untimed"].id))
    assert untimed["title"] is None
    assert untimed["date"].startswith("2019-11-28")


async def test_a_seven_day_window_reaches_the_recent_session_too(
    db, gm_client: AsyncClient, campaign: Campaign, gm_user: User, pinned
):
    rows = await _seed_sessions(db, campaign, gm_user)

    body = (
        await gm_client.get(
            f"/api/campaigns/{campaign.id}/retention-preview",
            params=_params("retain_days", 7, None, None),
        )
    ).json()

    assert _ids(body["audio"], rows) == {"old", "recent", "failed"} | OLD_CLOCK


async def test_keeping_it_for_good_takes_nothing(
    db, gm_client: AsyncClient, campaign: Campaign, gm_user: User, pinned
):
    await _seed_sessions(db, campaign, gm_user)

    body = (
        await gm_client.get(
            f"/api/campaigns/{campaign.id}/retention-preview",
            params=_params("retain_indefinitely", None, "retain_indefinitely", None),
        )
    ).json()

    assert body == {"audio": [], "transcripts": [], "bin_days": 7}


async def test_binning_on_approval_takes_every_approved_recording_at_once(
    db, gm_client: AsyncClient, campaign: Campaign, gm_user: User, pinned
):
    """``trash_after_approval`` bins every already-approved recording (#834).

    Not "every transcribed recording" any more (#778's original wording) — the
    owner's later decision, 2026-09-26, moved the trigger from transcription to
    the GM's approval. So the ten-day-old ``recent`` session, marked approved
    here, goes at once; the hundred-day-old ``old`` session, transcribed just
    as long ago but never approved, does **not** — "until then the audio
    stays" is the point of the mode. A failed run is a different thing again —
    it is kept so it can be reprocessed, approved or not — and keeps its usual
    debug window: the 50-day-old one and the reprocess of a session first
    processed 100 days ago are past it; the 2-day-old one is not. Nor is a
    restored failed run, which is ``ready`` but was never transcribed.
    """
    await settings_service.set_audio_retention_policy(db, "trash_after_approval", 30)
    rows = await _seed_sessions(db, campaign, gm_user)
    rows["recent"].content_approved_at = REF - timedelta(days=1)
    await db.flush()

    body = (
        await gm_client.get(
            f"/api/campaigns/{campaign.id}/retention-preview",
            params=_params("trash_after_approval", None, None, None),
        )
    ).json()

    assert _ids(body["audio"], rows) == {"recent", "failed", "failed_reprocess"}


async def test_left_out_is_the_instances(
    db, gm_client: AsyncClient, campaign: Campaign, gm_user: User, pinned
):
    """A missing field is "the instance's", as a null is on the campaign row."""
    await settings_service.set_transcript_retention_policy(db, "retain_months", 6)
    rows = await _seed_sessions(db, campaign, gm_user)

    body = (
        await gm_client.get(
            f"/api/campaigns/{campaign.id}/retention-preview",
            params=_params("retain_indefinitely", None, None, None),
        )
    ).json()

    # Six months back from 15 June 2020 is 15 December 2019.
    assert _ids(body["transcripts"], rows) == {"words", "untimed"}


async def test_it_only_ever_sees_its_own_campaign(
    db,
    gm_client: AsyncClient,
    campaign: Campaign,
    gm_user: User,
    pinned,
):
    other = Campaign(name="Somebody else's", owner_id=gm_user.id)
    db.add(other)
    await db.flush()
    await _seed_sessions(db, other, gm_user)

    body = (
        await gm_client.get(
            f"/api/campaigns/{campaign.id}/retention-preview",
            params=_params("retain_days", 1, "retain_months", 1),
        )
    ).json()

    assert body == {"audio": [], "transcripts": [], "bin_days": 7}


async def test_it_writes_nothing(
    db, gm_client: AsyncClient, campaign: Campaign, gm_user: User, pinned
):
    rows = await _seed_sessions(db, campaign, gm_user)

    await gm_client.get(
        f"/api/campaigns/{campaign.id}/retention-preview",
        params=_params("retain_days", 1, "retain_months", 1),
    )

    for session in rows.values():
        await db.refresh(session)
    assert rows["old"].audio_processing_status == AudioProcessingStatus.ready
    assert rows["old"].transcript is not None
    assert rows["old"].transcript_trashed_at is None
    await db.refresh(campaign)
    assert campaign.audio_retention_mode is None


# ── 2. The cap: the same refusal as the PATCH ─────────────────────────────────


async def test_an_over_cap_pair_gets_the_patchs_own_refusal(
    db, gm_client: AsyncClient, campaign: Campaign
):
    await settings_service.set_audio_retention_policy(
        db, "trash_after_approval", 7, "retain_days", 30
    )
    over = {"audio_retention_mode": "retain_days", "audio_retention_days": 90}

    preview = await gm_client.get(
        f"/api/campaigns/{campaign.id}/retention-preview",
        params=_params("retain_days", 90, None, None),
    )
    # The page PATCHes all four fields, so that is what is compared against.
    patch = await gm_client.patch(
        f"/api/campaigns/{campaign.id}",
        json={
            **over,
            "transcript_retention_mode": None,
            "transcript_retention_months": None,
        },
    )

    assert preview.status_code == 400
    assert patch.status_code == 400
    assert preview.json() == patch.json()
    assert "30 days" in preview.json()["detail"]


async def test_a_stored_over_cap_pair_left_as_it_is_is_refused_by_neither(
    db, gm_client: AsyncClient, campaign: Campaign
):
    """An override written before the cap is kept, and is not a new setting.

    The PATCH does not refuse it when a save carries it unchanged, so neither
    does the preview — parity in both directions, not only for a refusal.
    """
    campaign.audio_retention_mode = "retain_indefinitely"
    await db.flush()
    await settings_service.set_audio_retention_policy(
        db, "trash_after_approval", 7, "retain_days", 30
    )

    preview = await gm_client.get(
        f"/api/campaigns/{campaign.id}/retention-preview",
        params=_params("retain_indefinitely", None, None, None),
    )
    patch = await gm_client.patch(
        f"/api/campaigns/{campaign.id}",
        json={
            "audio_retention_mode": "retain_indefinitely",
            "audio_retention_days": None,
            "transcript_retention_mode": None,
            "transcript_retention_months": None,
        },
    )

    assert preview.status_code == 200
    assert patch.status_code == 200


async def test_an_over_cap_transcript_pair_is_refused_the_same_way(
    db, gm_client: AsyncClient, campaign: Campaign
):
    await settings_service.set_transcript_retention_policy(
        db, "retain_months", 3, "retain_months", 6
    )

    preview = await gm_client.get(
        f"/api/campaigns/{campaign.id}/retention-preview",
        params=_params(None, None, "retain_indefinitely", None),
    )

    assert preview.status_code == 400
    assert set(preview.json()) == {"detail"}
    assert "6 months" in preview.json()["detail"]


async def test_the_cap_narrows_a_pair_it_allows_exactly_as_the_sweep_does(
    db, gm_client: AsyncClient, campaign: Campaign, gm_user: User, pinned
):
    """Binning on approval with a 90-day debug grace, under a 30-day cap.

    Allowed — the mode is shorter than any window — but the sweep reads the
    grace as 30 days (``clamp_audio_retention``'s second branch). So does the
    preview. The campaign's number only governs a failed run — an approved
    recording goes at once whatever it says — so the 50-day-old failed run is
    the one the clamp decides: 50 is past the narrowed 30-day grace but not the
    un-narrowed 90-day one. The recordings nobody approved go on the
    instance's own 30 days (D414).
    """
    await settings_service.set_audio_retention_policy(
        db, "trash_after_approval", 7, "retain_days", 30
    )
    rows = await _seed_sessions(db, campaign, gm_user)
    rows["recent"].content_approved_at = REF - timedelta(days=1)
    await db.flush()

    resp = await gm_client.get(
        f"/api/campaigns/{campaign.id}/retention-preview",
        params=_params("trash_after_approval", 90, None, None),
    )

    assert resp.status_code == 200
    assert (
        _ids(resp.json()["audio"], rows)
        == {
            "recent",
            "failed",
            "old",
        }
        | OLD_CLOCK
    )


async def test_with_no_cap_nothing_is_refused(
    db, gm_client: AsyncClient, campaign: Campaign, pinned
):
    """An absent cap is no cap: a pair that keeps everything for good is fine."""
    resp = await gm_client.get(
        f"/api/campaigns/{campaign.id}/retention-preview",
        params=_params("retain_indefinitely", 3650, "retain_indefinitely", 900),
    )

    assert resp.status_code == 200


# ── 3. Who may ask ────────────────────────────────────────────────────────────


async def test_a_player_may_not_ask(
    player_client: AsyncClient, campaign_with_player: Campaign
):
    resp = await player_client.get(
        f"/api/campaigns/{campaign_with_player.id}/retention-preview",
        params=_params("retain_days", 30, None, None),
    )
    assert resp.status_code == 403


async def test_a_mode_it_does_not_know_is_refused(
    gm_client: AsyncClient, campaign: Campaign
):
    resp = await gm_client.get(
        f"/api/campaigns/{campaign.id}/retention-preview",
        params={"audio_mode": "beam_into_the_sun"},
    )
    assert resp.status_code == 422


# ── 4. The preview and the sweep agree ────────────────────────────────────────
#
# Preview a pair, save it, run the nightly sweep at the same instant, and
# compare what the sweep actually took with what the GM was told. Several
# pairs, including one the cap narrows, because the thing being proved is that
# there is one decision — not that one pair happens to line up.
#
# Since #791 the seeds include a session a member was erased from, one that was
# reprocessed, one whose reprocess failed and one being reprocessed now, so the
# two also agree that neither an erase nor a reprocess restarts the clock and
# that nothing mid-processing is ever taken.

_PAIRS = [
    ("retain_days", 30, "retain_months", 3),
    ("retain_days", 7, "retain_months", 12),
    ("trash_after_approval", None, "retain_indefinitely", None),
    # Under the cap this reads as 45 days, not 90 — the clamp has to reach
    # the preview as well as the sweep for the two to agree.
    ("trash_after_approval", 90, None, None),
    ("retain_indefinitely", None, "retain_months", 1),
    (None, None, None, None),
]


@pytest.mark.parametrize("pair", _PAIRS)
@pytest.mark.parametrize("capped", [False, True])
async def test_the_preview_and_the_sweep_take_the_same_sessions(
    db,
    gm_client: AsyncClient,
    campaign: Campaign,
    gm_user: User,
    pinned,
    same_task_session,
    pair,
    capped,
):
    await settings_service.set_audio_retention_policy(
        db,
        "trash_after_approval",
        20,
        *(("retain_days", 45) if capped else ()),
    )
    await settings_service.set_transcript_retention_policy(
        db,
        "retain_months",
        6,
        *(("retain_months", 6) if capped else ()),
    )
    rows = await _seed_sessions(db, campaign, gm_user)
    # Approved (#834): trash_after_approval only catches an already-approved
    # recording, and this test's real subject is the retention *clock*
    # (#791) — whether an erase or a reprocess moves it — not the approval
    # gate, which two dedicated tests above cover on their own. Approving
    # every session on "old"'s clock keeps them moving together here, exactly
    # as they did before #834.
    for key in ("old", "recent", "erased", "reprocessed"):
        rows[key].content_approved_at = REF - timedelta(days=1)
    await db.flush()
    audio_mode, audio_days, transcript_mode, transcript_months = pair

    preview = await gm_client.get(
        f"/api/campaigns/{campaign.id}/retention-preview",
        params=_params(audio_mode, audio_days, transcript_mode, transcript_months),
    )
    saved = await gm_client.patch(
        f"/api/campaigns/{campaign.id}",
        json={
            "audio_retention_mode": audio_mode,
            "audio_retention_days": audio_days,
            "transcript_retention_mode": transcript_mode,
            "transcript_retention_months": transcript_months,
        },
    )
    if preview.status_code == 400:
        # Refused before saving, and refused on saving, in the same words —
        # and so nothing was saved for the sweep to act on.
        assert saved.json() == preview.json()
        return
    assert saved.status_code == 200, saved.text
    told = preview.json()

    before = {
        key: (s.audio_processing_status, s.transcript, s.transcript_trashed_at)
        for key, s in rows.items()
    }
    await _enforce_retention_async()

    # ``cleared`` is the transcripts the sweep took — into the bin, since
    # #680: stamped at the sweep's instant, with every word still there.
    binned, cleared = set(), set()
    for key, session in rows.items():
        await db.refresh(session)
        was_status, was_transcript, was_in_bin = before[key]
        # Nothing is destroyed by a window any more, on either side.
        assert session.transcript == was_transcript, key
        if (
            was_status != AudioProcessingStatus.trashed
            and session.audio_processing_status == AudioProcessingStatus.trashed
        ):
            assert session.audio_trashed_at == REF
            binned.add(key)
        if was_in_bin is None and session.transcript_trashed_at is not None:
            assert session.transcript_trashed_at == REF
            cleared.add(key)

    assert _ids(told["audio"], rows) == binned
    assert _ids(told["transcripts"], rows) == cleared
    if pair == _PAIRS[0]:
        # Not agreement by both taking nothing: this pair reaches both sides,
        # and the erased and reprocessed sessions on both.
        assert binned and cleared
        assert OLD_CLOCK <= binned and OLD_CLOCK <= cleared
    # The retention clock is the first processing (#791). An erase, a
    # reprocess, or a reprocess that failed does not move it: each goes on both
    # sides exactly when "old", processed the same day, goes — never later.
    for key in OLD_CLOCK:
        assert (key in binned) == ("old" in binned), key
        assert (key in cleared) == ("old" in cleared), key
    # A session mid-processing is never caught, whatever its dates say — and
    # every one of its dates is past every window here.
    assert "reprocessing" not in binned
    assert "reprocessing" not in cleared
    # A transcript that was already in the bin is never told and never
    # re-stamped (#680): it keeps yesterday's stamp while the saved window
    # still reaches it, and is let out of the bin when it no longer does.
    was_binned = rows["transcript_binned"]
    assert "transcript_binned" not in cleared
    if "old" in cleared:
        assert was_binned.transcript_trashed_at == REF - timedelta(days=1)
    else:
        assert was_binned.transcript_trashed_at is None
    if audio_mode == "trash_after_approval" or audio_mode is None:
        # Binning on approval, chosen here or inherited from the instance's
        # default (#834): the ten-day-old, now-approved "recent" session goes
        # at once, well inside the 20-day default; a two-day-old failed run, a
        # restored-but-never-transcribed one and audio already in the bin do
        # not — on the preview and in the sweep alike.
        assert "recent" in binned
        assert not binned & {"failed_recent", "restored", "binned", "uploading"}
