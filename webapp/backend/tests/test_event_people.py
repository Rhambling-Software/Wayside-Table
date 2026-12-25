"""A GM can change who was involved when rewording an event (#1190).

The people travel on the reword correction (``actors`` on a ``rewrite``), so the
tests are about the three promises the issue makes of it:

* it is saved and recorded like a reword (who, when), and refused where it makes
  no sense;
* it survives a recompose, including a recompose of a recompose, and the next
  summary is composed from the corrected people;
* the event log and the summary's anchors show the corrected people, with the
  model's list kept for the GM only;

and the picker that searches names for it, which is the GM's alone.
"""

import pytest
from sqlalchemy import select

from app.models.campaign import CampaignMember, MemberRole
from app.models.campaign_character import CampaignCharacter
from app.models.lore_entry import LoreEntry, LoreType
from app.models.session_pending_correction import SessionPendingCorrection
from app.services import session_beat_service
from app.tasks import recording_tasks
from tests.conformance.stubs import LlmFake, install_transport
from tests.test_summary_recompose import (
    DISARM,
    DRAGON,
    IRONROOT,
    LLAMACPP,
    PROSE,
    _beat_id,
    _compose_bodies,
    _run_job,
    _seed,
    _three_events,
)


def _url(session, suffix=""):
    return f"/api/sessions/{session.id}/pending-corrections{suffix}"


def _people_url(session):
    return f"/api/sessions/{session.id}/event-people"


def _reword(run, event, actors, summary=None):
    entry = {
        "beat_id": _beat_id(run, event),
        "action": "rewrite",
        "summary": summary or event,
    }
    if actors is not None:
        entry["actors"] = actors
    return entry


@pytest.fixture
def llm(monkeypatch):
    async def _config(db, campaign_id=None):
        return LLAMACPP

    monkeypatch.setattr("app.services.settings_service.get_llm_config", _config)
    return LLAMACPP


@pytest.fixture
def fanout(monkeypatch):
    monkeypatch.setattr(
        "app.services.summary_events.on_session_summary_available",
        lambda session_id, campaign_id, *, first_time: set(),
    )


@pytest.fixture
def queued(monkeypatch):
    calls = []
    monkeypatch.setattr(
        recording_tasks.recompose_session_summary,
        "delay",
        lambda *args: calls.append(args),
    )
    return calls


@pytest.fixture
def wire(monkeypatch):
    fake = LlmFake(provider="llamacpp", text=PROSE)
    install_transport(monkeypatch, fake.handler)
    return fake


def _line_with(body, text):
    prompt = body["messages"][1]["content"]
    return next(line for line in prompt.splitlines() if text in line)


# ── 1. Saving it: recorded like a reword, refused where it makes no sense ──────


async def test_the_people_are_saved_with_the_reword_and_say_who_and_when(
    gm_client, db, confirmed_session, gm_user
):
    run = await _seed(db, confirmed_session, _three_events())
    beat = _beat_id(run, DISARM)

    r = await gm_client.put(
        _url(confirmed_session, f"/{beat}"),
        json={
            "corrections": [
                {
                    "action": "rewrite",
                    "summary": DISARM,
                    "actors": ["  Mira ", "mira", "Bryn Coldhearth", ""],
                }
            ]
        },
    )

    assert r.status_code == 200, r.text
    (saved,) = r.json()["corrections"]
    # Trimmed, de-duplicated ignoring case, the first spelling kept.
    assert saved["actors"] == ["Mira", "Bryn Coldhearth"]
    assert saved["created_by"] == {"id": str(gm_user.id), "name": "Test GM"}
    assert saved["created_at"]
    (row,) = (await db.scalars(select(SessionPendingCorrection))).all()
    assert row.actors == ["Mira", "Bryn Coldhearth"] and row.created_by == gm_user.id


async def test_a_reword_that_leaves_the_people_out_leaves_them_unchanged(
    gm_client, db, confirmed_session
):
    run = await _seed(db, confirmed_session, _three_events())
    beat = _beat_id(run, DISARM)

    r = await gm_client.put(
        _url(confirmed_session, f"/{beat}"),
        json={"corrections": [{"action": "rewrite", "summary": "Kira did it."}]},
    )

    assert r.json()["corrections"][0]["actors"] is None


async def test_changing_only_the_people_is_a_saved_change(
    gm_client, db, confirmed_session
):
    run = await _seed(db, confirmed_session, _three_events())
    beat = _beat_id(run, DISARM)
    url = _url(confirmed_session, f"/{beat}")
    await gm_client.put(
        url,
        json={
            "corrections": [{"action": "rewrite", "summary": DISARM, "actors": ["A"]}]
        },
    )
    first = (await gm_client.get(_url(confirmed_session))).json()["corrections"][0]

    await gm_client.put(
        url,
        json={
            "corrections": [{"action": "rewrite", "summary": DISARM, "actors": ["B"]}]
        },
    )

    second = (await gm_client.get(_url(confirmed_session))).json()["corrections"][0]
    assert first["actors"] == ["A"] and second["actors"] == ["B"]
    assert second["updated_at"] >= first["updated_at"]


@pytest.mark.parametrize(
    "item, needle",
    [
        (
            {"action": "strike", "actors": ["Mira"]},
            "Only a reword sets who was involved",
        ),
        ({"action": "emphasise", "actors": []}, "Only a reword sets who was involved"),
        (
            {
                "action": "rewrite",
                "summary": "x",
                "actors": [f"P{i}" for i in range(13)],
            },
            "at most 12 people",
        ),
        (
            {"action": "rewrite", "summary": "x", "actors": ["N" * 101]},
            "at most 100 characters",
        ),
    ],
)
async def test_people_are_refused_where_they_make_no_sense(
    gm_client, db, confirmed_session, item, needle
):
    run = await _seed(db, confirmed_session, _three_events())
    r = await gm_client.put(
        _url(confirmed_session, f"/{_beat_id(run, DISARM)}"),
        json={"corrections": [item]},
    )

    assert r.status_code == 422
    assert needle in r.json()["detail"]
    assert (await db.scalars(select(SessionPendingCorrection))).all() == []


# ── 2. A recompose keeps them, and composes from them ──────────────────────────


async def test_a_recompose_keeps_the_corrected_people_and_composes_from_them(
    db, confirmed_session, gm_user, llm, fanout, wire
):
    run = await _seed(db, confirmed_session, _three_events())

    await _run_job(
        db,
        confirmed_session,
        run,
        [
            _reword(
                run, DISARM, ["Mira", "Bryn"], "Mira and Bryn disarmed the rune trap"
            )
        ],
        gm_user=gm_user,
    )

    new = await session_beat_service.latest_run(db, confirmed_session.id)
    beat = next(b for b in new.beats if b.gm_action == "rewritten")
    assert beat.actors == ["Mira", "Bryn"]
    assert beat.gm_original_actors == ["Kira"]
    assert beat.gm_original_summary == DISARM
    # Left alone: the events nobody touched keep the model's people.
    untouched = next(b for b in new.beats if b.summary == DRAGON)
    assert untouched.actors == ["GM"] and untouched.gm_original_actors is None
    # The run the model produced is as it was.
    source = await session_beat_service.get_run(db, confirmed_session.id, run.id)
    assert next(b for b in source.beats if b.summary == DISARM).actors == ["Kira"]
    # And the next summary was composed from the corrected people.
    bodies = _compose_bodies(wire)
    assert bodies
    for body in bodies:
        line = _line_with(body, "Mira and Bryn disarmed the rune trap")
        assert "Mira" in line and "Bryn" in line and "Kira" not in line


async def test_the_people_survive_a_recompose_of_a_recompose(
    db, confirmed_session, gm_user, llm, fanout, wire
):
    run = await _seed(db, confirmed_session, _three_events())
    await _run_job(
        db, confirmed_session, run, [_reword(run, DISARM, ["Mira"])], gm_user=gm_user
    )
    second = await session_beat_service.latest_run(db, confirmed_session.id)

    # A different event is corrected the second time; this one is carried.
    await _run_job(
        db,
        confirmed_session,
        second,
        [{"beat_id": _beat_id(second, DRAGON), "action": "emphasise"}],
        gm_user=gm_user,
        expected=second.id,
    )

    third = await session_beat_service.latest_run(db, confirmed_session.id)
    beat = next(b for b in third.beats if b.summary == DISARM)
    assert beat.actors == ["Mira"]
    # Still the model's own list, not the first GM's.
    assert beat.gm_original_actors == ["Kira"]


async def test_setting_the_people_back_to_the_models_is_no_change(
    db, confirmed_session, gm_user, llm, fanout, wire
):
    run = await _seed(db, confirmed_session, _three_events())
    await _run_job(
        db, confirmed_session, run, [_reword(run, DISARM, ["Mira"])], gm_user=gm_user
    )
    second = await session_beat_service.latest_run(db, confirmed_session.id)

    await _run_job(
        db,
        confirmed_session,
        second,
        [_reword(second, DISARM, ["kira"])],
        gm_user=gm_user,
        expected=second.id,
    )

    third = await session_beat_service.latest_run(db, confirmed_session.id)
    beat = next(b for b in third.beats if b.summary == DISARM)
    assert beat.actors == ["kira"] and beat.gm_original_actors is None


async def test_an_event_left_with_nobody_is_allowed(
    gm_client, db, confirmed_session, gm_user, llm, fanout, wire
):
    run = await _seed(db, confirmed_session, _three_events())
    saved = await gm_client.put(
        _url(confirmed_session, f"/{_beat_id(run, DISARM)}"),
        json={"corrections": [{"action": "rewrite", "summary": DISARM, "actors": []}]},
    )
    assert saved.status_code == 200, saved.text
    assert saved.json()["corrections"][0]["actors"] == []

    rows = (await db.scalars(select(SessionPendingCorrection))).all()
    await _run_job(
        db,
        confirmed_session,
        run,
        [
            {
                "beat_id": str(row.beat_id),
                "action": row.action,
                "summary": row.summary,
                "actors": row.actors,
            }
            for row in rows
        ],
        gm_user=gm_user,
    )

    new = await session_beat_service.latest_run(db, confirmed_session.id)
    beat = next(b for b in new.beats if b.gm_action == "rewritten")
    assert beat.actors == [] and beat.gm_original_actors == ["Kira"]
    # Said plainly to the composer, not left as a blank.
    assert "unclear" in _line_with(_compose_bodies(wire)[0], DISARM)


async def test_use_pending_hands_the_saved_people_to_the_job(
    gm_client, db, confirmed_session, gm_user, llm, fanout, wire, queued
):
    run = await _seed(db, confirmed_session, _three_events())
    await gm_client.put(
        _url(confirmed_session, f"/{_beat_id(run, DISARM)}"),
        json={
            "corrections": [
                {"action": "rewrite", "summary": DISARM, "actors": ["Mira"]}
            ]
        },
    )

    r = await gm_client.post(
        f"/api/sessions/{confirmed_session.id}/summarisation-runs/{run.id}/recompose",
        json={"use_pending": True},
    )

    assert r.status_code == 202, r.text
    (args,) = queued
    queued_corrections = args[2]
    assert queued_corrections[0]["actors"] == ["Mira"]
    await _run_job(db, confirmed_session, run, queued_corrections, gm_user=gm_user)
    new = await session_beat_service.latest_run(db, confirmed_session.id)
    assert next(b for b in new.beats if b.gm_action == "rewritten").actors == ["Mira"]


# ── 3. The event log and the anchors show them ─────────────────────────────────


async def test_the_event_log_and_the_anchors_show_the_corrected_people(
    gm_client, db, confirmed_session, gm_user, llm, fanout, wire
):
    run = await _seed(db, confirmed_session, _three_events())
    await _run_job(
        db, confirmed_session, run, [_reword(run, DISARM, ["Mira"])], gm_user=gm_user
    )

    log = (
        await gm_client.get(f"/api/sessions/{confirmed_session.id}/event-log")
    ).json()
    row = next(e for e in log["events"] if e["summary"] == DISARM)
    assert row["actors"] == ["Mira"]
    assert row["original_actors"] == ["Kira"]  # the GM's marker
    other = next(e for e in log["events"] if e["summary"] == DRAGON)
    assert other["original_actors"] is None

    runs = (
        await gm_client.get(f"/api/sessions/{confirmed_session.id}/summarisation-runs")
    ).json()
    newest = runs[0]
    anchor = next(a for a in newest["anchors"] if a["summary"] == DISARM)
    assert anchor["actors"] == ["Mira"]
    beat = next(b for b in newest["beats"] if b["summary"] == DISARM)
    assert beat["actors"] == ["Mira"] and beat["gm_original_actors"] == ["Kira"]


async def test_a_player_sees_the_corrected_people_and_never_the_models(
    player_client,
    db,
    campaign,
    confirmed_session,
    player_user,
    gm_user,
    llm,
    fanout,
    wire,
):
    db.add(
        CampaignMember(
            campaign_id=campaign.id, user_id=player_user.id, role=MemberRole.player
        )
    )
    await db.commit()
    run = await _seed(db, confirmed_session, _three_events())
    await _run_job(
        db, confirmed_session, run, [_reword(run, DISARM, ["Mira"])], gm_user=gm_user
    )

    log = (
        await player_client.get(f"/api/sessions/{confirmed_session.id}/event-log")
    ).json()

    row = next(e for e in log["events"] if e["summary"] == DISARM)
    assert row["actors"] == ["Mira"]
    assert row["original_actors"] is None


# ── 4. The picker ──────────────────────────────────────────────────────────────


async def _seed_people(db, campaign, player_user, gm_user):
    db.add(
        CampaignMember(
            campaign_id=campaign.id, user_id=player_user.id, role=MemberRole.player
        )
    )
    await db.flush()
    db.add(
        CampaignCharacter(
            campaign_id=campaign.id,
            user_id=player_user.id,
            name="Mira Vale",
            is_active=True,
        )
    )
    db.add_all(
        [
            LoreEntry(
                campaign_id=campaign.id,
                entry_type=LoreType.npc,
                title="Old Marrow",
                body="x",
            ),
            LoreEntry(
                campaign_id=campaign.id,
                entry_type=LoreType.npc,
                title="Secret Miller",
                body="x",
                audience_kind="gm",
            ),
            LoreEntry(
                campaign_id=campaign.id,
                entry_type=LoreType.settlement,
                title="Marrow Keep",
                body="x",
            ),
        ]
    )
    await db.commit()


async def test_the_picker_lists_characters_and_members_then_npc_pages(
    gm_client, db, campaign, confirmed_session, player_user, gm_user
):
    await _seed_people(db, campaign, player_user, gm_user)

    r = await gm_client.get(_people_url(confirmed_session))

    assert r.status_code == 200, r.text
    people = r.json()["people"]
    assert [(p["kind"], p["name"]) for p in people] == [
        ("character", "Mira Vale"),
        ("member", "Test GM"),
        ("member", "Test Player"),
        ("npc", "Old Marrow"),
    ]
    assert people[0]["detail"] == "played by Test Player"
    # A page for the GM alone, and anything that is not an NPC, is not offered.
    assert "Secret Miller" not in {p["name"] for p in people}
    assert "Marrow Keep" not in {p["name"] for p in people}


async def test_the_picker_searches_by_substring_ignoring_case(
    gm_client, db, campaign, confirmed_session, player_user, gm_user
):
    await _seed_people(db, campaign, player_user, gm_user)

    r = await gm_client.get(_people_url(confirmed_session), params={"q": "MARR"})
    assert [p["name"] for p in r.json()["people"]] == ["Old Marrow"]

    r = await gm_client.get(_people_url(confirmed_session), params={"q": "player"})
    assert [p["name"] for p in r.json()["people"]] == ["Test Player"]

    r = await gm_client.get(_people_url(confirmed_session), params={"q": "100%"})
    assert r.json()["people"] == []


async def test_a_player_cannot_search_the_picker(
    player_client, db, campaign, confirmed_session, player_user, gm_user
):
    await _seed_people(db, campaign, player_user, gm_user)
    assert (await player_client.get(_people_url(confirmed_session))).status_code == 403


async def test_a_stranger_cannot_search_the_picker(player_client, confirmed_session):
    assert (await player_client.get(_people_url(confirmed_session))).status_code == 403


async def test_a_player_cannot_set_people(
    player_client, db, campaign, confirmed_session, player_user
):
    db.add(
        CampaignMember(
            campaign_id=campaign.id, user_id=player_user.id, role=MemberRole.player
        )
    )
    await db.commit()
    run = await _seed(db, confirmed_session, _three_events())

    r = await player_client.put(
        _url(confirmed_session, f"/{_beat_id(run, IRONROOT)}"),
        json={"corrections": [{"action": "rewrite", "summary": "x", "actors": ["A"]}]},
    )

    assert r.status_code == 403
    assert (await db.scalars(select(SessionPendingCorrection))).all() == []
