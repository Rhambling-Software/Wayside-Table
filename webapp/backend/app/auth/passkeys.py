"""Passkeys (#1148, docs/design/passwordless-sign-in.md, 3).

The checking is the ``webauthn`` library's. This keeps each challenge for the
one browser it was given to, once, and for one purpose. A browser can have
several, since two tabs may each be waiting for a passkey. It also says which web
address a passkey belongs to: the host of ``APP_URL``.

The device must have checked that it's the person (fingerprint, face or PIN)
every time, so a passkey is as good as a fresh code.
"""

from __future__ import annotations

import hashlib
import ipaddress
import json
import logging
import secrets
from dataclasses import asdict, dataclass
from urllib.parse import urlsplit

from webauthn import (
    generate_authentication_options,
    generate_registration_options,
    options_to_json,
    verify_authentication_response,
    verify_registration_response,
)
from webauthn.helpers import base64url_to_bytes, parse_client_data_json
from webauthn.helpers.exceptions import WebAuthnException
from webauthn.helpers.structs import (
    AuthenticatorSelectionCriteria,
    PublicKeyCredentialDescriptor,
    ResidentKeyRequirement,
    UserVerificationRequirement,
)

from app import redis_pool
from app.config import settings
from app.models.user import User
from app.models.user_passkey import UserPasskey

logger = logging.getLogger(__name__)

PASSKEY_COOKIE = "qb_passkey"
#: The sign-in page waits this long for a passkey picked from the address box.
CHALLENGE_SECONDS = 600
#: Enough for every device anyone has.
MAX_PASSKEYS = 20

ADD = "add"
SIGN_IN = "sign_in"
CONFIRM = "confirm"

_PREFIX = "qb:passkey:"


class PasskeyRefused(Exception):
    """It can't be used. Why is in the log: the page can only say to try again."""


@dataclass
class _Asked:
    purpose: str
    user_id: str


def _host() -> str:
    return urlsplit(settings.app_url).hostname or ""


def _origin() -> str:
    parts = urlsplit(settings.app_url)
    return f"{parts.scheme}://{parts.netloc}".lower()


def enabled() -> bool:
    """Passkeys go with codes, which are the way back in when one is lost. A
    passkey needs a name to belong to, so a server reached by a bare IP address
    has none. (The browser also wants HTTPS, and offers nothing without it.)"""
    if not settings.signs_in_with_email or not _host():
        return False
    try:
        ipaddress.ip_address(_host())
    except ValueError:
        return True
    return False


def _key(browser: str, challenge: bytes) -> str:
    kept = hashlib.sha256(browser.encode() + b"\0" + challenge).hexdigest()
    return f"{_PREFIX}{kept}"


async def _keep(
    browser: str | None, challenge: bytes, purpose: str, user_id: str
) -> str:
    """Keep a challenge. Returns the browser's cookie, a new one if it had none."""
    browser = browser or secrets.token_urlsafe(32)
    asked = json.dumps(asdict(_Asked(purpose, user_id)))
    async with redis_pool.client() as r:
        await r.setex(_key(browser, challenge), CHALLENGE_SECONDS, asked)
    return browser


async def take_challenge(
    browser: str | None, credential: dict, purpose: str, user_id: str = ""
) -> bytes:
    """The challenge *credential* answers, if this browser was given it for
    this. It is gone from then on."""
    try:
        answered = base64url_to_bytes(credential["response"]["clientDataJSON"])
        challenge = parse_client_data_json(answered).challenge
    except (WebAuthnException, KeyError, TypeError, ValueError):
        raise PasskeyRefused("unreadable") from None
    kept = None
    if browser:
        async with redis_pool.client() as r:
            kept = await r.getdel(_key(browser, challenge))
    if not kept or _Asked(**json.loads(kept)) != _Asked(purpose, user_id):
        raise PasskeyRefused("no challenge")
    return challenge


async def options_to_add(
    browser: str | None, user: User, has: list[UserPasskey]
) -> tuple[dict, str]:
    """What the browser needs to make a passkey, and its cookie."""
    options = generate_registration_options(
        rp_id=_host(),
        rp_name="Wayside Table",
        user_id=user.id.bytes,
        user_name=user.sign_in_email or user.email or user.effective_display_name,
        user_display_name=user.effective_display_name,
        authenticator_selection=AuthenticatorSelectionCriteria(
            # Kept on the device with the account, so signing in needs no address.
            resident_key=ResidentKeyRequirement.REQUIRED,
            user_verification=UserVerificationRequirement.REQUIRED,
        ),
        exclude_credentials=[
            PublicKeyCredentialDescriptor(id=key.credential_id) for key in has
        ],
    )
    browser = await _keep(browser, options.challenge, ADD, str(user.id))
    return json.loads(options_to_json(options)), browser


async def check_new(user: User, browser: str | None, credential: dict) -> UserPasskey:
    """The passkey the browser made for *user*, not yet added to the session."""
    challenge = await take_challenge(browser, credential, ADD, str(user.id))
    try:
        made = verify_registration_response(
            credential=credential,
            expected_challenge=challenge,
            expected_rp_id=_host(),
            expected_origin=_origin(),
            require_user_verification=True,
        )
    except (WebAuthnException, ValueError, KeyError, TypeError) as exc:
        logger.info("passkey_refused", extra={"purpose": ADD, "why": str(exc)[:200]})
        raise PasskeyRefused("not verified") from None
    return UserPasskey(
        user_id=user.id,
        credential_id=made.credential_id,
        public_key=made.credential_public_key,
        sign_count=made.sign_count,
    )


async def options_to_use(
    browser: str | None, purpose: str, user_id: str = ""
) -> tuple[dict, str]:
    """What the browser needs to use a passkey, and its cookie. It names none:
    the device offers the ones it has for this web address."""
    options = generate_authentication_options(
        rp_id=_host(), user_verification=UserVerificationRequirement.REQUIRED
    )
    browser = await _keep(browser, options.challenge, purpose, user_id)
    return json.loads(options_to_json(options)), browser


def credential_id(credential: dict) -> bytes:
    """Which passkey the browser used. Not checked: only for looking it up."""
    try:
        return base64url_to_bytes(credential["rawId"])
    except (KeyError, TypeError, ValueError, AttributeError):
        raise PasskeyRefused("no credential id") from None


def check_used(key: UserPasskey, challenge: bytes, credential: dict) -> int:
    """Check the signature. Returns the new count."""
    try:
        used = verify_authentication_response(
            credential=credential,
            expected_challenge=challenge,
            expected_rp_id=_host(),
            expected_origin=_origin(),
            credential_public_key=key.public_key,
            credential_current_sign_count=key.sign_count,
            require_user_verification=True,
        )
    except (WebAuthnException, ValueError, KeyError, TypeError) as exc:
        logger.info("passkey_refused", extra={"why": str(exc)[:200]})
        raise PasskeyRefused("not verified") from None
    return used.new_sign_count
