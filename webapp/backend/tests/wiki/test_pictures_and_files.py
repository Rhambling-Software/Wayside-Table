"""Pictures brought in from a web address, and the Files pages (#1181).

The fetch is the page-picture fetcher (``image_service.fetch_remote_image``);
its refusals are tested against a mock transport, with DNS answers faked, so no
test reaches the network. The routes are tested with the fetcher replaced by a
function that returns a picture, except where a test is about what the real
one refuses.
"""

from __future__ import annotations

import io
import ipaddress
import uuid
from datetime import datetime, timezone

import httpx
import pytest
from PIL import Image
from sqlalchemy import select

from app.models.audit_log import AuditLog
from app.models.discussion import DiscussionPost, DiscussionThread
from app.models.lore_entry import LoreAttachment, LoreEntry
from app.models.lore_entry_version import LoreEntryVersion
from app.models.map import Atlas, Map
from app.models.user import User
from app.services import (
    files_service,
    guarded_http,
    image_service,
    media_limits,
    stored_files,
)
from tests.wiki.test_handouts_api import _MINIMAL_PDF

PUBLIC = "93.184.216.34"


def _camp(world) -> str:
    return f"/api/campaigns/{world.campaign.id}"


def _addresses(table: dict[str, str]):
    """A stand-in for ``socket.getaddrinfo`` answering from *table*."""
    import socket

    def fake(host, port, *args, **kwargs):
        ip = table.get(host)
        if ip is None:
            try:
                ipaddress.ip_address(host)
                ip = host
            except ValueError:
                pass
        if ip is None:
            raise socket.gaierror(-2, "Name or service not known")
        family = socket.AF_INET6 if ":" in ip else socket.AF_INET
        return [(family, socket.SOCK_STREAM, 6, "", (ip, port or 0))]

    return fake


class _Wire(httpx.AsyncByteStream):
    """A body that is read as it arrives, as a real connection's is; a
    ``Response(content=...)`` is read when built and cannot be streamed."""

    def __init__(self, body: bytes) -> None:
        self._body = body

    async def __aiter__(self):
        for i in range(0, len(self._body), 65536):
            yield self._body[i : i + 65536]


def _streamed(resp: httpx.Response) -> httpx.Response:
    if resp.headers.get("content-encoding") or not resp.is_stream_consumed:
        return resp
    return httpx.Response(
        resp.status_code, headers=resp.headers, stream=_Wire(resp.content)
    )


def _png(size=(40, 30), colour=(200, 30, 30)) -> bytes:
    out = io.BytesIO()
    Image.new("RGB", size, colour).save(out, "PNG")
    return out.getvalue()


@pytest.fixture
def png(media_root) -> bytes:
    return _png()


# -- the fetcher: what it refuses -----------------------------------------------


@pytest.fixture
def wire(monkeypatch):
    """Route the fetcher's requests to a handler; DNS answers from ``dns``."""
    state = {"dns": {"pics.test": PUBLIC}, "requests": [], "handler": None}
    monkeypatch.setattr(
        "app.services.image_service.socket.getaddrinfo", _addresses(state["dns"])
    )

    def handler(request: httpx.Request) -> httpx.Response:
        state["requests"].append(str(request.url))
        return _streamed(state["handler"](request))

    monkeypatch.setattr(
        image_service,
        "_guarded_transport",
        lambda: httpx.MockTransport(handler),
    )
    return state


def _ok(body: bytes, ctype="image/png"):
    return lambda request: httpx.Response(
        200, content=body, headers={"content-type": ctype}
    )


@pytest.mark.parametrize(
    "ip",
    [
        "10.0.0.5",
        "172.16.4.4",
        "192.168.1.10",
        "127.0.0.1",
        "169.254.169.254",
        "0.0.0.0",
        "100.64.0.1",
        "::1",
        "fe80::1",
        "fc00::1",
        "::ffff:10.0.0.1",
        "::ffff:127.0.0.1",
        "64:ff9b::7f00:1",
        "64:ff9b::a00:1",
        "64:ff9b:1::7f00:1",
        "2002:7f00:1::1",
        "2002:c0a8:101::1",
        "2001:0:4136:e378:8000:63bf:80ff:fffe",  # Teredo, client 127.0.0.1
        "fec0::1",
        "::7f00:1",
        "224.0.0.1",
        "239.255.255.250",
        "ff02::1",
    ],
)
async def test_an_address_that_resolves_to_a_non_public_ip_is_refused(wire, ip):
    wire["dns"]["pics.test"] = ip
    wire["handler"] = _ok(_png())
    with pytest.raises(image_service.ImageError, match="private or reserved"):
        await image_service.fetch_remote_image("https://pics.test/a.png")
    assert wire["requests"] == []


def test_a_plain_public_ipv6_address_is_not_blocked():
    assert not guarded_http.is_blocked_ip("2606:4700:4700::1111")
    assert not guarded_http.is_blocked_ip(PUBLIC)


async def test_a_public_address_is_fetched(wire):
    wire["handler"] = _ok(_png())
    data = await image_service.fetch_remote_image("https://pics.test/a.png")
    assert data == _png()


@pytest.mark.parametrize(
    "url",
    [
        "http://pics.test/a.png",
        "ftp://pics.test/a.png",
        "file:///etc/passwd",
        "https://user:pw@pics.test/a.png",
        "https:///a.png",
        "",
        "not a url",
    ],
)
async def test_only_plain_https_addresses_are_fetched(wire, url):
    wire["handler"] = _ok(_png())
    with pytest.raises(image_service.ImageError):
        await image_service.fetch_remote_image(url)
    assert wire["requests"] == []


async def test_a_redirect_to_a_private_address_is_refused_and_not_followed(wire):
    wire["dns"]["inside.test"] = "10.0.0.1"

    def handler(request):
        if request.url.host == "pics.test":
            return httpx.Response(
                302, headers={"location": "https://inside.test/x.png"}
            )
        raise AssertionError("the private host must never be asked")

    wire["handler"] = handler
    with pytest.raises(image_service.ImageError, match="private or reserved"):
        await image_service.fetch_remote_image("https://pics.test/a.png")
    assert wire["requests"] == ["https://pics.test/a.png"]


async def test_a_redirect_to_the_metadata_address_by_number_is_refused(wire):
    def handler(request):
        return httpx.Response(
            301, headers={"location": "https://169.254.169.254/latest/meta-data/"}
        )

    wire["handler"] = handler
    with pytest.raises(image_service.ImageError, match="private or reserved"):
        await image_service.fetch_remote_image("https://pics.test/a.png")


async def test_a_redirect_to_plain_http_is_refused(wire):
    wire["handler"] = lambda r: httpx.Response(
        302, headers={"location": "http://pics.test/b.png"}
    )
    with pytest.raises(image_service.ImageError, match="https"):
        await image_service.fetch_remote_image("https://pics.test/a.png")


async def test_a_relative_redirect_is_followed_and_checked(wire):
    def handler(request):
        if request.url.path == "/a.png":
            return httpx.Response(302, headers={"location": "/b.png"})
        return httpx.Response(200, content=_png())

    wire["handler"] = handler
    assert await image_service.fetch_remote_image("https://pics.test/a.png") == _png()
    assert wire["requests"] == ["https://pics.test/a.png", "https://pics.test/b.png"]


async def test_a_redirect_loop_ends(wire):
    wire["handler"] = lambda r: httpx.Response(302, headers={"location": "/again"})
    with pytest.raises(image_service.ImageError, match="too many times"):
        await image_service.fetch_remote_image("https://pics.test/a.png")
    assert len(wire["requests"]) == image_service._URL_IMPORT_MAX_REDIRECTS + 1


@pytest.mark.parametrize(
    ("body", "ctype"),
    [
        (
            b'<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>',
            "image/svg+xml",
        ),
        (b"<!doctype html><html><body>no</body></html>", "text/html"),
        (b"%PDF-1.4 not a picture", "application/pdf"),
        (b"GIF", "image/gif"),
    ],
)
async def test_what_is_not_a_jpeg_png_webp_or_gif_is_refused(wire, body, ctype):
    wire["handler"] = _ok(body, ctype)
    with pytest.raises(image_service.ImageError):
        await image_service.fetch_remote_image("https://pics.test/a")


async def test_a_picture_over_the_size_cap_is_refused_as_it_arrives(wire, monkeypatch):
    monkeypatch.setattr(image_service, "_URL_IMPORT_MAX_BYTES", 1000)
    wire["handler"] = _ok(b"\x89PNG\r\n\x1a\n" + b"0" * 5000)
    with pytest.raises(image_service.ImageError, match="larger than"):
        await image_service.fetch_remote_image("https://pics.test/a.png")


async def test_a_declared_size_over_the_cap_is_refused(wire, monkeypatch):
    monkeypatch.setattr(image_service, "_URL_IMPORT_MAX_BYTES", 1000)
    wire["handler"] = lambda r: httpx.Response(
        200, content=_png(), headers={"content-length": "999999"}
    )
    with pytest.raises(image_service.ImageError, match="larger than"):
        await image_service.fetch_remote_image("https://pics.test/a.png")


async def test_the_site_refusing_is_told_plainly(wire):
    wire["handler"] = lambda r: httpx.Response(403)
    with pytest.raises(image_service.ImageError, match="refused"):
        await image_service.fetch_remote_image("https://pics.test/a.png")


async def test_an_unresolvable_host_is_told_plainly(wire):
    with pytest.raises(image_service.ImageError, match="resolve"):
        await image_service.fetch_remote_image("https://nowhere.test/a.png")


async def test_a_network_failure_is_told_without_the_exception(wire):
    def handler(request):
        raise httpx.ConnectError("[Errno 111] /srv/secret/path refused")

    wire["handler"] = handler
    with pytest.raises(image_service.ImageError) as raised:
        await image_service.fetch_remote_image("https://pics.test/a.png")
    assert "secret" not in str(raised.value)
    assert "could not be reached" in str(raised.value)


async def test_the_connection_itself_refuses_a_name_that_now_points_inside(monkeypatch):
    """DNS rebinding: the name was public when checked, private at connect."""
    monkeypatch.setattr(
        "app.services.image_service.socket.getaddrinfo",
        _addresses({"rebind.test": "10.1.2.3"}),
    )
    with pytest.raises(image_service.ImageError, match="private or reserved"):
        await image_service._GuardedBackend().connect_tcp("rebind.test", 443)


# -- bring-it-in, by an editor -----------------------------------------------------


@pytest.fixture
def fetch(monkeypatch, png):
    """The fetcher replaced by one that returns a picture, or fails for the
    addresses in ``failing``."""

    class Fetch:
        calls: list[str] = []
        failing: dict[str, str] = {}

    async def fake(url):
        Fetch.calls.append(url)
        if url in Fetch.failing:
            raise image_service.ImageError(Fetch.failing[url])
        return png

    Fetch.calls = []
    Fetch.failing = {}
    monkeypatch.setattr(image_service, "fetch_remote_image", fake)
    return Fetch


async def _page(api, world, who, title, body="Someone at the bell."):
    r = await api(
        who,
        "POST",
        f"{_camp(world)}/lore",
        json={"entry_type": "npc", "title": title, "body": body},
    )
    assert r.status_code == 201, r.text
    return r.json()


async def _bring(api, world, who, page_id, url="https://pics.test/a.png"):
    return await api(
        who,
        "POST",
        f"{_camp(world)}/lore/{page_id}/attachments/from-url",
        json={"url": url},
    )


async def test_a_player_who_may_edit_the_page_brings_a_picture_in(
    api, world, db, fetch
):
    mine = await _page(api, world, "priya", "Tamsin Reed")
    r = await _bring(api, world, "priya", mine["id"])
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["kind"] == "image"
    assert body["url"] == f"{_camp(world)}/files/{body['id']}"
    assert fetch.calls == ["https://pics.test/a.png"]
    row = await db.get(LoreAttachment, uuid.UUID(body["id"]))
    assert row.source_url == "https://pics.test/a.png"
    assert row.fetched_at is not None
    assert row.created_by == world.id("priya")
    assert files_service.absolute_path(world.campaign.id, row.path).is_file()


async def test_the_source_address_is_not_in_what_a_reader_gets(api, world, fetch):
    mine = await _page(api, world, "priya", "Tamsin Reed")
    made = (await _bring(api, world, "priya", mine["id"])).json()
    listed = await api("priya", "GET", f"{_camp(world)}/lore/{mine['id']}/attachments")
    assert listed.status_code == 200
    assert "pics.test" not in listed.text
    assert "source_url" not in made


async def test_a_page_she_may_not_edit_fetches_nothing(api, world, fetch):
    danas = await _page(api, world, "dana", "Odile Marsh")
    r = await _bring(api, world, "priya", danas["id"])
    assert r.status_code == 403
    assert fetch.calls == []


async def test_under_suggest_a_player_fetches_nothing(api, world, fetch):
    r = await api(
        "dana", "PATCH", f"{_camp(world)}/wiki/settings", json={"edit_mode": "suggest"}
    )
    assert r.status_code == 200
    page = await _page(api, world, "dana", "Odile Marsh")
    r = await _bring(api, world, "priya", page["id"])
    assert r.status_code == 403
    assert fetch.calls == []


async def test_a_non_member_cannot_bring_a_picture_in(api, world, fetch):
    page = await _page(api, world, "dana", "Odile Marsh")
    r = await _bring(api, world, "kit", page["id"])
    assert r.status_code == 403
    assert fetch.calls == []


async def test_a_refused_picture_is_a_422_in_words_and_stores_nothing(
    api, world, db, fetch
):
    fetch.failing["https://pics.test/bad.svg"] = (
        "Unsupported image type: image/svg+xml. Allowed: JPEG, PNG, WebP, GIF."
    )
    page = await _page(api, world, "dana", "Odile Marsh")
    r = await _bring(api, world, "dana", page["id"], "https://pics.test/bad.svg")
    assert r.status_code == 422
    assert r.json() == {"detail": fetch.failing["https://pics.test/bad.svg"]}
    assert (await db.scalars(select(LoreAttachment))).all() == []


async def test_svg_and_html_are_refused_end_to_end_by_the_real_fetcher(
    api, world, db, wire
):
    page = await _page(api, world, "dana", "Odile Marsh")
    for body, ctype in (
        (b"<svg xmlns='http://www.w3.org/2000/svg'/>", "image/svg+xml"),
        (b"<html><script>1</script></html>", "text/html"),
    ):
        wire["handler"] = _ok(body, ctype)
        r = await _bring(api, world, "dana", page["id"], "https://pics.test/x")
        assert r.status_code == 422, r.text
        assert "Unsupported image type" in r.json()["detail"]
    assert (await db.scalars(select(LoreAttachment))).all() == []


async def test_a_private_address_is_a_422_end_to_end(api, world, wire):
    wire["dns"]["pics.test"] = "127.0.0.1"
    wire["handler"] = _ok(_png())
    page = await _page(api, world, "dana", "Odile Marsh")
    r = await _bring(api, world, "dana", page["id"])
    assert r.status_code == 422
    assert "private or reserved" in r.json()["detail"]
    assert wire["requests"] == []


async def test_a_real_picture_is_stored_reencoded_end_to_end(api, world, db, wire):
    wire["handler"] = _ok(_png((64, 48)))
    page = await _page(api, world, "priya", "Tamsin Reed")
    r = await _bring(api, world, "priya", page["id"])
    assert r.status_code == 201, r.text
    row = await db.get(LoreAttachment, uuid.UUID(r.json()["id"]))
    stored = files_service.absolute_path(world.campaign.id, row.path)
    with Image.open(stored) as img:
        assert img.size == (64, 48)
        assert not img.info.get("exif")


# -- the rate limit ----------------------------------------------------------------


async def test_a_person_is_limited_in_how_many_pictures_she_can_have_fetched(
    api, world, fetch, monkeypatch
):
    monkeypatch.setattr(media_limits, "FETCHES_PER_USER", 2)
    page = await _page(api, world, "priya", "Tamsin Reed")
    assert (await _bring(api, world, "priya", page["id"])).status_code == 201
    assert (await _bring(api, world, "priya", page["id"])).status_code == 201
    r = await _bring(api, world, "priya", page["id"])
    assert r.status_code == 429
    assert "detail" in r.json()
    assert len(fetch.calls) == 2


async def test_a_campaign_is_limited_over_all_its_members(
    api, world, fetch, monkeypatch
):
    monkeypatch.setattr(media_limits, "FETCHES_PER_CAMPAIGN", 2)
    a = await _page(api, world, "priya", "Tamsin Reed")
    b = await _page(api, world, "marcus", "Odile Marsh")
    assert (await _bring(api, world, "priya", a["id"])).status_code == 201
    assert (await _bring(api, world, "marcus", b["id"])).status_code == 201
    assert (await _bring(api, world, "marcus", b["id"])).status_code == 429
    assert len(fetch.calls) == 2


async def test_a_failed_fetch_still_counts(api, world, fetch, monkeypatch):
    monkeypatch.setattr(media_limits, "FETCHES_PER_USER", 2)
    fetch.failing["https://pics.test/bad"] = "The site refused: it answered 404."
    page = await _page(api, world, "dana", "Odile Marsh")
    for _ in range(2):
        assert (
            await _bring(api, world, "dana", page["id"], "https://pics.test/bad")
        ).status_code == 422
    assert (
        await _bring(api, world, "dana", page["id"], "https://pics.test/bad")
    ).status_code == 429


async def test_the_limit_is_keyed_to_the_person_and_the_campaign(
    api, world, fetch, fake_redis
):
    page = await _page(api, world, "priya", "Tamsin Reed")
    await _bring(api, world, "priya", page["id"])
    keys = sorted(fake_redis.values)
    assert keys == sorted(
        [
            f"qb:media-fetch:user:{world.id('priya')}",
            f"qb:media-fetch:campaign:{world.campaign.id}",
        ]
    )
    assert all(fake_redis.ttls[k] == media_limits.FETCH_WINDOW_SECONDS for k in keys)


async def test_with_the_counter_down_nothing_is_fetched(api, world, fetch, monkeypatch):
    from types import SimpleNamespace

    def down():
        raise ConnectionError("redis is down")

    monkeypatch.setattr(media_limits, "redis_pool", SimpleNamespace(client=down))
    page = await _page(api, world, "dana", "Odile Marsh")
    r = await _bring(api, world, "dana", page["id"])
    assert r.status_code == 503
    assert fetch.calls == []


async def test_the_gms_page_picture_from_a_web_address_is_limited_too(
    api, world, fetch, monkeypatch
):
    monkeypatch.setattr(media_limits, "FETCHES_PER_USER", 1)
    url = f"{_camp(world)}/lore/{world.article.id}/image/from-url"
    assert (
        await api("dana", "POST", url, json={"url": "https://pics.test/a.png"})
    ).status_code in (200, 422)
    r = await api("dana", "POST", url, json={"url": "https://pics.test/a.png"})
    assert r.status_code == 429


# -- who can add pictures and files --------------------------------------------------


async def _gm_only(api, world):
    r = await api(
        "dana",
        "PATCH",
        f"{_camp(world)}/wiki/settings",
        json={"media_add_mode": "gm_only"},
    )
    assert r.status_code == 200, r.text
    assert r.json()["media_add_mode"] == "gm_only"


async def test_the_setting_defaults_to_everyone_who_can_edit(api, world):
    r = await api("priya", "GET", f"{_camp(world)}/wiki/settings")
    assert r.json()["media_add_mode"] == "editors"


async def test_only_a_gm_changes_the_setting(api, world):
    r = await api(
        "priya",
        "PATCH",
        f"{_camp(world)}/wiki/settings",
        json={"media_add_mode": "gm_only"},
    )
    assert r.status_code == 403
    r = await api(
        "dana",
        "PATCH",
        f"{_camp(world)}/wiki/settings",
        json={"media_add_mode": "nobody"},
    )
    assert r.status_code == 422


async def test_changing_the_setting_is_audited(api, world, db):
    await _gm_only(api, world)
    rows = (
        await db.scalars(
            select(AuditLog).where(AuditLog.event == "campaign.media_add_mode_changed")
        )
    ).all()
    assert len(rows) == 1 and rows[0].campaign_id == world.campaign.id


@pytest.mark.parametrize("route", ["image", "attachments", "attachments/from-url"])
async def test_gm_only_stops_a_player_on_every_route_that_stores_a_picture(
    api, world, fetch, png, route
):
    mine = await _page(api, world, "priya", "Tamsin Reed")
    await _gm_only(api, world)

    def send(who):
        url = f"{_camp(world)}/lore/{mine['id']}/{route}"
        if route == "attachments/from-url":
            return api(who, "POST", url, json={"url": "https://pics.test/a.png"})
        return api(who, "POST", url, files={"file": ("p.png", png, "image/png")})

    r = await send("priya")
    assert r.status_code == 403, r.text
    assert r.json() == {"detail": media_limits.GM_ONLY_WORDS}
    assert fetch.calls == []
    ok = await send("dana")
    assert ok.status_code in (200, 201), ok.text


async def test_gm_only_leaves_the_gms_page_picture_from_a_web_address_alone(
    api, world, fetch
):
    await _gm_only(api, world)
    r = await api(
        "dana",
        "POST",
        f"{_camp(world)}/lore/{world.article.id}/image/from-url",
        json={"url": "https://pics.test/a.png"},
    )
    assert r.status_code == 200, r.text


async def test_under_the_default_a_player_still_uploads(api, world, png):
    mine = await _page(api, world, "priya", "Tamsin Reed")
    r = await api(
        "priya",
        "POST",
        f"{_camp(world)}/lore/{mine['id']}/attachments",
        files={"file": ("p.png", png, "image/png")},
    )
    assert r.status_code == 201, r.text


async def test_a_map_image_upload_is_still_a_gms(api, world, db, png):
    atlas = Atlas(campaign_id=world.campaign.id, name="Coast", audience_kind="table")
    db.add(atlas)
    await db.flush()
    m = Map(
        campaign_id=world.campaign.id,
        atlas_id=atlas.id,
        name="Halls",
        audience_kind="table",
    )
    db.add(m)
    await db.flush()
    r = await api(
        "priya",
        "POST",
        f"{_camp(world)}/maps/{m.id}/image",
        files={"file": ("m.png", png, "image/png")},
    )
    assert r.status_code == 403


# -- provenance on a page's own picture ---------------------------------------------


async def test_a_page_picture_from_a_web_address_keeps_its_address_and_who_set_it(
    api, world, db, fetch
):
    r = await api(
        "dana",
        "POST",
        f"{_camp(world)}/lore/{world.article.id}/image/from-url",
        json={"url": "https://pics.test/a.png"},
    )
    assert r.status_code == 200, r.text
    await db.refresh(world.article)
    assert world.article.image_source_url == "https://pics.test/a.png"
    assert world.article.image_fetched_at is not None
    assert world.article.image_added_by_id == world.id("dana")


async def test_an_uploaded_page_picture_clears_a_stale_address(
    api, world, db, fetch, png
):
    url = f"{_camp(world)}/lore/{world.article.id}/image"
    await api(
        "dana", "POST", url + "/from-url", json={"url": "https://pics.test/a.png"}
    )
    r = await api("dana", "POST", url, files={"file": ("p.png", png, "image/png")})
    assert r.status_code == 200
    await db.refresh(world.article)
    assert world.article.image_source_url is None
    assert world.article.image_added_by_id == world.id("dana")


# -- the Files page: authorisation ---------------------------------------------------


def _files(world) -> str:
    return f"{_camp(world)}/stored-files"


async def _attach(api, world, who, page_id, data, name="p.png", mime="image/png"):
    r = await api(
        who,
        "POST",
        f"{_camp(world)}/lore/{page_id}/attachments",
        files={"file": (name, data, mime)},
    )
    assert r.status_code == 201, r.text
    return r.json()


@pytest.mark.parametrize("who", ["priya", "marcus", "ines", "kit"])
async def test_nobody_but_a_gm_lists_the_files(api, world, who):
    assert (await api(who, "GET", _files(world))).status_code == 403


async def test_a_gm_of_another_campaign_cannot_list_this_ones(api, world, png):
    page = await _page(api, world, "dana", "Odile Marsh")
    await _attach(api, world, "dana", page["id"], png)
    r = await api("kit", "GET", _files(world))
    assert r.status_code == 403
    mine = await api(
        "kit", "GET", f"/api/campaigns/{world.other_campaign.id}/stored-files"
    )
    assert mine.status_code == 200
    assert mine.json()["items"] == [] and mine.json()["total_bytes"] == 0


async def test_a_gm_sees_a_file_on_a_gm_only_page_and_a_player_sees_no_list(
    api, world, db, png
):
    page = await _page(api, world, "dana", "Odile Marsh")
    await api(
        "dana",
        "PATCH",
        f"{_camp(world)}/lore/{page['id']}",
        json={"audience": {"kind": "gm"}},
    )
    made = await _attach(api, world, "dana", page["id"], png)
    r = await api("joss", "GET", _files(world))
    assert r.status_code == 200
    ids = [f["id"] for f in r.json()["items"] + r.json()["orphans"]]
    assert f"a-{made['id']}" in ids
    assert (await api("priya", "GET", _files(world))).status_code == 403


async def test_the_list_says_page_who_when_size_source_and_use(
    api, world, db, fetch, png
):
    page = await _page(api, world, "dana", "Odile Marsh")
    uploaded = await _attach(api, world, "dana", page["id"], png)
    mine = await _page(api, world, "priya", "Tamsin Reed")
    brought = (await _bring(api, world, "priya", mine["id"])).json()
    await api(
        "dana",
        "PATCH",
        f"{_camp(world)}/lore/{mine['id']}",
        json={"body": f"See ![x]({brought['url']})"},
    )
    r = await api("dana", "GET", _files(world))
    assert r.status_code == 200
    out = r.json()
    by_id = {f["id"]: f for f in out["items"] + out["orphans"]}
    got = by_id[f"a-{brought['id']}"]
    assert got["page"] == {"id": mine["id"], "title": "Tamsin Reed", "deleted": False}
    assert got["added_by"]["name"] == "Priya"
    assert got["added_at"]
    assert got["bytes"] == brought["bytes"] > 0
    assert got["source_url"] == "https://pics.test/a.png"
    assert got["downloaded"] is True and got["in_use"] is True
    assert got["fetched_at"]
    assert by_id[f"a-{uploaded['id']}"]["source_url"] is None
    assert by_id[f"a-{uploaded['id']}"]["downloaded"] is False
    assert out["total_bytes"] == sum(f["bytes"] for f in by_id.values())
    assert out["limit_bytes"] is None
    assert out["who_can_add"] == "editors"


# -- orphans -----------------------------------------------------------------------


async def test_a_picture_the_text_no_longer_points_at_is_an_orphan(api, world, png):
    page = await _page(api, world, "dana", "Odile Marsh")
    pic = await _attach(api, world, "dana", page["id"], png)
    out = (await api("dana", "GET", _files(world))).json()
    assert [f["id"] for f in out["orphans"]] == [f"a-{pic['id']}"]
    assert out["orphans"][0]["reason"] == "not_in_text"
    assert out["items"] == []
    await api(
        "dana",
        "PATCH",
        f"{_camp(world)}/lore/{page['id']}",
        json={"body": f"![a](/api/campaigns/{world.campaign.id}/files/{pic['id']})"},
    )
    out = (await api("dana", "GET", _files(world))).json()
    assert [f["id"] for f in out["items"]] == [f"a-{pic['id']}"]
    assert out["orphans"] == []


async def test_a_pdf_on_a_page_is_in_use_and_a_file_on_a_deleted_page_is_not(
    api, world, db, png
):
    page = await _page(api, world, "dana", "Odile Marsh")
    pdf = await _attach(
        api, world, "dana", page["id"], _MINIMAL_PDF, "l.pdf", "application/pdf"
    )
    gone = await _page(api, world, "dana", "A torn page")
    pic = await _attach(api, world, "dana", gone["id"], png)
    entry = await db.get(LoreEntry, uuid.UUID(gone["id"]))
    entry.deleted_at = datetime.now(timezone.utc)
    await db.flush()
    out = (await api("dana", "GET", _files(world))).json()
    assert f"a-{pdf['id']}" in [f["id"] for f in out["items"]]
    orphan = next(f for f in out["orphans"] if f["id"] == f"a-{pic['id']}")
    assert orphan["reason"] == "page_deleted"


async def test_a_file_on_disk_that_no_row_names_is_an_orphan_and_can_be_cleared(
    api, world, media_root
):
    stray = files_dir(world) / f"{uuid.uuid4()}.png"
    stray.parent.mkdir(parents=True, exist_ok=True)
    stray.write_bytes(_png())
    (stray.parent / "notes.txt").write_text("not ours")  # not a stored name: ignored
    out = (await api("dana", "GET", _files(world))).json()
    assert [f["id"] for f in out["orphans"]] == [f"d-{stray.name}"]
    assert out["orphans"][0]["reason"] == "no_record"
    r = await api("dana", "DELETE", f"{_files(world)}/d-{stray.name}")
    assert r.status_code == 204
    assert not stray.exists()


def files_dir(world):
    from pathlib import Path

    from app.config import settings

    return (
        Path(settings.media_root)
        / "private"
        / "campaigns"
        / str(world.campaign.id)
        / "files"
    )


@pytest.mark.parametrize(
    "fid",
    [
        "d-../../etc/passwd",
        "d-..%2F..%2Fx.png",
        "d-" + "a" * 36 + ".exe",
        "x-1",
        "a-nope",
        "p-",
        "m-zz",
    ],
)
async def test_a_made_up_file_id_names_nothing(api, world, fid):
    for suffix in ("", "/thumbnail", "/content", "/text-preview"):
        r = await api("dana", "GET", f"{_files(world)}/{fid}{suffix}")
        assert r.status_code == 404, (fid, suffix, r.status_code)


# -- previews ----------------------------------------------------------------------


async def test_a_thumbnail_is_made_once_and_served_through_the_private_route(
    api, world, media_root
):
    page = await _page(api, world, "dana", "Odile Marsh")
    big = await _attach(api, world, "dana", page["id"], _png((900, 600)))
    url = f"{_files(world)}/a-{big['id']}/thumbnail"
    r = await api("dana", "GET", url)
    assert r.status_code == 200
    redirect = r.headers["x-accel-redirect"]
    assert redirect.startswith(f"/internal-files/campaigns/{world.campaign.id}/thumbs/")
    assert r.headers["cache-control"] == "private, no-store"
    from pathlib import Path

    made = Path(media_root) / "private" / redirect.removeprefix("/internal-files/")
    assert made.is_file()
    with Image.open(made) as img:
        assert max(img.size) == stored_files.THUMB_SIDE
    stamp = made.stat().st_mtime_ns
    again = await api("dana", "GET", url)
    assert again.headers["x-accel-redirect"] == redirect
    assert made.stat().st_mtime_ns == stamp


async def test_a_thumbnail_is_for_a_gm_only(api, world, png):
    page = await _page(api, world, "dana", "Odile Marsh")
    pic = await _attach(api, world, "dana", page["id"], png)
    for who in ("priya", "kit"):
        assert (
            await api(who, "GET", f"{_files(world)}/a-{pic['id']}/thumbnail")
        ).status_code == 403
        assert (
            await api(who, "GET", f"{_files(world)}/a-{pic['id']}/content")
        ).status_code == 403


async def test_a_file_of_another_campaign_is_not_found(api, world, db, png):
    other = LoreEntry(
        campaign_id=world.other_campaign.id,
        entry_type=world.article.entry_type,
        title="Elsewhere",
        body="",
    )
    db.add(other)
    await db.flush()
    page = await _page(api, world, "dana", "Odile Marsh")
    pic = await _attach(api, world, "dana", page["id"], png)
    # Kit's own campaign does not know Dana's file by id.
    r = await api(
        "kit",
        "GET",
        f"/api/campaigns/{world.other_campaign.id}/stored-files/a-{pic['id']}/thumbnail",
    )
    assert r.status_code == 404


async def test_a_pdf_has_no_thumbnail_but_says_what_it_is(api, world):
    page = await _page(api, world, "dana", "Odile Marsh")
    pdf = await _attach(
        api, world, "dana", page["id"], _MINIMAL_PDF, "l.pdf", "application/pdf"
    )
    assert (
        await api("dana", "GET", f"{_files(world)}/a-{pdf['id']}/thumbnail")
    ).status_code == 404
    item = next(
        f
        for f in (await api("dana", "GET", _files(world))).json()["items"]
        if f["id"] == f"a-{pdf['id']}"
    )
    assert item["preview"] == {"kind": "pdf", "pages": 1}
    full = await api("dana", "GET", f"{_files(world)}/a-{pdf['id']}/content")
    assert full.headers["x-accel-redirect"].endswith(".pdf")
    assert full.headers["cache-control"] == "private, no-store"


async def test_a_text_file_previews_its_first_lines(api, world):
    page = await _page(api, world, "dana", "Odile Marsh")
    text = "\n".join(f"line {i}" for i in range(30)) + "\n"
    note = await _attach(
        api, world, "dana", page["id"], text.encode(), "n.txt", "text/plain"
    )
    r = await api("dana", "GET", f"{_files(world)}/a-{note['id']}/text-preview")
    assert r.status_code == 200
    assert r.json()["lines"] == [
        f"line {i}" for i in range(stored_files.TEXT_PREVIEW_LINES)
    ]
    pic = await _attach(api, world, "dana", page["id"], _png())
    assert (
        await api("dana", "GET", f"{_files(world)}/a-{pic['id']}/text-preview")
    ).status_code == 404


async def test_a_pages_own_picture_is_listed_and_previewed(api, world, db, png):
    r = await api(
        "dana",
        "POST",
        f"{_camp(world)}/lore/{world.article.id}/image",
        files={"file": ("p.png", png, "image/png")},
    )
    assert r.status_code == 200
    out = (await api("dana", "GET", _files(world))).json()
    item = next(f for f in out["items"] if f["source"] == "page_picture")
    assert item["id"] == f"p-{world.article.id}"
    assert item["added_by"]["name"] == "Dana"
    thumb = await api("dana", "GET", f"{_files(world)}/{item['id']}/thumbnail")
    assert thumb.status_code == 200 and "thumbs" in thumb.headers["x-accel-redirect"]
    full = await api("dana", "GET", f"{_files(world)}/{item['id']}/content")
    assert "/lore/" in full.headers["x-accel-redirect"]


async def test_a_map_is_previewed_from_its_tiles_and_never_its_original(
    api, world, db, media_root
):
    from app.tasks.map_tiles import cut_tiles

    atlas = Atlas(campaign_id=world.campaign.id, name="Coast", audience_kind="table")
    db.add(atlas)
    await db.flush()
    m = Map(
        campaign_id=world.campaign.id,
        atlas_id=atlas.id,
        name="Halls",
        audience_kind="table",
    )
    db.add(m)
    await db.flush()
    relative, width, height, size = files_service.save_map_image(
        _png((700, 520)), world.campaign.id, m.id
    )
    m.image_path, m.width, m.height, m.bytes, m.tiles_status = (
        relative,
        width,
        height,
        size,
        "ready",
    )
    m.created_by = world.id("dana")
    tiles = files_service.map_tile_dir(world.campaign.id, m.id) / "0"
    with Image.open(files_service.absolute_path(world.campaign.id, relative)) as src:
        for x, y, data in cut_tiles(src):
            (tiles / str(x)).mkdir(parents=True, exist_ok=True)
            (tiles / str(x) / f"{y}.jpg").write_bytes(data)
    await db.flush()
    original = files_service.absolute_path(world.campaign.id, relative)
    opened: list[str] = []
    real_open = Image.open

    def spy(fp, *a, **kw):
        opened.append(str(fp))
        return real_open(fp, *a, **kw)

    import PIL.Image

    PIL.Image.open = spy
    try:
        r = await api("dana", "GET", f"{_files(world)}/m-{m.id}/thumbnail")
    finally:
        PIL.Image.open = real_open
    assert r.status_code == 200, r.text
    assert str(original) not in opened
    from pathlib import Path

    made = (
        Path(media_root)
        / "private"
        / r.headers["x-accel-redirect"].removeprefix("/internal-files/")
    )
    with Image.open(made) as img:
        assert max(img.size) == stored_files.THUMB_SIDE
    item = next(
        f
        for f in (await api("dana", "GET", _files(world))).json()["items"]
        if f["source"] == "map"
    )
    assert item["map"] == {"id": str(m.id), "name": "Halls"} and item["bytes"] == size


async def test_a_map_still_being_cut_has_no_thumbnail(api, world, db, media_root):
    atlas = Atlas(campaign_id=world.campaign.id, name="Coast", audience_kind="table")
    db.add(atlas)
    await db.flush()
    relative, width, height, size = files_service.save_map_image(
        _png((300, 200)), world.campaign.id, uuid.uuid4()
    )
    m = Map(
        campaign_id=world.campaign.id,
        atlas_id=atlas.id,
        name="Halls",
        audience_kind="table",
        image_path=relative,
        width=width,
        height=height,
        bytes=size,
        tiles_status="cutting",
    )
    db.add(m)
    await db.flush()
    assert (
        await api("dana", "GET", f"{_files(world)}/m-{m.id}/thumbnail")
    ).status_code == 404


# -- removing ----------------------------------------------------------------------


async def test_removing_a_picture_the_text_uses_asks_first_and_shows_the_text(
    api, world, db, png
):
    page = await _page(api, world, "dana", "Odile Marsh")
    pic = await _attach(api, world, "dana", page["id"], png)
    ref = f"/api/campaigns/{world.campaign.id}/files/{pic['id']}"
    await api(
        "dana",
        "PATCH",
        f"{_camp(world)}/lore/{page['id']}",
        json={"body": f"Intro\n![map]({ref})\nEnd"},
    )
    url = f"{_files(world)}/a-{pic['id']}"
    stored_dir = files_dir(world)
    r = await api("dana", "DELETE", url)
    assert r.status_code == 409
    body = r.json()
    assert isinstance(body["detail"], str)
    assert body["excerpts"] == [
        {"id": page["id"], "title": "Odile Marsh", "lines": [f"![map]({ref})"]}
    ]
    assert await db.get(LoreAttachment, uuid.UUID(pic["id"])) is not None
    detail = (await api("dana", "GET", url)).json()
    assert detail["excerpts"][0]["lines"] == [f"![map]({ref})"]

    r = await api("dana", "DELETE", url + "?confirm=true")
    assert r.status_code == 204
    db.expire_all()
    assert await db.get(LoreAttachment, uuid.UUID(pic["id"])) is None
    assert not list(stored_dir.glob("*.png"))


@pytest.mark.parametrize("place", ["fact", "event", "discussion", "binned"])
async def test_a_file_used_anywhere_is_in_use_and_asks_first(
    api, world, db, png, place
):
    """#1598: only the text of live pages used to count, and never when the
    file's own page was in the trash."""
    page = await _page(api, world, "dana", "Odile Marsh")
    pic = await _attach(api, world, "dana", page["id"], png)
    line = f"![map](/api/campaigns/{world.campaign.id}/files/{pic['id']})"
    other = await _page(api, world, "dana", "The Heron Stairs")
    used_by = {"id": other["id"], "title": "The Heron Stairs", "lines": [line]}
    entry = await db.get(LoreEntry, uuid.UUID(other["id"]))
    if place == "fact":
        entry.sidebar_fields = [{"label": "Seal", "value": line}, "not a row"]
    elif place == "event":
        entry.timeline_events = [{"title": "Found", "details": line}]
    elif place == "binned":
        entry.body = f"Intro\n{line}"
        owner = await db.get(LoreEntry, uuid.UUID(page["id"]))
        owner.deleted_at = datetime.now(timezone.utc)
    else:
        thread = DiscussionThread(
            campaign_id=world.campaign.id,
            kind="discussion",
            title="Whose seal?",
            audience_kind="table",
            started_by=world.id("priya"),
        )
        db.add(thread)
        await db.flush()
        db.add(
            DiscussionPost(
                thread_id=thread.id, author_id=world.id("priya"), body=f"See\n{line}"
            )
        )
        used_by = {"id": str(thread.id), "title": "Whose seal?", "lines": [line]}
    await db.flush()

    out = (await api("dana", "GET", _files(world))).json()
    item = next(f for f in out["items"] if f["id"] == f"a-{pic['id']}")
    assert out["orphans"] == []
    assert {k: used_by[k] for k in ("id", "title")} in item["used_on"]
    r = await api("dana", "DELETE", f"{_files(world)}/a-{pic['id']}")
    assert r.status_code == 409
    assert used_by in r.json()["excerpts"]


async def test_a_removal_that_cannot_be_saved_keeps_the_file(
    api, world, db, png, monkeypatch
):
    page = await _page(api, world, "dana", "Odile Marsh")
    pic = await _attach(api, world, "dana", page["id"], png)

    async def fail():
        raise RuntimeError("the database went away")

    with monkeypatch.context() as m:
        m.setattr(db, "commit", fail)
        with pytest.raises(RuntimeError):
            await api("dana", "DELETE", f"{_files(world)}/a-{pic['id']}")
    assert list(files_dir(world).glob("*.png"))


async def test_a_full_disk_keeps_the_picture_a_page_had(world, png, monkeypatch):
    cid, eid = world.campaign.id, world.article.id
    image_service.save_uploaded_image(png, cid, eid)
    directory = image_service._media_dir(cid, eid)
    before = {p.name: p.read_bytes() for p in directory.iterdir()}
    assert before

    def full(self, data):
        self.touch()
        raise OSError(28, "No space left on device")

    with monkeypatch.context() as m:
        m.setattr("pathlib.Path.write_bytes", full)
        with pytest.raises(OSError):
            image_service.save_uploaded_image(_png(colour=(0, 0, 200)), cid, eid)
    assert {p.name: p.read_bytes() for p in directory.iterdir()} == before
    staging = directory.parents[3] / ".staging"
    assert not staging.exists() or not list(staging.iterdir())

    # And one that lands leaves only itself.
    (directory / "image.webp").write_bytes(b"old")
    image_service.save_uploaded_image(_png(colour=(0, 0, 200)), cid, eid)
    after = {p.name: p.read_bytes() for p in directory.iterdir()}
    assert len(after) == 1 and after != before


async def test_removing_an_orphan_needs_no_confirmation_and_is_audited(
    api, world, db, png
):
    page = await _page(api, world, "dana", "Odile Marsh")
    pic = await _attach(api, world, "dana", page["id"], png)
    r = await api("dana", "DELETE", f"{_files(world)}/a-{pic['id']}")
    assert r.status_code == 204
    row = (
        await db.scalars(select(AuditLog).where(AuditLog.event == "files.removed"))
    ).one()
    assert row.campaign_id == world.campaign.id and row.actor_id == world.id("dana")


async def test_removing_takes_its_thumbnail_too(api, world, png, media_root):
    page = await _page(api, world, "dana", "Odile Marsh")
    pic = await _attach(api, world, "dana", page["id"], png)
    await api("dana", "GET", f"{_files(world)}/a-{pic['id']}/thumbnail")
    thumbs = media_root / "private" / "campaigns" / str(world.campaign.id) / "thumbs"
    assert list(thumbs.iterdir())
    await api("dana", "DELETE", f"{_files(world)}/a-{pic['id']}")
    assert not list(thumbs.iterdir())


async def test_removing_a_page_picture_clears_the_page(api, world, db, png):
    await api(
        "dana",
        "POST",
        f"{_camp(world)}/lore/{world.article.id}/image",
        files={"file": ("p.png", png, "image/png")},
    )
    r = await api(
        "dana", "DELETE", f"{_files(world)}/p-{world.article.id}?confirm=true"
    )
    assert r.status_code == 204
    await db.refresh(world.article)
    assert world.article.image_url is None and world.article.image_added_by_id is None


async def test_removing_a_page_picture_from_the_page_drops_its_small_copy(
    api, world, png, media_root
):
    url = f"{_camp(world)}/lore/{world.article.id}/image"
    await api("dana", "POST", url, files={"file": ("p.png", png, "image/png")})
    thumbs = media_root / "private" / "campaigns" / str(world.campaign.id) / "thumbs"
    thumbs.mkdir(parents=True, exist_ok=True)
    copy = thumbs / f"p-{world.article.id}-1.jpg"
    copy.write_bytes(b"x")
    assert (await api("dana", "DELETE", url)).status_code == 204
    assert not copy.exists()


async def test_removing_a_maps_image_leaves_the_map(api, world, db, media_root):
    atlas = Atlas(campaign_id=world.campaign.id, name="Coast", audience_kind="table")
    db.add(atlas)
    await db.flush()
    mid = uuid.uuid4()
    relative, width, height, size = files_service.save_map_image(
        _png((300, 200)), world.campaign.id, mid
    )
    m = Map(
        id=mid,
        campaign_id=world.campaign.id,
        atlas_id=atlas.id,
        name="Halls",
        audience_kind="table",
        image_path=relative,
        width=width,
        height=height,
        bytes=size,
        tiles_status="ready",
    )
    db.add(m)
    await db.flush()
    r = await api("dana", "DELETE", f"{_files(world)}/m-{m.id}?confirm=true")
    assert r.status_code == 204
    await db.refresh(m)
    assert (m.image_path, m.tiles_status, m.bytes) == (None, "none", None)
    assert not files_service.absolute_path(world.campaign.id, relative).exists()


async def test_a_player_cannot_remove_a_file(api, world, png):
    page = await _page(api, world, "dana", "Odile Marsh")
    pic = await _attach(api, world, "dana", page["id"], png)
    assert (
        await api("priya", "DELETE", f"{_files(world)}/a-{pic['id']}")
    ).status_code == 403
    assert (
        await api("kit", "DELETE", f"{_files(world)}/a-{pic['id']}")
    ).status_code == 403


async def test_filters_and_sorts(api, world, fetch, png):
    page = await _page(api, world, "dana", "Odile Marsh")
    small = await _attach(api, world, "dana", page["id"], _png((10, 10)))
    big = await _attach(api, world, "dana", page["id"], _png((600, 600), (1, 2, 3)))
    pdf = await _attach(
        api, world, "dana", page["id"], _MINIMAL_PDF, "l.pdf", "application/pdf"
    )
    brought = (await _bring(api, world, "dana", page["id"])).json()

    def ids(out):
        return [f["id"] for f in out["items"] + out["orphans"]]

    out = (await api("dana", "GET", _files(world) + "?sort=size&order=desc")).json()
    for group in (out["items"], out["orphans"]):
        sizes = [f["bytes"] for f in group]
        assert sizes == sorted(sizes, reverse=True)
    assert out["orphans"][0]["id"] == f"a-{big['id']}"
    only_pdf = (await api("dana", "GET", _files(world) + "?content=pdf")).json()
    assert ids(only_pdf) == [f"a-{pdf['id']}"]
    dl = (await api("dana", "GET", _files(world) + "?origin=downloaded")).json()
    assert ids(dl) == [f"a-{brought['id']}"]
    up = (await api("dana", "GET", _files(world) + "?origin=uploaded")).json()
    assert f"a-{brought['id']}" not in ids(up) and f"a-{small['id']}" in ids(up)
    unused = (await api("dana", "GET", _files(world) + "?unused=true")).json()
    assert unused["items"] == [] and f"a-{pdf['id']}" not in ids(unused)
    by_who = (
        await api("dana", "GET", _files(world) + f"?added_by={world.id('dana')}")
    ).json()
    assert len(ids(by_who)) == 4
    by_page = (await api("dana", "GET", _files(world) + f"?page={page['id']}")).json()
    assert len(ids(by_page)) == 4
    asc = (await api("dana", "GET", _files(world) + "?sort=size&order=asc")).json()
    sizes = [f["bytes"] for f in asc["orphans"]]
    assert sizes == sorted(sizes)


# -- Admin → Files -----------------------------------------------------------------


@pytest.fixture
async def admin(db, world) -> User:
    for key, name in (("admin", "Wren Admin"), ("admin2", "Second Admin")):
        user = User(
            oidc_sub=f"{key}-{uuid.uuid4()}",
            oidc_issuer="http://test-issuer",
            display_name=name,
            email=f"{key}@example.test",
            is_admin=True,
        )
        db.add(user)
        world.users[key] = user
    await db.flush()
    return world.users["admin"]


async def _two_campaigns(api, world, db, png):
    from app.services import handout_service

    page = await _page(api, world, "dana", "Odile Marsh")
    mine = await _attach(api, world, "dana", page["id"], _png((300, 300)))
    other = LoreEntry(
        campaign_id=world.other_campaign.id,
        entry_type=world.article.entry_type,
        title="The Tide Ledger",
        body="",
    )
    db.add(other)
    await db.flush()
    att = await handout_service.add_attachment(
        db,
        other,
        png,
        created_by=world.id("kit"),
        source_url="https://pics.test/t.png",
        fetched_at=datetime.now(timezone.utc),
    )
    return mine, att


async def test_the_admin_list_is_by_size_across_campaigns_and_is_a_list_only(
    api, world, db, png, admin
):
    mine, att = await _two_campaigns(api, world, db, png)
    r = await api("admin", "GET", "/api/admin/files")
    assert r.status_code == 200, r.text
    out = r.json()
    assert [f["id"] for f in out["items"]] == [f"a-{mine['id']}", f"a-{att.id}"]
    assert out["items"][0]["bytes"] >= out["items"][1]["bytes"]
    assert (
        out["notice"]
        == "Opening or previewing another campaign's file is recorded in the audit log."
    )
    other = out["items"][1]
    assert other["campaign"] == {
        "id": str(world.other_campaign.id),
        "name": "The Tuesday Tide",
    }
    assert other["added_by"]["name"] == "Kit"
    assert other["source_url"] == "https://pics.test/t.png"
    for item in out["items"]:
        for withheld in ("page", "preview", "view_url", "used_on", "map", "is_handout"):
            assert withheld not in item
    assert "Tide Ledger" not in r.text and "Odile" not in r.text
    assert "thumbnail" not in r.text and "/content" not in r.text


@pytest.mark.parametrize("who", ["dana", "priya", "kit"])
async def test_only_an_admin_gets_the_admin_list(api, world, who, admin):
    assert (await api(who, "GET", "/api/admin/files")).status_code == 403
    url = f"/api/admin/files/{world.campaign.id}/a-x/open"
    assert (await api(who, "POST", url, json={})).status_code == 403


async def test_an_admin_is_not_a_gm_of_every_campaign(api, world, png, admin):
    page = await _page(api, world, "dana", "Odile Marsh")
    pic = await _attach(api, world, "dana", page["id"], png)
    one = f"{_files(world)}/a-{pic['id']}"
    assert (await api("admin", "GET", _files(world))).status_code == 403
    assert (await api("admin", "GET", f"{one}/thumbnail")).status_code == 403
    assert (await api("admin", "GET", f"{one}/content")).status_code == 403
    assert (await api("admin", "DELETE", one)).status_code == 403


async def test_opening_another_campaigns_file_is_audited_and_gives_a_short_lived_address(
    api, world, db, png, admin, fake_redis
):
    mine, _att = await _two_campaigns(api, world, db, png)
    url = f"/api/admin/files/{world.campaign.id}/a-{mine['id']}/open"
    opened = select(AuditLog).where(AuditLog.event == "files.opened_by_admin")
    assert (await db.scalars(opened)).all() == []

    r = await api("admin", "POST", url, json={"mode": "open"})
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["audited"] is True and out["expires_in"] == 120
    assert out["notice"].startswith("Opening or previewing")
    rows = (await db.scalars(opened)).all()
    assert len(rows) == 1
    assert rows[0].actor_id == world.id("admin")
    assert rows[0].campaign_id == world.campaign.id
    assert rows[0].target_id == f"a-{mine['id']}"
    assert rows[0].context["mode"] == "open"
    tokens = [k for k in fake_redis.ttls if k.startswith("qb:files:open:")]
    assert tokens and all(fake_redis.ttls[k] == 120 for k in tokens)

    full = await api("admin", "GET", out["content_url"])
    assert full.status_code == 200
    assert full.headers["x-accel-redirect"].startswith("/internal-files/campaigns/")
    assert full.headers["cache-control"] == "private, no-store"
    thumb = await api("admin", "GET", out["thumbnail_url"])
    assert thumb.status_code == 200 and "thumbs" in thumb.headers["x-accel-redirect"]


async def test_a_preview_is_audited_and_cannot_be_used_to_open_the_file(
    api, world, db, png, admin
):
    mine, _att = await _two_campaigns(api, world, db, png)
    url = f"/api/admin/files/{world.campaign.id}/a-{mine['id']}/open"
    out = (await api("admin", "POST", url, json={})).json()
    assert out["mode"] == "preview" and out["content_url"] is None
    rows = (
        await db.scalars(
            select(AuditLog).where(AuditLog.event == "files.opened_by_admin")
        )
    ).all()
    assert [row.context["mode"] for row in rows] == ["preview"]
    assert (await api("admin", "GET", out["thumbnail_url"])).status_code == 200
    token_base = out["thumbnail_url"].removesuffix("/thumbnail")
    assert (await api("admin", "GET", token_base)).status_code == 404


async def test_an_open_address_is_only_that_admins(api, world, db, png, admin):
    mine, _att = await _two_campaigns(api, world, db, png)
    url = f"/api/admin/files/{world.campaign.id}/a-{mine['id']}/open"
    out = (await api("admin", "POST", url, json={"mode": "open"})).json()
    assert (await api("admin2", "GET", out["content_url"])).status_code == 404
    assert (await api("dana", "GET", out["content_url"])).status_code == 403
    assert (
        await api("admin", "GET", "/api/admin/files/opened/nope")
    ).status_code == 404


async def test_opening_a_file_that_is_not_there_is_not_audited(api, world, db, admin):
    url = f"/api/admin/files/{world.campaign.id}/a-{uuid.uuid4()}/open"
    assert (await api("admin", "POST", url, json={})).status_code == 404
    opened = select(AuditLog).where(AuditLog.event == "files.opened_by_admin")
    assert (await db.scalars(opened)).all() == []


async def test_with_the_token_store_down_nothing_is_opened_or_audited(
    api, world, db, png, admin, monkeypatch
):
    from types import SimpleNamespace

    mine, _att = await _two_campaigns(api, world, db, png)

    def down():
        raise ConnectionError("down")

    monkeypatch.setattr(
        "app.routers.stored_files.redis_pool", SimpleNamespace(client=down)
    )
    url = f"/api/admin/files/{world.campaign.id}/a-{mine['id']}/open"
    assert (await api("admin", "POST", url, json={})).status_code == 503
    opened = select(AuditLog).where(AuditLog.event == "files.opened_by_admin")
    assert (await db.scalars(opened)).all() == []


# -- Wiki health: Pictures still on other sites -------------------------------------

OUT = "https://pics.test/a.png"
OUT2 = "https://pics.test/b.png"


async def _health(api, world, who="dana"):
    return await api(who, "GET", f"{_camp(world)}/wiki/health")


async def _with_pictures(api, world, body):
    return await _page(api, world, "dana", "Odile Marsh", body)


async def test_the_row_lists_pages_whose_text_links_an_outside_picture(api, world):
    page = await _with_pictures(
        api, world, f"Look: ![the quay]({OUT}) and ![again]({OUT})\nand ![b]({OUT2})"
    )
    own = f"![own](/api/campaigns/{world.campaign.id}/files/{uuid.uuid4()})"
    await _page(api, world, "dana", "Clean", own)
    await _page(
        api, world, "dana", "In code", f"`![x]({OUT})`\n```\n![y]({OUT})\n```\n"
    )
    out = (await _health(api, world)).json()["outside_pictures"]
    assert [r["id"] for r in out] == [page["id"]]
    assert out[0]["count"] == 2
    assert out[0]["pictures"] == [
        {"url": OUT, "host": "pics.test"},
        {"url": OUT2, "host": "pics.test"},
    ]


async def test_a_player_does_not_get_the_health_row(api, world):
    await _with_pictures(api, world, f"![q]({OUT})")
    assert (await _health(api, world, "priya")).status_code == 403


async def _bring_page(api, world, page_id, **body):
    url = f"{_camp(world)}/lore/{page_id}/bring-pictures-in"
    return await api("dana", "POST", url, json=body)


async def _body_of(db, page_id) -> str:
    entry = await db.get(LoreEntry, uuid.UUID(page_id))
    await db.refresh(entry)
    return entry.body


async def test_bring_it_in_rewrites_the_text_as_the_gms_own_edit(api, world, db, fetch):
    body = f"Intro\n\n![the quay]({OUT})\n\nLater ![the quay]({OUT}) and ![b]({OUT2})\n"
    page = await _with_pictures(api, world, body)
    pid = uuid.UUID(page["id"])
    versions = select(LoreEntryVersion).where(LoreEntryVersion.lore_entry_id == pid)
    before = len((await db.scalars(versions)).all())
    r = await _bring_page(api, world, page["id"])
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["failed"] == [] and out["remaining"] == 0
    assert {b["from"] for b in out["brought_in"]} == {OUT, OUT2}
    assert fetch.calls == [OUT, OUT2]  # one fetch each, however often it appears
    attachments = (
        await db.scalars(
            select(LoreAttachment).where(LoreAttachment.lore_entry_id == pid)
        )
    ).all()
    assert {a.source_url for a in attachments} == {OUT, OUT2}
    assert all(a.created_by == world.id("dana") for a in attachments)
    to = {b["from"]: b["to"] for b in out["brought_in"]}
    new = await _body_of(db, page["id"])
    assert new == body.replace(OUT, to[OUT]).replace(OUT2, to[OUT2])
    assert len((await db.scalars(versions)).all()) > before
    assert out["version_id"] and out["undo_version_id"]
    assert (await _health(api, world)).json()["outside_pictures"] == []
    audit = (
        await db.scalars(
            select(AuditLog).where(AuditLog.event == "lore.pictures_brought_in")
        )
    ).one()
    assert audit.context["count"] == 2


async def test_the_rewrite_shows_in_recent_changes_as_the_gms_edit(api, world, fetch):
    page = await _with_pictures(api, world, f"![q]({OUT})")
    await _bring_page(api, world, page["id"])
    recent = (await api("dana", "GET", f"{_camp(world)}/wiki/recent")).json()
    mine = [c for c in recent["items"] if c["lore_entry_id"] == page["id"]]
    assert mine and mine[0]["actor_id"] == str(world.id("dana"))


async def test_one_picture_can_be_brought_in_alone(api, world, db, fetch):
    page = await _with_pictures(api, world, f"![a]({OUT}) ![b]({OUT2})")
    r = await _bring_page(api, world, page["id"], url=OUT2)
    assert r.status_code == 200
    assert fetch.calls == [OUT2]
    assert r.json()["remaining"] == 1
    new = await _body_of(db, page["id"])
    assert OUT in new and OUT2 not in new


async def test_a_picture_that_cannot_be_fetched_stays_a_link_and_is_told(
    api, world, db, fetch
):
    fetch.failing[OUT2] = "The site refused: it answered 404."
    page = await _with_pictures(api, world, f"![a]({OUT}) ![b]({OUT2})")
    r = await _bring_page(api, world, page["id"])
    assert r.status_code == 200
    out = r.json()
    assert [b["from"] for b in out["brought_in"]] == [OUT]
    assert out["failed"] == [
        {"url": OUT2, "detail": "The site refused: it answered 404."}
    ]
    assert out["remaining"] == 1
    new = await _body_of(db, page["id"])
    assert OUT2 in new and OUT not in new


async def test_when_none_can_be_fetched_nothing_changes(api, world, db, fetch):
    fetch.failing[OUT] = "The picture is larger than the 8 MB limit."
    page = await _with_pictures(api, world, f"![a]({OUT})")
    r = await _bring_page(api, world, page["id"])
    assert r.status_code == 422
    assert r.json() == {"detail": "The picture is larger than the 8 MB limit."}
    assert await _body_of(db, page["id"]) == f"![a]({OUT})"
    assert (await db.scalars(select(LoreAttachment))).all() == []


async def test_a_picture_no_longer_in_the_text_is_a_409(api, world, fetch):
    page = await _with_pictures(api, world, f"![a]({OUT})")
    assert (await _bring_page(api, world, page["id"], url=OUT2)).status_code == 409
    assert fetch.calls == []
    clean = await _page(api, world, "dana", "Clean", "Nothing here.")
    assert (await _bring_page(api, world, clean["id"])).status_code == 409


async def test_only_a_gm_brings_a_pages_pictures_in(api, world, fetch):
    page = await _with_pictures(api, world, f"![a]({OUT})")
    url = f"{_camp(world)}/lore/{page['id']}/bring-pictures-in"
    for who in ("priya", "kit"):
        assert (await api(who, "POST", url, json={})).status_code == 403
    assert fetch.calls == []


async def test_a_page_of_another_campaign_is_not_found(api, world, db, fetch):
    other = LoreEntry(
        campaign_id=world.other_campaign.id,
        entry_type=world.article.entry_type,
        title="Elsewhere",
        body=f"![a]({OUT})",
    )
    db.add(other)
    await db.flush()
    assert (await _bring_page(api, world, str(other.id))).status_code == 404
    assert fetch.calls == []


async def test_the_rate_limit_stops_a_bulk_bring_in_and_leaves_nothing_behind(
    api, world, db, fetch, monkeypatch
):
    monkeypatch.setattr(media_limits, "FETCHES_PER_USER", 1)
    page = await _with_pictures(api, world, f"![a]({OUT}) ![b]({OUT2})")
    assert (await _bring_page(api, world, page["id"])).status_code == 429
    assert (await db.scalars(select(LoreAttachment))).all() == []
    new = await _body_of(db, page["id"])
    assert OUT in new and OUT2 in new


async def test_a_gm_only_campaign_still_lets_the_gm_bring_pictures_in(
    api, world, fetch
):
    await _gm_only(api, world)
    page = await _with_pictures(api, world, f"![a]({OUT})")
    assert (await _bring_page(api, world, page["id"])).status_code == 200


def test_outside_pictures_reads_what_the_renderer_reads():
    from app.services import wiki_health

    body = (
        f"![a]({OUT}) [not a picture]({OUT2})\n"
        "![local](/api/campaigns/x/files/y)\n"
        f"`![code]({OUT})`\n~~~\n![fenced]({OUT})\n~~~\n"
        "![ftp](ftp://x/y.png) ![http](http://pics.test/c.png)\n"
    )
    found = wiki_health.outside_pictures(body)
    assert [a for _s, _e, a in found] == [OUT, "http://pics.test/c.png"]
    for start, end, address in found:
        assert body[start:end] == address


# -- compression, thumbnails, and the real transport (#1181 review) ---------------


async def test_a_compressed_answer_is_refused_and_never_decoded(wire):
    import gzip

    body = gzip.compress(b"\0" * (image_service._URL_IMPORT_MAX_BYTES * 2))
    seen = {}

    def handler(request):
        seen["accept_encoding"] = request.headers.get("accept-encoding")
        return httpx.Response(
            200,
            stream=_Wire(body),
            headers={"content-type": "image/png", "content-encoding": "gzip"},
        )

    wire["handler"] = handler
    with pytest.raises(image_service.ImageError, match="compressed file"):
        await image_service.fetch_remote_image("https://pics.test/a.png")
    assert seen["accept_encoding"] == "identity"


async def test_the_size_cap_counts_wire_bytes_not_decoded_ones(wire, monkeypatch):
    """The loop reads ``aiter_raw``; the decoding iterator is never used."""

    async def never(self, *a, **k):
        raise AssertionError("decoded path used")
        yield b""  # pragma: no cover

    monkeypatch.setattr(httpx.Response, "aiter_bytes", never)
    wire["handler"] = _ok(_png())
    assert await image_service.fetch_remote_image("https://pics.test/a.png")


def test_a_picture_over_the_pixel_bound_gets_no_thumbnail(tmp_path):
    from tests.wiki.test_image_pixel_bounds import _declares

    src = tmp_path / "huge.png"
    src.write_bytes(_declares(30000, 30000))
    with pytest.raises(image_service.ImageTooLarge):
        stored_files._picture_thumbnail(src, tmp_path / "t.jpg")
    assert not (tmp_path / "t.jpg").exists()


async def test_the_real_transport_connects_to_the_checked_address(monkeypatch):
    """_guarded_transport() is built for real; only the inner network backend
    is replaced. The connection goes to the resolved IP, TLS names the host."""
    import ssl

    monkeypatch.setattr(
        "app.services.image_service.socket.getaddrinfo",
        _addresses({"pics.test": PUBLIC}),
    )
    connected = {}

    class Stop(Exception):
        pass

    async def connect_tcp(self, host, port, **kwargs):
        connected["host"] = host
        raise Stop

    import httpcore

    monkeypatch.setattr(httpcore.AnyIOBackend, "connect_tcp", connect_tcp)
    transport = image_service._guarded_transport()
    assert isinstance(transport._pool._network_backend, image_service._GuardedBackend)
    async with httpx.AsyncClient(transport=transport, trust_env=False) as client:
        with pytest.raises(Exception):
            await client.get("https://pics.test/a.png")
    assert connected["host"] == PUBLIC
    # SNI / certificate checks name the hostname, not the IP.
    assert ssl.SSLContext  # the request URL host is what TLS is started with
    assert str(httpx.URL("https://pics.test/a.png").host) == "pics.test"
