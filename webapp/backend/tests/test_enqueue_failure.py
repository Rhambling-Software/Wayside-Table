"""A lost enqueue is reported, not left looking like work in progress (#413).

`lore_generation_status` is committed as `pending` and *then* the Celery task
is enqueued. The broker is deliberately configured to fail fast — 2s timeouts,
no retry — so an unreachable broker is a routine event rather than an edge
case. Left unhandled, the commit lands and nothing is queued: the session shows
"Lore generation queued…" with no work behind it, and the endpoint's own guard
then treats that ghost as a live run.

The fix marks it `failed` on the way out rather than reordering. The task does
not require `pending` on pickup, so enqueueing first — the issue's suggestion —
lets a fast worker set `extracting` and have the later commit overwrite it.
"""

from unittest.mock import patch

import pytest

from app.models.session import LoreGenerationStatus

pytestmark = pytest.mark.usefixtures("llm_is_set")


class _BrokerDown(Exception):
    """What .delay() raises when Redis is unreachable."""


# ── The endpoint ──────────────────────────────────────────────────────────────


async def test_a_lost_enqueue_does_not_leave_the_session_looking_busy(
    gm_client, db, confirmed_session
):
    """The issue's scenario: a broker blip exactly when the GM clicks.

    Run against the unfixed endpoint and this fails — it returns 202, commits
    `pending`, and the session claims queued work that will never run.
    """
    confirmed_session.summary = "A summary to extract lore from."
    await db.commit()

    with patch(
        "app.tasks.wiki_tasks.generate_lore_proposals.delay",
        side_effect=_BrokerDown("Redis unreachable"),
    ):
        r = await gm_client.post(
            f"/api/sessions/{confirmed_session.id}/lore-proposals/generate"
        )

    # The caller is told, rather than being handed a 202 for work that is not
    # queued.
    assert r.status_code == 503
    assert "try again" in r.json()["detail"].lower()

    await db.refresh(confirmed_session)
    assert confirmed_session.lore_generation_status == LoreGenerationStatus.failed
    assert "broker was unreachable" in confirmed_session.lore_generation_error


async def test_the_failed_state_is_immediately_retryable(
    gm_client, db, confirmed_session
):
    """`failed` is the state the retry paths accept — that is why it is used.

    Without this the GM waits out the 30-minute staleness threshold (#416) or
    the 8-hour watchdog (#398) before the button comes back.
    """
    confirmed_session.summary = "A summary."
    await db.commit()

    with patch(
        "app.tasks.wiki_tasks.generate_lore_proposals.delay",
        side_effect=_BrokerDown("Redis unreachable"),
    ):
        await gm_client.post(
            f"/api/sessions/{confirmed_session.id}/lore-proposals/generate"
        )

    queued = []
    with patch(
        "app.tasks.wiki_tasks.generate_lore_proposals.delay",
        side_effect=lambda *a: queued.append(a),
    ):
        r = await gm_client.post(
            f"/api/sessions/{confirmed_session.id}/lore-proposals/generate"
        )

    assert r.status_code == 202
    assert len(queued) == 1


async def test_a_successful_enqueue_is_unaffected(gm_client, db, confirmed_session):
    """The guard must not make the ordinary path worse."""
    confirmed_session.summary = "A summary."
    await db.commit()

    queued = []
    with patch(
        "app.tasks.wiki_tasks.generate_lore_proposals.delay",
        side_effect=lambda *a: queued.append(a),
    ):
        r = await gm_client.post(
            f"/api/sessions/{confirmed_session.id}/lore-proposals/generate"
        )

    assert r.status_code == 202
    assert len(queued) == 1
    await db.refresh(confirmed_session)
    assert confirmed_session.lore_generation_status == LoreGenerationStatus.pending


# ── The fan-out ───────────────────────────────────────────────────────────────


def test_the_fan_out_reports_which_enqueues_failed():
    """`_safe_delay` swallowed the exception and told nobody (#413).

    That is right for the tasks whose absence changes no stored state, and
    wrong for the self-reporting lore tasks — historically
    generate_lore_proposals, now clear_wiki_suggestions (#610) — whose target
    state is a column on the session rather than a post_session_tasks key, so
    record_fanout's own bookkeeping (below) has no way to notice a lost
    enqueue on its own.
    """
    from app.services.summary_events import on_session_summary_available

    def _explode(*_a, **_kw):
        raise _BrokerDown("Redis unreachable")

    with patch(
        "app.tasks.wiki_tasks.clear_wiki_suggestions.delay", side_effect=_explode
    ):
        failed = on_session_summary_available("s", "c", first_time=False)

    assert "clear_wiki_suggestions" in failed


def test_the_fan_out_reports_nothing_when_every_enqueue_lands():
    from app.services.summary_events import on_session_summary_available

    with (
        patch("app.tasks.wiki_tasks.update_campaign_storyline.delay"),
        patch("app.tasks.wiki_tasks.generate_journal_entry.delay"),
        patch("app.tasks.wiki_tasks.generate_session_title_suggestions.delay"),
    ):
        failed = on_session_summary_available("s", "c", first_time=True)

    assert failed == set()


def test_one_broker_hiccup_still_does_not_block_the_other_enqueues():
    """The original reason _safe_delay swallows, which must survive the change.

    ``send_recap_email`` is not part of this fan-out any more (D162, lane 10
    PR 3) — it fires from ``sessions.approve_session_content`` instead — so it
    is absent from every patch here too.
    """
    from app.services.summary_events import on_session_summary_available

    landed = []

    def _explode(*_a, **_kw):
        raise _BrokerDown("Redis unreachable")

    with (
        patch(
            "app.tasks.wiki_tasks.update_campaign_storyline.delay",
            side_effect=_explode,
        ),
        patch(
            "app.tasks.wiki_tasks.generate_journal_entry.delay",
            side_effect=lambda *a: landed.append("journal"),
        ),
        patch(
            "app.tasks.wiki_tasks.generate_session_title_suggestions.delay",
            side_effect=lambda *a: landed.append("titles"),
        ),
    ):
        failed = on_session_summary_available("s", "c", first_time=True)

    assert failed == {"update_campaign_storyline"}
    assert landed == ["titles"]  # the journal entry is not queued (D98)
