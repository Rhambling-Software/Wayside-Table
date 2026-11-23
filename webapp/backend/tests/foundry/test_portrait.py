"""A linked character's Foundry portrait becomes its page's picture (#1428, D354).

The fetch goes through ``image_service.fetch_remote_image`` against a mock
transport with DNS faked, so no test reaches the network.
"""

import httpx
import pytest
from sqlalchemy import select

from app.models.campaign_character import CampaignCharacter
from app.models.lore_entry import LoreEntry, LoreType
from app.services import foundry_members, image_service
from tests.foundry.conftest import make_world
from tests.foundry.test_journals import page
from tests.foundry.test_members import KEYS, NOW, add_character, sent_actor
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


async def linked_page(db, campaign, user, **kw):
    entry = await page(
        db, campaign, entry_type=LoreType.player_character, title="Skell Eton", **kw
    )
    char = await add_character(
        db,
        campaign,
        user,
        "Skell Eton",
        lore_entry_id=entry.id,
        foundry_document_id="A1",
        foundry_link_source="gm",
    )
    return entry, char


def actors(img="worlds/w/a.png"):
    return foundry_members.validate_snapshot(
        {"actors": [sent_actor("A1", img=img)]}, KEYS
    )


async def test_a_linked_page_without_a_picture_is_asked_for(db, pf2e_campaign, gm_user):
    entry, _ = await linked_page(db, pf2e_campaign, gm_user)
    jobs = await foundry_members.portrait_jobs(db, pf2e_campaign.id, actors(), ORIGIN)
    assert [(j[0], j[1]) for j in jobs] == [
        (entry.id, "https://foundry.example.org/worlds/w/a.png")
    ]


async def test_a_page_with_a_picture_is_never_asked_for(db, pf2e_campaign, gm_user):
    await linked_page(db, pf2e_campaign, gm_user, image_url="/api/chosen")
    assert (
        await foundry_members.portrait_jobs(db, pf2e_campaign.id, actors(), ORIGIN)
        == []
    )


async def test_a_foreign_origin_is_not_asked_for(db, pf2e_campaign, gm_user):
    await linked_page(db, pf2e_campaign, gm_user)
    assert (
        await foundry_members.portrait_jobs(
            db, pf2e_campaign.id, actors("https://evil.example.com/a.png"), ORIGIN
        )
        == []
    )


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
        image_service, "_guarded_transport", lambda: httpx.MockTransport(handler)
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
    db, pf2e_campaign, gm_user, wire
):
    entry, _ = await linked_page(db, pf2e_campaign, gm_user)
    wire["handler"] = ok(_png())
    assert await foundry_members.set_portrait(entry.id, pf2e_campaign.id, URL, HOST)
    assert (await fresh(db, entry)).startswith(
        f"/api/campaigns/{pf2e_campaign.id}/lore/{entry.id}/image"
    )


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


async def test_not_an_image_is_refused(db, pf2e_campaign, gm_user, wire):
    entry, _ = await linked_page(db, pf2e_campaign, gm_user)
    wire["handler"] = ok(b"<html>no</html>")
    assert not await foundry_members.set_portrait(entry.id, pf2e_campaign.id, URL, HOST)
    assert not await fresh(db, entry)
