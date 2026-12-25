"""Wiki pages as Foundry journals (#13, D362) and signed picture links (#150, D363)."""

import json
import uuid
from datetime import datetime, timezone

import pytest
import pytest_asyncio
from sqlalchemy import select

from app.config import settings
from app.foundry.adapters import NpcSource
from app.foundry.adapters.generic import GenericAdapter
from app.foundry.adapters.pf2e import Pf2eAdapter
from app.models.foundry import FoundryCommand, FoundryLink, FoundryWorld
from app.models.lore_entry import LoreEntry, LoreType
from app.services import foundry_images, foundry_journal, foundry_push
from tests.foundry.conftest import make_world

NOW = datetime(2026, 11, 13, 12, 0, tzinfo=timezone.utc)


def url(campaign, tail=""):
    return f"/api/campaigns/{campaign.id}/foundry{tail}"


async def page(db, campaign, entry_type=LoreType.settlement, **kw):
    entry = LoreEntry(
        campaign_id=campaign.id,
        entry_type=entry_type,
        title=kw.pop("title", "The Sea Wall"),
        body=kw.pop("body", "A grey wall against the tide."),
        **kw,
    )
    db.add(entry)
    await db.flush()
    return entry


@pytest_asyncio.fixture
async def ready(db, pf2e_campaign, gm_user):
    world = await make_world(db, pf2e_campaign, gm_user)
    # A world paired before links carried a tag (#1775); the tagged ones have
    # their own tests.
    world.picture_tag = None
    await db.flush()
    return pf2e_campaign


async def push(client, campaign, source_id, **extra):
    return await client.post(
        url(campaign, "/push"),
        json={"source_type": "lore_entry", "source_id": str(source_id), **extra},
    )


async def commands(db, campaign):
    return list(
        (
            await db.execute(
                select(FoundryCommand)
                .where(FoundryCommand.campaign_id == campaign.id)
                .order_by(FoundryCommand.created_at)
            )
        ).scalars()
    )


async def finish(db, command, document_id="J1"):
    await foundry_push.apply_result(
        db,
        command.campaign_id,
        command.id,
        {"ok": True, "result": {"document_id": document_id}},
        NOW,
    )
    await db.flush()


def pages_of(doc):
    return {p["name"]: p for p in doc["pages"]}


# ── The builder ──────────────────────────────────────────────────────────────


def test_an_everyone_page_has_an_observable_table_page_and_a_gm_page():
    doc = foundry_journal.journal(
        foundry_journal.JournalSource(
            title="The Sea Wall",
            table_md="A grey wall.",
            gm_md="Hides a door.",
            public_facts=[{"label": "Height", "value": "40 ft"}],
            gm_facts=[{"label": "Door", "value": "East end"}],
            observable=True,
        )
    )
    assert doc["name"] == "The Sea Wall"
    assert doc["ownership"] == {"default": 2}
    pages = pages_of(doc)
    assert list(pages) == ["For the table", "GM notes"]
    assert pages["For the table"]["ownership"] == {"default": 2}
    assert "A grey wall." in pages["For the table"]["html"]
    assert "<strong>Height:</strong> 40 ft" in pages["For the table"]["html"]
    assert "Hides a door" not in pages["For the table"]["html"]
    assert pages["GM notes"]["ownership"] == {"default": 0}
    assert "Hides a door." in pages["GM notes"]["html"]
    assert "East end" in pages["GM notes"]["html"]


def test_a_page_not_for_everyone_is_gm_only_throughout():
    doc = foundry_journal.journal(
        foundry_journal.JournalSource(title="X", table_md="t", observable=False)
    )
    assert doc["ownership"] == {"default": 0}
    assert pages_of(doc)["For the table"]["ownership"] == {"default": 0}


def test_no_gm_page_when_it_would_be_empty():
    doc = foundry_journal.journal(
        foundry_journal.JournalSource(title="X", table_md="t", observable=True)
    )
    assert list(pages_of(doc)) == ["For the table"]


def test_everything_is_escaped_and_the_picture_goes_first():
    doc = foundry_journal.journal(
        foundry_journal.JournalSource(
            title='<b>"X"</b>',
            table_md="<script>alert(1)</script> <img src=x onerror=alert(1)>",
            public_facts=[{"label": "<i>L</i>", "value": "<u>v</u>"}],
            image='https://example.org/a.png"onerror="x',
            observable=True,
        )
    )
    html = pages_of(doc)["For the table"]["html"]
    assert html.startswith('<p><img src="https://example.org/a.png&quot;')
    assert "<script" not in html and "onerror=alert" not in html
    assert 'alt="&lt;b&gt;' in html
    # The one <img> is the picture line.
    assert html.count("<img") == 1


def test_the_title_is_capped_and_never_empty():
    assert (
        len(
            foundry_journal.journal(foundry_journal.JournalSource(title="x" * 300))[
                "name"
            ]
        )
        == 200
    )
    assert foundry_journal.journal(foundry_journal.JournalSource())["name"] == "Unnamed"


def test_each_page_is_capped():
    big = "word " * 80_000
    doc = foundry_journal.journal(
        foundry_journal.JournalSource(
            title="X",
            table_md=big,
            gm_md=big,
            image="https://e.org/a.png",
            observable=True,
        )
    )
    for p in doc["pages"]:
        assert len(p["html"].encode("utf-8")) <= foundry_journal.PAGE_MAX_BYTES


# ── Which document a page becomes ────────────────────────────────────────────


async def test_a_wiki_location_queues_a_create_journal(db, ready, gm_client):
    entry = await page(db, ready)
    r = await push(gm_client, ready, entry.id)
    assert r.status_code == 202
    assert r.json()["command"]["kind"] == "create_journal"
    (cmd,) = await commands(db, ready)
    assert cmd.kind == "create_journal"
    assert cmd.payload["document_type"] == "JournalEntry"
    doc = cmd.payload["document"]
    assert doc["name"] == "The Sea Wall"
    assert doc["flags"]["quest-board"]["link"]
    assert "compendium" not in cmd.payload
    assert cmd.label == "The Sea Wall"


@pytest.mark.parametrize("kind", [LoreType.npc, LoreType.creature])
async def test_an_npc_or_creature_still_queues_an_actor(db, ready, gm_client, kind):
    entry = await page(db, ready, entry_type=kind, title="Odile")
    r = await push(gm_client, ready, entry.id)
    assert r.status_code == 202
    (cmd,) = await commands(db, ready)
    assert cmd.kind == "create_actor"


@pytest.mark.parametrize(
    "kind", [t for t in LoreType if t.value not in ("npc", "creature")]
)
async def test_every_other_type_is_a_journal(db, ready, gm_client, kind):
    entry = await page(db, ready, entry_type=kind)
    await push(gm_client, ready, entry.id)
    (cmd,) = await commands(db, ready)
    assert cmd.kind == "create_journal"


async def test_a_journal_needs_a_world_but_not_a_matching_system(
    db, campaign, gm_user, gm_client, game_systems
):
    entry = await page(db, campaign)
    assert (await push(gm_client, campaign, entry.id)).status_code == 409
    campaign.game_system_id = game_systems["pf2e"].id
    await make_world(db, campaign, gm_user, system_id="swade")
    r = await push(gm_client, campaign, entry.id)
    assert r.status_code == 202


async def test_a_second_send_updates_and_a_third_is_unchanged(db, ready, gm_client):
    entry = await page(db, ready)
    await push(gm_client, ready, entry.id)
    (cmd,) = await commands(db, ready)
    await finish(db, cmd, "J1")
    link = (await db.execute(select(FoundryLink))).scalar_one()
    assert link.document_type == "JournalEntry" and link.document_id == "J1"

    # Unchanged: skipped, nothing new queued.
    r = await push(gm_client, ready, entry.id)
    assert r.status_code == 200 and r.json()["delivery"] == "unchanged"
    assert len(await commands(db, ready)) == 1

    entry.body = "A grey wall, now cracked."
    await db.flush()
    r = await push(gm_client, ready, entry.id)
    assert r.status_code == 202 and r.json()["command"]["kind"] == "update_journal"
    second = (await commands(db, ready))[-1]
    assert second.payload["document_id"] == "J1"
    assert second.link_id == link.id
    assert second.payload["document"]["flags"]["quest-board"]["link"] == str(link.id)

    # Send again is forced.
    await finish(db, second, "J1")
    r = await push(gm_client, ready, entry.id, force=True)
    assert r.json()["command"]["kind"] == "update_journal"


async def test_push_status_reads_a_journal_link(db, ready, gm_client):
    entry = await page(db, ready)
    await push(gm_client, ready, entry.id)
    await finish(db, (await commands(db, ready))[0])
    q = f"/push-status?source_type=lore_entry&source_id={entry.id}"
    body = (await gm_client.get(url(ready, q))).json()
    assert body["linked"] is True and body["command"]["kind"] == "create_journal"


async def test_a_page_of_another_campaign_or_trashed_is_404(db, ready, gm_client):
    entry = await page(db, ready)
    entry.deleted_at = NOW
    await db.flush()
    assert (await push(gm_client, ready, entry.id)).status_code == 404
    assert (await push(gm_client, ready, uuid.uuid4())).status_code == 404


# ── What the journal carries, by audience ────────────────────────────────────

BODY = (
    "A grey wall.\n\n"
    ":::gm\nA smugglers' door.\n:::\n\n"
    ":::for @Priya\nPriya's own secret.\n:::\n\n"
    ":::party\nThe party saw the door.\n:::\n"
)
ROWS = [
    {"label": "Height", "value": "40 ft", "audience": {"kind": "table"}},
    {"label": "Door", "value": "East end", "audience": {"kind": "gm"}},
    {"label": "Oath", "value": "Party only", "audience": {"kind": "party"}},
    {"label": "Dream", "value": "Mine only", "visibility": "player_private"},
]


async def journal_of(db, campaign, client, entry):
    r = await push(client, campaign, entry.id)
    assert r.status_code == 202
    cmd = (await commands(db, campaign))[-1]
    return cmd, pages_of(cmd.payload["document"])


async def test_an_everyone_page(db, ready, gm_client):
    entry = await page(db, ready, body=BODY, sidebar_fields=ROWS, summary="Sums up.")
    cmd, pages = await journal_of(db, ready, gm_client, entry)
    doc = cmd.payload["document"]
    assert doc["ownership"] == {"default": 2}
    table, gm = pages["For the table"], pages["GM notes"]
    assert table["ownership"] == {"default": 2} and gm["ownership"] == {"default": 0}
    assert "A grey wall." in table["html"] and "Sums up." in table["html"]
    assert "40 ft" in table["html"]
    assert "smugglers" not in table["html"]
    assert "smugglers" in gm["html"] and "East end" in gm["html"]
    everything = json.dumps(cmd.payload)
    for secret in ("Priya", "party saw", "Party only", "Mine only", ":::"):
        assert secret not in everything


async def test_a_gm_only_page(db, ready, gm_client):
    entry = await page(db, ready, body=BODY, sidebar_fields=ROWS, summary="Sums up.")
    entry.audience_kind = "gm"
    await db.flush()
    cmd, pages = await journal_of(db, ready, gm_client, entry)
    doc = cmd.payload["document"]
    assert doc["ownership"] == {"default": 0}
    assert pages["For the table"]["ownership"] == {"default": 0}
    assert "A grey wall." not in pages["For the table"]["html"]
    assert "A grey wall." in pages["GM notes"]["html"]
    assert "smugglers" in pages["GM notes"]["html"]
    assert "Priya" not in json.dumps(cmd.payload)


async def test_a_page_for_some_players(db, ready, gm_client):
    entry = await page(db, ready, body=BODY, sidebar_fields=ROWS)
    entry.audience_kind = "chosen"
    await db.flush()
    cmd, pages = await journal_of(db, ready, gm_client, entry)
    assert cmd.payload["document"]["ownership"] == {"default": 0}
    assert pages["For the table"]["ownership"] == {"default": 0}
    assert pages["GM notes"]["ownership"] == {"default": 0}
    # Not the table's text, so none of it is on the table page.
    assert "A grey wall." not in pages["For the table"]["html"]
    everything = json.dumps(cmd.payload)
    for secret in ("Priya", "party saw", "Party only", "Mine only"):
        assert secret not in everything


async def test_the_unidentified_item_keeps_its_party_name(db, ready, gm_client):
    entry = await page(
        db,
        ready,
        entry_type=LoreType.artifact,
        title="Sword of Ash",
        player_title="A plain sword",
    )
    cmd, _ = await journal_of(db, ready, gm_client, entry)
    assert cmd.payload["document"]["name"] == "A plain sword"
    assert "Sword of Ash" not in json.dumps(cmd.payload)


async def test_the_payload_over_the_cap_is_refused(db, ready, gm_client, monkeypatch):
    monkeypatch.setattr(foundry_push, "PAYLOAD_MAX_BYTES", 200)
    entry = await page(db, ready)
    r = await push(gm_client, ready, entry.id)
    assert r.status_code == 422


# ── The signed link ──────────────────────────────────────────────────────────


def test_a_token_names_its_ids_and_version_and_nothing_else():
    c, e = uuid.uuid4(), uuid.uuid4()
    token = foundry_images.make_token(c, e, "abc123def456")
    assert len(token) <= foundry_images.MAX_TOKEN_LENGTH
    assert foundry_images.parse(token) == (c, e, "abc123def456")
    assert foundry_images.parse(foundry_images.make_token(c, e)) == (c, e, "")


def test_the_version_is_inside_the_mac():
    c, e = uuid.uuid4(), uuid.uuid4()
    old = foundry_images.make_token(c, e, "v1")
    new = foundry_images.make_token(c, e, "v2")
    assert old != new
    # The version bytes cannot be edited without breaking the MAC.
    import base64

    raw = bytearray(base64.urlsafe_b64decode(old + "=="))
    raw[33:35] = b"v2"
    edited = base64.urlsafe_b64encode(bytes(raw)).decode().rstrip("=")
    assert foundry_images.parse(edited) is None


def test_a_token_is_not_forgeable_or_reusable_across_campaigns():
    c, e = uuid.uuid4(), uuid.uuid4()
    token = foundry_images.make_token(c, e)
    other = foundry_images.make_token(uuid.uuid4(), e)
    # Same entry, another campaign: a different token, and the MAC of one does
    # not verify under the ids of the other.
    assert other != token
    swapped = other[:22] + token[22:]  # another campaign's ids, this MAC
    assert foundry_images.parse(swapped) is None
    for i in (0, 30, 50, len(token) - 1):
        flipped = token[:i] + ("A" if token[i] != "A" else "B") + token[i + 1 :]
        assert foundry_images.parse(flipped) is None, i
    for bad in ("", "short", token + "A", token[:-1], "!" * 64, "A" * 64, None, 5):
        assert foundry_images.parse(bad) is None


def test_the_key_is_its_own(monkeypatch):
    import hashlib
    import hmac

    c, e = uuid.uuid4(), uuid.uuid4()
    token = foundry_images.make_token(c, e)
    raw_key_mac = hmac.new(
        settings.secret_key.encode(),
        b"foundry-img:" + c.bytes + e.bytes + b"\x00",
        hashlib.sha256,
    ).digest()[:16]
    import base64

    forged = (
        base64.urlsafe_b64encode(c.bytes + e.bytes + b"\x00" + raw_key_mac)
        .decode()
        .rstrip("=")
    )
    assert forged != token and foundry_images.parse(forged) is None
    monkeypatch.setattr(
        settings, "secret_key", "another-secret-key-0000000000000000000000000"
    )
    assert foundry_images.parse(token) is None


def parse_link(signed: str):
    """What a signed link names: ``parse`` of its ``{token}.{ext}``."""
    token, ext = signed.split("/img/")[1].rsplit(".", 1)
    return foundry_images.parse(token, ext)


def test_a_link_ends_in_its_files_extension_and_the_mac_covers_it():
    c, e = uuid.uuid4(), uuid.uuid4()
    token = foundry_images.make_token(c, e, "v1", "png")
    assert foundry_images.parse(token, "png") == (c, e, "v1")
    # The same token under another extension is not a token.
    for other in ("webp", "jpg", "gif", "avif", "jpeg"):
        assert foundry_images.parse(token, other) is None
    assert foundry_images.parse(token, "exe") is None
    assert foundry_images.parse(token, "") is None
    assert foundry_images.split_name(f"{token}.png") == (token, "png")
    for bad in (token, f"{token}.", f"{token}.exe", f"{token}.PNG", ".png"):
        parsed = foundry_images.split_name(bad)
        assert parsed is None or foundry_images.parse(*parsed) is None, bad


def test_a_missing_or_unreadable_file_is_not_signed(db, media_root):
    c, e = uuid.uuid4(), uuid.uuid4()
    own = f"/api/campaigns/{c}/lore/{e}/image?v=abc123"
    assert foundry_images.stored_extension(c, e) is None
    assert foundry_images.signed_url(c, e, own) is None


def test_only_a_stored_picture_is_signed(monkeypatch):
    c, e = uuid.uuid4(), uuid.uuid4()
    monkeypatch.setattr(foundry_images, "stored_extension", lambda *_: "png")
    own = f"/api/campaigns/{c}/lore/{e}/image?v=abc123"
    signed = foundry_images.signed_url(c, e, own)
    assert signed.startswith(settings.app_url.rstrip("/") + "/api/foundry/img/")
    assert signed.endswith(".png")
    assert parse_link(signed) == (c, e, "abc123")
    assert "?" not in signed
    assert foundry_images.signed_url(c, e, f"/api/campaigns/{c}/lore/{e}/image")
    # Outside addresses, attachments and another page's picture are not.
    for other in (
        "https://example.org/a.png",
        f"/api/campaigns/{c}/files/{e}",
        f"/api/campaigns/{c}/lore/{uuid.uuid4()}/image?v=1",
        f"/api/campaigns/{c}/lore/{e}/image?v=a/../b",
        None,
        "",
    ):
        assert foundry_images.signed_url(c, e, other) is None


async def test_push_payloads_carry_the_signed_url(
    db, ready, gm_client, lore_image_file
):
    entry = await lore_image_file("Odile")
    r = await push(gm_client, ready, entry.id)
    assert r.status_code == 202
    (cmd,) = await commands(db, ready)
    doc = cmd.payload["document"]
    signed = foundry_images.signed_url(ready.id, entry.id, entry.image_url)
    assert signed and doc["img"] == signed
    assert doc["prototypeToken"] == {"texture": {"src": signed}}
    assert signed.endswith(".png")
    assert parse_link(signed) == (
        ready.id,
        entry.id,
        foundry_images.picture_version(entry.image_url),
    )


async def test_generic_actors_carry_it_too(
    db, campaign, gm_user, gm_client, game_systems, lore_image_file
):
    campaign.game_system_id = game_systems["dnd5e"].id
    await make_world(db, campaign, gm_user, system_id="swade")
    entry = await lore_image_file("Odile")
    await push(gm_client, campaign, entry.id)
    doc = (await commands(db, campaign))[0].payload["document"]
    assert doc["img"].startswith(foundry_images.url_prefix())
    assert doc["prototypeToken"]["texture"]["src"] == doc["img"]


async def test_a_journal_table_page_carries_the_picture(
    db, ready, gm_client, lore_image_file
):
    entry = await lore_image_file("The Sea Wall")
    entry.entry_type = LoreType.settlement
    await db.flush()
    cmd, pages = await journal_of(db, ready, gm_client, entry)
    signed = foundry_images.signed_url(ready.id, entry.id, entry.image_url)
    assert f'<img src="{signed}"' in pages["For the table"]["html"]


async def test_an_outside_address_goes_as_it_is_and_an_unsafe_one_not(
    db, ready, gm_client
):
    entry = await page(db, ready, entry_type=LoreType.npc)
    entry.image_url = "https://example.org/a.png"
    await db.flush()
    await push(gm_client, ready, entry.id)
    doc = (await commands(db, ready))[0].payload["document"]
    assert doc["img"] == "https://example.org/a.png"
    assert doc["prototypeToken"]["texture"]["src"] == "https://example.org/a.png"

    again = await page(db, ready, entry_type=LoreType.npc, title="Other")
    again.image_url = f"/api/campaigns/{ready.id}/files/{uuid.uuid4()}"
    await db.flush()
    await push(gm_client, ready, again.id)
    doc = (await commands(db, ready))[-1].payload["document"]
    assert "img" not in doc and "prototypeToken" not in doc


async def test_a_creature_with_no_picture_sends_none(db, ready, gm_client):
    entry = await page(db, ready, entry_type=LoreType.creature)
    await push(gm_client, ready, entry.id)
    doc = (await commands(db, ready))[0].payload["document"]
    assert "img" not in doc and "prototypeToken" not in doc


async def test_a_replaced_picture_is_a_changed_document(
    db, ready, gm_client, lore_image_file
):
    entry = await lore_image_file("Odile")
    await push(gm_client, ready, entry.id)
    await finish(db, (await commands(db, ready))[0], "A1")
    assert (await push(gm_client, ready, entry.id)).json()["delivery"] == "unchanged"
    old = (await commands(db, ready))[0].payload["document"]["img"]
    entry.image_url = entry.image_url.split("?v=")[0] + "?v=newversion1"
    await db.flush()
    r = await push(gm_client, ready, entry.id)
    assert r.json()["command"]["kind"] == "update_actor"
    # "Send again" carries the new link, which is not the old one.
    new = (await commands(db, ready))[-1].payload["document"]["img"]
    assert new != old and parse_link(new)[2] == "newversion1"


# ── The image route ──────────────────────────────────────────────────────────


def tok(campaign, entry):
    """The token a push would sign for the page's picture as it stands."""
    return foundry_images.make_token(
        campaign.id, entry.id, foundry_images.picture_version(entry.image_url), "png"
    )


def img_path(token, ext="png"):
    return f"/api/foundry/img/{token}.{ext}"


@pytest_asyncio.fixture
async def stored(db, ready, lore_image_file):
    entry = await lore_image_file("Odile")
    return entry


async def test_a_valid_token_serves_the_bytes_with_the_headers(
    db, ready, stored, anon_client, tiny_png_bytes
):
    r = await anon_client.get(img_path(tok(ready, stored)))
    assert r.status_code == 200
    assert r.headers["content-type"] == "image/png"
    assert r.headers["x-content-type-options"] == "nosniff"
    assert r.headers["cache-control"] == "private, max-age=300"
    assert r.headers["access-control-allow-origin"] == "*"
    assert r.content[:8] == b"\x89PNG\r\n\x1a\n"


NOT_FOUND = {"detail": "Wayside Table can't find that picture."}


async def test_the_extension_must_be_the_files_real_type(
    db, ready, stored, anon_client
):
    """The file is a PNG. A link that says anything else is the 404, whether
    or not it was signed for that extension."""
    token = tok(ready, stored)
    assert (await anon_client.get(img_path(token))).status_code == 200
    # Signed with a different extension, and genuinely so: the MAC passes, the
    # file's type does not.
    for ext in ("webp", "jpg", "gif"):
        signed = foundry_images.make_token(
            ready.id,
            stored.id,
            foundry_images.picture_version(stored.image_url),
            ext,
        )
        r = await anon_client.get(img_path(signed, ext))
        assert (r.status_code, r.json()) == (404, NOT_FOUND), ext
        # The png token under that extension is a bad MAC.
        r = await anon_client.get(img_path(token, ext))
        assert (r.status_code, r.json()) == (404, NOT_FOUND), ext


async def test_a_link_without_a_known_extension_is_the_404(
    db, ready, stored, anon_client
):
    token = tok(ready, stored)
    for name in (
        token,
        f"{token}.",
        f"{token}.exe",
        f"{token}.PNG",
        f"{token}.png.png",
    ):
        r = await anon_client.get(f"/api/foundry/img/{name}")
        assert (r.status_code, r.json()) == (404, NOT_FOUND), name


async def test_a_tampered_token_is_the_404(db, ready, stored, anon_client):
    token = tok(ready, stored)
    # A tail that differs whatever the token ends in: a fixed one is sometimes
    # the token's own, and then the picture is served.
    other = "AA" if token[-2] != "A" else "BA"
    for bad in (token[:-2] + other, token[:30], token + "x", "x" * 64, "%00" * 8):
        r = await anon_client.get(img_path(bad))
        assert (r.status_code, r.json()) == (404, NOT_FOUND)


@pytest.fixture
def make_another_world(db, ready, gm_user):
    """Unpair the campaign's world, and pair a new one."""

    async def make():
        await db.delete((await db.execute(select(FoundryWorld))).scalar_one())
        await db.flush()
        return await make_world(db, ready, gm_user)

    return make


async def test_every_failure_is_the_same_404(db, ready, stored, anon_client, gm_user):
    good = tok(ready, stored)
    seen = []

    async def get(token):
        r = await anon_client.get(img_path(token))
        seen.append((r.status_code, r.json()))

    await get("A" * 64)  # a wrong MAC
    # No stored picture.
    bare = await page(db, ready, entry_type=LoreType.npc, title="Bare")
    await get(foundry_images.make_token(ready.id, bare.id))
    # An outside address is never fetched: it has no stored file either.
    outside = await page(db, ready, entry_type=LoreType.npc, title="Out")
    outside.image_url = "https://example.org/a.png"
    await db.flush()
    await get(foundry_images.make_token(ready.id, outside.id))
    # A token for the right page but another campaign's id.
    await get(foundry_images.make_token(uuid.uuid4(), stored.id))
    # A page that does not exist.
    await get(foundry_images.make_token(ready.id, uuid.uuid4()))
    # A binned page.
    stored.deleted_at = NOW
    await db.flush()
    await get(good)
    stored.deleted_at = None
    # A campaign in the trash.
    ready.deleted_at = NOW
    await db.flush()
    await get(good)
    ready.deleted_at = None
    await db.flush()
    # An unpaired campaign.
    world = (await db.execute(select(FoundryWorld))).scalar_one()
    await db.delete(world)
    await db.flush()
    await get(good)
    assert seen == [(404, NOT_FOUND)] * 8


async def test_an_unpaired_worlds_links_stay_dead_when_another_is_paired(
    db, ready, stored, anon_client, gm_user, make_another_world
):
    """The link names its pairing (#1775). A world paired before links did
    keeps the ones it holds."""
    held = tok(ready, stored)
    assert (await anon_client.get(img_path(held))).status_code == 200

    async def link():
        world = (await db.execute(select(FoundryWorld))).scalar_one()
        signed = foundry_images.signed_url(
            ready.id, stored.id, stored.image_url, world.picture_tag
        )
        return signed.rsplit("/", 1)[1]

    async def status(name):
        return (await anon_client.get(f"/api/foundry/img/{name}")).status_code

    await make_another_world()
    assert await status(f"{held}.png") == 404
    second = await link()
    assert await status(second) == 200
    await make_another_world()
    assert await status(second) == 404
    assert await status(await link()) == 200


async def test_a_token_never_serves_another_pages_file(
    db, ready, stored, anon_client, media_root
):
    other = await page(db, ready, entry_type=LoreType.npc, title="Other")
    r = await anon_client.get(img_path(tok(ready, other)))
    assert r.status_code == 404


async def test_an_entry_of_another_campaign_is_not_served_under_this_token(
    db, ready, stored, anon_client, gm_user
):
    from app.models.campaign import Campaign

    other = Campaign(name="Other", owner_id=gm_user.id)
    db.add(other)
    await db.flush()
    await make_world(db, other, gm_user, world_id="w2")
    # A genuine token for (other campaign, this entry): it is signed, but the
    # entry is not that campaign's.
    token = foundry_images.make_token(
        other.id,
        stored.id,
        foundry_images.picture_version(stored.image_url),
        "png",
    )
    r = await anon_client.get(img_path(token))
    assert (r.status_code, r.json()) == (404, NOT_FOUND)


async def test_a_non_image_file_is_never_served(
    db, ready, stored, anon_client, media_root
):
    from app.services import image_service

    path = image_service.get_entry_image_path(ready.id, stored.id)
    path.write_bytes(b"<html><script>alert(1)</script></html>")
    r = await anon_client.get(img_path(tok(ready, stored)))
    assert (r.status_code, r.json()) == (404, NOT_FOUND)


async def test_a_file_left_on_disk_is_not_served_once_the_page_has_no_picture(
    db, ready, stored, anon_client
):
    """The file is still there; the page's picture is an outside address now."""
    from app.services import image_service

    token = tok(ready, stored)
    assert (await anon_client.get(img_path(token))).status_code == 200
    assert image_service.get_entry_image_path(ready.id, stored.id) is not None

    stored.image_url = "https://example.org/other.png"
    await db.flush()
    r = await anon_client.get(img_path(token))
    assert (r.status_code, r.json()) == (404, NOT_FOUND)
    assert image_service.get_entry_image_path(ready.id, stored.id) is not None

    stored.image_url = None
    await db.flush()
    assert (await anon_client.get(img_path(token))).status_code == 404


async def test_an_old_versions_token_stops_working_when_the_picture_changes(
    db, ready, stored, anon_client
):
    old = tok(ready, stored)
    assert (await anon_client.get(img_path(old))).status_code == 200
    stored.image_url = stored.image_url.split("?v=")[0] + "?v=replaced99"
    await db.flush()
    r = await anon_client.get(img_path(old))
    assert (r.status_code, r.json()) == (404, NOT_FOUND)
    assert (await anon_client.get(img_path(tok(ready, stored)))).status_code == 200


async def test_a_token_is_checked_before_the_database_is_touched(
    anon_client, monkeypatch
):
    from sqlalchemy.ext.asyncio import AsyncSession

    async def boom(*a, **k):
        raise AssertionError("the database was used before the HMAC check")

    monkeypatch.setattr(AsyncSession, "scalar", boom)
    monkeypatch.setattr(AsyncSession, "execute", boom)
    r = await anon_client.get(img_path("A" * 64))
    assert r.status_code == 404
    r = await anon_client.get(img_path("A" * 5000))
    assert r.status_code == 404


async def test_the_image_route_is_rate_limited(db, ready, anon_client):
    codes = [
        (await anon_client.get(img_path("A" * 64))).status_code for _ in range(125)
    ]
    assert codes[0] == 404 and codes[-1] == 429


# ── Adapters keep pure ───────────────────────────────────────────────────────


@pytest.mark.parametrize("adapter", [Pf2eAdapter(), GenericAdapter()])
def test_the_token_is_the_only_token_field(adapter):
    doc = adapter.npc_actor(NpcSource(name="A", img="https://example.org/a.png"))
    assert set(doc["prototypeToken"]) == {"texture"}
    assert set(doc["prototypeToken"]["texture"]) == {"src"}


# ── The migration ────────────────────────────────────────────────────────────


async def test_migration_up_down_up_with_one_head(engine):
    from importlib import util
    from pathlib import Path

    from alembic.config import Config
    from alembic.migration import MigrationContext
    from alembic.operations import Operations
    from alembic.script import ScriptDirectory
    from sqlalchemy import text
    from sqlalchemy.exc import IntegrityError

    root = Path(__file__).resolve().parent.parent.parent
    config = Config(str(root / "alembic.ini"))
    config.set_main_option("script_location", str(root / "alembic"))
    scripts = ScriptDirectory.from_config(config)
    # The play record (#1382) came after it; this one still revises member sync.
    assert scripts.get_revision("c7004a1b2c3d").down_revision == "c6004a1b2c3d"
    assert scripts.get_revision("c6004a1b2c3d").down_revision == "b6003a1b2c3d"

    path = root / "alembic" / "versions" / "c6004a1b2c3d_foundry_journals.py"
    spec = util.spec_from_file_location("c6004a1b2c3d", path)
    module = util.module_from_spec(spec)
    spec.loader.exec_module(module)
    source = path.read_text(encoding="utf-8")
    assert "op.create_table(" not in source and "sa.Enum(" not in source

    def run(sync_conn, step):
        with Operations.context(MigrationContext.configure(sync_conn)):
            getattr(module, step)()

    schema = f"mig_fj_{uuid.uuid4().hex[:8]}"
    async with engine.connect() as conn:
        transaction = await conn.begin()
        try:
            await conn.execute(text(f"CREATE SCHEMA {schema}"))
            await conn.execute(text(f"SET LOCAL search_path TO {schema}"))
            # The two tables as the push migration left them.
            await conn.execute(
                text(
                    "CREATE TABLE foundry_commands (id UUID PRIMARY KEY, kind TEXT NOT NULL,"
                    " CONSTRAINT ck_foundry_commands_kind"
                    " CHECK (kind IN ('create_actor', 'update_actor')))"
                )
            )
            await conn.execute(
                text(
                    "CREATE TABLE foundry_links (id UUID PRIMARY KEY, document_type TEXT NOT NULL,"
                    " CONSTRAINT ck_foundry_links_doctype CHECK (document_type IN ('Actor')))"
                )
            )

            async def accepts(table, column, value):
                sp = await conn.begin_nested()
                try:
                    await conn.execute(
                        text(f"INSERT INTO {table} (id, {column}) VALUES (:i, :v)"),
                        {"i": uuid.uuid4(), "v": value},
                    )
                    await sp.commit()
                    return True
                except IntegrityError:
                    await sp.rollback()
                    return False

            assert not await accepts("foundry_commands", "kind", "create_journal")
            assert await accepts("foundry_links", "document_type", "Actor")
            await conn.run_sync(run, "upgrade")
            for kind in (
                "create_actor",
                "update_actor",
                "create_journal",
                "update_journal",
            ):
                assert await accepts("foundry_commands", "kind", kind)
            assert await accepts("foundry_links", "document_type", "JournalEntry")
            assert not await accepts("foundry_commands", "kind", "run_macro")
            assert not await accepts("foundry_links", "document_type", "Macro")

            await conn.run_sync(run, "downgrade")
            assert not await accepts("foundry_commands", "kind", "update_journal")
            assert not await accepts("foundry_links", "document_type", "JournalEntry")
            assert await accepts("foundry_commands", "kind", "create_actor")
            remaining = (
                await conn.execute(text("SELECT count(*) FROM foundry_links"))
            ).scalar()
            assert remaining == 1  # the journal row went, the actor row stayed

            await conn.run_sync(run, "upgrade")
            assert await accepts("foundry_commands", "kind", "update_journal")
        finally:
            await transaction.rollback()
