"""The push routes: auth, each source, links, the guards, cancel, status."""

import json
import uuid
from datetime import datetime, timedelta, timezone

import pytest
import pytest_asyncio
from sqlalchemy import func, select

from app.models.campaign import Campaign, CampaignMember, MemberRole
from app.models.content_pack import ContentPack
from app.models.foundry import FoundryCommand, FoundryLink, FoundryWorld
from app.models.generation_result import GenerationResult
from app.models.lore_entry import LoreEntry, LoreType
from app.models.reference_entry import ReferenceEntry
from app.services import foundry_link, foundry_push, game_system_service
from tests.foundry.conftest import make_world

NOW = datetime(2026, 11, 8, 12, 0, tzinfo=timezone.utc)


def url(campaign, tail=""):
    return f"/api/campaigns/{campaign.id}/foundry{tail}"


async def npc_run(db, campaign, **npc):
    npc = {
        "name": "Aldous Pellow",
        "pronouns": "he/him",
        "occupation": "Ferryman",
        "want": "A quiet retirement",
        "secret": "Sells maps to smugglers",
        "voice_cue": "Dry, slow",
        **npc,
    }
    run = GenerationResult(
        campaign_id=campaign.id,
        tool_id="instant_npc",
        params={},
        output={"npcs": [npc]},
        status="ready",
    )
    db.add(run)
    await db.flush()
    return run


async def page(db, campaign, **kw):
    entry = LoreEntry(
        campaign_id=campaign.id,
        entry_type=LoreType.npc,
        title=kw.pop("title", "Captain Mirelle"),
        body=kw.pop("body", "A harbour captain."),
        **kw,
    )
    db.add(entry)
    await db.flush()
    return entry


@pytest_asyncio.fixture
async def ready(db, pf2e_campaign, gm_user):
    await make_world(db, pf2e_campaign, gm_user)
    return pf2e_campaign


async def push(client, campaign, source_type, source_id, **extra):
    return await client.post(
        url(campaign, "/push"),
        json={"source_type": source_type, "source_id": str(source_id), **extra},
    )


async def only_command(db, campaign):
    rows = (
        (
            await db.execute(
                select(FoundryCommand).where(FoundryCommand.campaign_id == campaign.id)
            )
        )
        .scalars()
        .all()
    )
    assert len(rows) == 1
    return rows[0]


async def finish(db, command, document_id="abc123", **result):
    """What the holder's session does with an ok result."""
    done = await foundry_push.apply_result(
        db,
        command.campaign_id,
        command.id,
        {"ok": True, "result": {"document_id": document_id, **result}},
        NOW,
    )
    await db.flush()
    return done


# ── Auth, on every route ─────────────────────────────────────────────────────

ROUTES = [
    ("post", "/push", {"source_type": "lore_entry", "source_id": str(uuid.uuid4())}),
    ("get", "/commands", None),
    ("delete", f"/commands/{uuid.uuid4()}", None),
    (
        "get",
        f"/push-status?source_type=lore_entry&source_id={uuid.uuid4()}",
        None,
    ),
]


@pytest.mark.parametrize("method,tail,body", ROUTES)
async def test_player_is_refused(
    method, tail, body, campaign_with_player, player_client
):
    r = await player_client.request(
        method.upper(), url(campaign_with_player, tail), json=body
    )
    assert r.status_code == 403


@pytest.mark.parametrize("method,tail,body", ROUTES)
async def test_non_member_is_refused(method, tail, body, campaign, player_client):
    r = await player_client.request(method.upper(), url(campaign, tail), json=body)
    assert r.status_code == 403


@pytest.mark.parametrize("method,tail,body", ROUTES)
async def test_signed_out_is_refused(method, tail, body, campaign, anon_client):
    r = await anon_client.request(method.upper(), url(campaign, tail), json=body)
    assert r.status_code == 401


async def test_a_gm_of_another_campaign_is_refused(
    db, ready, player_user, player_client
):
    other = Campaign(name="Elsewhere", owner_id=player_user.id)
    db.add(other)
    await db.flush()
    db.add(
        CampaignMember(campaign_id=other.id, user_id=player_user.id, role=MemberRole.gm)
    )
    await db.flush()
    run = await npc_run(db, ready)
    # A GM there, but not of ``ready``: its source id is not theirs to send.
    r = await push(player_client, other, "generation_result", run.id)
    assert r.status_code in (404, 409)


# ── Guards ───────────────────────────────────────────────────────────────────


async def test_no_world_is_409(db, pf2e_campaign, gm_client):
    run = await npc_run(db, pf2e_campaign)
    r = await push(gm_client, pf2e_campaign, "generation_result", run.id)
    assert r.status_code == 409
    assert r.json()["detail"] == "Pair a Foundry world in Settings first."


async def test_world_system_mismatch_is_409(db, pf2e_campaign, gm_user, gm_client):
    await make_world(db, pf2e_campaign, gm_user, system_id="dnd5e")
    run = await npc_run(db, pf2e_campaign)
    r = await push(gm_client, pf2e_campaign, "generation_result", run.id)
    assert r.status_code == 409
    assert r.json()["detail"] == (
        "This campaign plays Pathfinder Second Edition, but its Foundry world runs dnd5e."
    )
    assert (await db.scalar(select(FoundryCommand.id))) is None


async def test_mismatch_shows_in_the_status(db, pf2e_campaign, gm_user, gm_client):
    await make_world(db, pf2e_campaign, gm_user, system_id="dnd5e")
    body = (await gm_client.get(url(pf2e_campaign))).json()
    assert body["world_system_mismatch"] == {"campaign": "pf2e", "world": "dnd5e"}
    assert body["can_send"] is False
    # A journal is Foundry core (#13): a mismatched world still takes one.
    assert body["can_send_journal"] is True
    assert body["waiting"] == 0


async def test_no_mismatch_when_the_systems_agree(db, ready, gm_client):
    body = (await gm_client.get(url(ready))).json()
    assert body["world_system_mismatch"] is None
    assert body["can_send"] is True


async def test_generic_campaign_has_no_mismatch(
    db, campaign, gm_user, gm_client, game_systems
):
    campaign.game_system_id = game_systems["dnd5e"].id
    await make_world(db, campaign, gm_user, system_id="swade")
    body = (await gm_client.get(url(campaign))).json()
    assert body["adapter"] == "generic"
    assert body["world_system_mismatch"] is None
    assert body["can_send"] is True


async def test_pf2e_campaign_reports_its_adapter(db, ready, gm_client):
    assert (await gm_client.get(url(ready))).json()["adapter"] == "pf2e"


async def test_status_adapter_is_null_without_a_system(
    db, campaign, gm_user, gm_client
):
    await make_world(db, campaign, gm_user)
    body = (await gm_client.get(url(campaign))).json()
    assert body["adapter"] is None and body["can_send"] is False
    assert body["can_send_journal"] is True


async def test_no_journal_without_a_paired_world(db, campaign, gm_client):
    body = (await gm_client.get(url(campaign))).json()
    assert body["can_send"] is False and body["can_send_journal"] is False


async def test_generic_push_queues_an_actor_with_a_journal(
    db, campaign, gm_user, gm_client, game_systems
):
    campaign.game_system_id = game_systems["dnd5e"].id
    await make_world(db, campaign, gm_user, system_id="swade")
    entry = await page(
        db,
        campaign,
        body="A harbour captain.\n\n:::gm\nTakes bribes.\n:::\n\n"
        ":::for Wren\nWren's own secret.\n:::",
        sidebar_fields=[
            {"label": "Home", "value": "Port Vell", "visibility": "public"},
            {"label": "Dream", "value": "Mine only", "visibility": "player_private"},
        ],
    )
    r = await push(gm_client, campaign, "lore_entry", entry.id)
    assert r.status_code == 202
    cmd = await only_command(db, campaign)
    assert cmd.kind == "create_actor"
    doc = cmd.payload["document"]
    assert doc["type"] == "@npc" and "system" not in doc
    assert doc["flags"]["quest-board"]["link"]
    journal = doc["journal"]
    assert journal["title"] == "Captain Mirelle"
    assert "A harbour captain." in journal["html"]
    assert "GM notes" in journal["html"] and "Takes bribes." in journal["html"]
    assert "Port Vell" in journal["html"]
    everything = json.dumps(cmd.payload)
    assert "Wren's own secret" not in everything
    assert "Mine only" not in everything


async def test_generic_conjured_npc_pushes_too(
    db, campaign, gm_user, gm_client, game_systems
):
    campaign.game_system_id = game_systems["dnd5e"].id
    await make_world(db, campaign, gm_user, system_id="swade")
    run = await npc_run(db, campaign)
    r = await push(gm_client, campaign, "generation_result", run.id)
    assert r.status_code == 202
    doc = (await only_command(db, campaign)).payload["document"]
    assert "Ferryman" in doc["journal"]["html"]
    assert "smugglers" in doc["journal"]["html"]


async def test_campaign_without_a_system_is_422(db, campaign, gm_user, gm_client):
    await make_world(db, campaign, gm_user)
    run = await npc_run(db, campaign)
    r = await push(gm_client, campaign, "generation_result", run.id)
    assert r.status_code == 422


async def test_bad_body_is_422(ready, gm_client):
    r = await gm_client.post(url(ready, "/push"), json={"source_type": "member"})
    assert r.status_code == 422


# ── Source: a conjured NPC ───────────────────────────────────────────────────


async def test_conjured_npc_queues_a_create(db, ready, gm_client, env):
    run = await npc_run(db, ready)
    r = await push(gm_client, ready, "generation_result", run.id)
    assert r.status_code == 202
    body = r.json()
    assert body["delivery"] == "waiting"
    assert body["command"]["kind"] == "create_actor"
    assert body["command"]["label"] == "Aldous Pellow"
    assert body["command"]["status"] == "queued"
    assert "warning" not in body

    cmd = await only_command(db, ready)
    doc = cmd.payload["document"]
    assert cmd.payload["compendium"] is None
    assert doc["name"] == "Aldous Pellow" and doc["type"] == "npc"
    assert doc["flags"]["quest-board"]["link"]
    notes = doc["system"]["details"]
    assert "Ferryman" in notes["publicNotes"]
    assert "smugglers" in notes["privateNotes"]
    assert "smugglers" not in notes["publicNotes"]
    assert cmd.expires_at - cmd.created_at == timedelta(days=14)
    assert cmd.source_type == "generation_result" and cmd.source_index == 0
    # The nudge went out on the app's own Redis.
    assert env.redis.published == [(foundry_push.NUDGE_CHANNEL, str(ready.id))]


async def test_delivery_is_now_with_a_holder(db, ready, gm_client, env):
    await env.redis.set(foundry_link.holder_key(ready.id), json.dumps({"conn": "c"}))
    run = await npc_run(db, ready)
    r = await push(gm_client, ready, "generation_result", run.id)
    assert r.json()["delivery"] == "now"


async def test_run_of_another_campaign_is_404(db, ready, gm_client, gm_user):
    other = Campaign(name="Other", owner_id=gm_user.id)
    db.add(other)
    await db.flush()
    run = await npc_run(db, other)
    r = await push(gm_client, ready, "generation_result", run.id)
    assert r.status_code == 404
    assert (await db.scalar(select(FoundryCommand.id))) is None


async def test_unknown_index_and_other_tool_and_trashed(db, ready, gm_client):
    run = await npc_run(db, ready)
    assert (
        await push(gm_client, ready, "generation_result", run.id, source_index=3)
    ).status_code == 404
    run.tool_id = "one_liner"
    await db.flush()
    assert (
        await push(gm_client, ready, "generation_result", run.id)
    ).status_code == 422
    run.tool_id = "instant_npc"
    run.deleted_at = NOW
    await db.flush()
    assert (
        await push(gm_client, ready, "generation_result", run.id)
    ).status_code == 404


# ── Source: a wiki page, in both stats shapes ────────────────────────────────

ENVELOPE = {
    "system": "pf2e",
    "schema_version": 1,
    "visibility": "gm",
    "values": {
        "armor_class": 18,
        "hit_points": 40,
        "creature_level": 3,
        "perception": 9,
        "speed": "25 feet",
        "size": "Medium",
        "strength": 3,
        "charisma": 2,
    },
}


async def test_page_with_the_old_envelope(db, ready, gm_client):
    entry = await page(
        db,
        ready,
        stats=ENVELOPE,
        gm_notes="Meets the party at the docks",
        player_private_notes="A player's own note",
        summary="Harbour captain",
        sidebar_fields=[
            {"label": "Home", "value": "Port Vell", "visibility": "public"},
            {"label": "Debt", "value": "Owes the guild", "visibility": "gm"},
            {"label": "Dream", "value": "Mine only", "visibility": "player_private"},
        ],
    )
    r = await push(gm_client, ready, "lore_entry", entry.id)
    assert r.status_code == 202
    cmd = await only_command(db, ready)
    doc = cmd.payload["document"]
    s = doc["system"]
    assert doc["name"] == "Captain Mirelle"
    assert s["attributes"]["ac"]["value"] == 18
    assert s["attributes"]["hp"] == {"value": 40, "max": 40}
    assert s["details"]["level"]["value"] == 3
    assert s["perception"]["mod"] == 9
    assert s["traits"]["size"]["value"] == "med"
    assert s["abilities"]["str"]["mod"] == 3 and s["abilities"]["cha"]["mod"] == 2
    assert "Port Vell" in s["details"]["publicNotes"]
    assert "A harbour captain." in s["details"]["publicNotes"]
    assert "docks" in s["details"]["privateNotes"]
    assert "Owes the guild" in s["details"]["privateNotes"]
    everything = json.dumps(cmd.payload)
    assert "Mine only" not in everything
    assert "A player's own note" not in everything


async def test_page_with_a_sheet_projection_reads_the_legacy_block(
    db, ready, gm_client
):
    projection = {
        "kind": "sheet",
        "entity_kind": "creature",
        "block": [],
        "values": {"hp": {"max": 99}},
        "summary": "",
        "legacy": {
            "system": "pf2e",
            "schema_version": 1,
            "values": {"armor_class": 22, "hit_points": 61, "creature_level": 5},
            "visibility": "gm",
        },
    }
    entry = await page(db, ready, stats=projection)
    assert (await push(gm_client, ready, "lore_entry", entry.id)).status_code == 202
    s = (await only_command(db, ready)).payload["document"]["system"]
    assert s["attributes"]["ac"]["value"] == 22
    assert s["attributes"]["hp"]["max"] == 61
    assert s["details"]["level"]["value"] == 5


async def test_player_private_stats_are_not_pushed(db, ready, gm_client):
    entry = await page(db, ready, stats={**ENVELOPE, "visibility": "player_private"})
    assert (await push(gm_client, ready, "lore_entry", entry.id)).status_code == 202
    s = (await only_command(db, ready)).payload["document"]["system"]
    assert "attributes" not in s


async def test_page_of_another_campaign_or_trashed_is_404(
    db, ready, gm_client, gm_user
):
    other = Campaign(name="Other", owner_id=gm_user.id)
    db.add(other)
    await db.flush()
    foreign = await page(db, other)
    assert (await push(gm_client, ready, "lore_entry", foreign.id)).status_code == 404
    mine = await page(db, ready)
    mine.deleted_at = NOW
    await db.flush()
    assert (await push(gm_client, ready, "lore_entry", mine.id)).status_code == 404


async def test_unidentified_item_is_sent_under_its_true_name(db, ready, gm_client):
    entry = await page(db, ready, title="Sunblade", player_title="A tarnished sword")
    await push(gm_client, ready, "lore_entry", entry.id)
    assert (await only_command(db, ready)).label == "Sunblade"


# ── Source: a rules-library creature ─────────────────────────────────────────


async def pack_and_creature(
    db,
    system_id,
    *,
    path="packs/pf2e/pathfinder-bestiary/goblin.json",
    scope="instance",
    campaign_id=None,
    visibility="members",
    kind="creature",
):
    pack = ContentPack(
        scope=scope,
        campaign_id=campaign_id,
        system_id=system_id,
        key=f"p-{uuid.uuid4().hex[:8]}",
        name="Bestiary",
        format="foundry",
        status="active",
        licence={},
        default_visibility="members",
        counts={},
    )
    db.add(pack)
    await db.flush()
    entry = ReferenceEntry(
        pack_id=pack.id,
        system_id=system_id,
        kind=kind,
        slug=f"goblin-{uuid.uuid4().hex[:6]}",
        name="Goblin Warrior",
        level=-1,
        summary="A small fighter.",
        body_md="Mean and quick.",
        stats={
            "system": "pf2e",
            "schema_version": 1,
            "values": {"armor_class": 16, "hit_points": 6, "creature_level": -1},
        },
        extra={
            "foundry_type": "npc",
            "img": "systems/pf2e/icons/goblin.webp",
            "system": {"attributes": {"ac": {"value": 1}}, "resources": {"x": 2}},
        },
        source_ref={"format": "foundry", "id": "gob123", "path": path},
        visibility=visibility,
    )
    db.add(entry)
    await db.flush()
    return entry


async def test_reference_creature_with_a_compendium_path(db, ready, gm_client):
    entry = await pack_and_creature(db, game_systems_id())
    r = await push(gm_client, ready, "reference_entry", entry.id)
    assert r.status_code == 202
    # The adapter found a compendium, so the module can import it whole.
    assert "warning" not in r.json()
    cmd = await only_command(db, ready)
    assert cmd.payload["compendium"] == {
        "pack": "pf2e.pathfinder-bestiary",
        "id": "gob123",
    }
    doc = cmd.payload["document"]
    s = doc["system"]
    assert doc["name"] == "Goblin Warrior"
    assert doc["img"] == "systems/pf2e/icons/goblin.webp"
    assert s["attributes"]["ac"]["value"] == 16  # mapped values win
    assert s["resources"] == {"x": 2}  # extra.system is kept under them
    assert s["details"]["level"]["value"] == -1


async def test_reference_creature_without_a_compendium_path_says_so(
    db, ready, gm_client
):
    entry = await pack_and_creature(db, game_systems_id(), path="goblin.json")
    r = await push(gm_client, ready, "reference_entry", entry.id)
    assert r.status_code == 202
    assert r.json()["warning"] == "Sent without its attacks, actions or spells."
    cmd = await only_command(db, ready)
    assert cmd.payload["compendium"] is None
    assert (
        "without its attacks"
        in cmd.payload["document"]["system"]["details"]["publicNotes"]
    )


async def test_gm_only_creature_is_sendable_by_the_gm(db, ready, gm_client):
    entry = await pack_and_creature(db, game_systems_id(), visibility="gm")
    assert (
        await push(gm_client, ready, "reference_entry", entry.id)
    ).status_code == 202


async def test_creature_of_another_system_or_pack_is_404(
    db, ready, gm_client, gm_user, game_systems
):
    other_system = await pack_and_creature(db, game_systems["dnd5e"].id)
    assert (
        await push(gm_client, ready, "reference_entry", other_system.id)
    ).status_code == 404

    other = Campaign(name="Other", owner_id=gm_user.id)
    db.add(other)
    await db.flush()
    private_pack = await pack_and_creature(
        db, game_systems_id(), scope="campaign", campaign_id=other.id
    )
    assert (
        await push(gm_client, ready, "reference_entry", private_pack.id)
    ).status_code == 404


async def test_a_spell_is_not_an_actor(db, ready, gm_client):
    entry = await pack_and_creature(db, game_systems_id(), kind="spell")
    assert (
        await push(gm_client, ready, "reference_entry", entry.id)
    ).status_code == 422


def game_systems_id():
    return game_system_service.PF2E_SYSTEM_ID


# ── Links: create, update, unchanged ─────────────────────────────────────────


async def test_second_send_updates_and_a_third_is_unchanged(db, ready, gm_client):
    run = await npc_run(db, ready)
    first = (await push(gm_client, ready, "generation_result", run.id)).json()
    cmd = await only_command(db, ready)
    assert first["command"]["kind"] == "create_actor"
    link_flag = cmd.payload["document"]["flags"]["quest-board"]["link"]
    await finish(db, cmd, "actor-1", created=True)

    link = (await db.execute(select(FoundryLink))).scalar_one()
    assert str(link.id) == link_flag and link.document_id == "actor-1"
    assert link.last_push_hash and link.last_pushed_at == NOW
    old_hash = link.last_push_hash
    assert cmd.status == "done" and cmd.link_id == link.id

    # Nothing changed: nothing queued.
    r = await push(gm_client, ready, "generation_result", run.id)
    assert r.status_code == 200
    assert r.json() == {"command": None, "delivery": "unchanged"}
    assert (
        await db.scalar(
            select(FoundryCommand.id).where(FoundryCommand.status == "queued")
        )
    ) is None

    # The source changed: an update to the same actor, same link flag.
    run.output = {"npcs": [{**run.output["npcs"][0], "occupation": "Harbour pilot"}]}
    await db.flush()
    r = await push(gm_client, ready, "generation_result", run.id)
    assert r.status_code == 202 and r.json()["command"]["kind"] == "update_actor"
    update = (
        await db.execute(
            select(FoundryCommand).where(FoundryCommand.status == "queued")
        )
    ).scalar_one()
    assert update.payload["document_id"] == "actor-1"
    assert update.payload["document"]["flags"]["quest-board"]["link"] == link_flag
    assert "compendium" not in update.payload
    assert update.link_id == link.id
    await finish(db, update, "actor-1", created=False)
    await db.refresh(link)
    assert link.last_push_hash != old_hash


async def test_force_sends_even_when_unchanged(db, ready, gm_client):
    run = await npc_run(db, ready)
    await push(gm_client, ready, "generation_result", run.id)
    await finish(db, await only_command(db, ready))
    r = await push(gm_client, ready, "generation_result", run.id, force=True)
    assert r.status_code == 202 and r.json()["command"]["kind"] == "update_actor"


async def test_a_moved_document_id_moves_the_link(db, ready, gm_client):
    run = await npc_run(db, ready)
    await push(gm_client, ready, "generation_result", run.id)
    await finish(db, await only_command(db, ready), "old-id")
    await push(gm_client, ready, "generation_result", run.id, force=True)
    update = (
        await db.execute(
            select(FoundryCommand).where(FoundryCommand.status == "queued")
        )
    ).scalar_one()
    # The GM deleted the actor in Foundry; the module made a new one.
    await finish(db, update, "new-id", created=True)
    link = (await db.execute(select(FoundryLink))).scalar_one()
    assert link.document_id == "new-id"
    assert (await db.scalar(select(func.count(FoundryLink.id)))) == 1


async def test_links_are_per_source_index(db, ready, gm_client):
    run = await npc_run(db, ready)
    run.output = {"npcs": [run.output["npcs"][0], {"name": "Second"}]}
    await db.flush()
    await push(gm_client, ready, "generation_result", run.id)
    await push(gm_client, ready, "generation_result", run.id, source_index=1)
    labels = sorted((await db.execute(select(FoundryCommand.label))).scalars())
    assert labels == ["Aldous Pellow", "Second"]


async def test_unpairing_drops_links_and_cancels_what_waits(
    db, ready, gm_client, gm_user
):
    run = await npc_run(db, ready)
    await push(gm_client, ready, "generation_result", run.id)
    await finish(db, await only_command(db, ready))
    other = await npc_run(db, ready, name="Waiting One")
    await push(gm_client, ready, "generation_result", other.id)

    await foundry_link.unpair_world(db, ready.id)
    await db.flush()
    db.expire_all()
    assert (await db.execute(select(FoundryLink))).first() is None
    assert (await db.execute(select(FoundryWorld))).first() is None
    waiting = (
        await db.execute(
            select(FoundryCommand).where(FoundryCommand.label == "Waiting One")
        )
    ).scalar_one()
    assert waiting.status == "cancelled" and waiting.error_code == "unpaired"


# ── Double click, cancel, lists, status ──────────────────────────────────────


async def test_double_click_returns_the_same_command(db, ready, gm_client, env):
    run = await npc_run(db, ready)
    a = await push(gm_client, ready, "generation_result", run.id)
    b = await push(gm_client, ready, "generation_result", run.id)
    assert (a.status_code, b.status_code) == (202, 200)
    assert a.json()["command"]["id"] == b.json()["command"]["id"]
    assert len(env.redis.published) == 1
    await only_command(db, ready)


async def test_cancel_only_while_queued(db, ready, gm_client):
    run = await npc_run(db, ready)
    cid = (await push(gm_client, ready, "generation_result", run.id)).json()["command"][
        "id"
    ]
    cmd = await only_command(db, ready)

    cmd.status = "sent"
    await db.flush()
    r = await gm_client.delete(url(ready, f"/commands/{cid}"))
    assert r.status_code == 409
    assert r.json()["detail"] == "You can cancel only something that's still waiting."

    cmd.status = "queued"
    await db.flush()
    assert (await gm_client.delete(url(ready, f"/commands/{cid}"))).status_code == 204
    await db.refresh(cmd)
    assert cmd.status == "cancelled" and cmd.done_at is not None
    assert (await gm_client.delete(url(ready, f"/commands/{cid}"))).status_code == 409
    # Cancelled frees the source for a new send.
    assert (
        await push(gm_client, ready, "generation_result", run.id)
    ).status_code == 202


async def test_cancel_unknown_or_other_campaigns_command_is_404(
    db, ready, gm_client, gm_user
):
    assert (
        await gm_client.delete(url(ready, f"/commands/{uuid.uuid4()}"))
    ).status_code == 404
    other = Campaign(name="Other", owner_id=gm_user.id)
    db.add(other)
    await db.flush()
    db.add(CampaignMember(campaign_id=other.id, user_id=gm_user.id, role=MemberRole.gm))
    run = await npc_run(db, other)
    foreign = FoundryCommand(
        campaign_id=other.id,
        kind="create_actor",
        payload={},
        source_type="generation_result",
        source_id=run.id,
        label="x",
        expires_at=NOW + timedelta(days=1),
    )
    db.add(foreign)
    await db.flush()
    assert (
        await gm_client.delete(url(ready, f"/commands/{foreign.id}"))
    ).status_code == 404
    await db.refresh(foreign)
    assert foreign.status == "queued"


async def test_command_lists(db, ready, gm_client):
    for n in range(23):
        db.add(
            FoundryCommand(
                campaign_id=ready.id,
                kind="create_actor",
                payload={},
                source_type="generation_result",
                source_id=uuid.uuid4(),
                label=f"n{n}",
                status="done" if n < 21 else "queued",
                created_at=NOW + timedelta(minutes=n),
                expires_at=NOW + timedelta(days=14),
            )
        )
    await db.flush()
    waiting = (await gm_client.get(url(ready, "/commands?status=waiting"))).json()[
        "commands"
    ]
    assert [c["label"] for c in waiting] == ["n21", "n22"]
    assert set(waiting[0]) == {
        "id",
        "kind",
        "label",
        "status",
        "attempts",
        "error_code",
        "error",
        "created_at",
        "done_at",
    }
    assert [
        c["label"]
        for c in (await gm_client.get(url(ready, "/commands"))).json()["commands"]
    ] == ["n21", "n22"]
    recent = (await gm_client.get(url(ready, "/commands?status=recent"))).json()[
        "commands"
    ]
    assert len(recent) == 20 and recent[0]["label"] == "n22"
    assert (await gm_client.get(url(ready, "/commands?status=nope"))).status_code == 422
    assert (await gm_client.get(url(ready))).json()["waiting"] == 2


async def test_push_status(db, ready, gm_client):
    run = await npc_run(db, ready)
    q = f"/push-status?source_type=generation_result&source_id={run.id}&source_index=0"
    assert (await gm_client.get(url(ready, q))).json() == {
        "linked": False,
        "last_pushed_at": None,
        "command": None,
    }
    await push(gm_client, ready, "generation_result", run.id)
    body = (await gm_client.get(url(ready, q))).json()
    assert body["linked"] is False and body["command"]["status"] == "queued"
    await finish(db, await only_command(db, ready))
    body = (await gm_client.get(url(ready, q))).json()
    assert (
        body["linked"] is True
        and body["last_pushed_at"]
        and body["command"]["status"] == "done"
    )


async def test_push_status_does_not_leak_another_campaigns_link(
    db, ready, gm_client, gm_user
):
    run = await npc_run(db, ready)
    await push(gm_client, ready, "generation_result", run.id)
    await finish(db, await only_command(db, ready))
    other = Campaign(name="Other", owner_id=gm_user.id)
    db.add(other)
    await db.flush()
    db.add(CampaignMember(campaign_id=other.id, user_id=gm_user.id, role=MemberRole.gm))
    await db.flush()
    q = f"/push-status?source_type=generation_result&source_id={run.id}"
    body = (await gm_client.get(url(other, q))).json()
    assert body == {"linked": False, "last_pushed_at": None, "command": None}


async def test_push_is_rate_limited(db, ready, gm_client):
    run = await npc_run(db, ready)
    codes = [
        (await push(gm_client, ready, "generation_result", run.id)).status_code
        for _ in range(31)
    ]
    assert codes[-1] == 429


async def test_payload_over_the_cap_is_refused(db, ready, gm_client, monkeypatch):
    monkeypatch.setattr(foundry_push, "PAYLOAD_MAX_BYTES", 200)
    run = await npc_run(db, ready)
    r = await push(gm_client, ready, "generation_result", run.id)
    assert r.status_code == 422
    assert r.json()["detail"] == "This is too large to send to Foundry."
    assert (await db.scalar(select(FoundryCommand.id))) is None


async def test_unpair_route_ends_the_holder_key_and_nudges(db, ready, gm_client, env):
    await env.redis.set(foundry_link.holder_key(ready.id), json.dumps({"conn": "c"}))
    assert (await gm_client.delete(url(ready))).status_code == 204
    assert await env.redis.get(foundry_link.holder_key(ready.id)) is None
    assert (foundry_push.NUDGE_CHANNEL, str(ready.id)) in env.redis.published


async def test_page_text_goes_by_audience(db, ready, gm_client):
    """Open text is public; :::gm blocks are GM notes; :::for and :::party
    blocks (players' text) are never sent (security review, #9)."""
    body = (
        "A harbour captain.\n\n"
        ":::gm\nSecretly a smuggler.\n:::\n\n"
        ":::for @Priya\nPriya owes her money.\n:::\n\n"
        ":::party\nThe party saw her ship.\n:::\n"
    )
    entry = await page(db, ready, body=body)
    r = await push(gm_client, ready, "lore_entry", entry.id)
    assert r.status_code == 202
    cmd = await only_command(db, ready)
    notes = cmd.payload["document"]["system"]["details"]
    assert "A harbour captain." in notes["publicNotes"]
    assert "smuggler" not in notes["publicNotes"]
    assert "smuggler" in notes["privateNotes"]
    everything = json.dumps(cmd.payload)
    assert "owes her money" not in everything
    assert "saw her ship" not in everything
    assert ":::" not in everything


async def test_gm_only_page_has_no_public_text(db, ready, gm_client):
    entry = await page(
        db,
        ready,
        body="A spy in the guild.\n\n:::gm\nReports to the duke.\n:::\n",
        summary="A spy",
    )
    entry.audience_kind = "gm"
    await db.flush()
    r = await push(gm_client, ready, "lore_entry", entry.id)
    assert r.status_code == 202
    cmd = await only_command(db, ready)
    notes = cmd.payload["document"]["system"]["details"]
    assert "spy" not in notes.get("publicNotes", "").lower()
    assert "A spy in the guild." in notes["privateNotes"]
    assert "Reports to the duke." in notes["privateNotes"]


async def test_sidebar_rows_go_by_an_allowlist(db, ready, gm_client):
    """Only the table's rows are public and only the GMs' are GM notes; a
    party's, a player's own, chosen people's or an unknown audience's row is
    never sent (security review, #9)."""
    entry = await page(
        db,
        ready,
        sidebar_fields=[
            {"label": "Home", "value": "Port Vell", "audience": {"kind": "table"}},
            {"label": "Debt", "value": "Owes the guild", "audience": {"kind": "gm"}},
            {
                "label": "Oath",
                "value": "Sworn to the party",
                "audience": {"kind": "party"},
            },
            {"label": "Crush", "value": "Chosen only", "audience": {"kind": "chosen"}},
            {"label": "Odd", "value": "Unknown kind", "audience": {"kind": "martian"}},
            {"label": "Old", "value": "Legacy private", "visibility": "player_private"},
            {"label": "Old2", "value": "Legacy weird", "visibility": "sometimes"},
        ],
    )
    r = await push(gm_client, ready, "lore_entry", entry.id)
    assert r.status_code == 202
    cmd = await only_command(db, ready)
    notes = cmd.payload["document"]["system"]["details"]
    assert "Port Vell" in notes["publicNotes"]
    assert "Owes the guild" in notes["privateNotes"]
    assert "Owes the guild" not in notes["publicNotes"]
    everything = json.dumps(cmd.payload)
    for gone in (
        "Sworn to the party",
        "Chosen only",
        "Unknown kind",
        "Legacy private",
        "Legacy weird",
    ):
        assert gone not in everything


# ── Small faults in the queue (#1776) ────────────────────────────────────────


async def _give_up(db, cmd, code="no_answer"):
    cmd.status, cmd.error_code, cmd.attempts = "failed", code, 5
    cmd.created_at = NOW - timedelta(hours=1)
    await db.flush()


@pytest.mark.parametrize("code", ["no_answer", "expired"])
async def test_an_answer_after_quest_board_gave_up_is_still_taken(
    db, ready, gm_client, code
):
    run = await npc_run(db, ready)
    await push(gm_client, ready, "generation_result", run.id)
    cmd = await only_command(db, ready)
    await _give_up(db, cmd, code)
    assert (await finish(db, cmd, "actor-1")).status == "done"
    assert (await db.scalar(select(FoundryLink.document_id))) == "actor-1"


async def test_a_command_that_expired_unsent_takes_no_answer(db, ready, gm_client):
    run = await npc_run(db, ready)
    await push(gm_client, ready, "generation_result", run.id)
    cmd = await only_command(db, ready)
    await _give_up(db, cmd, "expired")
    cmd.attempts = 0
    await db.flush()
    assert await finish(db, cmd, "actor-1") is None


async def test_trying_again_after_no_answer_names_the_same_document(
    db, ready, gm_client
):
    """Foundry may have made it: a create under a new link would be a second."""
    run = await npc_run(db, ready)
    await push(gm_client, ready, "generation_result", run.id)
    first = await only_command(db, ready)
    link = first.payload["document"]["flags"]["quest-board"]["link"]
    await _give_up(db, first)
    r = await push(gm_client, ready, "generation_result", run.id)
    assert r.status_code == 202
    again = (
        await db.execute(select(FoundryCommand).where(FoundryCommand.id != first.id))
    ).scalar_one()
    assert again.kind == "update_actor" and again.payload["document_id"] == link
    assert again.payload["document"]["flags"]["quest-board"]["link"] == link


async def test_trying_again_after_a_refusal_is_a_new_document(db, ready, gm_client):
    run = await npc_run(db, ready)
    await push(gm_client, ready, "generation_result", run.id)
    first = await only_command(db, ready)
    await _give_up(db, first, "foundry_error")
    await push(gm_client, ready, "generation_result", run.id)
    again = (
        await db.execute(select(FoundryCommand).where(FoundryCommand.id != first.id))
    ).scalar_one()
    assert again.kind == "create_actor"


async def test_a_failure_goes_from_the_list_once_the_thing_is_sent(
    db, ready, gm_client
):
    run, other = await npc_run(db, ready), await npc_run(db, ready, name="Second")
    await push(gm_client, ready, "generation_result", other.id)
    await _give_up(db, await only_command(db, ready), "foundry_error")
    await push(gm_client, ready, "generation_result", run.id)
    first = (
        await db.execute(
            select(FoundryCommand).where(FoundryCommand.source_id == run.id)
        )
    ).scalar_one()
    await _give_up(db, first, "foundry_error")
    listed = "/commands?status=recent"

    async def failed():
        body = (await gm_client.get(url(ready, listed))).json()
        return sorted(c["label"] for c in body["commands"] if c["status"] == "failed")

    assert await failed() == ["Aldous Pellow", "Second"]
    await push(gm_client, ready, "generation_result", run.id)
    assert await failed() == ["Aldous Pellow", "Second"]  # sent, not there yet
    second = (
        await db.execute(
            select(FoundryCommand).where(
                FoundryCommand.source_id == run.id, FoundryCommand.id != first.id
            )
        )
    ).scalar_one()
    await finish(db, second)
    assert await failed() == ["Second"]


async def test_a_map_that_was_not_shown_is_not_a_failure_to_act_on(
    db, ready, gm_client
):
    db.add(
        FoundryCommand(
            campaign_id=ready.id,
            kind="view_scene",
            payload={"scene_id": "M1"},
            source_type="scene",
            source_id=uuid.uuid4(),
            source_index=0,
            label="The coast road",
            status="failed",
            error_code="expired",
            created_at=NOW,
            expires_at=NOW,
        )
    )
    await db.flush()
    body = (await gm_client.get(url(ready, "/commands?status=recent"))).json()
    assert body["commands"] == []


async def test_a_page_that_became_another_kind_gets_a_link_of_its_own(
    db, ready, gm_client
):
    """The actor's link is also on the GM-only journal made beside it, so a page
    sent as a journal must not name it."""
    entry = await page(db, ready)
    await push(gm_client, ready, "lore_entry", entry.id)
    first = await only_command(db, ready)
    link = first.payload["document"]["flags"]["quest-board"]["link"]
    await _give_up(db, first)
    entry.entry_type = LoreType.settlement
    await db.flush()
    assert (await push(gm_client, ready, "lore_entry", entry.id)).status_code == 202
    again = (
        await db.execute(select(FoundryCommand).where(FoundryCommand.id != first.id))
    ).scalar_one()
    assert again.kind == "create_journal"
    assert again.payload["document"]["flags"]["quest-board"]["link"] != link
