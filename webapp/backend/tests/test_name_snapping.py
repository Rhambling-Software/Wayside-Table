"""The names a GM says the transcriber gets wrong are corrected (#579).

Five layers, for five separate claims:

1. **The rules** — ``snap_names`` is pure, so whole-word matching, the
   possessive, longest-alias-first and the words it must *not* touch are
   asserted directly on segment lists rather than inferred from a pipeline run.
2. **The map** — which aliases are allowed to become corrections at all, since
   an alias that collides with a real name would rewrite somebody else's lines.
3. **The API** — every validation rule, through the endpoint a GM uses, because
   the rules only protect anything if they are enforced where the list is typed.
4. **The seam** — one run through ``process_audio``, showing the merged
   transcript carries the real name and the count reached the run record.
5. **The migration** — the tip of the chain, and the shape of the two columns.

The lines here are invented table talk. "Viq" and "Idani" are the names from the
session that motivated #579 and nothing else about it is reproduced.
"""

import json
import types
import uuid
from pathlib import Path

import pytest
from httpx import AsyncClient

from app.models.campaign import Campaign
from app.models.campaign_character import CampaignCharacter
from app.models.session import (
    AudioProcessingStatus,
    SchedulingMode,
    Session,
    SessionStatus,
)
from app.models.user import User
from app.services import session_beat_service
from app.services.summary_writer import SummarisationRecord
from app.services.transcript_filter import snap_names
from app.services.speaker_service import SpeakerIdentity
from app.services.vocabulary_service import (
    build_alias_map,
    campaign_character_aliases,
    campaign_vocabulary,
)
from app.tasks.recording_tasks import (
    _persist_summarisation_run,
    resolve_character_aliases,
)
from tests.fake_redis import install_fake_redis

VIQ = {"Vic": "Viq", "Vick": "Viq", "Nick": "Viq"}


def _seg(text, *, start=10.0, speaker="Kira", owner="222", **extra):
    """One segment in the shape ``merge_attributed_transcript`` documents."""
    return {
        "start": start,
        "end": start + 2.0,
        "text": text,
        "speaker": speaker,
        "track_owner_id": owner,
        **extra,
    }


def _texts(segments):
    return [s["text"] for s in segments]


# ── 1. The rules ──────────────────────────────────────────────────────────────


def test_a_misspelling_becomes_the_name_and_is_counted():
    snapped, counts = snap_names([_seg("Vic opens the ledger.")], VIQ)

    assert _texts(snapped) == ["Viq opens the ledger."]
    assert counts == {"Viq": 1}


def test_matching_ignores_case_and_the_replacement_does_not():
    """Whisper decides capitalisation by sentence position, not by what it heard.

    So the match has to ignore case, and the replacement must not: a name has
    one correct spelling, and inferring another from where the word landed in
    the sentence is how "Viq" became "Vic" in the first place.
    """
    snapped, counts = snap_names(
        [_seg("vic went first, then VICK, then Nick.")],
        VIQ,
    )

    assert _texts(snapped) == ["Viq went first, then Viq, then Viq."]
    assert counts == {"Viq": 3}


def test_the_possessive_comes_along():
    """ "Vic's" is Viq's, and nothing in the alias list has to say so.

    The word boundary is ``(?!\\w)`` rather than ``\\b``, so an apostrophe ends
    the match and the possessive falls out of the same rule that protects
    "Victor".
    """
    snapped, counts = snap_names([_seg("That is Vic's ledger, not Vick's.")], VIQ)

    assert _texts(snapped) == ["That is Viq's ledger, not Viq's."]
    assert counts == {"Viq": 2}


def test_a_longer_word_that_merely_starts_with_an_alias_is_left_alone():
    """ "Victor" is not "Vic", and a rule that thought so would be unusable."""
    snapped, counts = snap_names(
        [_seg("Victor and Vicky met Vic at the gate.")],
        VIQ,
    )

    assert _texts(snapped) == ["Victor and Vicky met Viq at the gate."]
    assert counts == {"Viq": 1}


def test_punctuation_around_the_word_survives():
    snapped, _counts = snap_names(
        [_seg('"Vic!" she shouted. (Vic, again.) — Vic?')],
        VIQ,
    )

    assert _texts(snapped) == ['"Viq!" she shouted. (Viq, again.) — Viq?']


def test_the_longest_alias_wins():
    """Alternation takes the first branch that matches, so the order is the rule.

    Without the sort, "Vic" would match inside "Vic Toria" and leave " Toria"
    stranded — a correction that produced a name nobody has.
    """
    aliases = {"Vic": "Viq", "Vic Toria": "Victoria"}

    snapped, counts = snap_names([_seg("Vic Toria spoke, then Vic.")], aliases)

    assert _texts(snapped) == ["Victoria spoke, then Viq."]
    assert counts == {"Victoria": 1, "Viq": 1}


def test_more_than_one_character_is_corrected_in_one_pass():
    aliases = {"Vic": "Viq", "Adani": "Idani", "Dani": "Idani"}

    snapped, counts = snap_names(
        [
            _seg("Adani, hold the door.", speaker="Kira"),
            _seg("Vic is already through.", start=20.0, speaker="Wren"),
            _seg("Dani!", start=30.0, speaker="Kira"),
        ],
        aliases,
    )

    assert _texts(snapped) == [
        "Idani, hold the door.",
        "Viq is already through.",
        "Idani!",
    ]
    assert counts == {"Idani": 2, "Viq": 1}


def test_every_track_is_corrected_not_only_the_character_s_own():
    """Players say each other's characters' names, constantly.

    The mention that decides whether a beat about Viq is supported is usually
    somebody else saying it, so a snap that ran only on Viq's own track would
    miss the ones that matter most.
    """
    segments = [
        _seg("Vic, behind you.", speaker="Kira", owner="1"),
        _seg("I have Vic covered.", start=20.0, speaker="Wren", owner="2"),
    ]

    snapped, counts = snap_names(segments, VIQ)

    assert _texts(snapped) == ["Viq, behind you.", "I have Viq covered."]
    assert counts == {"Viq": 2}


def test_an_empty_alias_map_is_a_no_op():
    """The state of nearly every campaign, and it must cost nothing."""
    segments = [_seg("Vic opens the ledger."), _seg("Victor waits.", start=20.0)]

    snapped, counts = snap_names(segments, {})

    assert _texts(snapped) == _texts(segments)
    assert counts == {}


def test_the_segments_handed_in_are_not_mutated():
    """The caller's list is evidence of what the transcriber returned.

    Every other reader of a segment list in this pipeline is handed the dicts
    the transcriber produced; a step that edited them in place would make "what
    did the ASR say" unanswerable a line later.
    """
    original = _seg("Vic opens the ledger.")
    before = dict(original)

    snapped, _counts = snap_names([original], VIQ)

    assert original == before
    assert snapped[0] is not original


def test_everything_but_the_text_is_carried_through_unchanged():
    segment = _seg(
        "Vic opens the ledger.",
        start=41.5,
        speaker="Wren",
        owner="909",
        no_speech_prob=0.02,
    )

    snapped, _counts = snap_names([segment], VIQ)

    assert snapped[0]["start"] == 41.5
    assert snapped[0]["end"] == 43.5
    assert snapped[0]["speaker"] == "Wren"
    assert snapped[0]["track_owner_id"] == "909"
    assert snapped[0]["no_speech_prob"] == 0.02


def test_word_timings_keep_their_times_and_do_not_double_the_count():
    """The word list is corrected, but it is not a second set of mentions.

    ``start``/``end`` are measured or estimated timings and a spelling
    correction says nothing about either — and the same mention appears in both
    the segment text and its words, so counting both would double every figure a
    GM reads.
    """
    segment = _seg(
        "Vic opens the ledger.",
        words=[
            {"word": "Vic", "text": "Vic", "start": 10.0, "end": 10.4},
            {"text": "opens", "start": 10.4, "end": 10.9},
        ],
    )

    snapped, counts = snap_names([segment], VIQ)

    assert snapped[0]["words"][0]["text"] == "Viq"
    assert snapped[0]["words"][0]["start"] == 10.0
    assert snapped[0]["words"][0]["end"] == 10.4
    # The provider's own key, untouched: this step owns ``text`` and nothing else.
    assert snapped[0]["words"][0]["word"] == "Vic"
    assert counts == {"Viq": 1}
    assert segment["words"][0]["text"] == "Vic"


def test_a_segment_without_words_or_text_is_survivable():
    """A provider that returns neither must not be the thing that raises here."""
    snapped, counts = snap_names(
        [{"start": 1.0, "end": 2.0, "speaker": "Kira"}, _seg("", start=5.0)],
        VIQ,
    )

    assert len(snapped) == 2
    assert counts == {}


def test_an_alias_that_is_already_the_name_is_corrected_but_not_counted():
    """Defensive: the map builder drops these, and the count must not claim work.

    ``name_snaps`` is read as "how often the transcriber got this wrong". A
    self-mapping alias that counted itself would make a name the ASR always got
    right look like the worst one in the campaign.
    """
    snapped, counts = snap_names([_seg("Viq opens the ledger.")], {"Viq": "Viq"})

    assert _texts(snapped) == ["Viq opens the ledger."]
    assert counts == {}


# ── 2. The alias map ──────────────────────────────────────────────────────────


def test_an_alias_that_is_somebody_else_s_name_is_dropped():
    """The API refuses to store one, and a later rename can create one anyway.

    Rewriting every mention of Wyatt to Idani is far worse than leaving "Adani"
    in the transcript, so the map is the second place this is stopped.
    """
    aliases = build_alias_map([("Idani", ["Adani", "Wyatt"]), ("Wyatt", [])])

    assert aliases == {"Adani": "Idani"}


def test_an_alias_two_characters_claim_is_dropped_for_both():
    """ "Dani" for both Idani and Danica is a question the data cannot answer.

    Guessing attributes one player's lines to another's character — the failure
    this feature exists to fix, inverted. Neither claim wins, because which
    character was created first is not evidence.
    """
    aliases = build_alias_map([("Idani", ["Dani", "Adani"]), ("Danica", ["Dani"])])

    assert aliases == {"Adani": "Idani"}


def test_aliases_are_normalised_the_way_the_schema_stored_them():
    """A stray double space would otherwise be an alias that matches nothing.

    Case is kept, because matching ignores it and the stored spelling only has
    to be legible to whoever typed it.
    """
    aliases = build_alias_map([("Viq", ["  Vic  Toria ", "VICK"])])

    assert aliases == {"Vic Toria": "Viq", "VICK": "Viq"}


def test_a_character_with_no_listed_misspellings_contributes_nothing():
    assert build_alias_map([("Viq", None), ("Idani", [])]) == {}


async def test_the_map_reads_every_character_active_or_not(
    db, campaign: Campaign, gm_user: User
):
    """An absent player's character is still a name the table says.

    It is also the name least likely to be transcribed right, because nobody on
    the call is saying it about themselves.
    """
    db.add_all(
        [
            CampaignCharacter(
                campaign_id=campaign.id,
                user_id=gm_user.id,
                name="Viquilonto",
                heard_as=["Vic", "Vick"],
                is_active=True,
                position=0,
            ),
            CampaignCharacter(
                campaign_id=campaign.id,
                user_id=gm_user.id,
                name="Idani",
                heard_as=["Adani"],
                is_active=False,
                position=1,
            ),
        ]
    )
    await db.flush()

    aliases = await campaign_character_aliases(db, campaign.id)

    assert aliases == {"Vic": "Viquilonto", "Vick": "Viquilonto", "Adani": "Idani"}


async def test_an_unreadable_campaign_costs_the_correction_not_the_recording():
    """An empty map is the behaviour of every release before this one.

    Which is the whole argument for swallowing the error: a query against the
    campaign must not be the thing that fails a session that has already been
    recorded and transcribed.
    """

    class Broken:
        async def execute(self, *a, **k):
            raise RuntimeError("the character query failed")

    assert await resolve_character_aliases(Broken(), uuid.uuid4()) == {}


# ── 3. The vocabulary ─────────────────────────────────────────────────────────


async def test_the_misspellings_go_to_the_transcriber_behind_the_real_names(
    db, campaign: Campaign, gm_user: User
):
    """Sending the wrong spelling looks backwards and is the point (#579).

    The snap can only correct a spelling it was told to expect, so what it needs
    from the decoder is a *consistent* wrong answer. The alias tier is behind
    every character and every wiki title, so it is first to go under truncation
    and never costs the real name its place.
    """
    db.add(
        CampaignCharacter(
            campaign_id=campaign.id,
            user_id=gm_user.id,
            name="Viquilonto",
            heard_as=["Vick"],
            is_active=True,
            position=0,
        )
    )
    await db.flush()

    terms = await campaign_vocabulary(db, campaign.id, limit=100)

    assert "Viquilonto" in terms
    assert "Vick" in terms
    assert terms.index("Viquilonto") < terms.index("Vick")


# ── 4. The API ────────────────────────────────────────────────────────────────


def _base(campaign_id, user_id) -> str:
    return f"/api/campaigns/{campaign_id}/members/{user_id}/characters"


async def test_heard_as_round_trips_on_create_and_update(
    gm_client: AsyncClient, campaign_with_player: Campaign, player_user: User
):
    base = _base(campaign_with_player.id, player_user.id)

    created = await gm_client.post(
        base, json={"name": "Viquilonto", "heard_as": ["Vic", " Vick ", "Nick"]}
    )
    assert created.status_code == 201
    # Trimmed on the way in, spelling otherwise untouched.
    assert created.json()["heard_as"] == ["Vic", "Vick", "Nick"]

    character_id = created.json()["id"]
    updated = await gm_client.patch(
        f"{base}/{character_id}", json={"heard_as": ["Vic", "Vick"]}
    )
    assert updated.status_code == 200
    assert updated.json()["heard_as"] == ["Vic", "Vick"]

    listed = await gm_client.get(base)
    assert listed.json()[0]["heard_as"] == ["Vic", "Vick"]


async def test_a_character_created_without_a_list_has_an_empty_one(
    gm_client: AsyncClient, campaign_with_player: Campaign, player_user: User
):
    """``[]``, never null: "nothing is misheard" is a fact, not a missing value."""
    created = await gm_client.post(
        _base(campaign_with_player.id, player_user.id), json={"name": "Kira"}
    )

    assert created.status_code == 201
    assert created.json()["heard_as"] == []


async def test_an_empty_list_clears_it_and_an_absent_one_leaves_it_alone(
    gm_client: AsyncClient, campaign_with_player: Campaign, player_user: User
):
    """The column is NOT NULL, so ``[]`` is the only way to say "none".

    Which leaves null free to mean "not changing this" — the state a client that
    sends every field on every PATCH would otherwise wipe the list from.
    """
    base = _base(campaign_with_player.id, player_user.id)
    character_id = (
        await gm_client.post(base, json={"name": "Viq", "heard_as": ["Vic"]})
    ).json()["id"]

    renamed = await gm_client.patch(
        f"{base}/{character_id}", json={"pronouns": "they/them"}
    )
    assert renamed.json()["heard_as"] == ["Vic"]

    nulled = await gm_client.patch(f"{base}/{character_id}", json={"heard_as": None})
    assert nulled.json()["heard_as"] == ["Vic"]

    cleared = await gm_client.patch(f"{base}/{character_id}", json={"heard_as": []})
    assert cleared.json()["heard_as"] == []


async def test_a_player_may_list_their_own_character_s_misspellings(
    player_client: AsyncClient, campaign_with_player: Campaign, player_user: User
):
    """Not a GM-only field, unlike the wiki link.

    What the transcriber mishears a name as is a property of the recording, and
    the player is as well placed to notice it as anybody.
    """
    created = await player_client.post(
        _base(campaign_with_player.id, player_user.id),
        json={"name": "Viquilonto", "heard_as": ["Vic"]},
    )

    assert created.status_code == 201
    assert created.json()["heard_as"] == ["Vic"]


@pytest.mark.parametrize(
    "heard_as",
    [
        pytest.param(["Vic"] * 21, id="more than twenty"),
        pytest.param(["Vic", "   "], id="blank after trimming"),
        pytest.param(["V" * 51], id="longer than fifty characters"),
        pytest.param(["Vic", "vic"], id="the same alias twice, in another case"),
    ],
)
async def test_a_list_that_cannot_be_stored_is_refused_at_the_boundary(
    gm_client: AsyncClient,
    campaign_with_player: Campaign,
    player_user: User,
    heard_as,
):
    """422: these are judged from the request body alone."""
    resp = await gm_client.post(
        _base(campaign_with_player.id, player_user.id),
        json={"name": "Viquilonto", "heard_as": heard_as},
    )

    assert resp.status_code == 422


async def test_a_character_may_not_be_heard_as_its_own_name(
    gm_client: AsyncClient, campaign_with_player: Campaign, player_user: User
):
    """A no-op that would still be counted, so the count would stop meaning anything."""
    resp = await gm_client.post(
        _base(campaign_with_player.id, player_user.id),
        json={"name": "Viquilonto", "heard_as": ["viquilonto"]},
    )

    assert resp.status_code == 400
    assert "own name" in resp.json()["detail"]


async def test_another_character_s_name_is_refused(
    gm_client: AsyncClient,
    campaign_with_player: Campaign,
    player_user: User,
    gm_user: User,
):
    """A GM typing "Wyatt" as a misspelling of Idani is a mistake, not a rule.

    Honouring it would rewrite every line that mentions Wyatt — including the
    evidence that decides whether a beat about Wyatt is supported.
    """
    await gm_client.post(
        _base(campaign_with_player.id, gm_user.id), json={"name": "Wyatt"}
    )

    resp = await gm_client.post(
        _base(campaign_with_player.id, player_user.id),
        json={"name": "Idani", "heard_as": ["Adani", "wyatt"]},
    )

    assert resp.status_code == 400
    assert "Wyatt" in resp.json()["detail"]


async def test_the_collision_check_uses_the_name_the_update_is_setting(
    gm_client: AsyncClient, campaign_with_player: Campaign, player_user: User
):
    """Rename and list in one PATCH, and the alias is checked against the new name.

    Checking the old one would let a single request leave an alias pointing at
    its own character.
    """
    base = _base(campaign_with_player.id, player_user.id)
    character_id = (await gm_client.post(base, json={"name": "Viq"})).json()["id"]

    resp = await gm_client.patch(
        f"{base}/{character_id}", json={"name": "Vic", "heard_as": ["Vic"]}
    )

    assert resp.status_code == 400
    assert "own name" in resp.json()["detail"]


# ── 4b. The reverse direction: a name against other characters' aliases (#634) ─


async def _idani_heard_as_wyatt(gm_client, campaign, player_user) -> None:
    resp = await gm_client.post(
        _base(campaign.id, player_user.id),
        json={"name": "Idani", "heard_as": ["Wyatt"]},
    )
    assert resp.status_code == 201, resp.text


async def test_a_new_character_named_for_another_s_alias_is_refused(
    gm_client: AsyncClient,
    campaign_with_player: Campaign,
    player_user: User,
    gm_user: User,
):
    """The issue's ordering: Idani heard as Wyatt, then a character called Wyatt."""
    await _idani_heard_as_wyatt(gm_client, campaign_with_player, player_user)

    resp = await gm_client.post(
        _base(campaign_with_player.id, gm_user.id), json={"name": "Wyatt"}
    )

    assert resp.status_code == 400
    detail = resp.json()["detail"]
    assert "Wyatt" in detail and "Idani" in detail
    assert "cannot be another character's name" in detail


async def test_the_name_check_folds_case_and_whitespace(
    gm_client: AsyncClient,
    campaign_with_player: Campaign,
    player_user: User,
    gm_user: User,
):
    await gm_client.post(
        _base(campaign_with_player.id, player_user.id),
        json={"name": "Vic", "heard_as": ["Vic  Toria"]},
    )
    for variant in ("vic toria", "  VIC TORIA ", "Vic	Toria"):
        resp = await gm_client.post(
            _base(campaign_with_player.id, gm_user.id), json={"name": variant}
        )
        assert resp.status_code == 400, variant
        assert "Vic" in resp.json()["detail"]


async def test_renaming_onto_another_s_alias_is_refused(
    gm_client: AsyncClient,
    campaign_with_player: Campaign,
    player_user: User,
    gm_user: User,
):
    await _idani_heard_as_wyatt(gm_client, campaign_with_player, player_user)
    base = _base(campaign_with_player.id, gm_user.id)
    character_id = (await gm_client.post(base, json={"name": "Kira"})).json()["id"]

    resp = await gm_client.patch(f"{base}/{character_id}", json={"name": "wyatt"})

    assert resp.status_code == 400
    assert "Idani" in resp.json()["detail"]


async def test_a_character_may_take_a_name_it_is_itself_heard_as(
    gm_client: AsyncClient, campaign_with_player: Campaign, player_user: User
):
    """Its own aliases do not count: only another character's can be confused."""
    base = _base(campaign_with_player.id, player_user.id)
    character_id = (
        await gm_client.post(base, json={"name": "Idani", "heard_as": ["Wyatt"]})
    ).json()["id"]

    # The alias has to go in the same PATCH, or the new name would be its own.
    resp = await gm_client.patch(
        f"{base}/{character_id}", json={"name": "Wyatt", "heard_as": []}
    )
    assert resp.status_code == 200, resp.text

    # And without clearing it, the rename itself is allowed by this check.
    other_id = (
        await gm_client.post(base, json={"name": "Odd", "heard_as": ["Odo"]})
    ).json()["id"]
    resp = await gm_client.patch(f"{base}/{other_id}", json={"name": "Odo"})
    assert resp.status_code == 200, resp.text


async def test_another_campaign_s_alias_does_not_block_a_name(
    gm_client: AsyncClient,
    campaign_with_player: Campaign,
    player_user: User,
    gm_user: User,
    db,
):
    await _idani_heard_as_wyatt(gm_client, campaign_with_player, player_user)
    elsewhere = Campaign(name="Elsewhere", game_system="D&D 5e", owner_id=gm_user.id)
    db.add(elsewhere)
    await db.flush()
    from app.models.campaign import CampaignMember, MemberRole

    db.add(
        CampaignMember(campaign_id=elsewhere.id, user_id=gm_user.id, role=MemberRole.gm)
    )
    await db.flush()

    resp = await gm_client.post(_base(elsewhere.id, gm_user.id), json={"name": "Wyatt"})

    assert resp.status_code == 201, resp.text


async def test_the_legacy_member_patch_refuses_a_name_that_is_an_alias(
    gm_client: AsyncClient,
    campaign_with_player: Campaign,
    player_user: User,
    gm_user: User,
):
    """``PATCH /members/{id}`` with ``character_name`` creates or renames."""
    await _idani_heard_as_wyatt(gm_client, campaign_with_player, player_user)

    resp = await gm_client.patch(
        f"/api/campaigns/{campaign_with_player.id}/members/{gm_user.id}",
        json={"character_name": "Wyatt"},
    )

    assert resp.status_code == 422
    assert "Idani" in resp.json()["detail"]


async def test_claiming_a_stub_named_for_another_s_alias_is_refused(
    gm_client: AsyncClient,
    campaign_with_player: Campaign,
    player_user: User,
    gm_user: User,
    db,
):
    """Import never refuses; the claim is where a stub becomes a character."""
    from app.models.campaign import MemberRole
    from app.models.unlinked_member import UnlinkedMember

    await _idani_heard_as_wyatt(gm_client, campaign_with_player, player_user)
    third = User(
        email="third@example.com",
        display_name="Third",
        oidc_sub="third-sub-634",
        oidc_issuer="http://test-issuer",
    )
    db.add(third)
    await db.flush()
    stub = UnlinkedMember(
        campaign_id=campaign_with_player.id,
        display_name="Imported",
        role=MemberRole.player,
        character_name="Wyatt",
    )
    db.add(stub)
    await db.flush()

    resp = await gm_client.post(
        f"/api/campaigns/{campaign_with_player.id}/unlinked-members/{stub.id}/assign",
        json={"user_id": str(third.id)},
    )

    assert resp.status_code >= 400 and resp.status_code < 500, resp.text
    assert "Idani" in resp.json()["detail"]


# ── 5. Through process_audio's seam ───────────────────────────────────────────
#
# The harness is the one in ``test_hallucination_filter.py``: a fake session row,
# every provider stubbed, and the task's own ``run`` invoked. Copied for the same
# reason it was copied there — the fixtures that stop the pipeline before
# transcription cannot exercise a step that runs after it.

_FAKE_ROWS: dict[str, types.SimpleNamespace] = {}

#: Two speakers, four mentions of one character across both tracks, one
#: possessive, and a word that must survive intact.
FAKE_SEGMENTS = [
    {"start": 1.0, "end": 4.0, "text": "Vic has the ledger."},
    {"start": 6.0, "end": 9.0, "text": "That is Vick's problem now."},
    {"start": 12.0, "end": 15.0, "text": "Victor is not Nick."},
    {"start": 18.0, "end": 21.0, "text": "Then we ride at first light."},
]


@pytest.fixture
def seam(monkeypatch, tmp_path):
    """``process_audio`` with everything except the snap stubbed out.

    Returns the captured artifacts: the transcript ``summarise`` was handed, and
    the record ``_persist_summarisation_run`` was asked to store.
    """
    from app.providers.llm import LLMConfig
    from app.services import (
        audio_path_service,
        audio_service,
        campaign_service,
        game_system_service,
        highlight_finder,
        post_session_tasks,
        recorded_tracks,
        settings_service,
        speaker_service,
        summary_events,
        summary_writer,
        transcript_assembly,
        usage_service,
    )
    from app.services.settings_service import WhisperConfig
    from app.tasks import recording_tasks

    install_fake_redis(monkeypatch)

    session_dir = tmp_path / "session"
    session_dir.mkdir()
    (session_dir / "222.wav").write_bytes(b"RIFF")
    (session_dir / "speakers.json").write_text(json.dumps({"222": "Kira"}))

    monkeypatch.setattr(
        audio_path_service, "validate_audio_path", lambda *a, **k: session_dir
    )
    monkeypatch.setattr(
        transcript_assembly, "check_tracks_cover_session", lambda *a, **k: None
    )
    monkeypatch.setattr(
        recorded_tracks, "drop_silent_tracks", lambda tracks: (tracks, [])
    )

    async def _no_campaign(*a, **k):
        return None

    monkeypatch.setattr(campaign_service, "get_campaign_even_in_trash", _no_campaign)
    monkeypatch.setattr(
        game_system_service, "resolve_system_prompt_context", _no_campaign
    )

    identity = SpeakerIdentity(
        owner_id="222", label="Kira", role="player", display_name="ash"
    )

    async def _identities(*a, **k):
        return [identity]

    monkeypatch.setattr(speaker_service, "resolve_speakers", _identities)
    monkeypatch.setattr(speaker_service, "format_legend", lambda ids: "Kira = Kira")

    async def _whisper(*a, **k):
        return WhisperConfig(
            endpoint_url="http://asr:9000", api_key="", provider="local_whisper"
        )

    async def _llm(*a, **k):
        return LLMConfig(
            endpoint_url="http://gpu:8080", api_key="", model="m", provider="llamacpp"
        )

    async def _vad(*a, **k):
        return None

    async def _beats_mode(*a, **k):
        return settings_service.SUMMARISATION_MODE_BEATS

    monkeypatch.setattr(settings_service, "get_whisper_config", _whisper)
    monkeypatch.setattr(settings_service, "get_llm_config", _llm)
    monkeypatch.setattr(settings_service, "get_vad_config", _vad)
    monkeypatch.setattr(settings_service, "get_summarisation_mode", _beats_mode)

    async def _vocabulary(*a, **k):
        return ("Viq", "Vic")

    async def _people(*a, **k):
        return frozenset({"Viq"})

    async def _aliases(*a, **k):
        return dict(VIQ)

    monkeypatch.setattr(recording_tasks, "resolve_asr_vocabulary", _vocabulary)
    monkeypatch.setattr(recording_tasks, "resolve_person_names", _people)
    monkeypatch.setattr(recording_tasks, "resolve_character_aliases", _aliases)

    async def _transcribe(tracks, *a, **k):
        return (
            [
                dict(seg, speaker=tracks[0].label, track_owner_id=tracks[0].owner_id)
                for seg in FAKE_SEGMENTS
            ],
            None,
            None,
        )

    monkeypatch.setattr(audio_service, "transcribe_with_optional_vad", _transcribe)

    captured: dict = {}

    async def _summarise(transcript, *a, **k):
        captured["transcript"] = transcript
        return "They rode at first light."

    async def _persist(db, session, *, record, identities, model):
        captured["record"] = record

    async def _highlights(*a, **k):
        return []

    monkeypatch.setattr(summary_writer, "summarise", _summarise)
    monkeypatch.setattr(highlight_finder, "extract_highlights", _highlights)
    monkeypatch.setattr(recording_tasks, "_persist_summarisation_run", _persist)
    monkeypatch.setattr(
        recording_tasks, "apply_post_processing_audio_retention", _no_campaign
    )
    monkeypatch.setattr(
        summary_events, "on_session_summary_available", lambda *a, **k: []
    )

    async def _fanout(*a, **k):
        return None

    monkeypatch.setattr(post_session_tasks, "record_fanout", _fanout)
    monkeypatch.setattr(recording_tasks, "_notify_gms_processing_failed", _fanout)

    async def _usage(db, *, status, **kwargs):
        captured.setdefault("usage", []).append(status)
        return None

    monkeypatch.setattr(usage_service, "record_session_usage", _usage)

    # The session row, and a database that accepts writes without having one.
    session_id = uuid.uuid4()
    row = types.SimpleNamespace(
        id=session_id,
        campaign_id=uuid.uuid4(),
        transcript_updated_at=None,
        audio_processed_at=None,
        canonical_names=[],
        audio_processing_status=AudioProcessingStatus.processing,
        audio_processing_started_at=None,
        audio_processing_error=None,
        title=None,
        confirmed_time=None,
    )
    _FAKE_ROWS[str(session_id)] = row
    captured["session"] = row

    class _Db:
        async def get(self, model, pk):
            return row

        async def scalar(self, *a, **k):
            return None

        async def execute(self, *a, **k):
            return None

        def add(self, obj):
            pass

        async def refresh(self, *a, **k):
            pass

        async def commit(self):
            pass

    from contextlib import asynccontextmanager

    @asynccontextmanager
    async def _session():
        yield _Db()

    monkeypatch.setattr("app.database.task_session", _session)
    captured["session_id"] = str(session_id)
    return captured


def test_process_audio_snaps_before_it_merges_and_records_the_count(seam):
    """End to end: the transcript says the real name, and the count is on the run.

    Both halves are needed. Correcting the transcript without recording it would
    make the pipeline quietly revisionist — nobody could tell a decoder that
    learned the name from one that never got it right — and recording a count
    without correcting the transcript would be provenance for nothing.
    """
    from app.tasks.recording_tasks import process_audio

    process_audio.run(seam["session_id"], "/audio/session", "", "", 300)

    transcript = seam["transcript"]
    assert transcript.splitlines() == [
        "[00:00:01] Kira: Viq has the ledger.",
        "[00:00:06] Kira: That is Viq's problem now.",
        "[00:00:12] Kira: Victor is not Viq.",
        "[00:00:18] Kira: Then we ride at first light.",
    ]
    # And the session got that transcript, not the one the transcriber returned.
    assert seam["session"].transcript == transcript
    assert seam["session"].audio_processing_status == AudioProcessingStatus.ready

    # Three mentions across three segments; "Victor" is not one of them.
    assert seam["record"].name_snaps == {"Viq": 3}
    assert seam["usage"] == ["succeeded"]


def test_a_campaign_with_no_listed_misspellings_records_the_empty_measurement(
    seam, monkeypatch
):
    """``{}`` is "the step ran and found nothing", which is not NULL.

    The distinction is what lets a run made before this existed be told apart
    from a campaign that has never needed a correction.
    """
    from app.tasks import recording_tasks
    from app.tasks.recording_tasks import process_audio

    async def _none(*a, **k):
        return {}

    monkeypatch.setattr(recording_tasks, "resolve_character_aliases", _none)

    process_audio.run(seam["session_id"], "/audio/session", "", "", 300)

    assert seam["record"].name_snaps == {}
    assert "Vic has the ledger." in seam["transcript"]


def test_the_snap_runs_after_the_filter_and_before_the_merge():
    """The order is the safety argument, and it is one line either way.

    Snapping first would hand the hallucination filter's prompt-echo rule a
    one-word line reading exactly like a term this run sent to the ASR — a
    corrected "Viq?" is indistinguishable from a vocabulary echo — and the rule
    would delete somebody's line. Asserted on the source because both orderings
    produce identical results on every transcript except that one.
    """
    import ast
    import inspect

    from app.tasks import recording_tasks

    tree = ast.parse(inspect.getsource(recording_tasks.process_audio))
    wanted = {"drop_hallucinations", "snap_names", "merge_attributed_transcript"}
    calls = [
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id in wanted
    ]
    order = [node.func.id for node in sorted(calls, key=lambda n: n.lineno)]
    assert order[:3] == [
        "drop_hallucinations",
        "snap_names",
        "merge_attributed_transcript",
    ]


# ── 6. The record ─────────────────────────────────────────────────────────────


async def _session_row(db):
    suffix = uuid.uuid4()
    gm = User(
        oidc_sub=f"snap-gm-{suffix}",
        oidc_issuer="http://test-issuer",
        display_name="GM",
        email=f"snap-{suffix}@test.example",
    )
    db.add(gm)
    await db.flush()
    campaign = Campaign(name=f"Snap Campaign {suffix}", owner_id=gm.id)
    db.add(campaign)
    await db.flush()
    session = Session(
        campaign_id=campaign.id,
        title="Recorded",
        scheduling_mode=SchedulingMode.direct,
        status=SessionStatus.completed,
        created_by=gm.id,
    )
    db.add(session)
    await db.flush()
    return session


async def test_the_run_records_which_names_were_corrected(db):
    session = await _session_row(db)

    await _persist_summarisation_run(
        db,
        session,
        record=SummarisationRecord(name_snaps={"Viq": 22, "Idani": 5}),
        identities=[],
        model="qwen3.5",
    )

    run = await session_beat_service.latest_run(db, session.id)
    assert run.name_snaps == {"Viq": 22, "Idani": 5}
    assert session_beat_service.to_response(run, transcript="").name_snaps == {
        "Viq": 22,
        "Idani": 5,
    }


async def test_a_run_that_did_not_transcribe_records_nothing_rather_than_zero(db):
    """NULL is "not measured"; ``{}`` is "measured, nothing to fix".

    A re-summarisation reads a transcript that was corrected on the run that
    produced it, so an empty dict there would claim a measurement nobody made.
    """
    session = await _session_row(db)

    await _persist_summarisation_run(
        db, session, record=SummarisationRecord(), identities=[], model="qwen3.5"
    )

    run = await session_beat_service.latest_run(db, session.id)
    assert run.name_snaps is None
    assert session_beat_service.to_response(run, transcript="").name_snaps is None


# ── 7. The migration ──────────────────────────────────────────────────────────


def _scripts():
    from alembic.config import Config
    from alembic.script import ScriptDirectory

    backend_root = Path(__file__).resolve().parent.parent
    config = Config(str(backend_root / "alembic.ini"))
    config.set_main_option("script_location", str(backend_root / "alembic"))
    return ScriptDirectory.from_config(config)


def test_this_migration_is_on_the_one_chain():
    """It was the head; #572 chained ``7c8d9e0f1a2b`` onto it.

    So what this asserts is what stays true as migrations land: there is exactly
    one head, and this migration is still on the way to it. The current tip is
    pinned by ``tests/test_failed_windows.py``.

    ``tests/test_content_pack_migration.py`` asserts the property that outlives
    any particular tip — that there is exactly one of it.
    """
    scripts = _scripts()
    heads = list(scripts.get_heads())
    assert len(heads) == 1, heads
    chain = {rev.revision for rev in scripts.iterate_revisions(heads[0], "base")}
    assert "6b7c8d9e0f1a" in chain
    assert scripts.get_revision("6b7c8d9e0f1a").down_revision == "4f5a6b7c8d9e"


def test_the_migration_adds_both_columns_as_raw_ddl():
    source = (
        Path(__file__).resolve().parent.parent
        / "alembic"
        / "versions"
        / "6b7c8d9e0f1a_character_heard_as.py"
    ).read_text(encoding="utf-8")

    # The input: NOT NULL with an empty list, because "no listed misspellings"
    # is the normal state and there is nothing a NULL would mean besides.
    # Asserted in two pieces because the statement is two string literals at
    # this line length; both halves of it are what matters.
    assert "ALTER TABLE campaign_characters " in source
    assert "ADD COLUMN heard_as JSONB NOT NULL DEFAULT '[]'::jsonb" in source
    # The output: nullable and not backfilled, so an existing row says "not
    # measured" rather than claiming the step ran and found nothing.
    assert "ALTER TABLE summarisation_runs ADD COLUMN name_snaps JSONB" in source
    assert "sa.Enum(" not in source
