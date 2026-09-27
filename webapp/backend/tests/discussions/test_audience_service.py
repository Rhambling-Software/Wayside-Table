"""The one audience definition (#593, lane 7): who is inside what.

Three ways to ask — :meth:`Viewer.can_see`, :meth:`Roster.members_of` and the
SQL :func:`sql_can_see` — and one rule. The expectations here are written out
by hand from the table in the service's docstring, not computed from the
service, so a change to the rule has to change this file too.
"""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy import select

from app.models.discussion import DiscussionAudiencePerson, DiscussionThread
from app.services import audience_service as aud
from app.services.audience_service import Audience, AudienceIn
from tests.discussions.world import PEOPLE, World


def _audiences(w: World) -> dict[str, Audience]:
    """Every kind, and every shape of ``chosen``."""
    c = w.characters
    return {
        "table": Audience("table"),
        "party": Audience("party"),
        "mine-priya": Audience("mine", user_id=w.id("priya")),
        "chosen-tomas": Audience("chosen", user_ids=frozenset({w.id("tomas")})),
        "chosen-wren": Audience(
            "chosen", character_ids=frozenset({c["Wren Halloway"].id})
        ),
        "chosen-old-bastian": Audience(
            "chosen", character_ids=frozenset({c["Old Bastian"].id})
        ),
        "chosen-ade-and-nix": Audience(
            "chosen",
            user_ids=frozenset({w.id("ade")}),
            character_ids=frozenset({c["Nix Tallow"].id}),
        ),
        "gm": Audience("gm"),
    }


#: Who, besides the GMs, is inside each audience. Written by hand.
EXPECTED = {
    "table": {"priya", "marcus", "tomas", "ines", "ade"},
    # Ines's only character is not active and Ade has none.
    "party": {"priya", "marcus", "tomas"},
    "mine-priya": {"priya"},
    "chosen-tomas": {"tomas"},
    "chosen-wren": {"marcus"},
    # A character that is not active still belongs to whoever plays it.
    "chosen-old-bastian": {"tomas"},
    "chosen-ade-and-nix": {"ade", "ines"},
    "gm": set(),
}


def _expected(key: str) -> set[str]:
    return EXPECTED[key] | {"dana", "joss"}


async def test_every_reader_of_every_audience(db, world):
    roster = await aud.load_roster(db, world.campaign.id)
    for key, audience in _audiences(world).items():
        for who in PEOPLE:
            viewer = roster.viewer(world.id(who))
            assert viewer.can_see(audience) == (who in _expected(key)), (key, who)
        assert roster.members_of(audience) == {
            world.id(who) for who in _expected(key)
        }, key


async def test_a_reader_across_campaigns_is_the_same_reader(db, world):
    """``viewers_for`` (Needs you, across campaigns) gives each campaign the
    same Viewer the roster does."""
    roster = await aud.load_roster(db, world.campaign.id)
    for who in PEOPLE:
        many = await aud.viewers_for(
            db, world.id(who), [world.campaign.id, world.other_campaign.id]
        )
        assert many[world.campaign.id] == roster.viewer(world.id(who)), who
    assert (await aud.viewers_for(db, world.id("kit"), [world.other_campaign.id]))[
        world.other_campaign.id
    ].is_gm


async def test_someone_outside_the_campaign_is_inside_nothing(db, world):
    roster = await aud.load_roster(db, world.campaign.id)
    kit = roster.viewer(world.id("kit"))
    assert not kit.is_member
    for audience in _audiences(world).values():
        assert not kit.can_see(audience)
    # Not even an audience that names them.
    assert not kit.can_see(Audience("chosen", user_ids=frozenset({world.id("kit")})))
    assert world.id("kit") not in roster.members_of(
        Audience("chosen", user_ids=frozenset({world.id("kit")}))
    )


async def test_an_intersection_is_every_audience_at_once(db, world):
    roster = await aud.load_roster(db, world.campaign.id)
    a = _audiences(world)
    both = roster.members_of(a["party"], a["chosen-ade-and-nix"])
    assert both == {world.id("dana"), world.id("joss")}
    assert roster.members_of(a["table"], None) == roster.members_of(a["table"])
    priya = roster.viewer(world.id("priya"))
    assert priya.can_see(a["table"], a["mine-priya"])
    assert not priya.can_see(a["mine-priya"], a["chosen-tomas"])


async def test_within_is_whether_the_inner_reaches_nobody_new(db, world):
    roster = await aud.load_roster(db, world.campaign.id)
    a = _audiences(world)
    assert roster.within(a["mine-priya"], a["table"])
    assert roster.within(a["gm"], a["mine-priya"])
    assert roster.within(a["chosen-wren"], a["party"])
    assert not roster.within(a["table"], a["mine-priya"])
    assert not roster.within(a["chosen-ade-and-nix"], a["party"])
    assert not roster.within(a["party"], a["chosen-tomas"])


async def test_membership_is_read_when_asked_not_when_written(db, world):
    """Ines picks up a character: she is in the party from then on, with no
    audience rewritten."""
    party = Audience("party")
    roster = await aud.load_roster(db, world.campaign.id)
    assert world.id("ines") not in roster.members_of(party)
    world.characters["Nix Tallow"].is_active = True
    await db.flush()
    roster = await aud.load_roster(db, world.campaign.id)
    assert world.id("ines") in roster.members_of(party)


# ── The SQL form agrees with the Python form ─────────────────────────────────


async def test_the_sql_predicate_is_the_same_rule(db, world):
    """One stored row per audience, then each reader's WHERE clause must pick
    exactly the rows :meth:`Viewer.can_see` says."""
    audiences = _audiences(world)
    rows: dict[uuid.UUID, str] = {}
    for key, audience in audiences.items():
        thread = DiscussionThread(
            campaign_id=world.campaign.id,
            kind="discussion",
            title=key,
            audience_kind=audience.kind,
            audience_user_id=audience.user_id,
        )
        db.add(thread)
        await db.flush()
        for uid in audience.user_ids:
            db.add(DiscussionAudiencePerson(thread_id=thread.id, user_id=uid))
        for cid in audience.character_ids:
            db.add(DiscussionAudiencePerson(thread_id=thread.id, character_id=cid))
        rows[thread.id] = key
    await db.flush()

    roster = await aud.load_roster(db, world.campaign.id)
    people = aud.PeopleTable(DiscussionAudiencePerson, "thread_id")
    for who in PEOPLE:
        viewer = roster.viewer(world.id(who))
        clause = aud.sql_can_see(
            viewer,
            kind=DiscussionThread.audience_kind,
            user_id=DiscussionThread.audience_user_id,
            party_id=DiscussionThread.audience_party_id,
            owner_id=DiscussionThread.id,
            people=people,
        )
        seen = set(
            (
                await db.execute(
                    select(DiscussionThread.id).where(
                        DiscussionThread.campaign_id == world.campaign.id, clause
                    )
                )
            ).scalars()
        )
        expected = {tid for tid, key in rows.items() if who in _expected(key)}
        assert seen == expected, who
        # And the Python form, asked of the same stored rows.
        assert expected == {
            tid for tid, key in rows.items() if viewer.can_see(audiences[key])
        }


# ── Choosing an audience ─────────────────────────────────────────────────────


async def test_a_player_chooses_from_their_four(db, world):
    roster = await aud.load_roster(db, world.campaign.id)
    priya = world.id("priya")
    for kind in ("table", "party", "mine"):
        assert (
            aud.from_wire(AudienceIn(kind=kind), roster, writer_id=priya).kind == kind
        )
    with pytest.raises(aud.AudienceError):
        aud.from_wire(AudienceIn(kind="gm"), roster, writer_id=priya)


async def test_a_gm_chooses_from_theirs(db, world):
    roster = await aud.load_roster(db, world.campaign.id)
    dana = world.id("dana")
    for kind in ("table", "party", "gm"):
        assert aud.from_wire(AudienceIn(kind=kind), roster, writer_id=dana).kind == kind
    with pytest.raises(aud.AudienceError):
        aud.from_wire(AudienceIn(kind="mine"), roster, writer_id=dana)


async def test_mine_is_the_writer_and_a_players_chosen_includes_them(db, world):
    roster = await aud.load_roster(db, world.campaign.id)
    priya = world.id("priya")
    mine = aud.from_wire(AudienceIn(kind="mine"), roster, writer_id=priya)
    assert mine.user_id == priya
    chosen = aud.from_wire(
        AudienceIn(kind="chosen", people=[{"user_id": world.id("tomas")}]),
        roster,
        writer_id=priya,
    )
    assert chosen.user_ids == {priya, world.id("tomas")}
    # A GM is inside anyway, so is not written in.
    by_gm = aud.from_wire(
        AudienceIn(
            kind="chosen",
            people=[{"character_id": world.characters["Wren Halloway"].id}],
            by="characters",
        ),
        roster,
        writer_id=world.id("dana"),
    )
    assert by_gm.user_ids == frozenset()
    assert by_gm.character_ids == {world.characters["Wren Halloway"].id}


async def test_what_cannot_be_chosen(db, world):
    roster = await aud.load_roster(db, world.campaign.id)
    dana, ade = world.id("dana"), world.id("ade")
    with pytest.raises(aud.AudienceError):  # someone outside the campaign
        aud.from_wire(
            AudienceIn(kind="chosen", people=[{"user_id": world.id("kit")}]),
            roster,
            writer_id=dana,
        )
    with pytest.raises(aud.AudienceError):  # a character of another campaign
        aud.from_wire(
            AudienceIn(kind="chosen", people=[{"character_id": uuid.uuid4()}]),
            roster,
            writer_id=dana,
        )
    with pytest.raises(aud.AudienceError):  # nobody but GMs
        aud.from_wire(
            AudienceIn(kind="chosen", people=[{"user_id": world.id("joss")}]),
            roster,
            writer_id=dana,
        )
    with pytest.raises(aud.AudienceError):  # people on a kind that names none
        aud.from_wire(
            AudienceIn(kind="table", people=[{"user_id": ade}]), roster, writer_id=dana
        )
    # Ade has no character, so "the party" would hide his own thread from him.
    with pytest.raises(aud.AudienceError):
        aud.from_wire(AudienceIn(kind="party"), roster, writer_id=ade)


def test_a_person_is_a_player_or_a_character():
    with pytest.raises(ValueError):
        AudienceIn(kind="chosen", people=[{}])
    with pytest.raises(ValueError):
        AudienceIn(
            kind="chosen",
            people=[{"user_id": str(uuid.uuid4()), "character_id": str(uuid.uuid4())}],
        )


async def test_the_wire_names_everyone_and_every_gm(db, world):
    """T10: the page names every GM, from ``gms``."""
    roster = await aud.load_roster(db, world.campaign.id)
    wren = world.characters["Wren Halloway"]
    wire = aud.to_wire(
        Audience(
            "chosen",
            user_ids=frozenset({world.id("tomas")}),
            character_ids=frozenset({wren.id}),
        ),
        roster,
    )
    assert wire["kind"] == "chosen"
    assert [p["name"] for p in wire["people"]] == ["Tomás", "Wren Halloway"]
    assert wire["people"][1]["played_by"]["name"] == "Marcus"
    assert [g["name"] for g in wire["gms"]] == ["Dana", "Joss"]
    assert wire["by"] == "players"
    mine = aud.to_wire(Audience("mine", user_id=world.id("priya")), roster)
    assert mine["user"]["name"] == "Priya"


# ── Two parties (lane 8 PR 3, D168) ──────────────────────────────────────────


async def _two_parties(db, world):
    """The main party, and the Tuesday Watch with Marcus's Wren moved into
    it."""
    from app.services import party_service

    main = await party_service.ensure_main_party(db, world.campaign.id)
    tuesday = await party_service.create_party(
        db, world.campaign.id, name="The Tuesday Watch"
    )
    await party_service.add_member(
        db,
        tuesday,
        character_id=world.characters["Wren Halloway"].id,
        left_reason="swapped",
    )
    return main, tuesday


#: Two parties, written by hand: who besides the GMs is in each.
EXPECTED_PARTIES = {
    "the party": {"priya", "tomas"},  # no party named: the main one
    "main": {"priya", "tomas"},
    "tuesday": {"marcus"},
}


async def test_the_party_names_one_party_three_ways(db, world):
    """``party`` with a party id is that party's current members; with none,
    the main party's — held equal in Python, in ``members_of``, in SQL and
    across campaigns."""
    main, tuesday = await _two_parties(db, world)
    audiences = {
        "the party": Audience("party"),
        "main": Audience("party", party_id=main.id),
        "tuesday": Audience("party", party_id=tuesday.id),
    }
    rows: dict[uuid.UUID, str] = {}
    for key, audience in audiences.items():
        thread = DiscussionThread(
            campaign_id=world.campaign.id,
            kind="discussion",
            title=key,
            audience_kind="party",
            audience_party_id=audience.party_id,
        )
        db.add(thread)
        await db.flush()
        rows[thread.id] = key
    roster = await aud.load_roster(db, world.campaign.id)
    people = aud.PeopleTable(DiscussionAudiencePerson, "thread_id")
    for who in PEOPLE:
        viewer = roster.viewer(world.id(who))
        for key, audience in audiences.items():
            inside = who != "kit" and (
                who in ("dana", "joss") or who in EXPECTED_PARTIES[key]
            )
            assert viewer.can_see(audience) == inside, (key, who)
            assert (world.id(who) in roster.members_of(audience)) == inside
        seen = set(
            (
                await db.execute(
                    select(DiscussionThread.id).where(
                        DiscussionThread.campaign_id == world.campaign.id,
                        aud.sql_can_see(
                            viewer,
                            kind=DiscussionThread.audience_kind,
                            user_id=DiscussionThread.audience_user_id,
                            party_id=DiscussionThread.audience_party_id,
                            owner_id=DiscussionThread.id,
                            people=people,
                        ),
                    )
                )
            ).scalars()
        )
        assert seen == {
            tid for tid, key in rows.items() if viewer.can_see(audiences[key])
        }, who
        many = await aud.viewers_for(db, world.id(who), [world.campaign.id])
        assert many[world.campaign.id] == viewer, who


async def test_a_party_audience_is_read_when_asked(db, world):
    """Wren dies: Marcus is outside the Tuesday Watch from then on, and a
    GM putting her back (the undo) puts him back in."""
    from app.services import party_service

    main, tuesday = await _two_parties(db, world)
    watch = Audience("party", party_id=tuesday.id)
    parties = await party_service.parties_out(db, world.campaign.id, world.id("dana"))
    member = next(m for m in parties[1]["members"] if m["current"])
    row = await party_service.get_member(db, tuesday, member["id"])
    await party_service.leave(db, row, campaign_id=world.campaign.id, reason="died")
    roster = await aud.load_roster(db, world.campaign.id)
    assert world.id("marcus") not in roster.members_of(watch)
    # She left every party: she isn't in the main one either.
    assert world.id("marcus") not in roster.members_of(Audience("party"))
    await party_service.update_member(
        db, row, campaign_id=world.campaign.id, fields={"current": True}
    )
    roster = await aud.load_roster(db, world.campaign.id)
    assert world.id("marcus") in roster.members_of(watch)


async def test_a_swap_keeps_the_record_and_the_party(db, world):
    """Tomás swaps Bastian Crowe for Old Bastian: Bastian leaves as
    ``swapped`` and Old Bastian joins the party Bastian was in, so Tomás
    stays in the party and the record says why."""
    from app.services import campaign_character_service, party_service

    await _two_parties(db, world)
    await campaign_character_service.set_active(
        db, world.campaign.id, world.id("tomas"), world.characters["Old Bastian"].id
    )
    roster = await aud.load_roster(db, world.campaign.id)
    assert world.id("tomas") in roster.members_of(Audience("party"))
    parties = await party_service.parties_out(db, world.campaign.id, world.id("dana"))
    rows = {
        m["character"]["name"]: m
        for m in parties[0]["members"]
        if m["kind"] == "character"
    }
    assert rows["Bastian Crowe"]["left"]["reason"] == "swapped"
    assert rows["Old Bastian"]["current"]
    assert rows["Old Bastian"]["joined"]["reason"] == "swapped"


async def test_choosing_the_party_names_it(db, world):
    main, tuesday = await _two_parties(db, world)
    roster = await aud.load_roster(db, world.campaign.id)
    dana = world.id("dana")
    # No party named: the main one, stored by id.
    chosen = aud.from_wire(AudienceIn(kind="party"), roster, writer_id=dana)
    assert chosen.party_id == main.id
    assert aud.to_wire(chosen, roster)["party"]["name"] == "The party"
    chosen = aud.from_wire(
        AudienceIn(kind="party", party_id=tuesday.id), roster, writer_id=dana
    )
    assert chosen.party_id == tuesday.id
    # A player outside the Tuesday Watch can't choose it: they couldn't see it.
    with pytest.raises(aud.AudienceError):
        aud.from_wire(
            AudienceIn(kind="party", party_id=tuesday.id),
            roster,
            writer_id=world.id("priya"),
        )
    with pytest.raises(aud.AudienceError):  # another campaign's party
        aud.from_wire(
            AudienceIn(kind="party", party_id=uuid.uuid4()), roster, writer_id=dana
        )
    with pytest.raises(aud.AudienceError):  # a party on a kind that names none
        aud.from_wire(
            AudienceIn(kind="table", party_id=main.id), roster, writer_id=dana
        )
