"""The OIDC callback's registration gate (#643).

With ``INVITE_CODE`` set, nobody could sign up through the UI: bb77ceb removed
the login page's invite-code field but kept the gate, so the callback compared
``""`` against the instance code and refused everyone — after the whole identity
provider round trip, and throwing ``next_url`` away. A player following a
campaign ``/join/<code>`` link was refused too, because the campaign code reached
the callback only buried inside ``next_url``.

Now ``login`` lifts the code out of an allowlisted ``next`` into the OIDC state,
and a campaign invite that can be redeemed *right now* admits a new user. The
user row and the redemption are one savepoint, so every refusal is asserted
twice: the redirect says no, and there is no ``users`` row.

The callback had no tests before this file. It also holds the sign-in's own
checks (#1621): only the browser that started a sign-in can finish it, a state
works once, and the ID token says who signed in: its signature, claims and nonce
are verified (#1631). State is seeded through the real ``store_pkce_state`` (and,
for the full flow, the real ``/auth/login``) against an in-process Redis; the
calls to the provider are mocked.
"""

import asyncio
import json
import logging
import time
import uuid
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock
from urllib.parse import parse_qs, quote, urlparse

import pytest
from authlib.jose import JsonWebKey, jwt
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth import accounts, oidc
from app.auth.session import get_session, store_pkce_state
from app.models.campaign import Campaign, CampaignMember, MemberRole
from app.models.campaign_invite import (
    CampaignInvite,
    CampaignJoinRequest,
    InviteRedemption,
)
from app.models.user import User
from app.routers import auth

ISSUER = "http://test-issuer"


class _FakeRedis:
    """The five commands the session module uses, in process."""

    def __init__(self) -> None:
        self.store: dict[str, str] = {}
        # What the sign-in now being finished sent, for the provider to echo.
        self.nonce = ""

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    async def setex(self, key, ttl, value):
        self.store[key] = value

    async def getdel(self, key):
        value = self.store.pop(key, None)
        if key.startswith("oidc_state:"):
            self.nonce = json.loads(value).get("nonce", "") if value else ""
        return value

    async def get(self, key):
        return self.store.get(key)

    async def expire(self, key, ttl):
        return True

    async def delete(self, *keys):
        return sum(1 for k in keys if self.store.pop(k, None) is not None)


@pytest.fixture
def fake_redis(monkeypatch):
    fake = _FakeRedis()
    monkeypatch.setattr("app.auth.session._redis", lambda: fake)
    return fake


@pytest.fixture(scope="module")
def provider_key():
    return JsonWebKey.generate_key("RSA", 2048, {"kid": "k"}, is_private=True)


def _published(*keys) -> dict:
    return {"keys": [key.as_dict(is_private=False) for key in keys]}


def _signed(key, claims: dict) -> str:
    claims = {name: value for name, value in claims.items() if value is not None}
    return jwt.encode({"alg": "RS256", "kid": key.kid}, claims, key).decode()


@pytest.fixture
def userinfo(monkeypatch, fake_redis, provider_key):
    """A provider that authenticates one brand-new identity."""
    profile = {
        "sub": f"new-player-{uuid.uuid4()}",
        "name": "New Player",
        "email": "new@test.example",
    }
    discovery = {"issuer": ISSUER, "authorization_endpoint": "http://idp/authorize"}
    monkeypatch.setattr(auth, "fetch_oidc_discovery", AsyncMock(return_value=discovery))
    monkeypatch.setattr(
        oidc, "fetch_jwks", AsyncMock(return_value=_published(provider_key))
    )
    _give_token(monkeypatch, fake_redis, provider_key, profile["sub"])
    monkeypatch.setattr(auth, "fetch_userinfo", AsyncMock(return_value=profile))
    monkeypatch.setattr(auth.settings, "app_url", "http://app.test")
    return profile


def _give_token(monkeypatch, redis, key, sub, **claims):
    """Make the provider answer the code with an ID token holding these claims.

    A claim given as None is left out.
    """

    async def exchange(*_args, **_kwargs):
        token = _signed(
            key,
            {
                "iss": ISSUER,
                "aud": auth.settings.oidc_client_id,
                "sub": sub,
                "exp": int(time.time()) + 300,
                "nonce": redis.nonce,
                **claims,
            },
        )
        return {"access_token": "access", "id_token": token}

    monkeypatch.setattr(auth, "exchange_code_for_tokens", exchange)


@pytest.fixture
def gated(monkeypatch):
    """An instance with the registration gate on."""
    monkeypatch.setattr(auth.settings, "invite_code", "instance-secret")


async def _callback(client, **state_fields):
    state = f"state-{uuid.uuid4()}"
    state_fields = {"browser": "this-one", "nonce": "this-sign-in", **state_fields}
    await store_pkce_state(state, "verifier", **state_fields)
    client.cookies.set("qb_sign_in", "this-one", path="/auth")
    return await client.get(
        "/auth/callback", params={"code": "auth-code", "state": state}
    )


async def _refused(client, **params) -> str:
    """Come back from the provider with these parameters and no code."""
    await store_pkce_state("refused", "verifier", browser="this-one")
    client.cookies.set("qb_sign_in", "this-one", path="/auth")
    return _message(
        await client.get("/auth/callback", params={"state": "refused", **params})
    )


async def _login_then_callback(client, next_path: str):
    """The real round trip: `/auth/login` stores the state the callback reads."""
    login = await client.get("/auth/login", params={"next": next_path})
    assert login.status_code == 302
    state = parse_qs(urlparse(login.headers["location"]).query)["state"][0]
    return await client.get(
        "/auth/callback", params={"code": "auth-code", "state": state}
    )


async def _user_row(db, sub):
    return await db.scalar(select(User).where(User.oidc_sub == sub))


def _message(resp) -> str:
    assert resp.status_code == 302
    location = resp.headers["location"]
    assert "/auth-error" in location, location
    return parse_qs(urlparse(location).query)["message"][0]


async def _invite(db, campaign, code, **fields) -> CampaignInvite:
    invite = CampaignInvite(campaign_id=campaign.id, code=code, **fields)
    db.add(invite)
    await db.flush()
    return invite


# ── The instance gate ─────────────────────────────────────────────────────────


async def test_with_invite_code_set_and_no_code_a_new_user_is_refused(
    anon_client, db, userinfo, gated
):
    resp = await _callback(anon_client)

    message = _message(resp)
    assert "invite link" in message
    # The old text sent people to a login-page field that no longer exists.
    assert "invite code and try again" not in message
    assert await _user_row(db, userinfo["sub"]) is None


async def test_the_instance_code_still_admits_a_new_user(
    anon_client, db, userinfo, gated
):
    resp = await _callback(anon_client, invite_code="instance-secret")

    assert resp.status_code == 302
    assert resp.headers["location"] == "http://app.test/dashboard"
    assert await _user_row(db, userinfo["sub"]) is not None


async def test_a_non_ascii_code_is_refused_rather_than_crashing(
    anon_client, db, userinfo, gated
):
    """`hmac.compare_digest` raises on a non-ASCII str; bytes compare cleanly.

    The raise used to land in the broad except and read as "A database error
    occurred" — the wrong answer to a wrong code.
    """
    resp = await _callback(anon_client, invite_code="café-secret")

    assert "database error" not in _message(resp)
    assert await _user_row(db, userinfo["sub"]) is None


# ── A campaign invite satisfies the gate ──────────────────────────────────────


async def test_a_redeemable_join_link_creates_the_user_and_joins_them(
    anon_client, db, campaign, userinfo, gated
):
    invite = await _invite(db, campaign, "welcome-in")

    resp = await _login_then_callback(anon_client, "/join/welcome-in")

    assert resp.status_code == 302
    user = await _user_row(db, userinfo["sub"])
    assert user is not None
    member = await db.get(CampaignMember, (campaign.id, user.id))
    assert member is not None and member.role == MemberRole.player
    assert invite.use_count == 1
    redemption = await db.scalar(
        select(InviteRedemption).where(InviteRedemption.user_id == user.id)
    )
    assert redemption is not None
    assert (redemption.invite_id, redemption.outcome) == (invite.id, "joined")
    # Straight to the campaign: back to /join/<code> would say "no longer
    # valid" whenever this was the invite's last use.
    assert resp.headers["location"] == f"http://app.test/campaigns/{campaign.id}"
    assert "qb_session" in resp.headers.get("set-cookie", "")


async def test_on_an_approval_campaign_the_user_is_created_but_only_requests(
    anon_client, db, campaign, userinfo, gated
):
    campaign.join_requires_approval = True
    invite = await _invite(db, campaign, "ask-first")

    resp = await _login_then_callback(anon_client, "/join/ask-first")

    user = await _user_row(db, userinfo["sub"])
    assert user is not None
    assert await db.get(CampaignMember, (campaign.id, user.id)) is None
    request = await db.scalar(
        select(CampaignJoinRequest).where(CampaignJoinRequest.user_id == user.id)
    )
    assert request is not None and request.campaign_id == campaign.id
    assert invite.use_count == 1
    assert resp.headers["location"] == "http://app.test/join/ask-first?requested=1"


@pytest.mark.parametrize(
    "dead", ["expired", "used_up", "revoked", "archived", "trashed"]
)
async def test_a_dead_campaign_invite_admits_nobody(
    anon_client, db, campaign, userinfo, gated, dead
):
    now = datetime.now(timezone.utc)
    fields = {
        "expired": {"expires_at": now - timedelta(seconds=1)},
        "used_up": {"max_uses": 1, "use_count": 1},
        "revoked": {"revoked_at": now},
    }.get(dead, {})
    await _invite(db, campaign, f"dead-{dead}", **fields)
    if dead == "archived":
        campaign.is_archived = True
    if dead == "trashed":
        campaign.deleted_at = now
    await db.flush()

    resp = await _login_then_callback(anon_client, f"/join/dead-{dead}")

    assert "no longer valid" in _message(resp)
    assert await _user_row(db, userinfo["sub"]) is None


async def test_an_invite_revoked_between_login_and_callback_is_refused(
    anon_client, db, campaign, userinfo, gated
):
    """Redeemability is decided at the callback, not remembered from login."""
    invite = await _invite(db, campaign, "pulled-back")
    login = await anon_client.get("/auth/login", params={"next": "/join/pulled-back"})
    state = parse_qs(urlparse(login.headers["location"]).query)["state"][0]

    invite.revoked_at = datetime.now(timezone.utc)
    await db.flush()
    resp = await anon_client.get(
        "/auth/callback", params={"code": "auth-code", "state": state}
    )

    assert "no longer valid" in _message(resp)
    assert await _user_row(db, userinfo["sub"]) is None
    assert invite.use_count == 0


@pytest.mark.parametrize(
    "hostile_next",
    [
        "/join/welcome-in?x=1",
        "https://evil.example/join/welcome-in",
        "//evil.example/join/welcome-in",
        "/dashboard/join/welcome-in",
    ],
)
async def test_a_campaign_code_in_a_next_that_is_not_allowlisted_is_ignored(
    anon_client, db, campaign, userinfo, gated, fake_redis, hostile_next
):
    await _invite(db, campaign, "welcome-in")

    resp = await _login_then_callback(anon_client, hostile_next)

    assert "needs an invite" in _message(resp)
    assert await _user_row(db, userinfo["sub"]) is None


async def test_without_the_gate_a_join_link_signs_up_but_leaves_joining_to_the_page(
    anon_client, db, campaign, userinfo
):
    """INVITE_CODE unset: nothing to satisfy, so nothing is redeemed on the way.

    The player lands back on the invite page and presses Join there, exactly as
    an existing user does — no use is taken for a sign-up the gate never needed.
    """
    invite = await _invite(db, campaign, "open-door")

    resp = await _login_then_callback(anon_client, "/join/open-door")

    assert resp.headers["location"] == "/join/open-door"
    assert await _user_row(db, userinfo["sub"]) is not None
    assert invite.use_count == 0


# ── Unchanged paths ───────────────────────────────────────────────────────────


async def test_an_existing_user_signs_in_regardless_of_the_gate(
    anon_client, db, userinfo, gated
):
    existing = User(oidc_sub=userinfo["sub"], oidc_issuer=ISSUER, display_name="Old")
    db.add(existing)
    await db.flush()

    resp = await _callback(anon_client)

    assert resp.headers["location"] == "http://app.test/dashboard"
    assert existing.display_name == "New Player"
    count = await db.scalar(
        select(func.count()).select_from(User).where(User.oidc_sub == userinfo["sub"])
    )
    assert count == 1


async def test_the_first_user_still_becomes_admin(anon_client, db, userinfo):
    # "First" means no real user yet. Earlier files in a full run can leave
    # committed users behind, so make that true inside this test's
    # transaction — which is rolled back — rather than assume an empty table.
    # Marking them system rows is what the count already excludes.
    await db.execute(update(User).values(is_system=True))
    # The "Deleted user" row is not a first user, so there is always one here.
    db.add(
        User(
            oidc_sub=f"deleted-{uuid.uuid4()}",
            oidc_issuer="system",
            display_name="Deleted user",
            is_system=True,
        )
    )
    await db.flush()

    resp = await _callback(anon_client)

    assert resp.status_code == 302
    user = await _user_row(db, userinfo["sub"])
    assert user is not None and user.is_admin is True
    assert user.is_server_owner is True


async def test_a_later_user_does_not(anon_client, db, userinfo, gm_user):
    await _callback(anon_client)

    user = await _user_row(db, userinfo["sub"])
    assert user is not None and user.is_admin is False
    assert user.is_server_owner is False


async def test_an_unexpected_failure_is_logged_not_just_redirected(
    anon_client, db, userinfo, monkeypatch, caplog
):
    """The broad except used to swallow the cause; the redirect says only
    "a database error", so the log is the only place the real one can live."""

    def boom(_code):
        raise RuntimeError("the real cause")

    monkeypatch.setattr(accounts, "passes_instance_gate", boom)

    with caplog.at_level(logging.ERROR, logger="app.routers.auth"):
        resp = await _callback(anon_client)

    assert "database error" in _message(resp)
    logged = [r for r in caplog.records if r.getMessage() == "auth_user_upsert_failed"]
    assert logged and logged[0].exc_info is not None


def test_the_refusal_redirect_is_a_302_to_the_error_page(monkeypatch):
    """docs/API.md documented a 403; it has always been this redirect."""
    monkeypatch.setattr(auth.settings, "app_url", "http://app.test")
    resp = auth._error_redirect(accounts.REGISTRATION_CLOSED)
    assert resp.status_code == 302
    assert resp.headers["location"] == (
        f"http://app.test/auth-error?message={quote(accounts.REGISTRATION_CLOSED)}"
    )


async def test_the_campaign_code_rides_in_the_state_only_from_an_allowlisted_next(
    anon_client, fake_redis, userinfo
):
    await anon_client.get("/auth/login", params={"next": "/join/AbC-123_xyz"})
    await anon_client.get("/auth/login", params={"next": "/join/x?y=/join/AbC"})

    import json

    stored = sorted(
        json.loads(v)["campaign_invite_code"] for v in fake_redis.store.values()
    )
    assert stored == ["", "AbC-123_xyz"]


async def test_the_campaign_record_is_untouched_by_a_refused_sign_up(
    anon_client, db, campaign, userinfo, gated
):
    """A refusal after the user row was flushed rolls back the savepoint only —
    the rest of the transaction (here, the fixture's campaign) survives it."""
    await _invite(db, campaign, "last-one", max_uses=1, use_count=1)

    await _login_then_callback(anon_client, "/join/last-one")

    assert await db.get(Campaign, campaign.id) is not None


# ── Only the browser that started a sign-in finishes it (#1621) ───────────────


async def _start(client) -> str:
    """Start a sign-in through `/auth/login`; return its state."""
    login = await client.get("/auth/login")
    return parse_qs(urlparse(login.headers["location"]).query)["state"][0]


async def _finish(client, state: str):
    return await client.get(
        "/auth/callback", params={"code": "auth-code", "state": state}
    )


@pytest.mark.parametrize("cookie", [None, "another-browser", "café"])
async def test_another_browser_cannot_finish_a_sign_in(
    anon_client, db, userinfo, cookie
):
    state = await _start(anon_client)
    anon_client.cookies.clear()
    headers = {"Cookie": f"qb_sign_in={cookie}".encode()} if cookie else {}

    resp = await anon_client.get(
        "/auth/callback", params={"code": "auth-code", "state": state}, headers=headers
    )

    assert "started in another browser" in _message(resp)
    assert "qb_session" not in resp.headers.get("set-cookie", "")
    assert await _user_row(db, userinfo["sub"]) is None


async def test_a_state_with_no_browser_recorded_is_refused(anon_client, userinfo):
    """An empty marker must not match a browser that sends no cookie."""
    await store_pkce_state("bare", "verifier")

    assert "another browser" in _message(await _finish(anon_client, "bare"))


async def test_two_tabs_can_each_start_a_sign_in(anon_client, userinfo):
    first = await _start(anon_client)
    second = await _start(anon_client)

    for state in (first, second):
        resp = await _finish(anon_client, state)
        assert resp.headers["location"] == "http://app.test/dashboard"


async def test_a_state_works_once(anon_client, userinfo):
    state = await _start(anon_client)
    assert "/dashboard" in (await _finish(anon_client, state)).headers["location"]

    assert "already used" in _message(await _finish(anon_client, state))


async def test_the_session_cookie_is_kept_from_scripts_and_other_sites(
    anon_client, userinfo
):
    resp = await _callback(anon_client)

    cookie = next(
        c
        for c in resp.headers.get_list("set-cookie")
        if c.startswith(f"{auth.SESSION_COOKIE}=")
    ).lower()
    assert "httponly" in cookie
    assert "samesite=lax" in cookie
    assert "path=/;" in cookie + ";"


# ── The ID token (#1621) ──────────────────────────────────────────────────────


@pytest.fixture
def id_token(monkeypatch, fake_redis, userinfo, provider_key):
    """Make the provider return an ID token with these claims."""

    def _issue(key=provider_key, **claims):
        _give_token(
            monkeypatch, fake_redis, key, claims.pop("sub", userinfo["sub"]), **claims
        )

    return _issue


async def test_a_good_id_token_signs_in(anon_client, id_token):
    id_token()

    resp = await _callback(anon_client)

    assert resp.headers["location"] == "http://app.test/dashboard"


@pytest.mark.parametrize(
    "claims",
    [
        {"iss": "http://another-issuer"},
        {"aud": "another-client"},
        {"exp": 1_000_000_000},
        {"exp": None},
        {"sub": None},
        {"nonce": "another-sign-in"},
        {"nonce": None},
    ],
    ids=[
        "issuer",
        "audience",
        "expired",
        "no-expiry",
        "nobody",
        "another-sign-in",
        "no-nonce",
    ],
)
async def test_an_id_token_with_a_wrong_claim_is_refused(
    anon_client, db, userinfo, id_token, claims
):
    id_token(**claims)

    assert "invalid token" in _message(await _callback(anon_client))
    assert await _user_row(db, userinfo["sub"]) is None


async def test_an_id_token_signed_by_another_key_is_refused(
    anon_client, db, userinfo, id_token
):
    id_token(key=JsonWebKey.generate_key("RSA", 2048, {"kid": "k"}, is_private=True))

    assert "invalid token" in _message(await _callback(anon_client))
    assert await _user_row(db, userinfo["sub"]) is None


async def test_an_answer_with_no_id_token_is_refused(
    anon_client, db, userinfo, monkeypatch
):
    """The profile alone does not say that this sign-in was theirs."""
    monkeypatch.setattr(
        auth,
        "exchange_code_for_tokens",
        AsyncMock(return_value={"access_token": "access"}),
    )

    assert "invalid token" in _message(await _callback(anon_client))
    assert await _user_row(db, userinfo["sub"]) is None


@pytest.mark.parametrize("sub", ["someone-else", None])
async def test_a_profile_for_anyone_else_is_refused(anon_client, db, userinfo, sub):
    signed_in = userinfo["sub"]
    userinfo["sub"] = sub

    assert "could not retrieve your profile" in _message(await _callback(anon_client))
    assert await _user_row(db, signed_in) is None
    assert await _user_row(db, "someone-else") is None


async def test_login_sends_the_nonce_the_callback_checks(
    anon_client, userinfo, fake_redis
):
    login = await anon_client.get("/auth/login")

    sent = parse_qs(urlparse(login.headers["location"]).query)
    (stored,) = fake_redis.store.values()
    assert sent["nonce"] == [json.loads(stored)["nonce"]]
    assert sent["nonce"] != sent["state"]


async def test_a_sign_in_started_before_the_upgrade_still_finishes(
    anon_client, id_token
):
    """Its stored state has no nonce, and the provider was sent none."""
    id_token(nonce=None)

    resp = await _callback(anon_client, nonce="")

    assert resp.headers["location"] == "http://app.test/dashboard"


async def test_a_provider_that_changed_its_keys_still_signs_people_in(
    anon_client, monkeypatch, id_token, provider_key
):
    """The cached keys are an hour old at most, and a provider changes its own
    whenever it likes (#1630)."""
    new_key = JsonWebKey.generate_key("RSA", 2048, {"kid": "new"}, is_private=True)
    id_token(key=new_key)

    async def fetch_jwks(_discovery, *, fresh=False):
        return _published(new_key if fresh else provider_key)

    monkeypatch.setattr(oidc, "fetch_jwks", fetch_jwks)

    resp = await _callback(anon_client)

    assert resp.headers["location"] == "http://app.test/dashboard"


async def test_a_key_reused_under_the_same_name_is_fetched_again(
    anon_client, monkeypatch, id_token, provider_key
):
    new_key = JsonWebKey.generate_key("RSA", 2048, {"kid": "k"}, is_private=True)
    id_token(key=new_key)

    async def fetch_jwks(_discovery, *, fresh=False):
        return _published(new_key if fresh else provider_key)

    monkeypatch.setattr(oidc, "fetch_jwks", fetch_jwks)

    resp = await _callback(anon_client)

    assert resp.headers["location"] == "http://app.test/dashboard"


async def test_a_wrong_claim_does_not_ask_for_the_keys_again(anon_client, id_token):
    id_token(aud="another-client")

    await _callback(anon_client)

    assert oidc.fetch_jwks.await_count == 1


async def test_fresh_keys_replace_the_kept_ones(monkeypatch):
    answers = iter(["old", "new"])

    class _Provider:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *exc):
            return False

        async def get(self, _url, **_kwargs):
            keys = {"keys": [next(answers)]}
            return SimpleNamespace(json=lambda: keys, raise_for_status=lambda: None)

    monkeypatch.setattr(oidc.httpx, "AsyncClient", lambda **_kwargs: _Provider())
    monkeypatch.setattr(oidc, "_jwks_cache", None)
    where = {"jwks_uri": "http://idp/jwks"}

    assert await oidc.fetch_jwks(where) == {"keys": ["old"]}
    assert await oidc.fetch_jwks(where) == {"keys": ["old"]}
    assert await oidc.fetch_jwks(where, fresh=True) == {"keys": ["new"]}
    assert await oidc.fetch_jwks(where) == {"keys": ["new"]}


# ── When the provider doesn't finish it (#1630) ───────────────────────────────


async def test_someone_who_cancels_at_the_provider_is_told_so(anon_client, userinfo):
    message = await _refused(anon_client, error="access_denied")

    assert "canceled or refused" in message


@pytest.mark.parametrize(
    "params", [{"error": "server_error"}, {}, {"error": "server_error", "code": "c"}]
)
async def test_a_provider_that_refused_is_named_as_the_reason(
    anon_client, userinfo, params
):
    message = await _refused(anon_client, **params)

    assert "identity provider couldn’t sign you in" in message


async def test_a_refusal_uses_the_state_up(anon_client, userinfo, fake_redis):
    await _refused(anon_client, error="access_denied")

    assert fake_redis.store == {}


async def test_a_refusal_with_no_state_goes_to_the_error_page(anon_client, userinfo):
    resp = await anon_client.get("/auth/callback", params={"error": "access_denied"})

    assert "expired or was already used" in _message(resp)


async def test_a_provider_that_is_down_is_said_to_be(
    anon_client, userinfo, monkeypatch
):
    monkeypatch.setattr(
        auth, "fetch_oidc_discovery", AsyncMock(side_effect=OSError("down"))
    )

    assert "Could not reach the identity provider" in _message(
        await _callback(anon_client)
    )


# ── Two first sign-ins at once (#1631) ────────────────────────────────────────


async def test_the_first_user_is_counted_again_under_a_lock(engine, monkeypatch):
    """The second of two waits for the first's account, then sees it."""
    everyone = AsyncMock(side_effect=[True, True])
    monkeypatch.setattr(accounts, "nobody_yet", everyone)
    async with AsyncSession(engine) as first, AsyncSession(engine) as second:
        assert await accounts._is_first_user(first) is True

        everyone.side_effect = [True, False]
        waiting = asyncio.create_task(accounts._is_first_user(second))
        done, _ = await asyncio.wait({waiting}, timeout=0.3)
        assert not done

        await first.rollback()
        assert await asyncio.wait_for(waiting, timeout=10) is False
        await second.rollback()


# ── Signing in again to confirm who it is (#1148) ─────────────────────────────


async def test_signing_in_again_asks_the_provider_to_check(anon_client, userinfo):
    async def sent(**params):
        login = await anon_client.get("/auth/login", params=params)
        return parse_qs(urlparse(login.headers["location"]).query)

    again = await sent(again="true")
    assert (again["prompt"], again["max_age"]) == (["login"], ["0"])
    assert "prompt" not in await sent()


@pytest.mark.parametrize(
    "again, checked_ago, proved",
    [
        (True, 5, True),
        (True, None, False),  # a provider that doesn't say
        (True, 3600, False),  # one that didn't check again
        (True, "soon", False),
        (False, 5, False),
    ],
)
async def test_what_proves_who_it_is(anon_client, id_token, again, checked_ago, proved):
    checked = checked_ago
    if isinstance(checked_ago, int):
        checked = int(time.time()) - checked_ago
    id_token(auth_time=checked)
    resp = await _callback(anon_client, again_since=time.time() if again else None)
    if again and not proved:
        assert "use a code instead" in _message(resp)
        assert "qb_session" not in resp.cookies
        return
    session = await get_session(resp.cookies["qb_session"])
    assert (session.proved_at is not None) is session.by_provider is proved
