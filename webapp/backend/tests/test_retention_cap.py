"""The instance retention cap: D24, `IS-311` / `IS-312`.

Separate from ``test_retention.py`` — which covers what retention *does* —
because this covers what a campaign is *allowed to ask for*, and the two fail
for different reasons. Everything here turns on one idea: retention is a
``(mode, quantity)`` pair, so a cap expressed as a number alone is not a cap.
A campaign could always keep audio longer by changing the mode.

The test that matters most is the last section. The read clamp is only worth
anything if the code that actually deletes obeys it, so the sweep is driven
end to end against the Celery task rather than only against the service: a
clamp that holds in ``get_effective_retention`` and not in
``enforce_retention`` would be worse than none, because it would look right.

Task-style tests commit for real (the task opens its own ``task_session``),
which means the two ``app_settings`` rows are global for the length of the
test — every one of them restores the unset state in a ``finally``.
"""

import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from httpx import AsyncClient
from sqlalchemy import delete as sa_delete

from app.config import settings
from app.database import AsyncSessionLocal
from app.models.app_setting import AppSetting
from app.models.audit_log import AuditLog
from app.models.campaign import Campaign, CampaignMember, MemberRole
from app.models.session import (
    AudioProcessingStatus,
    SchedulingMode,
    Session,
    SessionStatus,
)
from app.models.user import User
from app.services import settings_service
from app.services.settings_service import (
    AUDIO_RETENTION_RETAIN_DAYS,
    AUDIO_RETENTION_RETAIN_INDEFINITELY,
    AUDIO_RETENTION_TRASH_AFTER_APPROVAL,
    KEY_AUDIO_RETENTION_POLICY,
    KEY_TRANSCRIPT_RETENTION_POLICY,
    TRANSCRIPT_RETENTION_RETAIN_INDEFINITELY,
    TRANSCRIPT_RETENTION_RETAIN_MONTHS,
    clamp_audio_retention,
    clamp_transcript_retention,
    compare_audio_retention,
    compare_transcript_retention,
    get_effective_retention,
    get_retention_defaults,
)
from app.tasks.reminder_tasks import _enforce_retention_async

TRASH = AUDIO_RETENTION_TRASH_AFTER_APPROVAL
DAYS = AUDIO_RETENTION_RETAIN_DAYS
FOREVER = AUDIO_RETENTION_RETAIN_INDEFINITELY
MONTHS = TRANSCRIPT_RETENTION_RETAIN_MONTHS
T_FOREVER = TRANSCRIPT_RETENTION_RETAIN_INDEFINITELY


# ── 1. The two comparators, exhaustively ──────────────────────────────────────
#
# Every mode pair, both directions, and equality. This is the ordering the read
# clamp, the campaign write check and the admin write check all share, so it is
# the one piece of this feature that is worth enumerating rather than sampling.

_AUDIO_ASCENDING = [
    (TRASH, 7),
    (DAYS, 1),
    (DAYS, 30),
    (DAYS, 365),
    (FOREVER, 7),
]


@pytest.mark.parametrize("lower_index", range(len(_AUDIO_ASCENDING)))
@pytest.mark.parametrize("higher_index", range(len(_AUDIO_ASCENDING)))
def test_audio_ordering_is_total_and_symmetric(lower_index, higher_index):
    """Every pair of audio settings, both ways round, including with itself."""
    a_mode, a_days = _AUDIO_ASCENDING[lower_index]
    b_mode, b_days = _AUDIO_ASCENDING[higher_index]
    expected = (lower_index > higher_index) - (lower_index < higher_index)

    assert compare_audio_retention(a_mode, a_days, b_mode, b_days) == expected
    assert compare_audio_retention(b_mode, b_days, a_mode, a_days) == -expected


def test_audio_ordering_ignores_the_day_count_off_a_day_window():
    """A mode that is not ``retain_days`` sorts on the mode alone.

    ``trash_after_approval`` with a 900-day debug grace is still shorter than
    any window, and ``retain_indefinitely`` with a 1-day number is still
    longer: the number means nothing in either mode. (What that debug grace
    *does* still do is the second branch of ``clamp_audio_retention``, below.)
    """
    assert compare_audio_retention(TRASH, 900, DAYS, 1) == -1
    assert compare_audio_retention(FOREVER, 1, DAYS, 900) == 1
    assert compare_audio_retention(TRASH, 1, TRASH, 900) == 0
    assert compare_audio_retention(FOREVER, 1, FOREVER, 900) == 0


def test_audio_ordering_accepts_the_legacy_mode_name():
    """An install predating #427 stores ``delete_after_processing``."""
    assert compare_audio_retention("delete_after_processing", 7, TRASH, 7) == 0
    assert compare_audio_retention("delete_after_processing", 7, DAYS, 1) == -1


def test_audio_ordering_refuses_a_mode_it_does_not_know():
    """Refuse, rather than invent an ordering that decides a deletion."""
    with pytest.raises(ValueError):
        compare_audio_retention("beam_into_the_sun", 7, DAYS, 30)
    with pytest.raises(ValueError):
        compare_audio_retention(DAYS, 30, None, 30)
    with pytest.raises(ValueError):
        compare_audio_retention(DAYS, None, DAYS, 30)


_TRANSCRIPT_ASCENDING = [
    (MONTHS, 1),
    (MONTHS, 6),
    (MONTHS, 120),
    (T_FOREVER, 6),
]


@pytest.mark.parametrize("lower_index", range(len(_TRANSCRIPT_ASCENDING)))
@pytest.mark.parametrize("higher_index", range(len(_TRANSCRIPT_ASCENDING)))
def test_transcript_ordering_is_total_and_symmetric(lower_index, higher_index):
    a_mode, a_months = _TRANSCRIPT_ASCENDING[lower_index]
    b_mode, b_months = _TRANSCRIPT_ASCENDING[higher_index]
    expected = (lower_index > higher_index) - (lower_index < higher_index)

    assert compare_transcript_retention(a_mode, a_months, b_mode, b_months) == expected
    assert compare_transcript_retention(b_mode, b_months, a_mode, a_months) == -expected


def test_transcript_ordering_refuses_a_mode_it_does_not_know():
    with pytest.raises(ValueError):
        compare_transcript_retention("engrave_in_stone", 6, MONTHS, 6)
    with pytest.raises(ValueError):
        compare_transcript_retention(MONTHS, None, MONTHS, 6)


# ── 2. The clamps ─────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "value,cap,expected",
    [
        # No cap: everything passes through untouched, which is what every
        # instance that has never set one must see.
        ((FOREVER, 7), (FOREVER, None), (FOREVER, 7)),
        ((DAYS, 900), (FOREVER, None), (DAYS, 900)),
        ((TRASH, 90), (FOREVER, None), (TRASH, 90)),
        # Under the cap: untouched.
        ((DAYS, 7), (DAYS, 30), (DAYS, 7)),
        ((TRASH, 7), (DAYS, 30), (TRASH, 7)),
        # At the cap: untouched.
        ((DAYS, 30), (DAYS, 30), (DAYS, 30)),
        # Over it, by number and by mode: reads as the cap.
        ((DAYS, 90), (DAYS, 30), (DAYS, 30)),
        ((FOREVER, 90), (DAYS, 30), (DAYS, 30)),
        # A cap of "bin it once transcribed" is the tightest there is.
        ((FOREVER, 7), (TRASH, None), (TRASH, 7)),
        ((DAYS, 30), (TRASH, None), (TRASH, 30)),
    ],
)
def test_clamp_audio(value, cap, expected):
    assert clamp_audio_retention(*value, *cap) == expected


def test_clamp_audio_narrows_a_debug_grace_that_outlives_the_cap():
    """``trash_after_approval`` still carries a day count, and it is live.

    The sweep uses ``audio_days`` as the window for a run whose *processing
    failed*, in every mode but ``retain_indefinitely`` — a failed run is never
    approved, so it never reaches the trash any other way, and pass 2 is what
    eventually bins it. A campaign binning on approval with a 90-day grace
    would otherwise outlive a 30-day cap in exactly the case where the audio is
    the only record of the session.
    """
    assert clamp_audio_retention(TRASH, 90, DAYS, 30) == (TRASH, 30)
    # …and it only narrows. A grace already inside the cap is left alone.
    assert clamp_audio_retention(TRASH, 7, DAYS, 30) == (TRASH, 7)


@pytest.mark.parametrize(
    "value,cap,expected",
    [
        ((T_FOREVER, 12), (T_FOREVER, None), (T_FOREVER, 12)),
        ((MONTHS, 120), (T_FOREVER, None), (MONTHS, 120)),
        ((MONTHS, 3), (MONTHS, 6), (MONTHS, 3)),
        ((MONTHS, 6), (MONTHS, 6), (MONTHS, 6)),
        ((MONTHS, 24), (MONTHS, 6), (MONTHS, 6)),
        ((T_FOREVER, 24), (MONTHS, 6), (MONTHS, 6)),
    ],
)
def test_clamp_transcript(value, cap, expected):
    assert clamp_transcript_retention(*value, *cap) == expected


# ── 3. The settings blobs, which need no migration ────────────────────────────


async def test_an_instance_with_no_cap_reads_as_no_cap(db):
    """The default state, and the one every existing instance is in."""
    policy = await get_retention_defaults(db)
    assert policy.max_audio_mode == FOREVER
    assert policy.max_audio_days is None
    assert policy.max_transcript_mode == T_FOREVER
    assert policy.max_transcript_months is None


async def test_setting_a_cap_adds_keys_to_the_existing_blob(db):
    """New keys inside the two JSON rows — nothing to migrate."""
    await settings_service.set_audio_retention_policy(db, TRASH, 7, DAYS, 30)
    await settings_service.set_transcript_retention_policy(db, MONTHS, 3, MONTHS, 12)

    assert await settings_service.get_setting(db, KEY_AUDIO_RETENTION_POLICY) == {
        "mode": TRASH,
        "days": 7,
        "max_mode": DAYS,
        "max_days": 30,
    }
    assert await settings_service.get_setting(db, KEY_TRANSCRIPT_RETENTION_POLICY) == {
        "mode": MONTHS,
        "months": 3,
        "max_mode": MONTHS,
        "max_months": 12,
    }

    policy = await get_retention_defaults(db)
    assert (policy.max_audio_mode, policy.max_audio_days) == (DAYS, 30)
    assert (policy.max_transcript_mode, policy.max_transcript_months) == (MONTHS, 12)


async def test_writing_without_a_cap_leaves_the_blob_two_keys(db):
    """An instance that never sets one keeps the row it has today, exactly."""
    await settings_service.set_audio_retention_policy(db, DAYS, 30)
    assert await settings_service.get_setting(db, KEY_AUDIO_RETENTION_POLICY) == {
        "mode": DAYS,
        "days": 30,
    }


async def test_an_unreadable_cap_reads_as_no_cap(db):
    """A cap nobody can read must not delete audio on a guess.

    The opposite direction to the default beside it, deliberately: a malformed
    *default* falls back to the built-in default so a bad row cannot widen
    retention, and a malformed *cap* falls back to no cap so a bad row cannot
    narrow it. Both are the non-destructive reading of the thing they govern.
    """
    await settings_service.set_setting(
        db,
        KEY_AUDIO_RETENTION_POLICY,
        {"mode": DAYS, "days": 30, "max_mode": "beam_into_the_sun"},
    )
    await settings_service.set_setting(
        db,
        KEY_TRANSCRIPT_RETENTION_POLICY,
        {"mode": MONTHS, "months": 3, "max_mode": MONTHS, "max_months": 0},
    )

    policy = await get_retention_defaults(db)
    assert policy.max_audio_mode == FOREVER
    assert policy.max_transcript_mode == T_FOREVER


async def test_a_day_capped_cap_with_no_number_reads_as_no_cap(db):
    await settings_service.set_setting(
        db, KEY_AUDIO_RETENTION_POLICY, {"mode": TRASH, "days": 7, "max_mode": DAYS}
    )
    policy = await get_retention_defaults(db)
    assert policy.max_audio_mode == FOREVER
    assert policy.max_audio_days is None


# ── 4. The instance default may not exceed its own cap ────────────────────────


async def test_a_default_above_its_own_cap_is_refused_naming_both(db):
    with pytest.raises(ValueError) as exc:
        await settings_service.set_audio_retention_policy(db, FOREVER, 7, DAYS, 30)
    message = str(exc.value)
    assert "for good" in message
    assert "30 days" in message

    with pytest.raises(ValueError) as t_exc:
        await settings_service.set_transcript_retention_policy(
            db, MONTHS, 24, MONTHS, 6
        )
    assert "24 months" in str(t_exc.value)
    assert "6 months" in str(t_exc.value)


async def test_a_default_at_its_own_cap_is_allowed(db):
    await settings_service.set_audio_retention_policy(db, DAYS, 30, DAYS, 30)
    policy = await get_retention_defaults(db)
    assert (policy.audio_mode, policy.audio_days) == (DAYS, 30)
    assert (policy.max_audio_mode, policy.max_audio_days) == (DAYS, 30)


async def test_a_cap_number_with_no_cap_mode_is_refused(db):
    """A number on its own does not say what it caps."""
    with pytest.raises(ValueError):
        await settings_service.set_audio_retention_policy(db, TRASH, 7, None, 30)
    with pytest.raises(ValueError):
        await settings_service.set_transcript_retention_policy(db, MONTHS, 3, None, 6)


async def test_omitting_the_cap_keeps_the_configured_one(db):
    """The Admin form that predates D24 sends four fields, and must not clear it."""
    await settings_service.set_audio_retention_policy(db, TRASH, 7, DAYS, 30)

    await settings_service.set_audio_retention_policy(db, DAYS, 14)

    policy = await get_retention_defaults(db)
    assert (policy.audio_mode, policy.audio_days) == (DAYS, 14)
    assert (policy.max_audio_mode, policy.max_audio_days) == (DAYS, 30)

    # …and the old client is still held to it.
    with pytest.raises(ValueError):
        await settings_service.set_audio_retention_policy(db, DAYS, 90)


async def test_neither_side_is_written_when_the_other_is_refused(db):
    """Two rows, one decision. A half-saved posture is not an answer."""
    await settings_service.set_retention_defaults(
        db,
        audio_mode=TRASH,
        audio_days=7,
        transcript_mode=MONTHS,
        transcript_months=3,
        max_audio_mode=DAYS,
        max_audio_days=30,
        max_transcript_mode=MONTHS,
        max_transcript_months=6,
    )

    with pytest.raises(ValueError):
        await settings_service.set_retention_defaults(
            db,
            audio_mode=DAYS,
            audio_days=30,
            transcript_mode=T_FOREVER,  # above the transcript cap
            transcript_months=3,
        )

    policy = await get_retention_defaults(db)
    assert (policy.audio_mode, policy.audio_days) == (
        TRASH,
        7,
    ), "the audio half was written despite the transcript half being refused"
    assert policy.transcript_mode == MONTHS


# ── 5. PUT /api/admin/settings/retention ──────────────────────────────────────


async def test_admin_put_returns_the_cap_alongside_the_default(
    admin_client: AsyncClient,
):
    resp = await admin_client.put(
        "/api/admin/settings/retention",
        json={
            "audio_mode": TRASH,
            "audio_days": 7,
            "transcript_mode": MONTHS,
            "transcript_months": 3,
            "max_audio_mode": DAYS,
            "max_audio_days": 30,
            "max_transcript_mode": MONTHS,
            "max_transcript_months": 12,
        },
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["max_audio_mode"] == DAYS
    assert body["max_audio_days"] == 30
    assert body["max_transcript_mode"] == MONTHS
    assert body["max_transcript_months"] == 12

    assert (await admin_client.get("/api/admin/settings/retention")).json() == body


async def test_admin_put_refuses_a_default_above_the_cap(admin_client: AsyncClient):
    resp = await admin_client.put(
        "/api/admin/settings/retention",
        json={
            "audio_mode": FOREVER,
            "audio_days": 7,
            "transcript_mode": MONTHS,
            "transcript_months": 3,
            "max_audio_mode": DAYS,
            "max_audio_days": 30,
        },
    )
    assert resp.status_code == 422
    # {"detail": "..."} and nothing else.
    assert set(resp.json()) == {"detail"}
    assert "30 days" in resp.json()["detail"]


async def test_admin_put_without_cap_fields_keeps_the_cap(admin_client: AsyncClient):
    await admin_client.put(
        "/api/admin/settings/retention",
        json={
            "audio_mode": TRASH,
            "audio_days": 7,
            "transcript_mode": MONTHS,
            "transcript_months": 3,
            "max_audio_mode": DAYS,
            "max_audio_days": 30,
        },
    )

    resp = await admin_client.put(
        "/api/admin/settings/retention",
        json={
            "audio_mode": DAYS,
            "audio_days": 14,
            "transcript_mode": MONTHS,
            "transcript_months": 3,
        },
    )

    assert resp.status_code == 200
    assert resp.json()["max_audio_mode"] == DAYS
    assert resp.json()["max_audio_days"] == 30


async def test_admin_put_is_still_admin_only(gm_client: AsyncClient):
    resp = await gm_client.put(
        "/api/admin/settings/retention",
        json={
            "audio_mode": TRASH,
            "audio_days": 7,
            "transcript_mode": MONTHS,
            "transcript_months": 3,
        },
    )
    assert resp.status_code == 403


# ── 6. PATCH /api/campaigns/{id} refuses an over-cap override ─────────────────


async def _cap_audio_at_30_days(db):
    await settings_service.set_audio_retention_policy(db, TRASH, 7, DAYS, 30)


async def test_patch_refuses_an_over_cap_override_and_names_the_cap(
    db, gm_client: AsyncClient, campaign: Campaign
):
    await _cap_audio_at_30_days(db)

    resp = await gm_client.patch(
        f"/api/campaigns/{campaign.id}",
        json={"audio_retention_mode": FOREVER},
    )

    assert resp.status_code == 400
    assert set(resp.json()) == {"detail"}
    assert "30 days" in resp.json()["detail"]
    # Refused before anything was assigned.
    await db.refresh(campaign)
    assert campaign.audio_retention_mode is None


async def test_patch_refuses_a_lone_number_over_the_cap(
    db, gm_client: AsyncClient, campaign: Campaign
):
    """A PATCH is partial, so the check is on the pair the campaign ends up with."""
    campaign.audio_retention_mode = DAYS
    campaign.audio_retention_days = 10
    await db.flush()
    await _cap_audio_at_30_days(db)

    resp = await gm_client.patch(
        f"/api/campaigns/{campaign.id}", json={"audio_retention_days": 90}
    )

    assert resp.status_code == 400
    assert "30 days" in resp.json()["detail"]


async def test_patch_accepts_the_cap_itself_and_anything_under_it(
    db, gm_client: AsyncClient, campaign: Campaign
):
    await _cap_audio_at_30_days(db)

    at_the_cap = await gm_client.patch(
        f"/api/campaigns/{campaign.id}",
        json={"audio_retention_mode": DAYS, "audio_retention_days": 30},
    )
    assert at_the_cap.status_code == 200

    under_it = await gm_client.patch(
        f"/api/campaigns/{campaign.id}",
        json={"audio_retention_mode": TRASH},
    )
    assert under_it.status_code == 200


async def test_patch_refuses_an_over_cap_transcript_override(
    db, gm_client: AsyncClient, campaign: Campaign
):
    await settings_service.set_transcript_retention_policy(db, MONTHS, 3, MONTHS, 6)

    resp = await gm_client.patch(
        f"/api/campaigns/{campaign.id}",
        json={"transcript_retention_mode": T_FOREVER},
    )

    assert resp.status_code == 400
    assert "6 months" in resp.json()["detail"]


async def test_patch_leaves_an_unrelated_edit_alone(
    db, gm_client: AsyncClient, campaign: Campaign
):
    """A campaign already over a newly-set cap can still be edited.

    Its stored preference is kept (the read clamp is what protects the audio),
    so renaming the campaign must not be refused because of a number nobody is
    touching.
    """
    campaign.audio_retention_mode = FOREVER
    await db.flush()
    await _cap_audio_at_30_days(db)

    resp = await gm_client.patch(
        f"/api/campaigns/{campaign.id}", json={"name": "Still Editable"}
    )

    assert resp.status_code == 200
    assert resp.json()["name"] == "Still Editable"


# The same campaign, saved by a client that sends every retention field on
# every save — the Recording settings page did, and a GM whose override sat
# above a later cap could not save a single toggle there (#778). A present
# field equal to what is stored is not a change and is not checked.

_OVER_CAP_STORED = {
    "audio_retention_mode": FOREVER,
    "audio_retention_days": None,
    "transcript_retention_mode": None,
    "transcript_retention_months": None,
}


async def _stored_over_the_cap(db, campaign: Campaign) -> None:
    campaign.audio_retention_mode = FOREVER
    await db.flush()
    await _cap_audio_at_30_days(db)


async def test_a_toggle_saves_with_the_unchanged_retention_fields_present(
    db, gm_client: AsyncClient, campaign: Campaign
):
    await _stored_over_the_cap(db, campaign)

    resp = await gm_client.patch(
        f"/api/campaigns/{campaign.id}",
        json={"recap_email_enabled": False, **_OVER_CAP_STORED},
    )

    assert resp.status_code == 200, resp.text
    assert resp.json()["recap_email_enabled"] is False
    await db.refresh(campaign)
    # The GM's stated preference is kept, exactly as it was.
    assert campaign.audio_retention_mode == FOREVER
    assert campaign.audio_retention_days is None


async def test_saving_the_same_over_cap_value_again_is_not_refused(
    db, gm_client: AsyncClient, campaign: Campaign
):
    await _stored_over_the_cap(db, campaign)

    resp = await gm_client.patch(
        f"/api/campaigns/{campaign.id}",
        json={"audio_retention_mode": FOREVER},
    )

    assert resp.status_code == 200, resp.text
    # …and the sweep still reads it at the cap.
    effective = await get_effective_retention(db, campaign)
    assert (effective["audio_mode"], effective["audio_days"]) == (DAYS, 30)


async def test_a_new_over_cap_value_is_still_refused_in_the_same_words(
    db, gm_client: AsyncClient, campaign: Campaign
):
    await _stored_over_the_cap(db, campaign)

    resp = await gm_client.patch(
        f"/api/campaigns/{campaign.id}",
        json={
            **_OVER_CAP_STORED,
            "audio_retention_mode": DAYS,
            "audio_retention_days": 90,
        },
    )

    assert resp.status_code == 400
    assert resp.json() == {
        "detail": settings_service.audio_cap_refusal(DAYS, 30),
    }
    await db.refresh(campaign)
    assert campaign.audio_retention_mode == FOREVER


async def test_with_no_cap_a_patch_behaves_exactly_as_it_does_today(
    gm_client: AsyncClient, campaign: Campaign
):
    resp = await gm_client.patch(
        f"/api/campaigns/{campaign.id}",
        json={"audio_retention_mode": FOREVER, "audio_retention_days": 3650},
    )
    assert resp.status_code == 200
    assert resp.json()["audio_retention_mode"] == FOREVER


# ── 7. The cap is readable on the campaign (`IS-312`) ─────────────────────────


async def test_campaign_response_carries_the_cap(
    db, gm_client: AsyncClient, campaign: Campaign
):
    await _cap_audio_at_30_days(db)
    await settings_service.set_transcript_retention_policy(db, MONTHS, 3, MONTHS, 12)

    body = (await gm_client.get(f"/api/campaigns/{campaign.id}")).json()

    assert body["retention_caps"] == {
        "audio_mode": DAYS,
        "audio_days": 30,
        "transcript_mode": MONTHS,
        "transcript_months": 12,
    }


async def test_campaign_response_says_no_cap_when_there_is_none(
    gm_client: AsyncClient, campaign: Campaign
):
    body = (await gm_client.get(f"/api/campaigns/{campaign.id}")).json()
    assert body["retention_caps"] == {
        "audio_mode": FOREVER,
        "audio_days": None,
        "transcript_mode": T_FOREVER,
        "transcript_months": None,
    }


async def test_a_player_may_read_the_cap_too(
    db, player_client: AsyncClient, campaign_with_player: Campaign
):
    """Not a secret: it is the rule the GM is being held to."""
    await _cap_audio_at_30_days(db)

    body = (await player_client.get(f"/api/campaigns/{campaign_with_player.id}")).json()

    assert body["retention_caps"]["audio_days"] == 30


# ── 8. The read clamp, and the row that is not rewritten ──────────────────────


async def test_an_over_cap_campaign_reads_as_the_cap_without_its_row_changing(db):
    """The row will exist — no cap existed before D24 — and it is kept.

    The GM's stated preference is worth keeping for the day an administrator
    raises the cap again, and migrating it would write a number they never
    chose into their own settings form.
    """
    await _cap_audio_at_30_days(db)
    over = Campaign(
        name="Over",
        audio_retention_mode=FOREVER,
        audio_retention_days=900,
    )

    effective = await get_effective_retention(db, over)

    assert effective["audio_mode"] == DAYS
    assert effective["audio_days"] == 30
    assert over.audio_retention_mode == FOREVER, "the campaign row was rewritten"
    assert over.audio_retention_days == 900


async def test_an_under_cap_campaign_is_untouched(db):
    await _cap_audio_at_30_days(db)
    under = Campaign(name="Under", audio_retention_mode=DAYS, audio_retention_days=14)

    effective = await get_effective_retention(db, under)

    assert (effective["audio_mode"], effective["audio_days"]) == (DAYS, 14)


async def test_with_no_cap_nothing_changes_at_all(db):
    """The promise that makes this safe to ship: an absent cap is no cap."""
    await settings_service.set_audio_retention_policy(db, TRASH, 7)
    await settings_service.set_transcript_retention_policy(db, MONTHS, 3)
    greedy = Campaign(
        name="Greedy",
        audio_retention_mode=FOREVER,
        audio_retention_days=900,
        transcript_retention_mode=T_FOREVER,
        transcript_retention_months=900,
    )

    effective = await get_effective_retention(db, greedy)

    assert effective == {
        "audio_mode": FOREVER,
        "audio_days": 900,
        "audio_cap_days": None,
        "transcript_mode": T_FOREVER,
        "transcript_months": 900,
    }


async def test_the_clamp_covers_an_inherited_default_too(db):
    """The clamp is on the *resolved* pair, not only on the override.

    Only reachable by editing the row by hand — the admin route refuses a
    default above its cap — but the resolved value is what the sweep obeys, so
    it is the thing that has to be within the cap however it got there.
    """
    await settings_service.set_setting(
        db,
        KEY_AUDIO_RETENTION_POLICY,
        {"mode": FOREVER, "days": 7, "max_mode": DAYS, "max_days": 30},
    )
    inheriting = Campaign(name="Inheriting")

    effective = await get_effective_retention(db, inheriting)

    assert (effective["audio_mode"], effective["audio_days"]) == (DAYS, 30)


async def test_an_orphaned_session_is_capped_as_well(db):
    """``campaign is None`` takes the instance defaults, and those are capped."""
    await settings_service.set_setting(
        db,
        KEY_AUDIO_RETENTION_POLICY,
        {"mode": FOREVER, "days": 7, "max_mode": TRASH},
    )

    effective = await get_effective_retention(db, None)

    assert effective["audio_mode"] == TRASH


async def test_the_transcript_side_clamps_the_same_way(db):
    await settings_service.set_transcript_retention_policy(db, MONTHS, 3, MONTHS, 6)
    over = Campaign(
        name="Wordy",
        transcript_retention_mode=T_FOREVER,
        transcript_retention_months=120,
    )

    effective = await get_effective_retention(db, over)

    assert effective["transcript_mode"] == MONTHS
    assert effective["transcript_months"] == 6


# ── 9. The sweep obeys the clamp — the one that protects the audio ────────────
#
# Everything above is a service returning a dict. This section is the code that
# actually deletes, driven end to end: `enforce_retention` is what a clamp has
# to reach to be worth anything, and a clamp that held only in the service
# would be worse than none because it would look right.


def _make_audio_dir() -> Path:
    root = Path(settings.audio_temp_dir)
    root.mkdir(parents=True, exist_ok=True)
    session_dir = root / f"cap-{uuid.uuid4()}"
    session_dir.mkdir(parents=True, exist_ok=True)
    (session_dir / "123.wav").write_bytes(b"RIFF....WAVEfake")
    return session_dir


async def _seed_campaign(db, **campaign_kwargs):
    suffix = uuid.uuid4()
    user = User(
        oidc_sub=f"cap-gm-{suffix}",
        oidc_issuer="http://test-issuer",
        display_name="Cap GM",
        email=f"cap-{suffix}@test.example",
    )
    db.add(user)
    await db.flush()
    campaign = Campaign(
        name=f"Cap Campaign {suffix}", owner_id=user.id, **campaign_kwargs
    )
    db.add(campaign)
    await db.flush()
    db.add(CampaignMember(campaign_id=campaign.id, user_id=user.id, role=MemberRole.gm))
    await db.flush()
    return user, campaign


async def _cleanup(campaign_id, user_id):
    async with AsyncSessionLocal() as db:
        await db.execute(sa_delete(Session).where(Session.campaign_id == campaign_id))
        await db.execute(
            sa_delete(CampaignMember).where(CampaignMember.campaign_id == campaign_id)
        )
        await db.execute(sa_delete(Campaign).where(Campaign.id == campaign_id))
        await db.execute(sa_delete(User).where(User.id == user_id))
        # The sweep commits an audit entry that names no campaign. Left behind,
        # it is counted by the whole-table reads of files that run after this.
        await db.execute(
            sa_delete(AuditLog).where(AuditLog.event == "retention.enforced")
        )
        await db.commit()


async def _store_policy(key: str, value: dict | None) -> None:
    """Write (or remove) one committed policy row."""
    async with AsyncSessionLocal() as db:
        if value is None:
            await db.execute(sa_delete(AppSetting).where(AppSetting.key == key))
            await db.commit()
        else:
            await settings_service.set_setting(db, key, value)


async def _clear_policies() -> None:
    await _store_policy(KEY_AUDIO_RETENTION_POLICY, None)
    await _store_policy(KEY_TRANSCRIPT_RETENTION_POLICY, None)


async def test_the_nightly_sweep_obeys_the_cap_not_the_stored_override(engine):
    """A campaign that asked to keep audio for good, under a one-day cap.

    Run in two halves against the same rows, because the contrast is the whole
    assertion: with no cap the sweep leaves the audio alone, exactly as it does
    today; with the cap set, the very same campaign and session are swept at
    the cap. Nothing about the campaign changed in between.
    """
    session_dir = _make_audio_dir()
    user = campaign = None
    try:
        async with AsyncSessionLocal() as db:
            user, campaign = await _seed_campaign(
                db,
                audio_retention_mode=FOREVER,
                audio_retention_days=900,
            )
            session = Session(
                campaign_id=campaign.id,
                title="Kept For Good",
                scheduling_mode=SchedulingMode.direct,
                status=SessionStatus.completed,
                created_by=user.id,
                audio_file_path=str(session_dir),
                audio_processing_status=AudioProcessingStatus.ready,
                transcript="Said aloud.",
                transcript_updated_at=datetime.now(timezone.utc) - timedelta(days=10),
                audio_processed_at=datetime.now(timezone.utc) - timedelta(days=10),
                # Approved. The unapproved half of the cap has its own test
                # below (D414).
                content_approved_at=datetime.now(timezone.utc) - timedelta(days=5),
            )
            db.add(session)
            await db.commit()
            session_id = session.id

        # Half one: no cap, so retain_indefinitely means what it says.
        await _clear_policies()
        await _enforce_retention_async()

        async with AsyncSessionLocal() as db:
            refreshed = await db.get(Session, session_id)
            assert refreshed.audio_processing_status == AudioProcessingStatus.ready
            assert refreshed.audio_trashed_at is None

        # Half two: an administrator sets a one-day cap. Nothing else changes.
        await _store_policy(
            KEY_AUDIO_RETENTION_POLICY,
            {"mode": TRASH, "days": 7, "max_mode": DAYS, "max_days": 1},
        )
        await _enforce_retention_async()

        async with AsyncSessionLocal() as db:
            refreshed = await db.get(Session, session_id)
            assert (
                refreshed.audio_processing_status == AudioProcessingStatus.trashed
            ), "the sweep read the stored override rather than the cap"
            assert refreshed.audio_trashed_at is not None
            # An expiring window is never itself destructive (#427): the bytes
            # go to the trash and wait out the grace.
            assert refreshed.audio_file_path == str(session_dir)
            # And the GM's stated preference is still on the row.
            stored = await db.get(Campaign, campaign.id)
            assert stored.audio_retention_mode == FOREVER
        assert session_dir.exists()
    finally:
        import shutil

        shutil.rmtree(session_dir, ignore_errors=True)
        await _clear_policies()
        if campaign is not None:
            await _cleanup(campaign.id, user.id)


@pytest.mark.parametrize(
    ("max_mode", "age_days", "goes"),
    [
        pytest.param(DAYS, 31, True, id="past the limit"),
        pytest.param(DAYS, 29, False, id="not there yet"),
        pytest.param(None, 400, False, id="no limit set"),
    ],
)
async def test_the_limit_reaches_a_recording_nobody_approved(
    engine, max_mode, age_days, goes
):
    """Binning on approval, and approval never comes (D414, #1590).

    The mode is shorter than any number of days, so the clamp leaves it alone.
    That must not let an unapproved recording outlive the instance's limit.
    """
    session_dir = _make_audio_dir()
    user = campaign = None
    processed = datetime.now(timezone.utc) - timedelta(days=age_days)
    try:
        async with AsyncSessionLocal() as db:
            user, campaign = await _seed_campaign(db, audio_retention_mode=TRASH)
            session = Session(
                campaign_id=campaign.id,
                title="Never Approved",
                scheduling_mode=SchedulingMode.direct,
                status=SessionStatus.completed,
                created_by=user.id,
                audio_file_path=str(session_dir),
                audio_processing_status=AudioProcessingStatus.ready,
                transcript="Said aloud.",
                transcript_updated_at=processed,
                audio_processed_at=processed,
            )
            db.add(session)
            await db.commit()
            session_id = session.id

        policy = {"mode": TRASH, "days": 7}
        if max_mode is not None:
            policy |= {"max_mode": max_mode, "max_days": 30}
        await _store_policy(KEY_AUDIO_RETENTION_POLICY, policy)
        await _enforce_retention_async()

        async with AsyncSessionLocal() as db:
            refreshed = await db.get(Session, session_id)
            if goes:
                assert (
                    refreshed.audio_processing_status == AudioProcessingStatus.trashed
                )
                assert refreshed.audio_trashed_at is not None
            else:
                assert refreshed.audio_processing_status == AudioProcessingStatus.ready
                assert refreshed.audio_trashed_at is None
            assert refreshed.audio_file_path == str(session_dir)
        # To the trash, never straight off the disk (#427).
        assert session_dir.exists()
    finally:
        import shutil

        shutil.rmtree(session_dir, ignore_errors=True)
        await _clear_policies()
        if campaign is not None:
            await _cleanup(campaign.id, user.id)


async def test_the_nightly_sweep_clears_a_transcript_the_cap_reaches(engine):
    """The transcript half: into the bin, out again if the cap is lifted, and
    destroyed only once the bin's grace has passed under a cap that still
    reaches it (#680)."""
    user = campaign = None
    try:
        async with AsyncSessionLocal() as db:
            user, campaign = await _seed_campaign(
                db,
                transcript_retention_mode=T_FOREVER,
                transcript_retention_months=900,
            )
            session = Session(
                campaign_id=campaign.id,
                title="Words Kept For Good",
                scheduling_mode=SchedulingMode.direct,
                status=SessionStatus.completed,
                created_by=user.id,
                transcript="Everything the party said.",
                summary="A summary, which survives.",
                transcript_updated_at=datetime.now(timezone.utc) - timedelta(days=400),
            )
            db.add(session)
            await db.commit()
            session_id = session.id

        await _clear_policies()
        await _enforce_retention_async()

        async with AsyncSessionLocal() as db:
            refreshed = await db.get(Session, session_id)
            assert refreshed.transcript == "Everything the party said."

        await _store_policy(
            KEY_TRANSCRIPT_RETENTION_POLICY,
            {
                "mode": T_FOREVER,
                "months": 12,
                "max_mode": MONTHS,
                "max_months": 1,
            },
        )
        await _enforce_retention_async()

        # The cap reaches it: binned, every word still there.
        async with AsyncSessionLocal() as db:
            refreshed = await db.get(Session, session_id)
            assert refreshed.transcript == "Everything the party said."
            assert refreshed.transcript_trashed_at is not None

        # The admin lifts the cap again: the next sweep lets it back out,
        # however long it has been in the bin. Nothing is destroyed under a
        # policy that says to keep it.
        await _clear_policies()
        async with AsyncSessionLocal() as db:
            refreshed = await db.get(Session, session_id)
            refreshed.transcript_trashed_at = datetime.now(timezone.utc) - timedelta(
                days=30
            )
            await db.commit()
        await _enforce_retention_async()
        async with AsyncSessionLocal() as db:
            refreshed = await db.get(Session, session_id)
            assert refreshed.transcript == "Everything the party said."
            assert refreshed.transcript_trashed_at is None

        # The cap comes back and stays: binned again with a fresh grace,
        # and destroyed once that grace has passed.
        await _store_policy(
            KEY_TRANSCRIPT_RETENTION_POLICY,
            {
                "mode": T_FOREVER,
                "months": 12,
                "max_mode": MONTHS,
                "max_months": 1,
            },
        )
        await _enforce_retention_async()
        async with AsyncSessionLocal() as db:
            refreshed = await db.get(Session, session_id)
            assert refreshed.transcript is not None
            assert refreshed.transcript_trashed_at is not None
            refreshed.transcript_trashed_at = datetime.now(timezone.utc) - timedelta(
                days=8
            )
            refreshed.transcript_deletion_warned_at = refreshed.transcript_trashed_at
            await db.commit()
        await _enforce_retention_async()

        async with AsyncSessionLocal() as db:
            refreshed = await db.get(Session, session_id)
            assert refreshed.transcript is None
            assert refreshed.transcript_trashed_at is None
            assert refreshed.summary == "A summary, which survives."
    finally:
        await _clear_policies()
        if campaign is not None:
            await _cleanup(campaign.id, user.id)


async def test_the_post_processing_step_never_obeys_any_cap_any_more(engine):
    """The success path binning nothing is now unconditional (#834).

    A tight cap of "bin it once approved" used to reach the success path too,
    through ``apply_post_processing_audio_retention``. That function is a
    documented no-op now — binning moved to the GM's approval and the nightly
    sweep, both of which already read the cap through
    ``get_effective_retention`` — so a fresh, unapproved recording stays
    ``ready`` here regardless of how tight the cap is.
    """
    from app.tasks.reminder_tasks import apply_post_processing_audio_retention

    session_dir = _make_audio_dir()
    user = campaign = None
    try:
        async with AsyncSessionLocal() as db:
            user, campaign = await _seed_campaign(db, audio_retention_mode=FOREVER)
            session = Session(
                campaign_id=campaign.id,
                title="Just Transcribed",
                scheduling_mode=SchedulingMode.direct,
                status=SessionStatus.completed,
                created_by=user.id,
                audio_file_path=str(session_dir),
                audio_processing_status=AudioProcessingStatus.ready,
            )
            db.add(session)
            await db.commit()

            await _store_policy(
                KEY_AUDIO_RETENTION_POLICY,
                {"mode": TRASH, "days": 7, "max_mode": TRASH},
            )

            trashed = await apply_post_processing_audio_retention(
                db, session, campaign, str(session_dir)
            )

            assert trashed is False
            assert session.audio_processing_status == AudioProcessingStatus.ready
        assert session_dir.exists()
    finally:
        import shutil

        shutil.rmtree(session_dir, ignore_errors=True)
        await _clear_policies()
        if campaign is not None:
            await _cleanup(campaign.id, user.id)


# ── 10. GET /admin/settings/retention/preview (IS-311's confirm) ──────────────
#
# The instance cap preview: which campaigns a *proposed* cap would cut, before
# it is saved (lane 9 B2, §3.2). Runs in the ordinary rolled-back transaction —
# nothing here writes through a Celery task, so the shared session the
# `admin_client` fixture reads is enough.


async def test_preview_lists_a_campaign_the_proposed_cap_would_newly_catch(
    admin_client: AsyncClient, campaign: Campaign, db
):
    # Today's default keeps audio for a year — a recording processed 100 days
    # ago is not caught by it.
    await settings_service.set_retention_defaults(
        db,
        audio_mode=DAYS,
        audio_days=365,
        transcript_mode=T_FOREVER,
        transcript_months=12,
    )
    old = datetime.now(timezone.utc) - timedelta(days=100)
    session = Session(
        campaign_id=campaign.id,
        title="Old Session",
        scheduling_mode=SchedulingMode.direct,
        status=SessionStatus.completed,
        created_by=campaign.owner_id,
        audio_file_path="/tmp/questboard-audio-test/old.wav",
        audio_processing_status=AudioProcessingStatus.ready,
        audio_processed_at=old,
    )
    db.add(session)
    await db.flush()

    resp = await admin_client.get(
        "/api/admin/settings/retention/preview",
        params={"max_audio_mode": DAYS, "max_audio_days": 30},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert len(body) == 1
    assert body[0]["campaign_id"] == str(campaign.id)
    assert body[0]["name"] == campaign.name
    assert body[0]["audio_sessions"] == 1
    assert body[0]["transcript_sessions"] == 0


async def test_preview_is_empty_when_the_proposed_cap_catches_nothing_new(
    admin_client: AsyncClient, campaign: Campaign, db
):
    resp = await admin_client.get(
        "/api/admin/settings/retention/preview",
        params={"max_audio_mode": FOREVER},
    )
    assert resp.status_code == 200
    assert resp.json() == []


async def test_preview_skips_a_trashed_campaign(
    admin_client: AsyncClient, campaign: Campaign, db
):
    """Nothing may touch a trashed campaign's audio while it can still be
    restored whole (#405) — the sweep skips it, and so does the preview."""
    await settings_service.set_retention_defaults(
        db,
        audio_mode=DAYS,
        audio_days=365,
        transcript_mode=T_FOREVER,
        transcript_months=12,
    )
    old = datetime.now(timezone.utc) - timedelta(days=100)
    session = Session(
        campaign_id=campaign.id,
        title="Old Session In A Trashed Campaign",
        scheduling_mode=SchedulingMode.direct,
        status=SessionStatus.completed,
        created_by=campaign.owner_id,
        audio_file_path="/tmp/questboard-audio-test/old.wav",
        audio_processing_status=AudioProcessingStatus.ready,
        audio_processed_at=old,
    )
    db.add(session)
    campaign.deleted_at = datetime.now(timezone.utc)
    await db.flush()

    resp = await admin_client.get(
        "/api/admin/settings/retention/preview",
        params={"max_audio_mode": DAYS, "max_audio_days": 30},
    )
    assert resp.status_code == 200
    assert resp.json() == []


async def test_preview_omitting_a_field_keeps_that_side_of_the_cap(
    admin_client: AsyncClient, campaign: Campaign, db
):
    """Each cap field follows PUT's own rule: omitted keeps what is stored."""
    await settings_service.set_retention_defaults(
        db,
        audio_mode=DAYS,
        audio_days=7,
        transcript_mode=T_FOREVER,
        transcript_months=12,
        max_audio_mode=DAYS,
        max_audio_days=30,
    )
    # Proposing a transcript cap alone must not disturb the stored audio cap,
    # so nothing here should be newly caught on the audio side.
    resp = await admin_client.get(
        "/api/admin/settings/retention/preview",
        params={"max_transcript_mode": MONTHS, "max_transcript_months": 6},
    )
    assert resp.status_code == 200
    assert resp.json() == []


async def test_preview_is_admin_only(gm_client: AsyncClient):
    resp = await gm_client.get("/api/admin/settings/retention/preview")
    assert resp.status_code == 403
