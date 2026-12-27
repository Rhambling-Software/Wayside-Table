"""Profile → Signing in (#1148, part 2): the address, asking again, signing out
everywhere, and an administrator's change."""

import re
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select

from app.auth import codes, dependencies
from app.auth.session import create_session
from app.config import settings
from app.models.audit_log import AuditLog
from app.models.user import User
from app.notifications.email import email_backend
from app.services import email_tokens
from tests.test_sign_in_codes import (  # noqa: F401 - fixtures
    ADDRESS,
    by_email,
    client,
    clock,
    enter,
    has_account,
    mail,
    posted,
    store,
    wrong,
)

NEW = "priya.k@example.com"


@pytest.fixture(autouse=True)
def told(monkeypatch):
    """Every notice emailed, as (address, subject, html)."""
    sent = []
    monkeypatch.setattr(
        email_backend,
        "send_account_notice",
        lambda smtp, to, email: sent.append((to, email[0], email[1])),
    )
    return sent


@pytest.fixture
async def priya(db, client):  # noqa: F811
    """Signed in with a code a moment ago."""
    user = await has_account(db)
    await sign_in(client, user, proved=True)
    return user


async def sign_in(client, user, **proof):  # noqa: F811
    use_session(
        client, *await create_session(str(user.id), user.session_number, **proof)
    )


def use_session(client, session, proof=""):  # noqa: F811
    # The answer to each request sets the cookie again, for the server's name.
    for name, value in (("qb_session", session), ("qb_proof", proof)):
        client.cookies.delete(name)
        client.cookies.set(name, value)


async def change_to(client, posted, address=NEW):  # noqa: F811
    asked = await client.post("/auth/address/code", json={"email": address})
    assert asked.status_code == 200, asked.text
    return await client.post("/auth/address", json={"code": posted[-1][1]})


async def signed_in(client) -> bool:  # noqa: F811
    return (await client.get("/auth/address")).status_code == 200


def link_in(html: str) -> str:
    return re.search(r"/restore-address#([\w.\-]+)", html)[1]


# ── The address ───────────────────────────────────────────────────────────────


async def test_changing_the_address(db, client, priya, posted, told):  # noqa: F811
    changed = await change_to(client, posted, " Priya.K@Example.com ")
    assert changed.status_code == 200, changed.text
    assert changed.json()["email"] == NEW
    assert posted[-1][0] == NEW
    await db.refresh(priya)
    assert (priya.sign_in_email, priya.email) == (NEW, NEW)
    [(to, subject, html)] = told
    assert to == ADDRESS
    assert subject == "Your Wayside Table account has a new address"
    assert NEW in html and "Restore this address" in html
    assert await signed_in(client), "this device stays signed in"


async def test_the_old_address_takes_it_back(
    db,
    client,  # noqa: F811
    priya,
    posted,  # noqa: F811
    told,
):
    await change_to(client, posted)
    token = link_in(told[0][2])
    looked = await client.post("/auth/address/restore?look=true", json={"token": token})
    assert looked.json() == {"email": ADDRESS}
    await db.refresh(priya)
    assert priya.sign_in_email == NEW, "looking changes nothing"

    client.cookies.delete("qb_session")
    back = await client.post("/auth/address/restore", json={"token": token})
    assert back.status_code == 200, back.text
    await db.refresh(priya)
    assert priya.sign_in_email == ADDRESS
    assert priya.session_number == 1
    # The one it replaced is told, and can't take it back in turn.
    assert told[-1][0] == NEW
    assert "/restore-address" not in told[-1][2]


async def test_the_earliest_restore_link_wins(
    db,
    client,  # noqa: F811
    priya,
    posted,  # noqa: F811
    told,
):
    """Someone took the account and moved it twice. Their link to the address in
    between must not undo the owner's restore, nor end the owner's link."""
    await change_to(client, posted, "taker@example.com")
    owners = link_in(told[-1][2])
    priya.sign_in_email_confirmed_at -= timedelta(days=2)
    await db.flush()
    await change_to(client, posted, "taker.two@example.com")
    takers = link_in(told[-1][2])
    assert told[-1][0] == "taker@example.com"

    async def restore(token):
        return await client.post("/auth/address/restore", json={"token": token})

    assert (await restore(takers)).status_code == 200
    assert (await restore(owners)).status_code == 200
    await db.refresh(priya)
    assert priya.sign_in_email == ADDRESS
    assert (await restore(takers)).status_code == 410
    await db.refresh(priya)
    assert priya.sign_in_email == ADDRESS

    # A change after that has a link of its own, which works.
    await sign_in(client, priya, proved=True)
    priya.sign_in_email_confirmed_at -= timedelta(days=2)
    await db.flush()
    await change_to(client, posted, "taker@example.com")
    assert (await restore(link_in(told[-1][2]))).status_code == 200


async def test_no_link_for_an_address_that_was_only_passing(
    db,
    client,  # noqa: F811
    priya,
    posted,  # noqa: F811
    told,
):
    """Someone with the account for a moment goes to an address of their own and
    back. They are told, as anyone is, and get no link to come back with."""
    await change_to(client, posted, "taker@example.com")
    assert "/restore-address" in told[-1][2]
    await change_to(client, posted, ADDRESS)
    assert told[-1][0] == "taker@example.com"
    assert "/restore-address" not in told[-1][2]


async def test_a_restore_link_ends(db, client, priya):  # noqa: F811
    now = datetime.now(timezone.utc)
    make = email_tokens.make_restore_token
    spent = make(priya.id, ADDRESS, now - timedelta(days=8), now - timedelta(days=1))
    stop = email_tokens.make_stop_token(priya.id, "digest")
    good = make(priya.id, ADDRESS, now, now + timedelta(days=7))
    for token in (spent, stop, good[:-2] + "xx", "", "nonsense"):
        answer = await client.post("/auth/address/restore", json={"token": token})
        assert answer.status_code == 410, token


async def test_an_address_someone_else_has(db, client, priya, posted):  # noqa: F811
    await has_account(db, NEW)
    taken = await change_to(client, posted)
    assert taken.status_code == 409
    assert "Another account" in taken.json()["detail"]
    await db.refresh(priya)
    assert priya.sign_in_email == ADDRESS


async def test_an_account_from_the_provider_adds_an_address(
    db,
    client,  # noqa: F811
    player_user,
    posted,  # noqa: F811
    told,
):
    """It has no address to send a code to, so it signs in with the provider
    again first (D422)."""
    player_user.email = "sam@provider.example"
    await db.flush()
    await sign_in(client, player_user)
    before = (await client.get("/auth/address")).json()
    assert (before["email"], before["provider"]) == (None, True)
    asked = await client.post("/auth/address/code", json={"email": NEW})
    assert asked.json()["ways"] == ["provider"]
    await sign_in(client, player_user, proved=True, by_provider=True)
    assert (await change_to(client, posted)).status_code == 200
    await db.refresh(player_user)
    assert player_user.sign_in_email == NEW
    assert player_user.email == "sam@provider.example", "the provider's stays"
    assert [to for to, *_ in told] == ["sam@provider.example"]


# ── A code does one thing ─────────────────────────────────────────────────────


async def test_a_code_works_only_for_what_it_was_asked_for(
    db,
    client,  # noqa: F811
    priya,
    posted,  # noqa: F811
):
    await client.post("/auth/address/code", json={"email": NEW})
    code = posted[-1][1]
    assert (await enter(client, code)).status_code == 410
    assert (await client.post("/auth/confirm", json={"code": code})).status_code == 410
    # Nor for someone else in the same browser.
    other = await has_account(db, "dana@example.com")
    await sign_in(client, other)
    assert (await client.post("/auth/address", json={"code": code})).status_code == 410
    await sign_in(client, priya)
    assert (await client.post("/auth/address", json={"code": code})).status_code == 200


# ── Asking again ──────────────────────────────────────────────────────────────


async def test_an_old_proof_is_asked_for_again(
    db,
    client,  # noqa: F811
    priya,
    posted,  # noqa: F811
    monkeypatch,
):
    await sign_in(client, priya)
    refused = await client.post("/auth/address/code", json={"email": NEW})
    assert refused.status_code == 403
    assert refused.json() == {
        "detail": "Confirm it's you first.",
        "confirm": True,
        "ways": ["code"],
        "provider_name": settings.oidc_name.strip(),
    }

    asked = await client.post("/auth/confirm/code")
    assert asked.json()["email"] == ADDRESS
    code = posted[-1][1]
    bad = await client.post("/auth/confirm", json={"code": wrong(code)})
    assert bad.status_code == 400
    assert (await client.post("/auth/confirm", json={"code": code})).status_code == 204
    asked = await client.post("/auth/address/code", json={"email": NEW})
    assert asked.status_code == 200

    monkeypatch.setattr(dependencies, "PROOF_SECONDS", -1)
    later = await client.post("/auth/address/code", json={"email": NEW})
    assert later.status_code == 403


async def test_the_provider_counts_as_proof(
    db,
    client,  # noqa: F811
    player_user,
    posted,  # noqa: F811
    told,
    monkeypatch,
):
    """An address someone else added must not lock the owner out of the change."""
    monkeypatch.setattr(settings, "sign_in", "both")
    player_user.sign_in_email = "taker@example.com"
    await db.flush()
    await sign_in(client, player_user)
    refused = await client.post("/auth/address/code", json={"email": NEW})
    assert refused.json()["ways"] == ["code", "provider"]

    # They take it back, and the address someone else added gets no link.
    earlier = email_tokens.make_restore_token(
        player_user.id,
        "taker.one@example.com",
        datetime.now(timezone.utc) - timedelta(minutes=1),
        datetime.now(timezone.utc) + timedelta(days=7),
    )
    await sign_in(client, player_user, proved=True, by_provider=True)
    assert (await change_to(client, posted)).status_code == 200
    [(to, _, html)] = told
    assert to == "taker@example.com"
    assert "/restore-address" not in html
    back = await client.post("/auth/address/restore", json={"token": earlier})
    assert back.status_code == 410


async def test_a_copy_of_the_session_is_not_confirmed_with_it(
    client,  # noqa: F811
    priya,
    posted,  # noqa: F811
):
    """Someone who copied the session cookie waits for its owner to confirm."""
    await sign_in(client, priya)
    copied = client.cookies.get("qb_session")
    await client.post("/auth/confirm/code")
    confirmed = await client.post("/auth/confirm", json={"code": posted[-1][1]})
    assert confirmed.status_code == 204
    new = {"email": NEW}
    assert (await client.post("/auth/address/code", json=new)).status_code == 200
    for proof in ("", "nonsense"):
        use_session(client, copied, proof)
        asked = await client.post("/auth/address/code", json=new)
        assert asked.json().get("confirm") is True, proof
    # Nor does it work with what an earlier session was given.
    _, earlier = await create_session(str(priya.id), proved=True)
    use_session(client, copied, earlier)
    assert (await client.post("/auth/address/code", json=new)).status_code == 403


async def test_what_asks_again(client, priya, gm_user, campaign):  # noqa: F811
    await sign_in(client, priya)
    assert (await client.delete("/api/me")).json().get("confirm") is True
    priya.is_admin = True
    offer = await client.post(
        "/api/admin/server-owner/offers", json={"to_user_id": str(gm_user.id)}
    )
    assert offer.json().get("confirm") is True
    address = await client.put(
        f"/api/admin/users/{gm_user.id}/sign-in-address", json={"email": NEW}
    )
    assert address.json().get("confirm") is True
    someone = f"/api/admin/users/{gm_user.id}"
    for method, path, body in (
        ("PATCH", f"{someone}/admin?is_admin=true", None),
        ("PATCH", f"{someone}/admin?is_admin=false", None),
        ("DELETE", someone, None),
        (
            "PUT",
            f"/api/admin/campaigns/{campaign.id}/owner",
            {"user_id": str(gm_user.id)},
        ),
    ):
        refused = await client.request(method, path, json=body)
        assert refused.json().get("confirm") is True, (method, path)
    campaign.owner_id = priya.id
    handed = await client.post(
        f"/api/campaigns/{campaign.id}/ownership/offer",
        json={"user_id": str(gm_user.id)},
    )
    assert handed.json().get("confirm") is True


async def test_nobody_is_asked_where_codes_are_off(
    client,  # noqa: F811
    priya,
    monkeypatch,
):
    await sign_in(client, priya)
    monkeypatch.setattr(settings, "sign_in", "provider")
    assert (await client.delete("/api/me")).status_code == 204


# ── Every device ──────────────────────────────────────────────────────────────


async def test_signing_out_everywhere(db, client, priya):  # noqa: F811
    here, _ = await create_session(str(priya.id))
    gone = await client.post("/auth/sign-out-everywhere")
    assert gone.json()["redirect"].endswith("/login")
    use_session(client, here)
    assert not await signed_in(client), "the other device too"
    await db.refresh(priya)
    await sign_in(client, priya)
    assert await signed_in(client)


async def test_a_session_from_before_this_version_still_works(
    client,  # noqa: F811
    store,  # noqa: F811
    priya,
):
    await store.setex("session:old", 60, f'{{"user_id": "{priya.id}"}}')
    use_session(client, "old")
    assert await signed_in(client)


# ── The administrator ─────────────────────────────────────────────────────────


@pytest.fixture
async def dana(db, client):  # noqa: F811
    admin = await has_account(db, "dana@example.com", is_admin=True)
    await sign_in(client, admin, proved=True)
    return admin


async def set_for(client, user, address=NEW):  # noqa: F811
    return await client.put(
        f"/api/admin/users/{user.id}/sign-in-address", json={"email": address}
    )


async def test_an_administrator_sets_a_lost_address(
    db,
    client,  # noqa: F811
    dana,
    told,
):
    user = await has_account(db)
    now = datetime.now(timezone.utc)
    earlier = email_tokens.make_restore_token(
        user.id, ADDRESS, now - timedelta(minutes=1), now + timedelta(days=7)
    )
    done = await set_for(client, user)
    assert done.status_code == 200, done.text
    assert done.json()["sign_in_email"] == NEW
    await db.refresh(user)
    assert user.session_number == 1
    [(to, _, html)] = told
    assert to == ADDRESS
    assert "/restore-address" not in html, "whoever has the lost mailbox gets no way in"
    # Nor with a link from before.
    back = await client.post("/auth/address/restore", json={"token": earlier})
    assert back.status_code == 410
    event = await db.scalar(
        select(AuditLog).where(AuditLog.event == "admin.user.sign_in_address_set")
    )
    assert event.actor_id == dana.id
    assert NEW not in event.description and ADDRESS not in event.description


async def test_whose_address_an_administrator_cannot_set(
    db,
    client,  # noqa: F811
    dana,
    monkeypatch,
):
    owner = await has_account(db, "owner@example.com", is_admin=True)
    owner.is_server_owner = True
    user = await has_account(db)
    await db.flush()
    assert (await set_for(client, owner)).status_code == 403
    assert (await set_for(client, dana)).status_code == 400
    assert (await set_for(client, user, "owner@example.com")).status_code == 409
    assert (await set_for(client, user, "nope")).status_code == 400
    await sign_in(client, user, proved=True)
    assert (await set_for(client, dana)).status_code == 403
    monkeypatch.setattr(settings, "sign_in", "provider")
    await sign_in(client, dana)
    assert (await set_for(client, user)).status_code == 404


async def test_who_only_the_owner_can_set_an_address_for(
    db,
    client,  # noqa: F811
    dana,
    monkeypatch,
):
    """An administrator can't become another one, or someone who isn't locked out."""
    admin = await has_account(db, "omar@example.com", is_admin=True)
    linked = await has_account(db, oidc_sub="s", oidc_issuer="https://id.example.com")
    assert (await set_for(client, admin)).status_code == 403
    assert (await set_for(client, linked)).status_code == 403
    # Without the provider there is no other way in for them.
    monkeypatch.setattr(settings, "sign_in", "email")
    assert (await set_for(client, linked)).status_code == 200
    dana.is_server_owner = True
    await db.flush()
    await sign_in(client, dana, proved=True)
    assert (await set_for(client, admin, "o@example.com")).status_code == 200


SMTP = {"host": "mail.example.com", "from_address": "wayside@example.com"}


async def save_mail(client, **smtp):  # noqa: F811
    return await client.put(
        "/api/admin/settings/notifications", json={"smtp": {**SMTP, **smtp}}
    )


async def test_only_the_owner_changes_the_mail_server(
    db,
    client,  # noqa: F811
    dana,
    monkeypatch,
):
    """Every sign-in code goes through it, the owner's included."""
    settings_path = "/api/admin/settings/notifications"
    # Nobody owns this server yet, so any administrator can, once they confirm.
    assert (await client.get(settings_path)).json()["can_change_smtp"] is True
    assert (await save_mail(client, port=2525)).status_code == 200
    await sign_in(client, dana)
    assert (await save_mail(client, port=25)).json()["confirm"] is True

    owner = await has_account(db, "owner@example.com", is_admin=True)
    owner.is_server_owner = True
    await db.flush()
    await sign_in(client, dana, proved=True)
    assert (await client.get(settings_path)).json()["can_change_smtp"] is False
    refused = await save_mail(client, host="mail.taker.example")
    assert refused.status_code == 403
    assert "owner" in refused.json()["detail"]
    # What isn't the mail server is still theirs to set.
    saved = await client.put(settings_path, json={"sign_in_codes_an_hour": 50})
    assert saved.status_code == 200

    await sign_in(client, owner, proved=True)
    assert (await save_mail(client, host="mail2.example.com")).status_code == 200
    # Where no codes are sent, nothing of this applies.
    monkeypatch.setattr(settings, "sign_in", "provider")
    await sign_in(client, dana)
    assert (await save_mail(client)).status_code == 200


def test_each_purpose_has_its_own_words():
    from app.notifications.email import _CODE_FOR

    assert set(_CODE_FOR) == {codes.SIGN_IN, codes.CONFIRM, codes.ADDRESS}
    assert User.__table__.c.session_number.server_default is not None
