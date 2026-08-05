"""Recent-session context budgeting for Workbench prompts (#271).

Reported from live use: the session prep sheet "appears to only be pulling from
the first paragraph of last session's summary". It was — a single 800-char cap
applied to every recent session, against real summaries of 1700-2900 chars.

Two things are under test here, and the second is the one the report was really
about: the previous session needs a budget that fits a real summary, AND when it
does not fit, the *ending* has to survive. The end of a summary is where the
party left off, which is the single most useful line for planning what happens
next; head-truncation threw exactly that away.
"""

from sqlalchemy.ext.asyncio import AsyncSession

from app.models.campaign import Campaign
from app.models.session import SchedulingMode, Session, SessionStatus
from app.models.user import User
from app.services.generation_service import (
    _RECENT_SUMMARY_CHARS_LATEST,
    _RECENT_SUMMARY_CHARS_OLDER,
    _truncate_keeping_ends,
    recent_sessions_context,
)

# Representative of the live instance: 1725-2874 chars in practice.
_REALISTIC_SUMMARY_LEN = 2600


def _summary(opening: str, closing: str, length: int = _REALISTIC_SUMMARY_LEN) -> str:
    """A summary with a recognisable opening and closing and filler between."""
    filler = " The party travelled onward through the fog." * 200
    body = filler[: max(0, length - len(opening) - len(closing))]
    return f"{opening}{body}{closing}"


# ── _truncate_keeping_ends ────────────────────────────────────────────────────


def test_keeps_short_text_verbatim():
    assert _truncate_keeping_ends("short enough", 100) == "short enough"


def test_keeps_both_ends_when_over_budget():
    text = _summary("OPENING-MARKER.", "CLOSING-MARKER.", length=5000)
    out = _truncate_keeping_ends(text, 1000)

    assert "OPENING-MARKER." in out, "the opening establishes who and where"
    assert "CLOSING-MARKER." in out, "the ending is where the party left off"
    assert "[…]" in out, "the elision must be visible to the model, not silent"
    assert len(out) <= 1000


def test_favours_the_ending_over_the_opening():
    """More budget goes to the tail — that is the half that informs prep."""
    text = "A" * 3000 + "B" * 3000
    out = _truncate_keeping_ends(text, 900)
    assert out.count("B") > out.count("A")


def test_handles_a_budget_too_small_for_the_marker():
    out = _truncate_keeping_ends("x" * 500, 4)
    assert len(out) <= 5  # 4 chars + the ellipsis
    assert out


def test_empty_input_is_empty():
    assert _truncate_keeping_ends(None, 100) == ""
    assert _truncate_keeping_ends("", 100) == ""


# ── recent_sessions_context ───────────────────────────────────────────────────


async def _make_session(
    db: AsyncSession,
    campaign: Campaign,
    gm_user: User,
    title: str,
    summary: str,
    day: int,
) -> Session:
    from datetime import datetime, timedelta, timezone

    s = Session(
        campaign_id=campaign.id,
        title=title,
        scheduling_mode=SchedulingMode.direct,
        status=SessionStatus.completed,
        created_by=gm_user.id,
        confirmed_time=datetime.now(timezone.utc) - timedelta(days=day),
        summary=summary,
    )
    db.add(s)
    await db.flush()
    return s


async def test_latest_session_summary_survives_in_full(
    db: AsyncSession, campaign: Campaign, gm_user: User
):
    """The regression: a realistic-length summary must not be cut to a paragraph."""
    summary = _summary("They entered the crypt.", "Then the door sealed behind them.")
    assert len(summary) > 800, "fixture must exceed the old cap to be meaningful"
    await _make_session(db, campaign, gm_user, "Last Session", summary, day=1)

    out = await recent_sessions_context(db, campaign.id, n=2)

    assert "They entered the crypt." in out
    assert "Then the door sealed behind them." in out
    assert "[…]" not in out, "under the latest-session budget, nothing should be elided"


async def test_older_sessions_get_the_smaller_budget(
    db: AsyncSession, campaign: Campaign, gm_user: User
):
    """Only the most recent session gets the generous allowance."""
    recent = _summary("RECENT-OPEN.", "RECENT-CLOSE.")
    older = _summary("OLDER-OPEN.", "OLDER-CLOSE.")
    await _make_session(db, campaign, gm_user, "Newer", recent, day=1)
    await _make_session(db, campaign, gm_user, "Older", older, day=8)

    out = await recent_sessions_context(db, campaign.id, n=2)

    # Newest keeps its ending; the older one is head-truncated to the gist.
    assert "RECENT-CLOSE." in out
    assert "OLDER-OPEN." in out
    assert "OLDER-CLOSE." not in out


async def test_context_is_bounded(db: AsyncSession, campaign: Campaign, gm_user: User):
    """Prompt size is not free — oversized prompts drive malformed JSON (#279)."""
    for day in range(1, 4):
        await _make_session(
            db,
            campaign,
            gm_user,
            f"S{day}",
            _summary("O.", "C.", length=20000),
            day=day,
        )

    out = await recent_sessions_context(db, campaign.id, n=3)

    ceiling = _RECENT_SUMMARY_CHARS_LATEST + 2 * _RECENT_SUMMARY_CHARS_OLDER
    assert len(out) < ceiling + 500  # + titles and framing


async def test_no_summarised_sessions_yields_empty(
    db: AsyncSession, campaign: Campaign, gm_user: User
):
    assert await recent_sessions_context(db, campaign.id, n=2) == ""


async def test_sessions_without_a_summary_are_skipped(
    db: AsyncSession, campaign: Campaign, gm_user: User
):
    await _make_session(
        db, campaign, gm_user, "Summarised", _summary("A.", "B."), day=1
    )
    unsummarised = Session(
        campaign_id=campaign.id,
        title="Not Summarised",
        scheduling_mode=SchedulingMode.direct,
        status=SessionStatus.completed,
        created_by=gm_user.id,
        summary=None,
    )
    db.add(unsummarised)
    await db.flush()

    out = await recent_sessions_context(db, campaign.id, n=3)
    assert "Not Summarised" not in out
