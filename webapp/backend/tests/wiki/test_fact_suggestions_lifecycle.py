"""A suggestion's quote and speaker are copies of the transcript (#1280), so
they follow its life:

1. the retention sweep that destroys a binned transcript deletes the waiting
   suggestions and blanks the quote and speaker of the decided ones (their
   status, label and values stay);
2. while the transcript is in the bin no read lists, counts or carries them,
   and a restore brings them back;
3. a member's erasure takes the suggestions that quote their lines, by the same
   identity the erasure used (the track owner), and leaves others';
4. a session's or a campaign's deletion takes them by the foreign keys.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from sqlalchemy import delete, select

from app.models.campaign import Campaign
from app.models.fact_suggestion import FactSuggestion
from app.models.lore_entry import LoreEntry, LoreType
from app.models.session import Session
from app.models.transcript_segment import TranscriptSegment
from app.tasks.cleanup_tasks import _enforce_retention_async
from app.tasks.erasure_tasks import run_member_erasure
from tests.test_member_erasure import _DISCORD_ID, _seed as _erasure_seed
from tests.test_transcript_bin import (  # noqa: F401 - clock is a fixture
    GRACE_DAYS,
    _keeps_for_a_month,
    _seed as _binned_seed,
    clock,
)
from tests.wiki.test_fact_suggestions import (  # noqa: F401 - model is a fixture
    _change,
    _one,
    _pending,
    _url,
    model,
)


def _suggestion(campaign_id, page, session, *, status="pending", label="Status", **kw):
    return FactSuggestion(
        campaign_id=campaign_id,
        lore_entry_id=page.id,
        session_id=session.id,
        label=label,
        value=kw.pop("value", "Dead"),
        quote=kw.pop("quote", "He is dead now"),
        speaker=kw.pop("speaker", "Dana Whitlock"),
        at_seconds=4.0,
        status=status,
        **kw,
    )


async def _npc(db, campaign_id, title="Captain Harrow") -> LoreEntry:
    page = LoreEntry(
        campaign_id=campaign_id,
        entry_type=LoreType.npc,
        title=title,
        body="A captain.",
    )
    db.add(page)
    await db.flush()
    return page


# ── 1. The retention sweep ───────────────────────────────────────────────────


async def test_the_sweep_that_destroys_the_transcript_takes_the_quotes(
    db,
    campaign,
    gm_user,
    same_task_session,
    clock,  # noqa: F811
):
    _keeps_for_a_month(campaign)
    session = await _binned_seed(db, campaign, gm_user)
    page = await _npc(db, campaign.id)
    waiting = _suggestion(campaign.id, page, session)
    decided = _suggestion(
        campaign.id,
        page,
        session,
        status="used",
        label="Allegiances",
        value="The Tidewatch",
        used_value="The Tidewatch",
        segment_seqs=[0],
    )
    db.add_all([waiting, decided])
    await db.flush()
    start = clock["now"]

    await _enforce_retention_async()  # into the bin
    await db.refresh(session)
    assert session.transcript_trashed_at is not None
    # In the bin the quote is still there: the transcript is.
    await db.refresh(decided)
    assert decided.quote == "He is dead now"

    # Nothing is destroyed until its warning has gone out (#1589).
    session.transcript_deletion_warned_at = start + timedelta(days=GRACE_DAYS - 3)
    await db.flush()
    clock["now"] = start + timedelta(days=GRACE_DAYS, minutes=1)
    await _enforce_retention_async()  # destroyed
    await db.refresh(session)
    assert session.transcript is None

    left = (await db.execute(select(FactSuggestion))).scalars().all()
    assert [r.id for r in left] == [decided.id]
    await db.refresh(decided)
    assert decided.quote is None and decided.speaker is None
    assert decided.segment_seqs is None
    # What the decision was stays, for the counts and the page's history.
    assert (decided.status, decided.label, decided.value, decided.used_value) == (
        "used",
        "Allegiances",
        "The Tidewatch",
        "The Tidewatch",
    )


# ── 2. The bin ───────────────────────────────────────────────────────────────


async def test_while_the_transcript_is_binned_no_read_has_them(
    db,
    api,
    world,
    model,  # noqa: F811
):
    session, page, s = await _one(db, world, model)
    page.audience_kind = "table"
    await db.flush()
    assert (
        len(
            fact_suggestions_list := (await api("dana", "GET", _url(world))).json()[
                "suggestions"
            ]
        )
        == 1
    )
    assert fact_suggestions_list[0]["id"] == str(s.id)

    session.transcript_trashed_at = datetime.now(timezone.utc)
    await db.flush()
    assert (await api("dana", "GET", _url(world))).json() == {"suggestions": []}
    article = await api(
        "dana", "GET", f"/api/campaigns/{world.campaign.id}/lore/{page.id}"
    )
    assert article.json()["entry"]["fact_suggestions"] == []
    assert "Harrow is dead" not in article.text
    read = await api("dana", "GET", f"/api/sessions/{session.id}")
    assert read.json()["fact_suggestions_waiting"] == 0
    # Nor does the Home count.
    from app.services import attention_service

    items = await attention_service.get_attention_items(db, world.id("dana"))
    (row,) = [i for i in items if i.kind == "wiki_suggestions"]
    assert row.count == 1  # the world's bot proposal, not the suggestion

    # A restore brings them back.
    session.transcript_trashed_at = None
    await db.flush()
    assert len((await api("dana", "GET", _url(world))).json()["suggestions"]) == 1
    article = await api(
        "dana", "GET", f"/api/campaigns/{world.campaign.id}/lore/{page.id}"
    )
    assert len(article.json()["entry"]["fact_suggestions"]) == 1
    read = await api("dana", "GET", f"/api/sessions/{session.id}")
    assert read.json()["fact_suggestions_waiting"] == 1


# ── 3. A member's erasure ────────────────────────────────────────────────────


async def _lines(db, session, rows):
    for seq, (owner, label, text) in enumerate(rows):
        db.add(
            TranscriptSegment(
                session_id=session.id,
                seq=seq,
                track_owner_id=owner,
                speaker_label=label,
                start_seconds=float(seq),
                end_seconds=float(seq) + 1,
                text=text,
            )
        )
    await db.flush()


async def test_erasing_a_member_takes_the_suggestions_quoting_their_lines(db):
    data = await _erasure_seed(db)
    campaign, session = data["campaign"], data["session"]
    await _lines(
        db,
        session,
        [
            (_DISCORD_ID, "Bob", "He is dead now, I saw it."),
            ("alice-track", "Alice", "Watch out for the trap."),
            ("alice-track", "Alice", "Nicely done everyone."),
        ],
    )
    page = await _npc(db, campaign.id)
    other = await _npc(db, campaign.id, "Mother Quill")
    members_waiting = _suggestion(
        campaign.id, page, session, speaker="Bob", segment_seqs=[0]
    )
    members_decided = _suggestion(
        campaign.id,
        page,
        session,
        status="rejected",
        label="Allegiances",
        speaker="Bob",
        segment_seqs=[0],
    )
    # Quoted across a line of theirs and one of Alice's: also theirs.
    across = _suggestion(
        campaign.id, other, session, speaker="Alice", segment_seqs=[1, 0]
    )
    alices = _suggestion(
        campaign.id,
        other,
        session,
        label="Allegiances",
        value="The Tidewatch",
        quote="Watch out for the trap",
        speaker="Alice",
        segment_seqs=[1],
    )
    db.add_all([members_waiting, members_decided, across, alices])
    await db.flush()

    await run_member_erasure(db, campaign.id, data["member"].id)

    rows = {r.id: r for r in (await db.execute(select(FactSuggestion))).scalars()}
    assert members_waiting.id not in rows and across.id not in rows
    decided = rows[members_decided.id]
    await db.refresh(decided)
    assert decided.quote is None and decided.speaker is None
    assert (decided.status, decided.label) == ("rejected", "Allegiances")
    kept = rows[alices.id]
    await db.refresh(kept)
    assert kept.quote == "Watch out for the trap" and kept.speaker == "Alice"
    assert kept.status == "pending"


async def test_a_mixed_erasure_clears_the_owned_line_and_the_label_only_one(db):
    """No linked Discord account: the scrub goes by name, and the lines it
    redacts are an owned one and one with no track owner at all. The
    suggestions are matched on the lines redacted, not on the identity."""
    from tests.test_member_erasure import _CHAR_WORD, _DISPLAY_WORD

    data = await _erasure_seed(db, with_discord=False)
    campaign, session = data["campaign"], data["session"]
    await _lines(
        db,
        session,
        [
            ("track-of-bob", f"Bob {_DISPLAY_WORD}", "He is dead now, I saw it."),
            ("", f"Thoradin {_CHAR_WORD}", "The captain is missing."),
            ("alice-track", "Alice", "Watch out for the trap."),
        ],
    )
    owned_page = await _npc(db, campaign.id)
    label_page = await _npc(db, campaign.id, "Mother Quill")
    alice_page = await _npc(db, campaign.id, "Old Sourpuss")
    owned = _suggestion(campaign.id, owned_page, session, segment_seqs=[0])
    label_only = _suggestion(
        campaign.id, label_page, session, status="used", segment_seqs=[1]
    )
    alices = _suggestion(campaign.id, alice_page, session, segment_seqs=[2])
    db.add_all([owned, label_only, alices])
    await db.flush()

    await run_member_erasure(db, campaign.id, data["member"].id)

    rows = {r.id: r for r in (await db.execute(select(FactSuggestion))).scalars()}
    assert owned.id not in rows  # pending: deleted
    gone = rows[label_only.id]
    await db.refresh(gone)
    assert (gone.quote, gone.speaker) == (None, None) and gone.status == "used"
    kept = rows[alices.id]
    await db.refresh(kept)
    assert kept.quote == "He is dead now" and kept.status == "pending"


# ── 4. Deleting the session or the campaign ──────────────────────────────────


async def test_deleting_a_session_or_a_campaign_takes_the_suggestions(db, world):
    session, other_session = world.played, world.other_session
    page = await _npc(db, world.campaign.id)
    other_page = await _npc(db, world.other_campaign.id, "Elsewhere NPC")
    db.add_all(
        [
            _suggestion(world.campaign.id, page, session),
            _suggestion(world.other_campaign.id, other_page, other_session),
        ]
    )
    await db.flush()

    await db.execute(delete(Session).where(Session.id == session.id))
    assert (await db.execute(select(FactSuggestion))).scalars().all()[0].session_id == (
        other_session.id
    )
    assert len((await db.execute(select(FactSuggestion))).scalars().all()) == 1

    await db.execute(
        delete(LoreEntry).where(LoreEntry.campaign_id == world.other_campaign.id)
    )
    assert (await db.execute(select(FactSuggestion))).scalars().all() == []

    # The campaign's own delete, the third foreign key.
    third = await _npc(db, world.other_campaign.id, "Third NPC")
    db.add(_suggestion(world.other_campaign.id, third, other_session))
    await db.flush()
    await db.execute(
        delete(Session).where(Session.campaign_id == world.other_campaign.id)
    )
    await db.execute(delete(Campaign).where(Campaign.id == world.other_campaign.id))
    assert (await db.execute(select(FactSuggestion))).scalars().all() == []


def test_a_reprocess_forgets_the_suggestions_before_it_renumbers_the_lines():
    """A reprocess deletes the session's transcript rows and numbers the new
    ones afresh, so a suggestion's ``segment_seqs`` would name the wrong lines
    and a later erasure could miss its quote. ``forget_transcript`` must run
    on that path, before the delete. Read from the source, because driving a
    whole reprocess is the audio pipeline's own test."""
    from pathlib import Path

    source = (
        Path(__file__).resolve().parents[2] / "app" / "tasks" / "recording_tasks.py"
    ).read_text(encoding="utf-8")
    renumber = source.index("_delete(TranscriptSegment).where(")
    forget = source.rfind("_facts.forget_transcript(db, [session.id])", 0, renumber)
    assert forget != -1, "the reprocess path must forget the fact suggestions"
    assert renumber - forget < 400, "and right before it deletes the lines"
