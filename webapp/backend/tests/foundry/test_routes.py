"""The Foundry HTTP routes: campaign pages, the public manifest and zip."""

import io
import json
import zipfile

import pytest_asyncio
from sqlalchemy import select

from app.config import settings
from app.models.campaign import CampaignMember, MemberRole
from app.models.foundry import FoundryToken, FoundryWorld
from app.models.user import User
from app.services import foundry_link
from app.version import APP_VERSION
from tests.foundry.conftest import QUIET, fuser, pair


# ── Auth ─────────────────────────────────────────────────────────────────────


async def test_status_is_gm_only_player_403(campaign_with_player, player_client):
    r = await player_client.get(f"/api/campaigns/{campaign_with_player.id}/foundry")
    assert r.status_code == 403


async def test_status_non_member_403(campaign, player_client):
    r = await player_client.get(f"/api/campaigns/{campaign.id}/foundry")
    assert r.status_code == 403


async def test_status_unpaired_shape(campaign, gm_client):
    r = await gm_client.get(f"/api/campaigns/{campaign.id}/foundry")
    assert r.status_code == 200
    body = r.json()
    assert body["world"] is None and body["gms"] == []
    assert body["link"] == {"state": "not_connected", "holder": None, "standby": 0}
    assert body["can_unpair"] is True
    assert body["module"] == {
        "manifest_url": f"{settings.app_url.rstrip('/')}/api/foundry/module.json",
        "version": APP_VERSION,
    }


async def test_pairing_code_gm_only(campaign_with_player, player_client):
    r = await player_client.post(
        f"/api/campaigns/{campaign_with_player.id}/foundry/pairing-code"
    )
    assert r.status_code == 403


async def test_pairing_code_created_for_gm(env, campaign, gm_client, gm_user):
    r = await gm_client.post(f"/api/campaigns/{campaign.id}/foundry/pairing-code")
    assert r.status_code == 201
    body = r.json()
    assert len(body["code"]) == 9 and body["code"][4] == "-" and body["expires_at"]
    spent = await foundry_link.consume_pairing_code(env.redis, body["code"])
    assert spent == {"campaign_id": campaign.id, "user_id": gm_user.id}


async def test_pairing_code_is_rate_limited(campaign, gm_client):
    codes = [
        (
            await gm_client.post(f"/api/campaigns/{campaign.id}/foundry/pairing-code")
        ).status_code
        for _ in range(11)
    ]
    assert codes[:10] == [201] * 10
    assert codes[10] == 429


# ── Status with a paired world ───────────────────────────────────────────────


async def test_status_after_pairing_has_no_token(env, campaign, gm_user, gm_client):
    _, ws, token = await pair(env, campaign, gm_user, timings=QUIET)
    r = await gm_client.get(f"/api/campaigns/{campaign.id}/foundry")
    assert r.status_code == 200
    body = r.json()
    assert token not in r.text
    assert "token" not in json.dumps(body).replace("token_hash", "")
    assert body["world"]["world_id"] == "the-amberwake-accord"
    assert body["world"]["core_version"] == "14.369"
    assert body["link"]["state"] == "connected"
    assert body["link"]["holder"]["foundry_user_name"] == "Ryan"
    assert body["link"]["standby"] == 0
    [gm] = body["gms"]
    assert gm["foundry_user_name"] == "Ryan"
    assert gm["paired_by"] == {"id": str(gm_user.id), "display_name": "Test GM"}
    assert set(gm) == {
        "id",
        "foundry_user_name",
        "paired_by",
        "created_at",
        "last_seen_at",
    }


async def test_status_counts_standby(env, campaign, gm_user, gm_client):
    from tests.foundry.conftest import until

    await pair(env, campaign, gm_user, timings=QUIET)
    _, ws_b, _ = await pair(
        env, campaign, gm_user, u=fuser("fu2", "Sam"), timings=QUIET
    )
    await until(lambda: "standby" in ws_b.types())
    body = (await gm_client.get(f"/api/campaigns/{campaign.id}/foundry")).json()
    assert body["link"]["standby"] == 1 and len(body["gms"]) == 2


# ── Unpair and per-GM delete ─────────────────────────────────────────────────


async def test_unpair_is_owner_only_and_deletes_tokens(
    env, campaign_with_player, gm_user, gm_client, db
):
    campaign = campaign_with_player
    await pair(env, campaign, gm_user, timings=QUIET)
    r = await gm_client.delete(f"/api/campaigns/{campaign.id}/foundry")
    assert r.status_code == 204
    async with env.reading():
        assert (await db.execute(select(FoundryWorld))).scalars().all() == []
        assert (await db.execute(select(FoundryToken))).scalars().all() == []


async def test_unpair_refused_to_a_gm_who_is_not_owner(
    env, db, campaign, gm_user, player_user, player_client
):
    db.add(
        CampaignMember(
            campaign_id=campaign.id, user_id=player_user.id, role=MemberRole.gm
        )
    )
    await db.flush()
    r = await player_client.delete(f"/api/campaigns/{campaign.id}/foundry")
    assert r.status_code == 403


async def test_non_owner_gm_cannot_see_unpair(
    env, db, campaign, player_user, player_client
):
    db.add(
        CampaignMember(
            campaign_id=campaign.id, user_id=player_user.id, role=MemberRole.gm
        )
    )
    await db.flush()
    r = await player_client.get(f"/api/campaigns/{campaign.id}/foundry")
    assert r.status_code == 200 and r.json()["can_unpair"] is False


async def _second_gm_token(env, db, campaign, gm_user, other_gm):
    """Ryan paired by gm_user; Sam paired by other_gm (a second QB GM)."""
    await pair(env, campaign, gm_user, timings=QUIET)
    await pair(env, campaign, other_gm, u=fuser("fu2", "Sam"), timings=QUIET)
    async with env.reading():
        rows = (await db.execute(select(FoundryToken))).scalars().all()
    return {t.foundry_user_name: t for t in rows}


@pytest_asyncio.fixture
async def other_gm(db, campaign):
    user = User(
        oidc_sub="gm2",
        oidc_issuer="http://test-issuer",
        display_name="Other GM",
        email="gm2@test.example",
        is_admin=False,
    )
    db.add(user)
    await db.flush()
    db.add(CampaignMember(campaign_id=campaign.id, user_id=user.id, role=MemberRole.gm))
    await db.flush()
    return user


async def test_owner_can_remove_any_gm(env, db, campaign, gm_user, other_gm, gm_client):
    tokens = await _second_gm_token(env, db, campaign, gm_user, other_gm)
    r = await gm_client.delete(
        f"/api/campaigns/{campaign.id}/foundry/gms/{tokens['Sam'].id}"
    )
    assert r.status_code == 204
    body = (await gm_client.get(f"/api/campaigns/{campaign.id}/foundry")).json()
    assert [g["foundry_user_name"] for g in body["gms"]] == ["Ryan"]
    assert tokens["Sam"].revoked_at is not None


async def test_pairer_can_remove_their_own_gm_but_not_others(
    env, db, campaign, gm_user, other_gm
):
    from httpx import ASGITransport, AsyncClient
    from app.main import app
    from tests.conftest import _build_overrides

    tokens = await _second_gm_token(env, db, campaign, gm_user, other_gm)
    app.dependency_overrides.update(_build_overrides(db, auth_user=other_gm))
    try:
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as client:
            denied = await client.delete(
                f"/api/campaigns/{campaign.id}/foundry/gms/{tokens['Ryan'].id}"
            )
            assert denied.status_code == 403
            allowed = await client.delete(
                f"/api/campaigns/{campaign.id}/foundry/gms/{tokens['Sam'].id}"
            )
            assert allowed.status_code == 204
            again = await client.delete(
                f"/api/campaigns/{campaign.id}/foundry/gms/{tokens['Sam'].id}"
            )
            assert again.status_code == 404
    finally:
        app.dependency_overrides.clear()


async def test_player_cannot_remove_a_gm(
    env, db, campaign_with_player, gm_user, player_client
):
    await pair(env, campaign_with_player, gm_user, timings=QUIET)
    async with env.reading():
        tok = (await db.execute(select(FoundryToken))).scalars().one()
    r = await player_client.delete(
        f"/api/campaigns/{campaign_with_player.id}/foundry/gms/{tok.id}"
    )
    assert r.status_code == 403


# ── The module ───────────────────────────────────────────────────────────────


async def test_manifest_is_public_and_per_server(anon_client, monkeypatch):
    monkeypatch.setattr(settings, "app_url", "https://qb.example.org/")
    r = await anon_client.get("/api/foundry/module.json")
    assert r.status_code == 200
    m = r.json()
    assert m["id"] == "quest-board" and m["version"] == APP_VERSION
    assert m["compatibility"] == {
        "minimum": "14",
        "verified": "14.369",
        "maximum": "14",
    }
    assert m["manifest"] == "https://qb.example.org/api/foundry/module.json"
    assert m["download"] == "https://qb.example.org/api/foundry/quest-board.zip"
    assert m["esmodules"] == ["scripts/main.js"]
    assert m["styles"] == ["styles/quest-board.css"]
    assert m["languages"] == [{"lang": "en", "name": "English", "path": "lang/en.json"}]


def _zip(r) -> zipfile.ZipFile:
    return zipfile.ZipFile(io.BytesIO(r.content))


async def test_zip_has_generated_files_and_no_tests_or_dotfiles(
    anon_client, monkeypatch, tmp_path
):
    module = tmp_path / "module"
    (module / "scripts").mkdir(parents=True)
    (module / "tests").mkdir()
    (module / "scripts" / "tests").mkdir()
    (module / "lang").mkdir()
    (module / "scripts" / "main.js").write_text("// main")
    (module / "scripts" / "config.js").write_text("// stale, to be replaced")
    (module / "lang" / "en.json").write_text("{}")
    (module / "tests" / "a.test.js").write_text("x")
    (module / "scripts" / "tests" / "b.test.js").write_text("x")
    (module / ".eslintrc").write_text("x")
    monkeypatch.setattr(foundry_link, "MODULE_DIR", module)
    monkeypatch.setattr(settings, "app_url", "https://qb.example.org:8443")

    r = await anon_client.get("/api/foundry/quest-board.zip")
    assert r.status_code == 200 and r.headers["content-type"] == "application/zip"
    z = _zip(r)
    names = set(z.namelist())
    assert names == {
        "module.json",
        "scripts/config.js",
        "scripts/main.js",
        "lang/en.json",
    }
    assert not any("tests" in n or n.startswith(".") for n in names)
    assert z.read("scripts/config.js").decode() == (
        f'export const QB = {{ server: "wss://qb.example.org:8443/api/foundry/ws", '
        f'version: "{APP_VERSION}" }};\n'
    )
    assert json.loads(z.read("module.json"))["id"] == "quest-board"


async def test_zip_uses_ws_for_http_and_works_without_module_dir(
    anon_client, monkeypatch, tmp_path
):
    monkeypatch.setattr(foundry_link, "MODULE_DIR", tmp_path / "absent")
    monkeypatch.setattr(settings, "app_url", "http://localhost:5173")
    z = _zip(await anon_client.get("/api/foundry/quest-board.zip"))
    assert set(z.namelist()) == {"module.json", "scripts/config.js"}
    assert "ws://localhost:5173/api/foundry/ws" in z.read("scripts/config.js").decode()
    assert "wss://" not in z.read("scripts/config.js").decode()


async def test_zip_is_cached_per_process(anon_client, monkeypatch, tmp_path):
    monkeypatch.setattr(foundry_link, "MODULE_DIR", tmp_path / "absent")
    first = await anon_client.get("/api/foundry/quest-board.zip")
    (tmp_path / "absent").mkdir()
    (tmp_path / "absent" / "late.js").write_text("x")
    second = await anon_client.get("/api/foundry/quest-board.zip")
    assert first.content == second.content
