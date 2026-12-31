"""Signing in with an emailed code (#1148, docs/design/passwordless-sign-in.md).

Redis is in process with real expiry read off a clock the test moves, and the
mail server is a list.
"""

import re
import time
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from redis.exceptions import ConnectionError as RedisDown
from sqlalchemy import func, select

from app.auth import codes, passkeys
from app.auth.session import create_session
from app.config import settings
from app.models.campaign_invite import CampaignInvite
from app.models.user import User
from app.services import settings_service

ADDRESS = "priya@example.com"


class Clock:
    def __init__(self) -> None:
        self.now = time.time()


class FakeRedis:
    def __init__(self, clock: Clock) -> None:
        self.clock = clock
        self.kept: dict[str, tuple[object, float | None]] = {}
        self.down = False

    async def __aenter__(self):
        if self.down:
            raise RedisDown("down")
        return self

    async def __aexit__(self, *exc):
        return False

    def _live(self, key):
        value, ends = self.kept.get(key, (None, None))
        if ends is not None and ends <= self.clock.now:
            del self.kept[key]
            return None
        return value

    async def get(self, key):
        return self._live(key)

    async def getdel(self, key):
        value = self._live(key)
        self.kept.pop(key, None)
        return value

    async def setex(self, key, seconds, value):
        self.kept[key] = (value, self.clock.now + seconds)

    async def set(self, key, value, *, ex, xx):
        if not xx or self._live(key) is not None:
            await self.setex(key, ex, value)
            return True

    async def incrby(self, key, amount):
        value = int(self._live(key) or 0) + amount
        self.kept[key] = (value, self.kept.get(key, (None, None))[1])
        return value

    async def ttl(self, key):
        ends = self.kept[key][1]
        return -1 if ends is None else int(ends - self.clock.now)

    async def expire(self, key, seconds):
        self.kept[key] = (self.kept[key][0], self.clock.now + seconds)

    async def delete(self, *keys):
        return sum(1 for k in keys if self.kept.pop(k, None) is not None)


@pytest.fixture
def clock():
    return Clock()


@pytest.fixture
def store(monkeypatch, clock):
    fake = FakeRedis(clock)
    pool = SimpleNamespace(client=lambda: fake)
    monkeypatch.setattr(codes, "redis_pool", pool)
    monkeypatch.setattr(passkeys, "redis_pool", pool)
    monkeypatch.setattr("app.auth.session._redis", lambda: fake)
    return fake


@pytest.fixture
def posted(monkeypatch):
    """Every code emailed, as (address, code)."""
    sent = []
    monkeypatch.setattr(
        "app.routers.sign_in.email_backend.send_sign_in_code",
        lambda smtp, address, code, purpose: sent.append((address, code)),
    )
    return sent


@pytest.fixture
async def mail(db):
    await settings_service.set_setting(
        db,
        settings_service.KEY_SMTP,
        {"host": "mail.example.com", "from_address": "wayside@example.com"},
    )


@pytest.fixture(autouse=True)
def by_email(monkeypatch):
    monkeypatch.setattr(settings, "sign_in", "both")
    monkeypatch.setattr(settings, "invite_code", "")


@pytest.fixture
def client(anon_client, store, posted, mail, gm_user):
    """Someone signed out, on a server that has a user and can send email."""
    return anon_client


async def ask(client, email=ADDRESS, **more):
    return await client.post("/auth/code", json={"email": email, **more})


async def enter(client, code):
    return await client.post("/auth/code/check", json={"code": code})


async def has_account(db, address=ADDRESS, **more) -> User:
    user = User(
        display_name="Priya",
        email=address,
        sign_in_email=address,
        sign_in_email_confirmed_at=datetime.now(timezone.utc) - timedelta(days=30),
        **more,
    )
    db.add(user)
    await db.flush()
    return user


def wrong(code: str) -> str:
    return f"{(int(code) + 1) % 10**8:08d}"


# ── The code ──────────────────────────────────────────────────────────────────


async def test_the_code_signs_in(db, client, posted, store):
    user = await has_account(db)
    asked = await ask(client, " Priya@Example.com ", next="/campaigns/7")
    assert asked.status_code == 200, asked.text
    assert asked.json() == {"email": ADDRESS, "in_log": False}
    [(to, code)] = posted
    assert to == ADDRESS and re.fullmatch(r"\d{8}", code)
    # Not in Redis, in any form it could be read from.
    assert code not in str(store.kept) and ADDRESS not in str(list(store.kept))

    done = await enter(client, f"{code[:4]} {code[4:]}")
    assert done.json() == {
        "state": "signed_in",
        "redirect": "/campaigns/7",
        "offer_passkey": True,
    }
    cookie = done.headers.get_list("set-cookie")
    session = next(c for c in cookie if c.startswith("qb_session="))
    assert "HttpOnly" in session and "samesite=lax" in session.lower()
    me = await client.get("/api/me")
    assert me.status_code == 200 and me.json()["id"] == str(user.id)


async def test_a_code_works_once(db, client, posted, store):
    await has_account(db)
    await ask(client)
    browser = client.cookies["qb_code"]
    code = posted[0][1]
    assert (await enter(client, code)).status_code == 200
    client.cookies.set("qb_code", browser, path="/auth")
    again = await enter(client, code)
    assert again.status_code == 410


async def test_five_tries_and_then_the_right_code_is_refused(db, client, posted):
    await has_account(db)
    await ask(client)
    code = posted[0][1]
    said = [(await enter(client, wrong(code))) for _ in range(5)]
    assert [r.status_code for r in said] == [400, 400, 400, 400, 410]
    assert said[0].json()["detail"] == "That code is wrong. You have 4 tries left."
    assert said[3].json()["detail"] == "That code is wrong. You have 1 try left."
    assert said[4].json()["detail"].startswith("You've used all 5 tries.")
    assert (await enter(client, code)).status_code == 410


async def test_a_code_runs_out_after_ten_minutes(db, client, posted, clock):
    await has_account(db)
    await ask(client)
    clock.now += codes.CODE_SECONDS + 1
    late = await enter(client, posted[0][1])
    assert late.status_code == 410
    assert late.json()["detail"] == "That code has expired. Ask for a new one."


async def test_a_code_works_only_in_the_browser_that_asked(db, client, posted):
    await has_account(db)
    await ask(client)
    client.cookies.clear()
    assert (await enter(client, posted[0][1])).status_code == 410
    # Nor with another browser's own cookie.
    await ask(client, "someone@example.com")
    assert (await enter(client, posted[0][1])).status_code == 400


async def test_asking_again_cancels_the_code_before_it(db, client, posted):
    await has_account(db)
    await ask(client)
    await ask(client)
    assert (await enter(client, posted[0][1])).status_code in (400, 410)
    assert (await enter(client, posted[1][1])).status_code == 200


@pytest.mark.parametrize(
    "typed",
    [
        "",
        "priya",
        "priya@",
        "priya@example",
        "a b@example.com",
        "a@b.co\r\nBcc: c@d.co",
        "a@b.co,c@d.co",
        "<a@b.co>",
        "a@b@c.co",
        "x" * 250 + "@example.com",
    ],
)
async def test_what_is_not_an_address_is_refused(client, posted, typed):
    resp = await ask(client, typed)
    assert resp.status_code == 400, typed
    assert posted == []


async def test_the_answer_is_the_same_with_and_without_an_account(db, client, posted):
    await has_account(db)
    known, unknown = await ask(client), await ask(client, "nobody@example.com")
    assert known.status_code == unknown.status_code == 200
    assert known.json().keys() == unknown.json().keys()
    assert [to for to, _ in posted] == [ADDRESS, "nobody@example.com"]


# ── Limits ────────────────────────────────────────────────────────────────────


@pytest.fixture
def no_slowapi(monkeypatch):
    """Without the limit on requests, which is another one."""
    from app.limiter import limiter

    monkeypatch.setattr(limiter, "enabled", False)


async def test_three_codes_to_an_address_in_fifteen_minutes(
    client, posted, clock, no_slowapi
):
    for _ in range(3):
        assert (await ask(client)).status_code == 200
    refused = await ask(client)
    assert refused.status_code == 429
    assert 0 < int(refused.headers["Retry-After"]) <= 15 * 60
    assert "this address. Try again in 15 minutes." in refused.json()["detail"]
    assert (await ask(client, "other@example.com")).status_code == 200
    clock.now += 15 * 60 + 1
    assert (await ask(client)).status_code == 200
    assert len(posted) == 5


async def test_ten_a_day_to_an_address(client, clock, no_slowapi):
    sent = 0
    for _ in range(6):
        for _ in range(3):
            sent += (await ask(client)).status_code == 200
        clock.now += 61 * 60
    assert sent == 10


async def test_twenty_an_hour_from_one_source(client, no_slowapi):
    got = [(await ask(client, f"a{n}@example.com")).status_code for n in range(21)]
    assert got == [200] * 20 + [429]


async def test_the_whole_server_has_a_limit(client, monkeypatch, no_slowapi):
    async def two(_db):
        return 2

    monkeypatch.setattr(settings_service, "get_sign_in_codes_an_hour", two)
    got = [(await ask(client, f"a{n}@example.com")).status_code for n in range(3)]
    assert got == [200, 200, 429]


async def test_nothing_is_sent_when_redis_is_down(client, posted, store):
    store.down = True
    resp = await ask(client)
    assert resp.status_code == 503 and posted == []


# ── A new account ─────────────────────────────────────────────────────────────


async def confirmed(client, posted, **more):
    await ask(client, **more)
    return await enter(client, posted[-1][1])


async def make(client, name="Priya"):
    return await client.post("/auth/code/account", json={"name": name})


async def test_a_new_person_gives_a_name(db, client, posted):
    assert (await confirmed(client, posted)).json()["state"] == "name"
    assert await db.scalar(select(User).where(User.sign_in_email == ADDRESS)) is None
    assert (await make(client, "  ")).status_code == 400
    done = await make(client, " Priya  Shah ")
    assert done.json()["state"] == "signed_in"
    assert done.json()["redirect"].endswith("/dashboard")
    user = await db.scalar(select(User).where(User.sign_in_email == ADDRESS))
    assert (user.display_name, user.email, user.oidc_sub) == (
        "Priya Shah",
        ADDRESS,
        None,
    )
    assert user.sign_in_email_confirmed_at and not user.is_admin
    # And it is made once.
    assert (await make(client)).status_code == 410


async def test_no_account_without_a_right_code(db, client, posted):
    before = await db.scalar(select(func.count()).select_from(User))
    assert (await make(client)).status_code == 410
    await ask(client)
    assert (await make(client)).status_code == 410
    await enter(client, wrong(posted[0][1]))
    assert (await make(client)).status_code == 410
    assert await db.scalar(select(func.count()).select_from(User)) == before


async def test_a_server_that_needs_an_invite(db, client, posted, monkeypatch, campaign):
    monkeypatch.setattr(settings, "invite_code", "sesame")
    assert (await confirmed(client, posted)).json()["state"] == "invite"
    assert (await make(client)).status_code == 410

    invite = CampaignInvite(
        campaign_id=campaign.id, code="abc123", created_by=campaign.owner_id
    )
    db.add(invite)
    await db.flush()
    assert (await confirmed(client, posted, next="/join/abc123")).json()["state"] == (
        "name"
    )
    done = await make(client)
    assert done.json()["redirect"].endswith(f"/campaigns/{campaign.id}"), done.text


async def test_while_new_accounts_are_paused(db, client, posted, campaign):
    await settings_service.pause_sign_ups(db, True)
    assert (await confirmed(client, posted)).json()["state"] == "paused"
    assert (await make(client)).status_code == 410

    invite = CampaignInvite(
        campaign_id=campaign.id, code="abc123", created_by=campaign.owner_id
    )
    db.add(invite)
    await db.flush()
    asked = await confirmed(client, posted, next="/join/abc123")
    assert asked.json()["state"] == "name"


async def test_a_pause_that_begins_after_the_code_still_counts(db, client, posted):
    assert (await confirmed(client, posted)).json()["state"] == "name"
    await settings_service.pause_sign_ups(db, True)
    refused = await make(client)
    assert refused.status_code == 403
    assert "isn't taking new accounts" in refused.json()["detail"]
    assert await db.scalar(select(User).where(User.sign_in_email == ADDRESS)) is None


async def test_the_servers_own_invite_still_works_while_paused(
    db, client, posted, monkeypatch
):
    monkeypatch.setattr(settings, "invite_code", "sesame")
    await settings_service.pause_sign_ups(db, True)
    asked = await confirmed(client, posted, invite_code="sesame")
    assert asked.json()["state"] == "name"
    assert (await confirmed(client, posted)).json()["state"] == "paused"


async def test_a_dead_invite_makes_no_account(db, client, posted, monkeypatch):
    monkeypatch.setattr(settings, "invite_code", "sesame")
    await confirmed(client, posted, next="/join/gone")
    refused = await make(client)
    assert refused.status_code == 403 and "no longer valid" in refused.text
    assert await db.scalar(select(User).where(User.sign_in_email == ADDRESS)) is None


async def test_a_providers_account_is_never_joined(db, client, posted):
    db.add(
        User(
            oidc_sub="s",
            oidc_issuer="i",
            display_name="Priya",
            email="PRIYA@example.com",
        )
    )
    await db.flush()
    assert (await confirmed(client, posted)).json() == {
        "state": "provider",
        "redirect": None,
        "offer_passkey": False,
    }
    assert "qb_session" not in client.cookies
    assert (await make(client)).status_code == 410


async def test_next_stays_on_this_server(db, client, posted):
    await has_account(db)
    done = await confirmed(client, posted, next="https://evil.example/")
    assert done.json()["redirect"].endswith("/dashboard")


# ── A server without email ────────────────────────────────────────────────────


async def test_the_first_account_reads_its_code_in_the_log(
    db, anon_client, store, posted, caplog
):
    resp = await ask(anon_client)
    assert resp.json() == {"email": ADDRESS, "in_log": True} and posted == []
    code = re.search(r"first account: (\d{4} \d{4})", caplog.text)[1]
    assert (await enter(anon_client, code)).json()["state"] == "name"
    await make(anon_client)
    user = await db.scalar(select(User).where(User.sign_in_email == ADDRESS))
    assert user.is_admin and user.is_server_owner


async def test_no_code_in_the_log_once_there_is_an_account(
    anon_client, store, posted, gm_user, caplog
):
    resp = await ask(anon_client)
    assert resp.status_code == 502 and "couldn't send" in resp.json()["detail"]
    assert not re.search(r"\d{4} \d{4}", caplog.text)


async def test_an_email_that_fails_says_so_and_leaves_no_code(
    client, store, monkeypatch
):
    def fail(*_):
        raise OSError("no route")

    monkeypatch.setattr("app.routers.sign_in.email_backend.send_sign_in_code", fail)
    assert (await ask(client)).status_code == 502
    assert "qb_code" not in client.cookies


async def test_the_operators_code_is_used_in_place_of_an_email(db, client, posted):
    await has_account(db)
    code = await codes.leave_waiting(ADDRESS)
    assert (await ask(client, next="/campaigns/7")).status_code == 200
    assert posted == []
    assert (await enter(client, code)).json()["redirect"] == "/campaigns/7"
    # Used, so the next one is emailed.
    await ask(client)
    assert len(posted) == 1


# ── Which ways a server has ───────────────────────────────────────────────────


@pytest.mark.parametrize(
    "way, email, provider",
    [("provider", False, True), ("email", True, False), ("both", True, True)],
)
async def test_the_ways(client, monkeypatch, way, email, provider):
    monkeypatch.setattr(settings, "sign_in", way)
    ways = (await client.get("/auth/ways")).json()
    assert (ways["email"], ways["provider"]) == (email, provider)
    assert ((await ask(client)).status_code == 200) is email
    if not provider:
        login = await client.get("/auth/login")
        assert login.headers["location"].endswith("/login")


async def test_the_sign_in_page_is_told_where_to_go_next(client, monkeypatch):
    monkeypatch.setattr(settings, "sign_in", "email")
    asked = {"next": "/join/ABC123", "invite_code": "let me in"}
    login = await client.get("/auth/login", params=asked)
    assert login.headers["location"] == (
        f"{settings.app_url}/login?next=%2Fjoin%2FABC123&invite_code=let+me+in"
    )
    # Checked here too: the page is handed only what would be followed.
    away = await client.get("/auth/login", params={"next": "https://evil.example"})
    assert away.headers["location"] == f"{settings.app_url}/login"


async def test_linking_discord_offers_every_way_in(client):
    link = await client.get("/auth/link", params={"token": "t"})
    assert link.status_code == 303
    assert link.headers["location"] == (
        f"{settings.app_url}/login?next=%2Fauth%2Flink%3Ftoken%3Dt"
    )


async def test_the_operators_code_works_once(db, client):
    """Every browser that asks while it waits is given it; one can use it."""
    await has_account(db)
    code = await codes.leave_waiting(ADDRESS)
    await ask(client)
    first = client.cookies.get(codes.CODE_COOKIE)
    client.cookies.delete(codes.CODE_COOKIE)
    await ask(client)
    assert (await enter(client, code)).json()["state"] == "signed_in"
    client.cookies.set(codes.CODE_COOKIE, first, path="/auth")
    assert (await enter(client, code)).status_code == 410


async def test_strangers_cannot_use_up_the_codes_to_confirm_with(db, client, posted):
    user = await has_account(db)
    for _ in range(3):
        assert (await ask(client)).status_code == 200
    assert (await ask(client)).status_code == 429
    session, _ = await create_session(str(user.id))
    client.cookies.set("qb_session", session)
    assert (await client.post("/auth/confirm/code")).status_code == 200
    # It has a limit of its own.
    for _ in range(2):
        assert (await client.post("/auth/confirm/code")).status_code == 200
    assert (await client.post("/auth/confirm/code")).status_code == 429
