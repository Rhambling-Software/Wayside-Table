"""Passkeys (#1148, part 3), with an authenticator made of real keys: every
signature here is checked by the same library as in production."""

import hashlib
import json
from datetime import datetime, timedelta, timezone

import cbor2
import pytest
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from sqlalchemy import func, select, update
from webauthn.helpers import base64url_to_bytes, bytes_to_base64url

from app.auth import passkeys
from app.config import settings
from app.models.user import User
from app.models.user_passkey import UserPasskey
from app.routers import passkeys as routes
from tests.test_sign_in_address import (  # noqa: F401 - fixtures
    change_to,
    dana,
    link_in,
    priya,
    set_for,
    sign_in,
    signed_in,
    told,
    use_session,
)
from tests.test_sign_in_codes import (  # noqa: F401 - fixtures
    ADDRESS,
    by_email,
    client,
    clock,
    has_account,
    mail,
    posted,
    store,
)

HOST = "table.example.com"
# Not https, or the test client would keep back the Secure cookies.
ORIGIN = f"http://{HOST}"


@pytest.fixture(autouse=True)
def named(monkeypatch, by_email):  # noqa: F811
    monkeypatch.setattr(settings, "app_url", ORIGIN)


class Device:
    """A phone or a security key that holds one passkey."""

    def __init__(self, origin=ORIGIN, host=HOST, verifies=True, counts=True):
        self.origin, self.host = origin, host
        self.verifies, self.counts = verifies, counts
        self.key = ec.generate_private_key(ec.SECP256R1())
        self.id = hashlib.sha256(str(id(self)).encode()).digest()
        self.count = 0

    def _data(self, made=b""):
        flags = 0x01 | (0x04 if self.verifies else 0) | (0x40 if made else 0)
        if self.counts:
            self.count += 1
        host = hashlib.sha256(self.host.encode()).digest()
        return host + bytes([flags]) + self.count.to_bytes(4, "big") + made

    def _client(self, kind, options):
        said = {
            "type": kind,
            "challenge": options["challenge"],
            "origin": self.origin,
            "crossOrigin": False,
        }
        return json.dumps(said).encode()

    def _credential(self, **response):
        name = bytes_to_base64url(self.id)
        response = {k: bytes_to_base64url(v) for k, v in response.items()}
        return {"id": name, "rawId": name, "type": "public-key", "response": response}

    def make(self, options):
        point = self.key.public_key().public_numbers()
        x, y = (n.to_bytes(32, "big") for n in (point.x, point.y))
        public = cbor2.dumps({1: 2, 3: -7, -1: 1, -2: x, -3: y})
        made = bytes(16) + len(self.id).to_bytes(2, "big") + self.id + public
        attestation = {"fmt": "none", "attStmt": {}, "authData": self._data(made)}
        return self._credential(
            clientDataJSON=self._client("webauthn.create", options),
            attestationObject=cbor2.dumps(attestation),
        )

    def use(self, options):
        client_data = self._client("webauthn.get", options)
        data = self._data()
        signed = data + hashlib.sha256(client_data).digest()
        return self._credential(
            clientDataJSON=client_data,
            authenticatorData=data,
            signature=self.key.sign(signed, ec.ECDSA(hashes.SHA256())),
        )


async def add(client, device, name="Priya’s phone"):  # noqa: F811
    options = await client.post("/auth/passkeys/options")
    assert options.status_code == 200, options.text
    return await client.post(
        "/auth/passkeys",
        json={"credential": device.make(options.json()), "name": name},
    )


async def options_for(client, path="/auth/passkey/options"):  # noqa: F811
    answer = await client.post(path)
    assert answer.status_code == 200, answer.text
    return answer.json()


async def enter_with(client, device, **more):  # noqa: F811
    used = device.use(await options_for(client))
    return await client.post("/auth/passkey/check", json={"credential": used, **more})


async def confirm_with(client, device):  # noqa: F811
    used = device.use(await options_for(client, "/auth/confirm/passkey/options"))
    return await client.post("/auth/confirm/passkey", json={"credential": used})


@pytest.fixture
async def phone(client, priya):  # noqa: F811
    device = Device()
    added = await add(client, device)
    assert added.status_code == 201, added.text
    return device


# ── Adding, and signing in ────────────────────────────────────────────────────


async def test_what_the_browser_is_asked_for(client, priya):  # noqa: F811
    options = await options_for(client, "/auth/passkeys/options")
    assert options["rp"] == {"id": HOST, "name": "Wayside Table"}
    assert options["user"]["name"] == ADDRESS
    assert base64url_to_bytes(options["user"]["id"]) == priya.id.bytes
    selection = options["authenticatorSelection"]
    assert selection["residentKey"] == selection["userVerification"] == "required"
    using = await options_for(client)
    assert (using["rpId"], using["userVerification"]) == (HOST, "required")
    assert not using.get("allowCredentials"), "it names nobody's passkeys"


async def test_adding_one_and_signing_in_with_it(
    db,
    client,  # noqa: F811
    priya,  # noqa: F811
    phone,
    told,  # noqa: F811
):
    [(to, subject, html)] = told
    assert (to, subject) == (ADDRESS, "Your Wayside Table account has a new passkey")
    assert "Priya’s phone" in html
    client.cookies.delete("qb_session")
    done = await enter_with(client, phone, next="/join/abc")
    assert done.status_code == 200, done.text
    assert done.json() == {
        "state": "signed_in",
        "redirect": "/join/abc",
        "offer_passkey": False,
    }
    assert await signed_in(client)
    [mine] = (await client.get("/auth/passkeys")).json()
    assert mine["name"] == "Priya’s phone"
    assert mine["last_used_at"]
    # It proves who it is, as a code does.
    assert (await client.post("/auth/passkeys/options")).status_code == 200


async def test_next_goes_nowhere_else(client, phone):  # noqa: F811
    done = await enter_with(client, phone, next="https://evil.example/")
    assert done.json()["redirect"] == f"{ORIGIN}/dashboard"


async def test_a_device_that_does_not_count(client, priya):  # noqa: F811
    device = Device(counts=False)
    assert (await add(client, device)).status_code == 201
    for _ in range(2):
        assert (await enter_with(client, device)).status_code == 200


# ── What is refused ───────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "wrong",
    [
        {"origin": "http://table.example.com.evil.example"},
        {"origin": f"https://{HOST}"},
        {"host": "evil.example"},
        {"verifies": False},
    ],
)
async def test_a_passkey_made_or_used_wrongly(client, phone, wrong):  # noqa: F811
    assert (await add(client, Device(**wrong))).status_code == 400
    for name, value in wrong.items():
        setattr(phone, name, value)
    refused = await enter_with(client, phone)
    assert refused.status_code == 400
    assert refused.json() == {
        "detail": "The passkey didn't sign you in. Try again, or use a code."
    }
    assert (await confirm_with(client, phone)).status_code == 400


async def test_another_key_under_the_same_name(client, phone):  # noqa: F811
    phone.key = ec.generate_private_key(ec.SECP256R1())
    assert (await enter_with(client, phone)).status_code == 400


async def test_a_copied_key_is_refused(client, phone):  # noqa: F811
    assert (await enter_with(client, phone)).status_code == 200
    phone.count = 0
    assert (await enter_with(client, phone)).status_code == 400


async def test_an_answer_works_once_and_in_one_browser(client, phone):  # noqa: F811
    used = phone.use(await options_for(client))
    browser = client.cookies.get(passkeys.PASSKEY_COOKIE)

    async def send():
        return await client.post("/auth/passkey/check", json={"credential": used})

    client.cookies.delete(passkeys.PASSKEY_COOKIE)
    assert (await send()).status_code == 400, "no cookie"
    client.cookies.set(passkeys.PASSKEY_COOKIE, "another", path="/auth")
    assert (await send()).status_code == 400
    client.cookies.delete(passkeys.PASSKEY_COOKIE)
    client.cookies.set(passkeys.PASSKEY_COOKIE, browser, path="/auth")
    assert (await send()).status_code == 200
    phone.count = 0
    assert (await send()).status_code == 400, "a second time"


async def test_two_tabs_can_each_wait(client, phone):  # noqa: F811
    first, second = await options_for(client), await options_for(client)
    for options in (first, second):
        used = phone.use(options)
        done = await client.post("/auth/passkey/check", json={"credential": used})
        assert done.status_code == 200


async def test_an_answer_is_for_one_thing(db, client, priya, phone):  # noqa: F811
    used = phone.use(await options_for(client))
    refused = await client.post("/auth/confirm/passkey", json={"credential": used})
    assert refused.status_code == 400
    confirming = await options_for(client, "/auth/confirm/passkey/options")
    refused = await client.post(
        "/auth/passkey/check", json={"credential": phone.use(confirming)}
    )
    assert refused.status_code == 400


async def test_someone_elses_passkey_confirms_nothing(
    db,
    client,  # noqa: F811
    phone,
):
    other = await has_account(db, "sam@example.com")
    await sign_in(client, other)
    assert (await confirm_with(client, phone)).status_code == 400
    # And nobody can add one that is in use.
    await sign_in(client, other, proved=True)
    assert (await add(client, phone)).status_code == 409


@pytest.mark.parametrize("junk", ["", "e30", "%%%", "bm9wZQ"])
async def test_nonsense_is_refused(client, phone, junk):  # noqa: F811
    used = phone.use(await options_for(client))
    for part in ("clientDataJSON", "authenticatorData", "signature"):
        bad = {**used, "response": {**used["response"], part: junk}}
        sent = await client.post("/auth/passkey/check", json={"credential": bad})
        assert sent.status_code == 400, part
    made = Device().make((await client.post("/auth/passkeys/options")).json())
    made["response"]["attestationObject"] = junk
    sent = await client.post("/auth/passkeys", json={"credential": made, "name": "x"})
    assert sent.status_code == 400


# ── Asking again ──────────────────────────────────────────────────────────────


async def test_a_passkey_confirms_that_it_is_you(client, priya, phone):  # noqa: F811
    await sign_in(client, priya)
    refused = await client.post("/auth/passkeys/options")
    assert refused.json()["ways"] == ["passkey", "code"]
    assert (await confirm_with(client, phone)).status_code == 204
    assert (await client.post("/auth/passkeys/options")).status_code == 200


async def test_an_account_with_only_a_passkey_is_asked(
    db,
    client,  # noqa: F811
    player_user,
    monkeypatch,
):
    monkeypatch.setattr(settings, "sign_in", "both")
    await sign_in(client, player_user)
    # With only the provider, they sign in there again for the first (D422).
    refused = await client.post("/auth/passkeys/options")
    assert refused.json()["ways"] == ["provider"]
    await sign_in(client, player_user, proved=True, by_provider=True)
    device = Device()
    assert (await add(client, device)).status_code == 201
    await sign_in(client, player_user)
    refused = await client.post("/auth/passkeys/options")
    assert refused.json()["ways"] == ["passkey", "provider"]
    assert (await confirm_with(client, device)).status_code == 204
    assert (await client.post("/auth/passkeys/options")).status_code == 200


# ── The list ──────────────────────────────────────────────────────────────────


async def test_renaming_and_removing(db, client, priya, phone):  # noqa: F811
    [mine] = (await client.get("/auth/passkeys")).json()
    path = f"/auth/passkeys/{mine['id']}"
    renamed = await client.patch(path, json={"name": "  Old   phone "})
    assert renamed.json()["name"] == "Old phone"
    for bad in (" ", "x" * 61):
        assert (await client.patch(path, json={"name": bad})).status_code == 400

    other = await has_account(db, "sam@example.com")
    await sign_in(client, other, proved=True)
    assert (await client.patch(path, json={"name": "Mine"})).status_code == 404
    assert (await client.delete(path)).status_code == 404

    await sign_in(client, priya)
    assert (await client.delete(path)).json()["confirm"] is True
    await sign_in(client, priya, proved=True)
    assert (await client.delete(path)).status_code == 204
    assert (await enter_with(client, phone)).status_code == 400


async def test_there_is_a_limit(client, phone, monkeypatch):  # noqa: F811
    monkeypatch.setattr(passkeys, "MAX_PASSKEYS", 1)
    refused = await client.post("/auth/passkeys/options")
    assert refused.status_code == 409
    monkeypatch.setattr(passkeys, "MAX_PASSKEYS", 2)
    options = (await client.post("/auth/passkeys/options")).json()
    assert [row["id"] for row in options["excludeCredentials"]] == [
        bytes_to_base64url(phone.id)
    ]
    monkeypatch.setattr(passkeys, "MAX_PASSKEYS", 1)
    late = {"credential": Device().make(options), "name": "Late"}
    assert (await client.post("/auth/passkeys", json=late)).status_code == 409


# ── Taking an account back ────────────────────────────────────────────────────


async def how_many(db, user):
    mine = select(func.count()).select_from(UserPasskey)
    return await db.scalar(mine.where(UserPasskey.user_id == user.id))


async def test_restoring_the_address_removes_every_passkey(
    db,
    client,  # noqa: F811
    priya,  # noqa: F811
    phone,
    posted,  # noqa: F811
    told,  # noqa: F811
):
    """The one added before the address was changed too."""
    await change_to(client, posted)
    assert await how_many(db, priya) == 1
    back = await client.post(
        "/auth/address/restore", json={"token": link_in(told[-1][2])}
    )
    assert back.status_code == 200, back.text
    assert await how_many(db, priya) == 0
    assert (await enter_with(client, phone)).status_code == 400


async def test_an_administrators_address_removes_every_passkey(
    db,
    client,  # noqa: F811
    priya,  # noqa: F811
    phone,
    dana,  # noqa: F811
):
    assert (await set_for(client, priya)).status_code == 200
    assert await how_many(db, priya) == 0


# ── When there are any, and the offer ─────────────────────────────────────────


@pytest.mark.parametrize(
    "way, url, on",
    [
        ("both", ORIGIN, True),
        ("email", "http://localhost:5173", True),
        ("provider", ORIGIN, False),
        ("email", "http://10.1.1.14:8080", False),
        ("email", "http://[::1]:8080", False),
    ],
)
async def test_which_servers_have_them(
    client,  # noqa: F811
    priya,  # noqa: F811
    monkeypatch,
    way,
    url,
    on,
):
    monkeypatch.setattr(settings, "sign_in", way)
    monkeypatch.setattr(settings, "app_url", url)
    assert (await client.get("/auth/ways")).json()["passkeys"] is on
    assert (await client.get("/auth/passkeys")).status_code == (200 if on else 404)


async def test_one_is_offered_once(db, client, posted):  # noqa: F811
    user = await has_account(db)

    async def by_code():
        await client.post("/auth/code", json={"email": ADDRESS})
        done = await client.post("/auth/code/check", json={"code": posted[-1][1]})
        return done.json()["offer_passkey"]

    assert await by_code() is True
    assert (await client.post("/auth/passkeys/offered")).status_code == 204
    await db.refresh(user)
    assert user.passkey_offered_at > datetime.now(timezone.utc) - timedelta(minutes=1)
    assert await by_code() is False


def test_every_field_the_browser_sends_is_known():
    """A name the model drops would make every passkey fail."""
    sent = set(Device().make({"challenge": "e30"})["response"])
    sent |= set(Device().use({"challenge": "e30"})["response"])
    assert sent <= set(routes._Answer.model_fields)


async def test_a_session_ended_meanwhile_adds_nothing(
    db,
    client,  # noqa: F811
    priya,  # noqa: F811
    monkeypatch,
):
    """Signed out everywhere between the start of the request and its change."""
    check = passkeys.check_new

    async def slow(*args):
        await db.execute(
            update(User)
            .where(User.id == priya.id)
            .values(session_number=User.session_number + 1)
            .execution_options(synchronize_session=False)
        )
        return await check(*args)

    monkeypatch.setattr(passkeys, "check_new", slow)
    assert (await add(client, Device())).status_code == 401
    assert await how_many(db, priya) == 0


async def test_both_addresses_are_told(db, client, player_user, told):  # noqa: F811
    player_user.email = "sam@provider.example"
    player_user.sign_in_email = "taker@example.com"
    await db.flush()
    await sign_in(client, player_user, proved=True)
    assert (await add(client, Device())).status_code == 201
    assert [to for to, *_ in told] == ["sam@provider.example", "taker@example.com"]


async def test_the_providers_owner_takes_it_all_back(
    db,
    client,  # noqa: F811
    player_user,
    posted,  # noqa: F811
    monkeypatch,
):
    """Someone else added an address and a passkey. The owner confirms with the
    provider and replaces the address: nothing of theirs is left."""
    monkeypatch.setattr(settings, "sign_in", "both")
    player_user.sign_in_email = "taker@example.com"
    await db.flush()
    await sign_in(client, player_user, proved=True)
    takers, device = client.cookies.get("qb_session"), Device()
    assert (await add(client, device)).status_code == 201

    await sign_in(client, player_user, proved=True, by_provider=True)
    assert (await client.get("/auth/address")).json()["by_provider"] is True
    assert (await change_to(client, posted)).status_code == 200
    assert await signed_in(client), "the owner's own device"
    assert await how_many(db, player_user) == 0
    assert (await enter_with(client, device)).status_code == 400
    use_session(client, takers)
    assert not await signed_in(client)
