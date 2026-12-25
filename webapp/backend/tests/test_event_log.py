"""Everything that happened, timestamped, for whoever can read the summary (#568).

The summary is composed from at most 36 events (#600) so that "3-7 paragraphs"
and "represent every event" stop contradicting each other. That is only acceptable
because nothing is lost by it, and this endpoint is where the rest of them are.

Two properties matter here and neither is about formatting:

* **Only verified events.** A rejected beat's ``problems`` quote transcript
  content, which is why ``summarisation-runs`` is GM-only. This must never
  become a way round that.
* **Exactly the summary's audience.** ``build_session_response`` returns
  ``summary`` to every campaign member ungated — unlike ``transcript`` and
  ``beat_notes``, which it nulls for non-GMs. So the log is member-readable, and
  no wider: a non-member gets the 403 the session itself gives them.
"""

from app.models.campaign import CampaignMember, MemberRole
from app.services.summary_writer import SummarisationRecord
from app.services.beat_service import Beat, BeatValidation
from app.services.speaker_service import GM_LABEL, SpeakerIdentity
from app.tasks.recording_tasks import _persist_summarisation_run

IDENTITIES = [
    SpeakerIdentity(owner_id="1", label=GM_LABEL, role="gm", display_name="Ryan"),
    SpeakerIdentity(
        owner_id="2",
        label="Kira",
        role="player",
        display_name="ash",
        character_name="Kira",
        characters=("Kira",),
    ),
]


def _validation(
    summary,
    *,
    t=25,
    kind="decision",
    actors=("Kira",),
    problems=(),
    evidence=None,
):
    return BeatValidation(
        beat=Beat(
            t_start=t,
            t_end=t + 10,
            actors=tuple(actors),
            kind=kind,
            summary=summary,
            evidence=tuple(evidence) if evidence is not None else (t,),
        ),
        problems=tuple(problems),
    )


async def _record_run(db, session, validations):
    await _persist_summarisation_run(
        db,
        session,
        record=SummarisationRecord(
            validations=list(validations), extraction_passes=2, used_beats=True
        ),
        identities=IDENTITIES,
        model="gemma-4-26b",
    )
    await db.commit()


async def _add_player(db, campaign, player_user):
    db.add(
        CampaignMember(
            campaign_id=campaign.id, user_id=player_user.id, role=MemberRole.player
        )
    )
    await db.commit()


# ── What it returns ──────────────────────────────────────────────────────────


async def test_the_log_lists_every_verified_event_in_order(
    gm_client, db, confirmed_session
):
    await _record_run(
        db,
        confirmed_session,
        [
            _validation("Kira picked the crypt lock", t=195, kind="decision"),
            _validation("The amphora was a mimic", t=25, kind="reveal"),
            _validation("The party rode north", t=600, kind="travel"),
        ],
    )

    r = await gm_client.get(f"/api/sessions/{confirmed_session.id}/event-log")

    assert r.status_code == 200
    body = r.json()
    assert [event["summary"] for event in body["events"]] == [
        "The amphora was a mimic",
        "Kira picked the crypt lock",
        "The party rode north",
    ]
    assert [event["timestamp"] for event in body["events"]] == [
        "00:00:25",
        "00:03:15",
        "00:10:00",
    ]
    assert body["events"][0]["kind"] == "reveal"
    assert body["events"][0]["actors"] == ["Kira"]
    assert body["events"][0]["range_label"] == "00:00:25-00:00:35"
    assert body["run_id"] == str((await _latest_run_id(db, confirmed_session)))


async def _latest_run_id(db, session):
    from app.services import session_beat_service

    run = await session_beat_service.latest_run(db, session.id)
    return run.id


async def test_a_beat_the_validator_rejected_never_appears(
    gm_client, db, confirmed_session
):
    """The reason this can be shown to players at all.

    The rejected beat is still recorded and still visible with its reason on the
    GM-only run detail — it is flagged, not dropped (#333). It is just not in the
    log, because the log's audience cannot be shown why.
    """
    await _record_run(
        db,
        confirmed_session,
        [
            _validation("Kira disarmed the rune trap", t=25),
            _validation(
                "Kira fought a dragon",
                t=90,
                problems=("cites 07:00:00, which is not in the transcript",),
            ),
        ],
    )

    r = await gm_client.get(f"/api/sessions/{confirmed_session.id}/event-log")

    assert r.status_code == 200
    summaries = [event["summary"] for event in r.json()["events"]]
    assert summaries == ["Kira disarmed the rune trap"]
    # And nothing anywhere in the payload leaks the reason it was rejected.
    assert "not in the transcript" not in r.text


async def test_a_session_that_was_never_summarised_is_empty_not_an_error(
    gm_client, confirmed_session
):
    """No log at all is a fact about the session, not a failure.

    Every session summarised before beats were persisted lands here. A client
    that had to catch a rejection to learn it could not tell that apart from a
    request that went wrong, and would end up hiding the panel on a real error.
    """
    r = await gm_client.get(f"/api/sessions/{confirmed_session.id}/event-log")

    assert r.status_code == 200
    assert r.json() == {"run_id": None, "created_at": None, "events": []}


async def test_a_run_whose_every_beat_failed_reads_as_empty_too(
    gm_client, db, confirmed_session
):
    await _record_run(
        db,
        confirmed_session,
        [_validation("Kira fought a dragon", problems=("cites no transcript line",))],
    )

    r = await gm_client.get(f"/api/sessions/{confirmed_session.id}/event-log")

    assert r.status_code == 200
    assert r.json()["events"] == []
    # The run is still named: there *was* a summarisation, it just produced
    # nothing anyone could confirm, and that is different from no run at all.
    assert r.json()["run_id"] is not None


async def test_the_log_follows_the_newest_run(gm_client, db, confirmed_session):
    """Reprocessing appends a run rather than replacing one, and the log has to
    describe the summary on the session now — not the one it replaced."""
    await _record_run(db, confirmed_session, [_validation("The first reading", t=25)])
    await _record_run(db, confirmed_session, [_validation("The second reading", t=25)])

    r = await gm_client.get(f"/api/sessions/{confirmed_session.id}/event-log")

    assert [event["summary"] for event in r.json()["events"]] == ["The second reading"]


# ── Who can read it ──────────────────────────────────────────────────────────


async def test_a_player_reads_the_log_because_a_player_reads_the_summary(
    player_client, db, campaign, confirmed_session, player_user
):
    """The visibility rule, mirrored rather than invented.

    ``summary`` goes to every campaign member with no gate — not on GM role, not
    on ``content_approved_at``. The log is the same events in a scannable shape,
    so gating it more tightly would mean showing a player the prose about an
    event and withholding the line saying when it happened.
    """
    await _add_player(db, campaign, player_user)
    await _record_run(
        db, confirmed_session, [_validation("The amphora was a mimic", kind="reveal")]
    )

    r = await player_client.get(f"/api/sessions/{confirmed_session.id}/event-log")

    assert r.status_code == 200
    assert [event["summary"] for event in r.json()["events"]] == [
        "The amphora was a mimic"
    ]


async def test_someone_outside_the_campaign_cannot_read_it(
    player_client, db, confirmed_session
):
    """And no wider than the summary. ``player_user`` is not a member of this
    campaign here, so they get what the session detail gives them."""
    await _record_run(db, confirmed_session, [_validation("The amphora was a mimic")])

    r = await player_client.get(f"/api/sessions/{confirmed_session.id}/event-log")

    assert r.status_code == 403


async def test_an_unapproved_session_still_shows_its_log_to_a_player(
    player_client, db, campaign, confirmed_session, player_user
):
    """Pinning the decision, not just the behaviour.

    ``content_approved_at`` gates the Discord repost and the published quotes,
    not the API read of ``summary`` — so it must not gate this either. If someone
    later decides the summary should be withheld until approval, this fails and
    the two rules get changed together instead of drifting apart.
    """
    await _add_player(db, campaign, player_user)
    assert confirmed_session.content_approved_at is None
    await _record_run(db, confirmed_session, [_validation("The amphora was a mimic")])

    r = await player_client.get(f"/api/sessions/{confirmed_session.id}/event-log")

    assert r.status_code == 200
    assert r.json()["events"]
