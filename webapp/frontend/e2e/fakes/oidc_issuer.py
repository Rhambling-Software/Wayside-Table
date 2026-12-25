"""A fake OIDC issuer for the journeys harness (#726).

Why a fake issuer rather than a test-only login endpoint: the sign-in code is
the single most security-relevant path in the product, and it is exactly the
kind of code a "just set a cookie" shortcut stops testing. Everything in
``app/routers/auth.py`` and ``app/auth/oidc.py`` runs for real against this —
discovery, PKCE, the state round trip through Redis, the RS256 signature check
against a published JWKS, the userinfo fetch, the user upsert, the session
cookie. Nothing in the product knows this issuer is not an identity provider.

**Choosing who signs in, without a UI.** A real IdP would show a login form.
This one keeps an "IdP session" in a cookie on its own origin, set by
``GET /pick?who=dana``. A test (or the seed) hits ``/pick`` once, then drives
the product's own ``/auth/login``; ``/authorize`` reads the cookie and issues a
code for that person. ``login_hint`` is honoured too, for anything that can put
it on the authorization URL. With neither, ``/authorize`` refuses with a
sentence naming the fix rather than defaulting to somebody — a run that
silently signed in as the wrong person would be worse than a red one.

**What is real and what is not.**

* Real: RS256 with a key generated at start and published at ``/jwks``; PKCE
  S256 verification; single-use authorization codes with a short TTL; client id
  and secret checked at the token endpoint; ``redirect_uri`` checked against the
  registered one at both ``/authorize`` and ``/token``; ``state`` echoed
  untouched; ``nonce`` carried into the ID token when one is sent.
* Not real: no user database (the identities are a JSON file), no refresh
  tokens, no consent screen, no session management or RP-initiated logout, and
  codes/tokens live in a dict that dies with the process. The stack is torn down
  between runs, so that is the correct amount of durability.

Runs on the backend image — fastapi, uvicorn, authlib and cryptography are all
already in ``webapp/backend/requirements.txt``, and signing with the same
authlib the backend verifies with keeps the two ends honest. The script is bind
mounted, so editing it and restarting the service is the whole edit loop.
"""

from __future__ import annotations

import json
import os
import secrets
import time
from hashlib import sha256
from base64 import urlsafe_b64encode
from pathlib import Path
from typing import Any
from urllib.parse import urlencode

import uvicorn
from authlib.jose import JsonWebKey, jwt
from fastapi import FastAPI, Form, Request
from fastapi.responses import JSONResponse, RedirectResponse

# ── Configuration ─────────────────────────────────────────────────────────────

ISSUER = os.environ.get("E2E_OIDC_ISSUER", "http://oidc:9000")
CLIENT_ID = os.environ.get("OIDC_CLIENT_ID", "questboard-e2e")
CLIENT_SECRET = os.environ.get("OIDC_CLIENT_SECRET", "")
REDIRECT_URI = os.environ.get("OIDC_REDIRECT_URI", "http://frontend/auth/callback")
IDENTITIES_PATH = Path(os.environ.get("E2E_IDENTITIES_PATH", "/e2e/identities.json"))
PORT = int(os.environ.get("E2E_OIDC_PORT", "9000"))

#: How long an authorization code is good for. Short, because it is exchanged
#: within milliseconds here and a long-lived code would hide an ordering bug.
CODE_TTL_SECONDS = 120
ACCESS_TOKEN_TTL_SECONDS = 3600
ID_TOKEN_TTL_SECONDS = 3600

#: The cookie the issuer keeps its own "who is signed in here" state in. Named
#: for what it is so nobody mistakes it for one of the product's.
IDENTITY_COOKIE = "e2e_oidc_identity"

_raw = json.loads(IDENTITIES_PATH.read_text(encoding="utf-8"))
IDENTITIES: dict[str, dict[str, Any]] = {
    person["key"]: person for person in _raw["identities"]
}

# ── Signing key ───────────────────────────────────────────────────────────────
#
# Generated at start rather than committed: a private key in the repository is a
# thing somebody eventually copies somewhere it matters, and there is no reason
# for the harness to need a stable one. The backend fetches JWKS after
# discovery and caches it for an hour, which is longer than a run.

_key = JsonWebKey.generate_key("RSA", 2048, is_private=True)
_KID = _key.thumbprint()
_PRIVATE_JWK = _key.as_dict(is_private=True, kid=_KID)
_PUBLIC_JWK = {**_key.as_dict(is_private=False, kid=_KID), "use": "sig", "alg": "RS256"}

# ── In-memory state ───────────────────────────────────────────────────────────

#: code -> {"identity", "code_challenge", "redirect_uri", "nonce", "expires_at"}
_codes: dict[str, dict[str, Any]] = {}
#: access token -> identity key
_access_tokens: dict[str, str] = {}

app = FastAPI(title="Wayside Table e2e fake OIDC issuer", docs_url=None, redoc_url=None)


def _error(status: int, code: str, description: str) -> JSONResponse:
    return JSONResponse(
        status_code=status, content={"error": code, "error_description": description}
    )


def _s256(verifier: str) -> str:
    digest = sha256(verifier.encode("ascii")).digest()
    return urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")


# ── Discovery ─────────────────────────────────────────────────────────────────


@app.get("/.well-known/openid-configuration")
async def discovery() -> dict:
    return {
        "issuer": ISSUER,
        "authorization_endpoint": f"{ISSUER}/authorize",
        "token_endpoint": f"{ISSUER}/token",
        "userinfo_endpoint": f"{ISSUER}/userinfo",
        "jwks_uri": f"{ISSUER}/jwks",
        "response_types_supported": ["code"],
        "subject_types_supported": ["public"],
        "id_token_signing_alg_values_supported": ["RS256"],
        "scopes_supported": ["openid", "profile", "email"],
        "token_endpoint_auth_methods_supported": ["client_secret_post"],
        "code_challenge_methods_supported": ["S256"],
        "claims_supported": [
            "sub",
            "iss",
            "aud",
            "exp",
            "iat",
            "email",
            "name",
            "preferred_username",
        ],
    }


@app.get("/jwks")
async def jwks() -> dict:
    return {"keys": [_PUBLIC_JWK]}


# ── Choosing an identity ──────────────────────────────────────────────────────


@app.get("/pick")
async def pick(who: str = "", next: str = "") -> Any:
    """Set the issuer's own session cookie to *who*, then optionally move on.

    This is the harness's substitute for typing a password into a login form.
    ``next`` exists so a test can chain straight into the product's
    ``/auth/login`` in one navigation; without it the caller gets a small JSON
    acknowledgement and does the second hop itself.
    """
    if who not in IDENTITIES:
        return _error(
            400,
            "unknown_identity",
            f"No such identity {who!r}. Known: {', '.join(sorted(IDENTITIES))}. "
            "Add one to webapp/frontend/e2e/identities.json.",
        )
    response: Any = (
        RedirectResponse(url=next, status_code=302)
        if next
        else JSONResponse({"signed_in_as": who, "identity": IDENTITIES[who]})
    )
    response.set_cookie(
        key=IDENTITY_COOKIE,
        value=who,
        path="/",
        httponly=True,
        # Lax, not None: the browser arrives at /authorize by a top-level GET
        # redirect from the app's origin, which Lax allows. None would need
        # Secure, and this stack is plain HTTP on a private network.
        samesite="lax",
    )
    return response


@app.get("/forget")
async def forget() -> Any:
    """Clear the issuer's session cookie — "sign out of the IdP"."""
    response = JSONResponse({"signed_in_as": None})
    response.delete_cookie(key=IDENTITY_COOKIE, path="/", samesite="lax")
    return response


@app.get("/identities")
async def list_identities() -> dict:
    """Who this issuer can authenticate. Handy when a spec names a stranger."""
    return {"identities": IDENTITIES}


# ── Authorization ─────────────────────────────────────────────────────────────


@app.get("/authorize")
async def authorize(request: Request) -> Any:
    params = request.query_params
    if params.get("client_id") != CLIENT_ID:
        return _error(
            400, "unauthorized_client", f"Unknown client_id {params.get('client_id')!r}"
        )

    redirect_uri = params.get("redirect_uri", "")
    if redirect_uri != REDIRECT_URI:
        # A real issuer refuses an unregistered redirect_uri rather than
        # redirecting to it, and so does this one: it is the check that stops an
        # authorization code being delivered to an attacker's origin.
        return _error(
            400,
            "invalid_request",
            f"redirect_uri {redirect_uri!r} is not registered for this client "
            f"(expected {REDIRECT_URI!r}).",
        )

    if params.get("response_type") != "code":
        return _error(400, "unsupported_response_type", "Only `code` is supported.")

    identity = params.get("login_hint") or request.cookies.get(IDENTITY_COOKIE, "")
    if identity not in IDENTITIES:
        return _error(
            400,
            "login_required",
            "This fake issuer has no idea who you are. Visit "
            f"{ISSUER}/pick?who=<identity> first (or put ?login_hint=<identity> "
            "on the authorization URL). Known identities: "
            f"{', '.join(sorted(IDENTITIES))}.",
        )

    code = secrets.token_urlsafe(32)
    _codes[code] = {
        "identity": identity,
        "code_challenge": params.get("code_challenge", ""),
        "code_challenge_method": params.get("code_challenge_method", ""),
        "redirect_uri": redirect_uri,
        "nonce": params.get("nonce", ""),
        "expires_at": time.time() + CODE_TTL_SECONDS,
    }

    query = {"code": code}
    if params.get("state"):
        query["state"] = params["state"]
    return RedirectResponse(url=f"{redirect_uri}?{urlencode(query)}", status_code=302)


# ── Token ─────────────────────────────────────────────────────────────────────


@app.post("/token")
async def token(
    grant_type: str = Form(default=""),
    code: str = Form(default=""),
    redirect_uri: str = Form(default=""),
    client_id: str = Form(default=""),
    client_secret: str = Form(default=""),
    code_verifier: str = Form(default=""),
) -> Any:
    if grant_type != "authorization_code":
        return _error(400, "unsupported_grant_type", f"grant_type={grant_type!r}")
    if client_id != CLIENT_ID or not secrets.compare_digest(
        client_secret, CLIENT_SECRET
    ):
        return _error(401, "invalid_client", "Bad client_id or client_secret.")

    # Single use: popped, not read. A code replayed after a successful exchange
    # must fail, which is the property PKCE exists to back up.
    record = _codes.pop(code, None)
    if record is None:
        return _error(400, "invalid_grant", "Unknown or already-used code.")
    if record["expires_at"] < time.time():
        return _error(400, "invalid_grant", "Code expired.")
    if record["redirect_uri"] != redirect_uri:
        return _error(
            400, "invalid_grant", "redirect_uri does not match the authorization."
        )

    challenge = record["code_challenge"]
    if challenge:
        if record["code_challenge_method"] != "S256":
            return _error(400, "invalid_request", "Only S256 PKCE is supported.")
        if not code_verifier or not secrets.compare_digest(
            _s256(code_verifier), challenge
        ):
            return _error(400, "invalid_grant", "PKCE verification failed.")

    person = IDENTITIES[record["identity"]]
    now = int(time.time())
    claims = {
        "iss": ISSUER,
        "sub": person["sub"],
        "aud": CLIENT_ID,
        "iat": now,
        "exp": now + ID_TOKEN_TTL_SECONDS,
        "auth_time": now,
        "email": person["email"],
        "email_verified": True,
        "name": person["name"],
        "preferred_username": person["preferred_username"],
    }
    if record["nonce"]:
        claims["nonce"] = record["nonce"]

    id_token = jwt.encode({"alg": "RS256", "kid": _KID}, claims, _PRIVATE_JWK).decode(
        "ascii"
    )

    access_token = secrets.token_urlsafe(32)
    _access_tokens[access_token] = record["identity"]

    return {
        "access_token": access_token,
        "token_type": "Bearer",
        "expires_in": ACCESS_TOKEN_TTL_SECONDS,
        "id_token": id_token,
        "scope": "openid profile email",
    }


# ── Userinfo ──────────────────────────────────────────────────────────────────


@app.get("/userinfo")
async def userinfo(request: Request) -> Any:
    header = request.headers.get("Authorization", "")
    if not header.startswith("Bearer "):
        return _error(401, "invalid_token", "Missing bearer token.")
    identity = _access_tokens.get(header[len("Bearer ") :])
    if identity is None:
        return _error(401, "invalid_token", "Unknown access token.")
    person = IDENTITIES[identity]
    return {
        "sub": person["sub"],
        "email": person["email"],
        "email_verified": True,
        "name": person["name"],
        "preferred_username": person["preferred_username"],
    }


@app.get("/health")
async def health() -> dict:
    return {"status": "ok", "issuer": ISSUER, "identities": sorted(IDENTITIES)}


if __name__ == "__main__":
    uvicorn.run(app, host="0.0.0.0", port=PORT, log_level="info")
