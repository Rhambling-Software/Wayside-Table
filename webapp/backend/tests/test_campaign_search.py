"""One search box over a whole campaign (SH-9, #667).

What matters here is not that a substring can be found. It is that each kind is
searched through the same permissions its own page uses — a player never sees a
GM's material, and a transcript is never searched by accident — and that the
counts tell the truth about how much there is even when the list is capped.

Every name and every line of invented play in this file is invented for it.
"""

from datetime import datetime, timedelta, timezone

import pytest_asyncio
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.campaign import Campaign, CampaignMember, MemberRole
from app.models.campaign_character import CampaignCharacter
from app.models.lore_entry import LoreEntry, LoreEntryAlias, LoreType
from app.models.session import SchedulingMode, Session, SessionStatus
from app.models.transcript_segment import TranscriptSegment
from app.models.user import User
from tests.test_reference_search import make_entry, make_pack


def _url(campaign: Campaign) -> str:
    return f"/api/campaigns/{campaign.id}/search-all"


@pytest_asyncio.fixture
async def searchable(
    db: AsyncSession, campaign_with_player: Campaign, gm_user: User, player_user: User
) -> Campaign:
    """A campaign with one of everything, all mentioning "amberwake"."""
    now = datetime.now(timezone.utc)
    session = Session(
        campaign_id=campaign_with_player.id,
        title="The Amberwake Accord",
        scheduling_mode=SchedulingMode.direct,
        status=SessionStatus.completed,
        confirmed_time=now - timedelta(days=7),
        created_by=gm_user.id,
        summary="They signed the accord at dawn.",
        transcript="Spoken words live in segments.",
    )
    db.add(session)
    await db.flush()
    db.add(
        TranscriptSegment(
            session_id=session.id,
            seq=1,
            track_owner_id="1234",
            speaker_label="Tidecaller",
            start_seconds=182.5,
            end_seconds=186.0,
            text="We should never have trusted the amberwake envoy.",
        )
    )

    entry = LoreEntry(
        campaign_id=campaign_with_player.id,
        entry_type=LoreType.player_character,
        title="Tidecaller of Amberwake",
        body="A tidecaller who speaks for the drowned coast.",
        pronouns="he/him",
    )
    db.add(entry)
    await db.flush()
    db.add(LoreEntryAlias(lore_entry_id=entry.id, alias="Amberwake's Voice"))
    db.add(
        CampaignCharacter(
            campaign_id=campaign_with_player.id,
            user_id=player_user.id,
            name="Tidecaller",
            pronouns="he/him",
            lore_entry_id=entry.id,
            heard_as=["Tide caller"],
            is_active=True,
        )
    )

    db.add(
        LoreEntry(
            campaign_id=campaign_with_player.id,
            entry_type=LoreType.settlement,
            title="Amberwake Harbour",
            body="Where the fog never lifts.",
        )
    )
    await db.flush()
    return campaign_with_player


# ── The two-character rule ────────────────────────────────────────────────────


async def test_one_letter_is_not_a_search(gm_client: AsyncClient, searchable: Campaign):
    response = await gm_client.get(_url(searchable), params={"q": "a"})
    assert response.status_code == 400
    assert response.json()["detail"] == "Type at least 1 more letter."


async def test_percent_and_underscore_are_letters_in_a_search(
    gm_client: AsyncClient, searchable: Campaign
):
    for q in ("%25%25", "__"):
        resp = await gm_client.get(f"{_url(searchable)}?q={q}&transcripts=1")
        assert resp.status_code == 200
        assert "Amberwake" not in resp.text
        assert "amberwake" not in resp.text


async def test_whitespace_does_not_count_as_letters(
    gm_client: AsyncClient, searchable: Campaign
):
    response = await gm_client.get(_url(searchable), params={"q": "  a  "})
    assert response.status_code == 400


# ── Who may search ────────────────────────────────────────────────────────────


async def test_searching_needs_a_signed_in_person(
    anon_client: AsyncClient, searchable: Campaign
):
    response = await anon_client.get(_url(searchable), params={"q": "amberwake"})
    assert response.status_code == 401


async def test_somebody_outside_the_campaign_is_refused(
    db: AsyncSession, admin_client: AsyncClient, searchable: Campaign
):
    response = await admin_client.get(_url(searchable), params={"q": "amberwake"})
    assert response.status_code == 403


# ── The kinds ─────────────────────────────────────────────────────────────────


async def test_a_search_finds_every_kind_at_once(
    gm_client: AsyncClient, searchable: Campaign
):
    body = (await gm_client.get(_url(searchable), params={"q": "amberwake"})).json()
    kinds = {item["kind"] for item in body["items"]}
    assert kinds == {"session", "person", "wiki"}
    assert body["q"] == "amberwake"
    assert body["total"] == sum(body["by_kind"].values())
    assert body["by_kind"]["session"] == 1
    assert body["by_kind"]["person"] == 1
    assert body["by_kind"]["wiki"] == 2
    assert body["by_kind"]["rule"] == 0


async def test_a_session_hit_says_when_and_shows_the_phrase(
    gm_client: AsyncClient, searchable: Campaign
):
    body = (await gm_client.get(_url(searchable), params={"q": "accord"})).json()
    hit = next(item for item in body["items"] if item["kind"] == "session")
    assert hit["title"] == "The Amberwake Accord"
    assert "·" in hit["line"]
    assert hit["href"].startswith("/sessions/")
    assert hit["spoken"] is False


async def test_a_person_hit_names_the_character_and_who_plays_them(
    gm_client: AsyncClient, searchable: Campaign, player_user: User
):
    body = (await gm_client.get(_url(searchable), params={"q": "tidecaller"})).json()
    hit = next(item for item in body["items"] if item["kind"] == "person")
    assert hit["title"] == "Tidecaller"
    assert hit["line"] == (
        f"Tidecaller · he/him · played by {player_user.effective_display_name}"
    )
    assert hit["href"].startswith(f"/campaigns/{searchable.id}/wiki/")


async def test_a_character_is_found_by_a_name_they_are_only_heard_as(
    gm_client: AsyncClient, searchable: Campaign
):
    body = (await gm_client.get(_url(searchable), params={"q": "tide caller"})).json()
    assert body["by_kind"]["person"] == 1


async def test_a_wiki_entry_is_found_by_its_alias(
    gm_client: AsyncClient, searchable: Campaign
):
    body = (await gm_client.get(_url(searchable), params={"q": "voice"})).json()
    titles = {item["title"] for item in body["items"] if item["kind"] == "wiki"}
    assert "Tidecaller of Amberwake" in titles


async def test_kinds_can_be_narrowed(gm_client: AsyncClient, searchable: Campaign):
    body = (
        await gm_client.get(
            _url(searchable), params={"q": "amberwake", "kinds": "wiki"}
        )
    ).json()
    assert set(body["by_kind"]) == {"wiki"}
    assert {item["kind"] for item in body["items"]} == {"wiki"}


async def test_a_kind_that_does_not_exist_is_refused(
    gm_client: AsyncClient, searchable: Campaign
):
    response = await gm_client.get(
        _url(searchable), params={"q": "amberwake", "kinds": "spells"}
    )
    assert response.status_code == 400
    assert "isn't a kind of thing you can search" in response.json()["detail"]


async def test_each_kind_is_capped_but_the_count_is_not(
    db: AsyncSession, gm_client: AsyncClient, searchable: Campaign, gm_user: User
):
    for n in range(12):
        db.add(
            LoreEntry(
                campaign_id=searchable.id,
                entry_type=LoreType.npc,
                title=f"Amberwake sailor {n}",
                body="One of many.",
            )
        )
    await db.flush()

    body = (await gm_client.get(_url(searchable), params={"q": "amberwake"})).json()
    returned = [item for item in body["items"] if item["kind"] == "wiki"]
    assert len(returned) == 10
    assert body["by_kind"]["wiki"] == 14


# ── What a player may not see ─────────────────────────────────────────────────
#
# Each of these is two tests rather than one with both clients: the client
# fixtures share ``app.dependency_overrides``, so asking for ``gm_client`` and
# ``player_client`` in the same test silently makes both of them whichever was
# built last.


async def _harbourmaster(db: AsyncSession, campaign: Campaign) -> None:
    """A wiki entry whose only mention of "smugglers" is a GM-only field."""
    db.add(
        LoreEntry(
            campaign_id=campaign.id,
            entry_type=LoreType.npc,
            title="The harbourmaster",
            body="Keeps the ledgers.",
            sidebar_fields=[
                {"label": "Secret", "value": "Owes the smugglers", "visibility": "gm"}
            ],
        )
    )
    await db.flush()


async def test_a_gm_only_sidebar_field_is_found_only_by_the_gm(
    db: AsyncSession,
    gm_client: AsyncClient,
    searchable: Campaign,
):
    await _harbourmaster(db, searchable)
    body = (await gm_client.get(_url(searchable), params={"q": "smugglers"})).json()
    assert body["by_kind"]["wiki"] == 1
    # Visible only because the reader is a GM, and the row says so.
    assert body["items"][0]["gm"] is True


async def test_a_gm_only_sidebar_field_is_not_in_a_players_search(
    db: AsyncSession,
    player_client: AsyncClient,
    searchable: Campaign,
):
    await _harbourmaster(db, searchable)
    body = (await player_client.get(_url(searchable), params={"q": "smugglers"})).json()
    assert body["by_kind"]["wiki"] == 0


async def test_a_public_hit_is_not_marked_gm_even_for_a_gm(
    gm_client: AsyncClient, searchable: Campaign
):
    body = (await gm_client.get(_url(searchable), params={"q": "harbour"})).json()
    hit = next(item for item in body["items"] if item["kind"] == "wiki")
    assert hit["gm"] is False


async def test_a_pending_wiki_suggestion_is_in_nobodys_search(
    db: AsyncSession, gm_client: AsyncClient, searchable: Campaign
):
    db.add(
        LoreEntry(
            campaign_id=searchable.id,
            entry_type=LoreType.npc,
            title="Amberwake stranger",
            body="Proposed, not approved.",
            proposed_by_bot=True,
        )
    )
    await db.flush()
    body = (await gm_client.get(_url(searchable), params={"q": "stranger"})).json()
    assert body["by_kind"]["wiki"] == 0


# ── Transcripts ───────────────────────────────────────────────────────────────


async def test_transcripts_are_not_searched_unless_asked_for(
    gm_client: AsyncClient, searchable: Campaign
):
    body = (await gm_client.get(_url(searchable), params={"q": "envoy"})).json()
    assert body["total"] == 0


async def test_a_player_may_not_search_transcripts(
    player_client: AsyncClient, searchable: Campaign
):
    response = await player_client.get(
        _url(searchable), params={"q": "envoy", "transcripts": 1}
    )
    assert response.status_code == 403
    assert "GM" in response.json()["detail"]


async def test_a_spoken_hit_carries_the_speaker_and_a_timestamp(
    gm_client: AsyncClient, searchable: Campaign
):
    body = (
        await gm_client.get(_url(searchable), params={"q": "envoy", "transcripts": 1})
    ).json()
    hit = next(item for item in body["items"] if item["spoken"])
    assert hit["kind"] == "session"
    assert hit["gm"] is True
    assert "Tidecaller" in hit["line"]
    assert "3:02" in hit["line"]
    assert hit["href"].endswith("#t=182")


# ── Rules ─────────────────────────────────────────────────────────────────────


async def test_a_campaign_with_no_game_system_has_no_rules_to_search(
    gm_client: AsyncClient, searchable: Campaign
):
    body = (await gm_client.get(_url(searchable), params={"q": "amberwake"})).json()
    assert body["by_kind"]["rule"] == 0


async def test_a_loaded_pack_is_searchable_as_a_rule(
    db: AsyncSession, gm_client: AsyncClient, dnd5e_campaign: Campaign
):
    pack = await make_pack(db, key="emberhollow-conditions")
    await make_entry(
        db,
        pack,
        slug="concealed",
        name="Concealed",
        kind="condition",
        summary="Attacks against you have disadvantage.",
    )
    body = (
        await gm_client.get(
            f"/api/campaigns/{dnd5e_campaign.id}/search-all", params={"q": "concealed"}
        )
    ).json()
    hit = next(item for item in body["items"] if item["kind"] == "rule")
    assert hit["title"] == "Concealed"
    assert hit["line"].startswith("condition · ")
    # Deliberately null: the app has no page for a rules entry. The client
    # opens it in place, from its id (#1033).
    assert hit["href"] is None


async def test_a_rule_with_a_level_shows_it_in_the_line(
    db: AsyncSession, gm_client: AsyncClient, dnd5e_campaign: Campaign
):
    """The owner's "add the level everywhere" (lane 5, #731): a Find hit reads the
    same word as the card it opens into — "creature 2", not "creature"."""
    pack = await make_pack(db, key="emberhollow-bestiary")
    await make_entry(
        db,
        pack,
        slug="marsh-stalker",
        name="Marsh Stalker",
        kind="creature",
        level=2,
        summary="Waits in the reeds.",
    )
    body = (
        await gm_client.get(
            f"/api/campaigns/{dnd5e_campaign.id}/search-all", params={"q": "marsh"}
        )
    ).json()
    hit = next(item for item in body["items"] if item["kind"] == "rule")
    assert hit["line"].startswith("creature 2 · ")


async def _gloomfen(db: AsyncSession, campaign: Campaign, player: User) -> str:
    db.add(
        CampaignMember(
            campaign_id=campaign.id, user_id=player.id, role=MemberRole.player
        )
    )
    pack = await make_pack(db, key="emberhollow-secrets")
    await make_entry(
        db,
        pack,
        slug="warden",
        name="Gloomfen Warden",
        kind="creature",
        summary="A thing in the fog.",
        visibility="gm",
    )
    await db.flush()
    return f"/api/campaigns/{campaign.id}/search-all"


async def test_a_gm_only_reference_record_is_a_gms_rule(
    db: AsyncSession,
    gm_client: AsyncClient,
    dnd5e_campaign: Campaign,
    player_user: User,
):
    url = await _gloomfen(db, dnd5e_campaign, player_user)
    body = (await gm_client.get(url, params={"q": "gloomfen"})).json()
    assert body["by_kind"]["rule"] == 1
    assert body["items"][0]["gm"] is True


async def test_a_gm_only_reference_record_is_not_a_players_rule(
    db: AsyncSession,
    player_client: AsyncClient,
    dnd5e_campaign: Campaign,
    player_user: User,
):
    url = await _gloomfen(db, dnd5e_campaign, player_user)
    body = (await player_client.get(url, params={"q": "gloomfen"})).json()
    assert body["by_kind"]["rule"] == 0


# ── Every match, for the results page (full=1, #1033) ─────────────────────────
#
# The page behind "All 14 in Wiki" asks the same route for all of them. What
# has to hold is that it is the *same* search with a longer list: nothing a
# player may not see comes through it, and the panel's list is its start.


async def _sailors(db: AsyncSession, campaign: Campaign, count: int = 12) -> None:
    for n in range(count):
        db.add(
            LoreEntry(
                campaign_id=campaign.id,
                entry_type=LoreType.npc,
                title=f"Amberwake sailor {n:03d}",
                body="One of many.",
            )
        )
    await db.flush()


async def test_full_returns_every_match_of_a_kind(
    db: AsyncSession, gm_client: AsyncClient, searchable: Campaign
):
    await _sailors(db, searchable)
    body = (
        await gm_client.get(_url(searchable), params={"q": "amberwake", "full": 1})
    ).json()
    returned = [item for item in body["items"] if item["kind"] == "wiki"]
    assert len(returned) == 14
    assert body["by_kind"]["wiki"] == 14
    # The other kinds are still there, in the kinds' order, after the list
    # passed the default `limit` of twenty.
    assert [item["kind"] for item in body["items"]][:2] == ["session", "person"]
    assert len(body["items"]) == body["total"] == 16


async def test_without_full_nothing_changes(
    db: AsyncSession, gm_client: AsyncClient, searchable: Campaign
):
    await _sailors(db, searchable)
    plain = (await gm_client.get(_url(searchable), params={"q": "amberwake"})).json()
    asked = (
        await gm_client.get(_url(searchable), params={"q": "amberwake", "full": 0})
    ).json()
    assert plain == asked
    assert len([i for i in plain["items"] if i["kind"] == "wiki"]) == 10
    assert set(plain) == {"q", "items", "total", "by_kind"}


async def test_the_panels_list_is_the_start_of_the_full_one(
    db: AsyncSession, gm_client: AsyncClient, searchable: Campaign
):
    """Same ranking: a page called what was typed leads both, and the ten the
    panel shows are the first ten of the page's."""
    await _sailors(db, searchable)
    db.add(
        LoreEntry(
            campaign_id=searchable.id,
            entry_type=LoreType.settlement,
            title="Amberwake",
            body="The town itself.",
        )
    )
    await db.flush()
    params = {"q": "amberwake", "kinds": "wiki"}
    panel = (await gm_client.get(_url(searchable), params=params)).json()
    page = (await gm_client.get(_url(searchable), params={**params, "full": 1})).json()
    panel_ids = [item["id"] for item in panel["items"]]
    page_ids = [item["id"] for item in page["items"]]
    assert len(panel_ids) == 10
    assert len(page_ids) == 15
    assert page_ids[:10] == panel_ids
    assert page["items"][0]["title"] == "Amberwake"
    assert page["by_kind"] == panel["by_kind"]


async def test_full_stops_at_its_bound_and_still_counts_the_rest(
    db: AsyncSession, gm_client: AsyncClient, searchable: Campaign, monkeypatch
):
    from app.routers import search as search_router

    assert search_router.FULL_KIND_CAP == 200
    monkeypatch.setattr(search_router, "FULL_KIND_CAP", 12)
    await _sailors(db, searchable, count=15)
    body = (
        await gm_client.get(
            _url(searchable), params={"q": "amberwake", "kinds": "wiki", "full": 1}
        )
    ).json()
    assert len(body["items"]) == 12
    # 15 sailors and the fixture's two pages: the page can say "the first 12
    # of 17".
    assert body["by_kind"]["wiki"] == 17
    assert body["total"] == 17


async def test_full_still_waits_for_a_second_letter(
    gm_client: AsyncClient, searchable: Campaign
):
    response = await gm_client.get(_url(searchable), params={"q": "a", "full": 1})
    assert response.status_code == 400
    assert response.json()["detail"] == "Type at least 1 more letter."


async def test_full_is_one_or_nothing(gm_client: AsyncClient, searchable: Campaign):
    response = await gm_client.get(
        _url(searchable), params={"q": "amberwake", "full": 2}
    )
    assert response.status_code == 422


async def test_full_does_not_show_a_player_a_gms_material(
    db: AsyncSession, player_client: AsyncClient, searchable: Campaign
):
    await _harbourmaster(db, searchable)
    body = (
        await player_client.get(_url(searchable), params={"q": "smugglers", "full": 1})
    ).json()
    assert body["items"] == []
    assert body["by_kind"]["wiki"] == 0


async def test_full_does_not_let_a_player_into_transcripts(
    player_client: AsyncClient, searchable: Campaign
):
    # Not asked for: the transcript's word is simply not found.
    body = (
        await player_client.get(_url(searchable), params={"q": "envoy", "full": 1})
    ).json()
    assert body["total"] == 0
    # Asked for: refused, exactly as without `full`.
    response = await player_client.get(
        _url(searchable), params={"q": "envoy", "full": 1, "transcripts": 1}
    )
    assert response.status_code == 403


async def test_full_gives_a_gm_every_spoken_hit_when_asked(
    db: AsyncSession, gm_client: AsyncClient, searchable: Campaign
):
    session_id = (await gm_client.get(_url(searchable), params={"q": "accord"})).json()[
        "items"
    ][0]["id"]
    for n in range(12):
        db.add(
            TranscriptSegment(
                session_id=session_id,
                seq=10 + n,
                track_owner_id="1234",
                speaker_label="Tidecaller",
                start_seconds=200.0 + n,
                end_seconds=201.0 + n,
                text=f"The envoy again, for the {n}th time.",
            )
        )
    await db.flush()
    params = {"q": "envoy", "kinds": "session", "transcripts": 1}
    capped = (await gm_client.get(_url(searchable), params=params)).json()
    whole = (await gm_client.get(_url(searchable), params={**params, "full": 1})).json()
    assert len(capped["items"]) == 10
    assert len(whole["items"]) == 13
    assert all(item["spoken"] for item in whole["items"])
    # Not asked for, `full` alone finds none of them.
    quiet = (
        await gm_client.get(_url(searchable), params={"q": "envoy", "full": 1})
    ).json()
    assert quiet["total"] == 0


async def _conditions(db: AsyncSession, campaign: Campaign, player: User) -> str:
    """Thirteen rules a member may read and one only a GM may, all "fenmark"."""
    db.add(
        CampaignMember(
            campaign_id=campaign.id, user_id=player.id, role=MemberRole.player
        )
    )
    pack = await make_pack(db, key="emberhollow-fenmark")
    for n in range(13):
        await make_entry(
            db,
            pack,
            slug=f"fenmark-{n}",
            name=f"Fenmark {n:02d}",
            kind="condition",
            summary="A mark the fen leaves.",
        )
    await make_entry(
        db,
        pack,
        slug="fenmark-warden",
        name="Fenmark Warden",
        kind="creature",
        summary="What leaves the marks.",
        visibility="gm",
    )
    await db.flush()
    return f"/api/campaigns/{campaign.id}/search-all"


async def test_the_rules_count_is_the_true_one_past_the_cap(
    db: AsyncSession,
    gm_client: AsyncClient,
    dnd5e_campaign: Campaign,
    player_user: User,
):
    """The rules are cut by their own search, so the count used to be the
    length of the cut list: "Rules · 10" over fourteen."""
    url = await _conditions(db, dnd5e_campaign, player_user)
    panel = (await gm_client.get(url, params={"q": "fenmark"})).json()
    assert len([i for i in panel["items"] if i["kind"] == "rule"]) == 10
    assert panel["by_kind"]["rule"] == 14

    page = (await gm_client.get(url, params={"q": "fenmark", "full": 1})).json()
    rules = [i for i in page["items"] if i["kind"] == "rule"]
    assert len(rules) == 14
    assert page["by_kind"]["rule"] == 14
    assert [i["id"] for i in rules][:10] == [
        i["id"] for i in panel["items"] if i["kind"] == "rule"
    ]
    assert sum(1 for i in rules if i["gm"]) == 1


async def test_full_does_not_show_a_player_a_gm_only_rule(
    db: AsyncSession,
    player_client: AsyncClient,
    dnd5e_campaign: Campaign,
    player_user: User,
):
    url = await _conditions(db, dnd5e_campaign, player_user)
    body = (await player_client.get(url, params={"q": "fenmark", "full": 1})).json()
    rules = [i for i in body["items"] if i["kind"] == "rule"]
    assert len(rules) == 13
    # Neither the row nor the count says the fourteenth exists.
    assert body["by_kind"]["rule"] == 13
    assert not any(i["gm"] for i in rules)
    assert "Fenmark Warden" not in {i["title"] for i in rules}


async def test_the_rules_stop_at_the_bound_too(
    db: AsyncSession,
    gm_client: AsyncClient,
    dnd5e_campaign: Campaign,
    player_user: User,
    monkeypatch,
):
    from app.routers import search as search_router

    monkeypatch.setattr(search_router, "FULL_KIND_CAP", 12)
    url = await _conditions(db, dnd5e_campaign, player_user)
    body = (await gm_client.get(url, params={"q": "fenmark", "full": 1})).json()
    assert len([i for i in body["items"] if i["kind"] == "rule"]) == 12
    assert body["by_kind"]["rule"] == 14


# ── Nothing found ─────────────────────────────────────────────────────────────


async def test_finding_nothing_is_a_shape_not_an_error(
    gm_client: AsyncClient, searchable: Campaign
):
    body = (await gm_client.get(_url(searchable), params={"q": "zzzznothing"})).json()
    assert body["items"] == []
    assert body["total"] == 0
    assert set(body["by_kind"]) == {"session", "person", "wiki", "rule"}
