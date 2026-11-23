"""A linked character's Foundry portrait becomes its page's picture (#1428, D354).

The fetch goes through ``image_service.fetch_remote_image`` against a mock
transport with DNS faked, so no test reaches the network.
"""

import httpx
import pytest
from sqlalchemy import select

from app.models.campaign import CampaignMember, MemberRole
from app.models.campaign_character import CampaignCharacter
from app.models.foundry import FoundryWorld
from app.models.lore_entry import LoreEntry, LoreType
from app.services import foundry_link, foundry_members, image_service
from tests.foundry.conftest import FakeSocket, hello_msg, make_world, pair_msg, until
from tests.foundry.test_journals import page
from tests.foundry.test_socket import _rows
from tests.foundry.test_members import KEYS, add_character, sent_actor
from tests.wiki.test_pictures_and_files import (
    PUBLIC,
    _addresses,
    _png,
    _streamed,
)

ORIGIN = "https://foundry.example.org"


# ── What the server will fetch ───────────────────────────────────────────────


@pytest.mark.parametrize(
    "img,expected",
    [
        ("worlds/w/a.webp", "https://foundry.example.org/worlds/w/a.webp"),
        ("/worlds/w/a.png", "https://foundry.example.org/worlds/w/a.png"),
        ("worlds/w/my pic.JPG", "https://foundry.example.org/worlds/w/my%20pic.JPG"),
        (
            "https://foundry.example.org/worlds/w/a.gif",
            "https://foundry.example.org/worlds/w/a.gif",
        ),
    ],
)
def test_a_path_or_an_own_origin_url_is_resolved_against_the_origin(img, expected):
    assert foundry_members.portrait_url(ORIGIN, img)[0] == expected


@pytest.mark.parametrize(
    "img",
    [
        "https://evil.example.com/a.png",  # foreign origin
        "https://foundry.example.org:8443/a.png",  # same host, other port
        "http://foundry.example.org/a.png",  # other scheme
        "//evil.example.com/a.png",
        "https://u:p@foundry.example.org/a.png",
        "worlds/../../etc/a.png",
        "icons/svg/mystery-man.svg",
        "worlds/w/a.png?x=1",
        "worlds/w/a\\b.png",
        "worlds/w/a.png\n",
        "",
        None,
    ],
)
def test_anything_off_the_origin_or_odd_is_not_fetched(img):
    assert foundry_members.portrait_url(ORIGIN, img) is None


@pytest.mark.parametrize(
    "origin",
    [
        None,
        "",
        "null",
        "http://foundry.example.org",
        "https://x.example/p?q",
        "ftp://x",
    ],
)
def test_no_usable_origin_means_no_fetch(origin):
    assert foundry_members.portrait_url(origin, "worlds/w/a.png") is None


def test_validate_snapshot_keeps_a_capped_img():
    out = foundry_members.validate_snapshot(
        {
            "actors": [
                sent_actor("A1", img="worlds/w/a.png"),
                sent_actor("A2", "Two", img="x" * 301),
                sent_actor("A3", "Three", img=5),
            ]
        },
        KEYS,
    )
    assert [a["img"] for a in out] == ["worlds/w/a.png", None, None]


# ── Which pages are asked for ────────────────────────────────────────────────


async def linked_page(db, campaign, user, source="gm", **kw):
    world = (
        await db.execute(
            select(FoundryWorld)
            .where(FoundryWorld.campaign_id == campaign.id)
            .execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()
    if world is None:
        world = await make_world(db, campaign, user)
    world.origin = ORIGIN
    await db.flush()
    entry = await page(
        db, campaign, entry_type=LoreType.player_character, title="Skell Eton", **kw
    )
    if await db.get(CampaignMember, (campaign.id, user.id)) is None:
        db.add(
            CampaignMember(
                campaign_id=campaign.id, user_id=user.id, role=MemberRole.player
            )
        )
        await db.flush()
    char = await add_character(
        db,
        campaign,
        user,
        "Skell Eton",
        lore_entry_id=entry.id,
        foundry_document_id="A1",
        foundry_link_source=source,
    )
    return entry, char


def actors(img="worlds/w/a.png", owners=("Someone",)):
    return foundry_members.validate_snapshot(
        {"actors": [sent_actor("A1", img=img, owners=list(owners))]}, KEYS
    )


async def jobs(db, campaign, snapshot=None, stored=ORIGIN, live=ORIGIN):
    return await foundry_members.portrait_jobs(
        db, campaign.id, snapshot or actors(), stored, live
    )


async def test_a_gm_linked_page_without_a_picture_is_asked_for(
    db, pf2e_campaign, gm_user
):
    entry, _ = await linked_page(db, pf2e_campaign, gm_user)
    got = await jobs(db, pf2e_campaign)
    assert [(j[0], j[1]) for j in got] == [
        (entry.id, "https://foundry.example.org/worlds/w/a.png")
    ]


async def test_a_page_with_a_picture_is_never_asked_for(db, pf2e_campaign, gm_user):
    await linked_page(db, pf2e_campaign, gm_user, image_url="/api/chosen")
    assert await jobs(db, pf2e_campaign) == []


async def test_a_foreign_origin_is_not_asked_for(db, pf2e_campaign, gm_user):
    await linked_page(db, pf2e_campaign, gm_user)
    snap = actors("https://evil.example.com/a.png")
    assert await jobs(db, pf2e_campaign, snap) == []


async def test_only_the_origin_a_gm_paired_is_used(db, pf2e_campaign, gm_user):
    await linked_page(db, pf2e_campaign, gm_user)
    # A world never paired with an origin fetches nothing.
    assert await jobs(db, pf2e_campaign, stored=None) == []
    # A socket now claiming another origin fetches nothing, and its host is
    # never the one fetched from.
    assert await jobs(db, pf2e_campaign, live="https://169.254.169.254") == []
    assert await jobs(db, pf2e_campaign, live=None) == []


async def test_an_automatic_link_needs_the_players_own_actor_ownership(
    db, pf2e_campaign, player_user
):
    await linked_page(db, pf2e_campaign, player_user, source="auto")
    assert await jobs(db, pf2e_campaign) == []
    mine = actors(owners=[player_user.effective_display_name.upper()])
    assert len(await jobs(db, pf2e_campaign, mine)) == 1


async def test_a_gm_only_campaign_takes_portraits_from_gm_links_alone(
    db, pf2e_campaign, player_user
):
    pf2e_campaign.media_add_mode = "gm_only"
    await db.flush()
    await linked_page(db, pf2e_campaign, player_user, source="auto")
    mine = actors(owners=[player_user.effective_display_name])
    assert await jobs(db, pf2e_campaign, mine) == []
    char = (
        await db.execute(
            select(CampaignCharacter).execution_options(populate_existing=True)
        )
    ).scalar_one()
    char.foundry_link_source = "gm"
    await db.flush()
    assert len(await jobs(db, pf2e_campaign, mine)) == 1


async def test_a_pairing_binds_the_origin_and_a_hello_cannot_move_it(
    env, campaign, gm_user
):
    code, _ = await foundry_link.create_pairing_code(env.redis, campaign.id, gm_user.id)
    ws = FakeSocket()
    env.start(ws, origin="https://Foundry.Example.org/")
    ws.feed(pair_msg(code))
    await until(lambda: "paired" in ws.types())
    token = next(m for m in ws.sent if m["type"] == "paired")["token"]
    assert (await _rows(env, FoundryWorld))[0].origin == ORIGIN

    ws2 = FakeSocket()
    env.start(ws2, origin="https://internal.example")
    ws2.feed(hello_msg(token))
    await until(lambda: len(ws2.sent) > 0)
    assert (await _rows(env, FoundryWorld))[0].origin == ORIGIN


@pytest.mark.parametrize("again", [ORIGIN, "https://other.example.org"])
async def test_pairing_again_clears_the_administrators_trust(
    env, db, campaign, gm_user, again
):
    from datetime import datetime, timezone

    code, _ = await foundry_link.create_pairing_code(env.redis, campaign.id, gm_user.id)
    ws = FakeSocket()
    env.start(ws, origin=ORIGIN)
    ws.feed(pair_msg(code))
    await until(lambda: "paired" in ws.types())
    world = (await _rows(env, FoundryWorld))[0]
    world.local_network_trusted_at = datetime.now(timezone.utc)
    world.local_network_trusted_by_id = gm_user.id
    world.local_network_trusted_origin = ORIGIN
    await db.flush()

    code2, _ = await foundry_link.create_pairing_code(
        env.redis, campaign.id, gm_user.id
    )
    ws2 = FakeSocket()
    env.start(ws2, origin=again)
    ws2.feed(pair_msg(code2))
    await until(lambda: "paired" in ws2.types())
    world = (await _rows(env, FoundryWorld))[0]
    assert world.local_network_trusted_at is None
    assert world.local_network_trusted_by_id is None
    assert world.local_network_trusted_origin is None


# ── The worker ───────────────────────────────────────────────────────────────


@pytest.fixture
def wire(monkeypatch, media_root, same_task_session):
    state = {"dns": {"foundry.example.org": PUBLIC}, "requests": [], "handler": None}
    monkeypatch.setattr(
        "app.services.image_service.socket.getaddrinfo", _addresses(state["dns"])
    )

    def handler(request):
        state["requests"].append(str(request.url))
        return _streamed(state["handler"](request))

    monkeypatch.setattr(
        image_service, "_guarded_transport", lambda **k: httpx.MockTransport(handler)
    )
    return state


def ok(body):
    return lambda request: httpx.Response(
        200, content=body, headers={"content-type": "image/png"}
    )


HOST = "foundry.example.org"
URL = "https://foundry.example.org/worlds/w/a.png"


async def fresh(db, entry):
    return (
        await db.execute(
            select(LoreEntry.image_url)
            .where(LoreEntry.id == entry.id)
            .execution_options(populate_existing=True)
        )
    ).scalar_one()


async def test_a_page_without_a_picture_gets_the_portrait(
    db, pf2e_campaign, gm_user, wire, media_root
):
    entry, _ = await linked_page(db, pf2e_campaign, gm_user)
    wire["handler"] = ok(_png())
    assert await foundry_members.set_portrait(entry.id, pf2e_campaign.id, URL, HOST)
    assert (await fresh(db, entry)).startswith(
        f"/api/campaigns/{pf2e_campaign.id}/lore/{entry.id}/image"
    )
    assert image_service.get_entry_image_path(pf2e_campaign.id, entry.id) is not None
    row = (
        await db.execute(
            select(LoreEntry)
            .where(LoreEntry.id == entry.id)
            .execution_options(populate_existing=True)
        )
    ).scalar_one()
    assert row.image_source_url == URL
    assert row.image_fetched_at is not None and row.image_added_at is not None
    assert staged_files(media_root) == []


def staged_files(media_root):
    staging = media_root / "private" / ".staging"
    return list(staging.iterdir()) if staging.exists() else []


async def test_a_picture_chosen_while_it_was_fetched_keeps_its_file_and_address(
    db, pf2e_campaign, gm_user, wire, media_root, monkeypatch
):
    entry, _ = await linked_page(db, pf2e_campaign, gm_user)
    wire["handler"] = ok(_png())
    real = image_service.stage_picture

    def gm_uploads_meanwhile(data):
        # The GM's upload lands after the fetch, before the claim.
        image_service.save_uploaded_image(_png((9, 9)), pf2e_campaign.id, entry.id)
        return real(data)

    monkeypatch.setattr(image_service, "stage_picture", gm_uploads_meanwhile)
    mine = image_service.get_entry_image_path(pf2e_campaign.id, entry.id)
    assert mine is None
    assert not await foundry_members.set_portrait(entry.id, pf2e_campaign.id, URL, HOST)
    path = image_service.get_entry_image_path(pf2e_campaign.id, entry.id)
    from PIL import Image

    assert Image.open(path).size == (9, 9)
    assert staged_files(media_root) == []
    # No claim was made, so the address is untouched (the GM's route sets it).
    assert not await fresh(db, entry)


async def test_a_page_deleted_meanwhile_is_not_claimed(
    db, pf2e_campaign, gm_user, wire, media_root, monkeypatch
):
    from datetime import datetime, timezone

    entry, _ = await linked_page(db, pf2e_campaign, gm_user)
    wire["handler"] = ok(_png())
    real = image_service.stage_picture

    def trashed_meanwhile(data):
        entry.deleted_at = datetime.now(timezone.utc)
        return real(data)

    monkeypatch.setattr(image_service, "stage_picture", trashed_meanwhile)
    assert not await foundry_members.set_portrait(entry.id, pf2e_campaign.id, URL, HOST)
    assert image_service.get_entry_image_path(pf2e_campaign.id, entry.id) is None
    assert staged_files(media_root) == []


async def test_a_page_with_a_picture_is_untouched_and_nothing_is_fetched(
    db, pf2e_campaign, gm_user, wire
):
    entry, _ = await linked_page(db, pf2e_campaign, gm_user, image_url="/api/chosen")
    wire["handler"] = ok(_png())
    assert not await foundry_members.set_portrait(entry.id, pf2e_campaign.id, URL, HOST)
    assert await fresh(db, entry) == "/api/chosen"
    assert wire["requests"] == []


async def test_a_redirect_to_another_host_is_refused(db, pf2e_campaign, gm_user, wire):
    entry, _ = await linked_page(db, pf2e_campaign, gm_user)
    wire["dns"]["cdn.example.net"] = PUBLIC

    def handler(request):
        if request.url.host == HOST:
            return httpx.Response(
                302, headers={"location": "https://cdn.example.net/a.png"}
            )
        raise AssertionError("the other host must never be asked")

    wire["handler"] = handler
    assert not await foundry_members.set_portrait(entry.id, pf2e_campaign.id, URL, HOST)
    assert not await fresh(db, entry)


async def test_an_oversize_picture_is_refused(
    db, pf2e_campaign, gm_user, wire, monkeypatch
):
    entry, _ = await linked_page(db, pf2e_campaign, gm_user)
    monkeypatch.setattr(image_service, "_URL_IMPORT_MAX_BYTES", 100)
    wire["handler"] = ok(_png((400, 400)))
    assert not await foundry_members.set_portrait(entry.id, pf2e_campaign.id, URL, HOST)
    assert not await fresh(db, entry)


@pytest.mark.parametrize(
    "ip", ["10.0.0.5", "127.0.0.1", "192.168.1.9", "169.254.169.254"]
)
async def test_a_private_address_is_refused_even_for_the_origin_itself(
    db, pf2e_campaign, gm_user, wire, ip
):
    entry, _ = await linked_page(db, pf2e_campaign, gm_user)
    wire["dns"][HOST] = ip
    wire["handler"] = ok(_png())
    assert not await foundry_members.set_portrait(entry.id, pf2e_campaign.id, URL, HOST)
    assert wire["requests"] == []
    assert not await fresh(db, entry)


async def world_of(db, campaign):
    return (
        await db.execute(
            select(FoundryWorld)
            .where(FoundryWorld.campaign_id == campaign.id)
            .execution_options(populate_existing=True)
        )
    ).scalar_one()


async def trust(db, campaign, by=None):
    from datetime import datetime, timezone

    world = await world_of(db, campaign)
    world.local_network_trusted_at = datetime.now(timezone.utc)
    world.local_network_trusted_by_id = by.id if by else None
    world.local_network_trusted_origin = world.origin
    await db.flush()


async def test_a_trusted_world_may_be_on_the_home_network(
    db, pf2e_campaign, gm_user, wire
):
    entry, _ = await linked_page(db, pf2e_campaign, gm_user)
    await trust(db, pf2e_campaign)
    wire["dns"][HOST] = "192.168.1.30"
    wire["handler"] = ok(_png())
    assert await foundry_members.set_portrait(entry.id, pf2e_campaign.id, URL, HOST)
    assert await fresh(db, entry)


async def test_an_untrusted_private_world_is_still_refused(
    db, pf2e_campaign, gm_user, wire
):
    entry, _ = await linked_page(db, pf2e_campaign, gm_user)
    wire["dns"][HOST] = "192.168.1.30"
    wire["handler"] = ok(_png())
    assert not await foundry_members.set_portrait(entry.id, pf2e_campaign.id, URL, HOST)
    assert wire["requests"] == []


async def test_trusting_one_world_does_not_help_another_claiming_the_same_host(
    db, pf2e_campaign, gm_user, wire
):
    from app.models.campaign import Campaign
    from app.services import game_system_service

    await linked_page(db, pf2e_campaign, gm_user)
    await trust(db, pf2e_campaign)  # world A is trusted
    other = Campaign(name="Other", game_system="PF2e", owner_id=gm_user.id)
    db.add(other)
    await db.flush()
    other.game_system_id = game_system_service.PF2E_SYSTEM_ID
    db.add(CampaignMember(campaign_id=other.id, user_id=gm_user.id, role=MemberRole.gm))
    await db.flush()
    entry_b, _ = await linked_page(db, other, gm_user)  # world B, same host claimed
    wire["dns"][HOST] = "192.168.1.30"
    wire["handler"] = ok(_png())
    assert not await foundry_members.set_portrait(entry_b.id, other.id, URL, HOST)
    assert wire["requests"] == []


async def test_trust_given_for_another_origin_fails_closed(
    db, pf2e_campaign, gm_user, wire
):
    entry, _ = await linked_page(db, pf2e_campaign, gm_user)
    await trust(db, pf2e_campaign)
    world = await world_of(db, pf2e_campaign)
    world.local_network_trusted_origin = "https://foundry.lan"  # what was reviewed
    await db.flush()
    wire["dns"][HOST] = "192.168.1.30"
    wire["handler"] = ok(_png())
    assert not await foundry_members.set_portrait(entry.id, pf2e_campaign.id, URL, HOST)
    assert wire["requests"] == []


async def test_a_task_naming_another_host_is_refused_even_for_a_trusted_world(
    db, pf2e_campaign, gm_user, wire
):
    entry, _ = await linked_page(db, pf2e_campaign, gm_user)
    await trust(db, pf2e_campaign)
    wire["dns"]["elsewhere.example.org"] = "192.168.1.30"
    wire["handler"] = ok(_png())
    got = await foundry_members.set_portrait(
        entry.id,
        pf2e_campaign.id,
        "https://elsewhere.example.org/a.png",
        "elsewhere.example.org",
    )
    assert not got
    assert wire["requests"] == []


@pytest.mark.parametrize(
    "ip",
    ["169.254.169.254", "169.254.170.2", "fd00:ec2::254", "::ffff:169.254.169.254"],
)
async def test_a_metadata_address_is_refused_even_when_trusted(
    db, pf2e_campaign, gm_user, wire, ip
):
    entry, _ = await linked_page(db, pf2e_campaign, gm_user)
    await trust(db, pf2e_campaign)
    wire["dns"][HOST] = ip
    wire["handler"] = ok(_png())
    assert not await foundry_members.set_portrait(entry.id, pf2e_campaign.id, URL, HOST)
    assert wire["requests"] == []


async def test_the_connection_may_only_go_to_the_listed_hosts_own_address(
    monkeypatch,
):
    dns = {
        "lan.test": "192.168.1.30",
        "evil.test": "192.168.1.31",
        "m.test": "169.254.169.254",
    }
    monkeypatch.setattr(
        "app.services.image_service.socket.getaddrinfo", _addresses(dns)
    )
    backend = image_service._GuardedBackend("lan.test")
    reached = []

    async def connect(host, port, **kw):
        reached.append(host)
        return object()

    monkeypatch.setattr(backend._inner, "connect_tcp", connect)
    assert await backend.connect_tcp("lan.test", 443) is not None
    assert reached == ["192.168.1.30"]
    for other in ("evil.test", "m.test"):
        with pytest.raises(image_service.ImageError):
            await backend.connect_tcp(other, 443)


async def test_not_an_image_is_refused(db, pf2e_campaign, gm_user, wire):
    entry, _ = await linked_page(db, pf2e_campaign, gm_user)
    wire["handler"] = ok(b"<html>no</html>")
    assert not await foundry_members.set_portrait(entry.id, pf2e_campaign.id, URL, HOST)
    assert not await fresh(db, entry)
