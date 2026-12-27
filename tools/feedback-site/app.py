"""Wayside Table redesign feedback site.

A deliberately small service: static review pages (round one's players and
GMs concept pages; round two's two full-scale mockups plus a short reaction
form) with an admin readout and a JSON-file store. It exists so that beta
testers without accounts can answer, and so the owner (and Claude, over SSH)
can read the answers directly. Nothing here is part of Wayside Table itself.

Keys, from the environment:

- ``SHARE_KEY`` rides on the links given to testers (``?k=…``). It gates
  writing. Without it the pages still render, but cannot save.
- ``SHARE_KEYS`` (optional) adds more share keys, each with a label:
  ``external:<key>,coworkers:<key>``. Every response records the label of the
  key that saved it as ``source``, set by the server, so answers that came
  through different links can be told apart and nobody can relabel their own.
  Responses saved through ``SHARE_KEY`` are labelled ``group``, and so is every
  response from before labels existed, when it was the only key.
- ``ADMIN_KEY`` gates reading everything back (the admin page, the JSON list,
  the CSV export).

Storage: one JSON file per respondent under ``DATA_DIR``
(``<audience>-<respondent id>.json``). The respondent id is minted by the
browser and kept in localStorage, so a person can come back on the same device
and edit what they wrote. No accounts, no cookies, no IP addresses stored.
"""

from __future__ import annotations

import csv
import io
import json
import os
import re
import secrets
import time
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

from fastapi import FastAPI, Header, HTTPException, Query, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, PlainTextResponse, RedirectResponse, Response
from pydantic import BaseModel, ConfigDict, Field, ValidationInfo, field_validator
from starlette.types import ASGIApp, Message, Receive, Scope, Send

DATA_DIR = Path(os.environ.get("DATA_DIR", "/data"))
STATIC_DIR = Path(__file__).parent / "static"
SHARE_KEY = os.environ.get("SHARE_KEY", "")
ADMIN_KEY = os.environ.get("ADMIN_KEY", "")

# Which link a response came through is decided by the server from the key
# that matched, never by anything the respondent sends. SHARE_KEY keeps the
# label "group", so the links already sent keep working and keep meaning what
# they meant.
LEGACY_SOURCE = "group"
_SOURCE_RE = re.compile(r"^[a-z0-9_-]{1,20}$")


def _parse_share_keys(legacy: str, labelled: str) -> dict[str, str]:
    """Map each share key to the label of its link. A malformed entry stops the app.

    Failing at start-up is deliberate. A mistyped entry that was skipped instead
    would leave its link refusing every respondent with a 403, which looks like
    the respondent's mistake rather than a setting to fix. The messages never
    repeat any part of an entry, because an entry may be a bare key.
    """
    keys: dict[str, str] = {}
    if legacy:
        keys[legacy] = LEGACY_SOURCE
    for entry in filter(None, (e.strip() for e in labelled.split(","))):
        label, sep, key = entry.partition(":")
        label, key = label.strip(), key.strip()
        if not sep or not key or not _SOURCE_RE.match(label):
            raise ValueError(
                "SHARE_KEYS entries must be label:key, with a label of lowercase "
                "letters, digits, - or _ (up to 20)"
            )
        if key in keys:
            raise ValueError(f"SHARE_KEYS reuses a key already labelled {keys[key]!r}")
        keys[key] = label
    return keys


SHARE_KEYS = _parse_share_keys(SHARE_KEY, os.environ.get("SHARE_KEYS", ""))
# The three audiences that share ResponseDoc (rounds one and two), and the
# names page (#1257), which has its own document shape (NamesDoc) and its own
# write route. Both are stored as <audience>-<id>.json beside each other.
ROUND_AUDIENCES = ("players", "gms", "round2")
NAMES_AUDIENCE = "names"
# The companies rating page (#1328), a third document shape of its own: one mark
# and one optional note per trade. Stored beside the others.
COMPANIES_AUDIENCE = "companies"
AUDIENCES = (*ROUND_AUDIENCES, NAMES_AUDIENCE, COMPANIES_AUDIENCE)
# Every style a names mark or note may name. static/name-styles.js holds the
# same ids with their labels (tests/test_names.py checks the two agree).
NAME_STYLES = (
    "hearth", "elf", "dwarf",
    # Added 2 Nov (#1257): more kinds to score.
    "sun", "north", "halfling", "gnome", "orc", "goblin", "realm",
    # Added 3 Nov: the owner's splits (Organisations, Taverns & inns, Ships,
    # Landscape, Settlements) and the kinds asked for in Q219.
    "kobold", "leshy", "catfolk", "ratfolk", "kitsune", "tengu", "dragonborn", "tiefling",
    "village", "towns", "city", "tavern", "lodging",
    "forest", "mountain", "cave", "water", "coast", "wild",
    "street", "temple", "house", "guild", "company", "order", "deity",
    "boat", "merchant", "warship", "animal", "book", "item", "battle", "festival",
    # Retired 3 Nov by those splits: no longer offered, but marks and notes
    # already given on them stay valid and are still counted.
    "town", "inn", "geo", "org", "ship",
)
RETIRED_NAME_STYLES = ("town", "inn", "geo", "org", "ship")
# The people names round (#1376): names-people.html saves into the same names
# document, a mark under "<style>-<reading>" and a note under "<style>-people",
# for each of the 17 person styles. static/names-people.js lists the ids it
# offers (tests/test_names.py checks they are all here).
PEOPLE_STYLES = (
    "hearth", "elf", "dwarf", "sun", "north", "halfling", "gnome", "orc", "goblin",
    "kobold", "leshy", "catfolk", "ratfolk", "kitsune", "tengu", "dragonborn", "tiefling",
)
PEOPLE_ROUND_STYLES = tuple(
    f"{s}-{part}"
    for s in PEOPLE_STYLES
    for part in ("feminine", "masculine", "either", "people")
)
NAME_STYLES = NAME_STYLES + PEOPLE_ROUND_STYLES
# Every trade a companies mark or note may name: the 22 the owner chose (Q227) and
# Magic & enchantments. static/fill-data.js holds the same ids with their recipes;
# tests/test_companies.py checks the two agree.
COMPANY_TRADES = (
    "tavern", "inn", "brewery", "provisions",
    "smithy", "carpenter", "textiles", "tannery", "jeweller",
    "mill", "quarry", "farm", "fishing",
    "healer", "apothecary", "stables", "carter", "bank", "books", "theatre", "mercenary", "pawnbroker",
    "magic",
)
COMPANY_MARKS = ("up", "down")
NAMES_MAX_VOTES = 3000
CONCEPTS = ("C0", "C1", "C2", "C3", "C4", "C5", "C6", "C7")

# Round two dropped the eight wireframes for two full-scale mockups (A: "book
# and table", B: "session first") and asks two ratings per mockup instead of
# one per concept. Ratings are validated against a per-audience set rather
# than the single CONCEPTS tuple so an unknown key is still rejected — see
# ResponseDoc._ratings.
ROUND2_RATINGS = ("a_find", "a_table", "a_wiki", "b_find", "b_table", "b_wiki")
ROUND2_CHOICES = ("a", "b", "both")
RATING_KEYS_BY_AUDIENCE = {"players": CONCEPTS, "gms": CONCEPTS, "round2": ROUND2_RATINGS}
RID_RE = re.compile(r"^[a-z0-9]{6,40}$")

app = FastAPI(
    title="Wayside Table feedback",
    docs_url=None,
    redoc_url=None,
    openapi_url=None,
    # Off: Starlette's own slash redirect is wrong behind a path-stripping
    # proxy. See strip_trailing_slash below.
    redirect_slashes=False,
)

CSP = (
    "default-src 'self'; script-src 'self' 'unsafe-inline'; "
    "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
    "font-src https://fonts.gstatic.com; img-src 'self' data:; connect-src 'self'; "
    "frame-ancestors 'none'; base-uri 'none'; form-action 'self'"
)


# The largest document a page can send is a names one: 3,000 votes and a note
# for each style, well under this.
MAX_BODY_BYTES = 2 * 1024 * 1024


class BodyLimit:
    """Refuse a body over the limit before anything parses or stores it.

    It counts what arrives rather than trusting Content-Length, which a sender
    can leave out. Added before the middlewares below, so its answer carries
    the same security headers as every other one.
    """

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or scope["method"] in ("GET", "HEAD"):
            await self.app(scope, receive, send)
            return
        body = bytearray()
        more = True
        while more:
            message = await receive()
            if message["type"] != "http.request":
                return  # the sender went away part-way
            body += message.get("body", b"")
            if len(body) > MAX_BODY_BYTES:
                refusal = JSONResponse({"detail": "That is too much to save"}, status_code=413)
                await refusal(scope, receive, send)
                return
            more = message.get("more_body", False)
        whole: Message | None = {"type": "http.request", "body": bytes(body), "more_body": False}

        async def replay() -> Message:
            nonlocal whole
            if whole is not None:
                message, whole = whole, None
                return message
            return await receive()

        await self.app(scope, replay, send)


app.add_middleware(BodyLimit)


# A trailing slash must not bounce the reader out of the site. The app is
# served behind a proxy that strips /feedback before the request arrives, so
# Starlette's own slash redirect builds its Location from the stripped path and
# sends /feedback/mockups/ to /mockups -- which on questboard-dev is the Wayside
# Table app and its login page. Redirect with a *relative* Location instead:
# the browser resolves it against the URL it actually requested, so the prefix
# survives without the app having to be told what it is. GET and HEAD only;
# nothing writes to a slash-terminated path. Defined before security_headers,
# so that middleware wraps this one and the redirect carries the same headers.
@app.middleware("http")
async def strip_trailing_slash(request: Request, call_next):
    path = request.url.path
    if path != "/" and path.endswith("/") and request.method in ("GET", "HEAD"):
        location = "../" + path.rstrip("/").rsplit("/", 1)[-1]
        if request.url.query:
            location += "?" + request.url.query
        return RedirectResponse(location, status_code=307)
    return await call_next(request)


@app.middleware("http")
async def security_headers(request: Request, call_next):
    response = await call_next(request)
    response.headers["Content-Security-Policy"] = CSP
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["Cache-Control"] = "no-store"
    return response


# ── keys ─────────────────────────────────────────────────────────────────────

def _same_key(given: str, expected: str) -> bool:
    # As bytes: compare_digest raises on text with a character outside ASCII.
    return secrets.compare_digest(given.encode("utf-8"), expected.encode("utf-8"))


def _check(key: str | None, expected: str, what: str) -> None:
    if not expected:
        raise HTTPException(503, f"{what} key is not configured on the server")
    if not key or not _same_key(key, expected):
        raise HTTPException(403, f"{what} key is missing or wrong")


def require_share(key: str | None) -> str:
    """Check a share key and return the label of the link it belongs to."""
    if not SHARE_KEYS:
        raise HTTPException(503, "Share key is not configured on the server")
    label = None
    for known, known_label in SHARE_KEYS.items():
        # Compare against every key rather than stopping at the first match, so
        # the time taken says nothing about which key a guess was near.
        if key and _same_key(key, known):
            label = known_label
    if label is None:
        raise HTTPException(403, "Share key is missing or wrong")
    return label


def require_admin(header_key: str | None, query_key: str | None) -> None:
    _check(header_key or query_key, ADMIN_KEY, "Admin")


# ── a small rate limit on writes, per client address ─────────────────────────

_buckets: dict[str, list[float]] = defaultdict(list)
WRITE_LIMIT, WRITE_WINDOW_S = 60, 60.0


def rate_limit(request: Request) -> None:
    ip = request.client.host if request.client else "?"
    now = time.monotonic()
    hits = [t for t in _buckets[ip] if now - t < WRITE_WINDOW_S]
    if len(hits) >= WRITE_LIMIT:
        raise HTTPException(429, "Too many saves; wait a minute")
    hits.append(now)
    _buckets[ip] = hits


# ── the response document ────────────────────────────────────────────────────

# More questions than any round asks.
MAX_TEXTS = 40


class ResponseDoc(BaseModel):
    audience: str
    name: str = Field(min_length=1, max_length=80)
    ratings: dict[str, int] = Field(default_factory=dict)
    comments: dict[str, str] = Field(default_factory=dict)
    top: list[str] = Field(default_factory=list)
    answers: dict[str, str] = Field(default_factory=dict)
    # Round two's one required choice: "a", "b", or "both". None for
    # round-one documents, which never had it; the write endpoint enforces
    # it is set for audience "round2".
    choice: str | None = None
    updatedAt: str | None = Field(default=None, max_length=40)
    version: int = 2
    # Which link saved this response ("group", "external", …). The server sets
    # it from the matching share key on every write and overwrites anything the
    # client sent, so a respondent cannot relabel their own answers.
    source: str | None = None

    @field_validator("audience")
    @classmethod
    def _aud(cls, v: str) -> str:
        if v not in ROUND_AUDIENCES:
            raise ValueError("unknown audience")
        return v

    @field_validator("ratings")
    @classmethod
    def _ratings(cls, v: dict[str, int], info: ValidationInfo) -> dict[str, int]:
        allowed = RATING_KEYS_BY_AUDIENCE.get(info.data.get("audience"), ())
        for k, n in v.items():
            if k not in allowed or not 1 <= int(n) <= 5:
                raise ValueError("bad rating")
        return {k: int(n) for k, n in v.items()}

    @field_validator("comments", "answers")
    @classmethod
    def _texts(cls, v: dict[str, str]) -> dict[str, str]:
        if len(v) > MAX_TEXTS:
            raise ValueError("too many answers")
        out = {}
        for k, s in v.items():
            if not re.fullmatch(r"[A-Za-z0-9_-]{1,20}", k):
                raise ValueError("bad key")
            out[k] = str(s)[:4000]
        return out

    @field_validator("top")
    @classmethod
    def _top(cls, v: list[str], info: ValidationInfo) -> list[str]:
        # Top-two picks only exist for the round-one concept pages; round
        # two uses `choice` instead.
        if info.data.get("audience") == "round2":
            if v:
                raise ValueError("round2 has no top picks")
            return v
        if any(k not in CONCEPTS for k in v) or len(v) > 2:
            raise ValueError("bad top picks")
        return v

    @field_validator("choice")
    @classmethod
    def _choice(cls, v: str | None) -> str | None:
        if v is not None and v not in ROUND2_CHOICES:
            raise ValueError("bad choice")
        return v


class NameVote(BaseModel):
    model_config = ConfigDict(extra="forbid")
    style: str
    name: str = Field(min_length=1, max_length=120)
    vote: str

    @field_validator("style")
    @classmethod
    def _style(cls, v: str) -> str:
        if v not in NAME_STYLES:
            raise ValueError("unknown style")
        return v

    @field_validator("vote")
    @classmethod
    def _vote(cls, v: str) -> str:
        if v not in ("up", "down"):
            raise ValueError("vote must be up or down")
        return v


class NamesDoc(BaseModel):
    """The names page's document: one rater's marks and notes (#1257).

    Strict where the round documents are lenient: unknown fields are refused,
    and a (style, name) pair may appear once, so a rater's answer to a name is
    one vote and not a tally of clicks.
    """

    model_config = ConfigDict(extra="forbid")
    audience: str = NAMES_AUDIENCE
    name: str = Field(min_length=1, max_length=120)
    votes: list[NameVote] = Field(default_factory=list, max_length=NAMES_MAX_VOTES)
    notes: dict[str, str] = Field(default_factory=dict)
    updatedAt: str | None = Field(default=None, max_length=40)
    version: int = 1
    # Set by the server from the matching share key; anything sent is overwritten.
    source: str | None = None

    @field_validator("audience")
    @classmethod
    def _aud(cls, v: str) -> str:
        if v != NAMES_AUDIENCE:
            raise ValueError("unknown audience")
        return v

    @field_validator("votes")
    @classmethod
    def _unique(cls, v: list[NameVote]) -> list[NameVote]:
        seen = set()
        for item in v:
            k = (item.style, item.name)
            if k in seen:
                raise ValueError("a name can be marked once per style")
            seen.add(k)
        return v

    @field_validator("notes")
    @classmethod
    def _notes(cls, v: dict[str, str]) -> dict[str, str]:
        for k, text in v.items():
            if k not in NAME_STYLES:
                raise ValueError("unknown style")
            if len(text) > 2000:
                raise ValueError("note too long")
        return v


class CompaniesDoc(BaseModel):
    """The companies page's document: one rater's marks and notes (#1328).

    The same marks as the names page (up: sounds right, down: sounds wrong), but
    one per trade rather than one per name: a trade's recipe is what is being
    rated, and the companies rolled from it are only the evidence. Strict like
    NamesDoc: unknown fields are refused, and a trade holds one mark.
    """

    model_config = ConfigDict(extra="forbid")
    audience: str = COMPANIES_AUDIENCE
    name: str = Field(min_length=1, max_length=120)
    marks: dict[str, str] = Field(default_factory=dict)
    notes: dict[str, str] = Field(default_factory=dict)
    updatedAt: str | None = Field(default=None, max_length=40)
    version: int = 1
    # Set by the server from the matching share key; anything sent is overwritten.
    source: str | None = None

    @field_validator("audience")
    @classmethod
    def _aud(cls, v: str) -> str:
        if v != COMPANIES_AUDIENCE:
            raise ValueError("unknown audience")
        return v

    @field_validator("marks")
    @classmethod
    def _marks(cls, v: dict[str, str]) -> dict[str, str]:
        for trade, mark in v.items():
            if trade not in COMPANY_TRADES:
                raise ValueError("unknown trade")
            if mark not in COMPANY_MARKS:
                raise ValueError("mark must be up or down")
        return v

    @field_validator("notes")
    @classmethod
    def _notes(cls, v: dict[str, str]) -> dict[str, str]:
        for trade, text in v.items():
            if trade not in COMPANY_TRADES:
                raise ValueError("unknown trade")
            if len(text) > 2000:
                raise ValueError("note too long")
        return v


def _path(audience: str, rid: str) -> Path:
    if audience not in AUDIENCES or not RID_RE.fullmatch(rid):
        raise HTTPException(400, "bad id")
    return DATA_DIR / f"{audience}-{rid}.json"


def _load_all() -> list[dict]:
    docs = []
    for p in sorted(DATA_DIR.glob("*.json")):
        try:
            docs.append(json.loads(p.read_text(encoding="utf-8")))
        except (OSError, ValueError):
            continue
    docs.sort(key=lambda d: d.get("receivedAt", ""), reverse=True)
    return docs


# ── pages ────────────────────────────────────────────────────────────────────

def _page(name: str) -> FileResponse:
    return FileResponse(STATIC_DIR / f"{name}.html", media_type="text/html; charset=utf-8")


def _asset(*parts: str, media_type: str) -> FileResponse:
    return FileResponse(STATIC_DIR.joinpath(*parts), media_type=media_type)


# GET and HEAD: link previewers and uptime checks probe with HEAD, and a 405
# there reads as a dead link in some clients.
PAGE = {"methods": ["GET", "HEAD"], "response_class": HTMLResponse}
ASSET = {"methods": ["GET", "HEAD"]}


@app.api_route("/", **PAGE)
async def index() -> FileResponse:
    return _page("index")


@app.api_route("/players", **PAGE)
async def players() -> FileResponse:
    return _page("players")


@app.api_route("/gms", **PAGE)
async def gms() -> FileResponse:
    return _page("gms")


# The names rating page (#1257). Like the other pages it needs no key to open
# or to draw names; only saving is gated.
@app.api_route("/names", **PAGE)
async def names_page() -> FileResponse:
    return _page("names")


# The people names round (#1376): gendered names from Wayside Table's own
# generator, written into names-people.js by scripts/export_people_names.py.
@app.api_route("/names-people", **PAGE)
async def names_people_page() -> FileResponse:
    return _page("names-people")


@app.api_route("/names-people.js", **ASSET)
async def names_people_js() -> FileResponse:
    return _asset("names-people.js", media_type="application/javascript; charset=utf-8")


# The companies rating page (#1328): rolls whole companies from the recipes in
# fill-data.js. Like the names page it needs no key to open or to roll; only
# saving is gated. Its scripts are linked relatively, so they resolve beside it
# under the /feedback/ prefix.
@app.api_route("/companies", **PAGE)
async def companies_page() -> FileResponse:
    return _page("companies")


@app.api_route("/fill-data.js", **ASSET)
async def fill_data_js() -> FileResponse:
    return _asset("fill-data.js", media_type="application/javascript; charset=utf-8")


@app.api_route("/fill-engine.js", **ASSET)
async def fill_engine_js() -> FileResponse:
    return _asset("fill-engine.js", media_type="application/javascript; charset=utf-8")


# The names page's style list, shared by the page and the admin readout
# (#1257). Linked relatively ("name-styles.js"), so it resolves beside them.
@app.api_route("/name-styles.js", **ASSET)
async def name_styles_js() -> FileResponse:
    return _asset("name-styles.js", media_type="application/javascript; charset=utf-8")


# The names page's generators, split out of names.html so the companies page
# (#1328) draws names from the same ones. Linked relatively, like the above.
@app.api_route("/name-engine.js", **ASSET)
async def name_engine_js() -> FileResponse:
    return _asset("name-engine.js", media_type="application/javascript; charset=utf-8")


@app.api_route("/admin", **PAGE)
async def admin() -> FileResponse:
    return _page("admin")


# Round two: two full-scale mockups, opened in their own tab (the CSP sets
# frame-ancestors 'none', so they are never iframed), plus the landing page
# that explains the ask and holds the form. None of these require a key —
# only the write endpoint does — so someone outside the project can open the
# links cold.
@app.api_route("/mockups", **PAGE)
async def mockups_landing() -> FileResponse:
    return _page("mockups")


@app.api_route("/mockups/a", **ASSET, response_class=HTMLResponse)
async def mockup_a() -> FileResponse:
    return _asset("mockups", "a-book-and-table.html", media_type="text/html; charset=utf-8")


@app.api_route("/mockups/b", **ASSET, response_class=HTMLResponse)
async def mockup_b() -> FileResponse:
    return _asset("mockups", "b-session-first.html", media_type="text/html; charset=utf-8")


# Both mockups link these with the relative paths "shared/kit.css",
# "shared/data.js" and "shared/wiki.js", which resolve here because the
# mockups themselves are served at /mockups/a and /mockups/b (no trailing
# slash).
@app.api_route("/mockups/shared/kit.css", **ASSET)
async def mockup_kit_css() -> FileResponse:
    return _asset("mockups", "shared", "kit.css", media_type="text/css; charset=utf-8")


@app.api_route("/mockups/shared/data.js", **ASSET)
async def mockup_data_js() -> FileResponse:
    return _asset("mockups", "shared", "data.js", media_type="application/javascript; charset=utf-8")


# The wiki components both mockups render from (#593), so the wiki reads
# identically in each and the designs differ only in how you reach it.
@app.api_route("/mockups/shared/wiki.js", **ASSET)
async def mockup_wiki_js() -> FileResponse:
    return _asset("mockups", "shared", "wiki.js", media_type="application/javascript; charset=utf-8")


# The redesign prototype area (#661): a landing page and, for now, one look
# direction switcher built on Design A. Served the same way as /mockups --
# no key needed, GET and HEAD only -- because these are review pages, not
# the product.
@app.api_route("/prototype", **PAGE)
async def prototype_landing() -> FileResponse:
    return _asset("prototype", "index.html", media_type="text/html; charset=utf-8")


@app.api_route("/prototype/look", **ASSET, response_class=HTMLResponse)
async def prototype_look() -> FileResponse:
    return _asset("prototype", "look.html", media_type="text/html; charset=utf-8")


@app.api_route("/prototype/icons", **ASSET, response_class=HTMLResponse)
async def prototype_icons() -> FileResponse:
    """The icon set, one row per icon, for the owner to review (#661)."""
    return _asset("prototype", "icons.html", media_type="text/html; charset=utf-8")


@app.api_route("/prototype/lane1", **ASSET, response_class=HTMLResponse)
async def prototype_lane1() -> FileResponse:
    """Lane 1 of the surface mockups (#659): the shell around every screen."""
    return _asset("prototype", "lane1.html", media_type="text/html; charset=utf-8")


@app.api_route("/prototype/lane1b", **ASSET, response_class=HTMLResponse)
async def prototype_lane1b() -> FileResponse:
    """Lane 1b (#659, #696): Home and you, HOME-1 to HOME-7."""
    return _asset("prototype", "lane1b.html", media_type="text/html; charset=utf-8")


@app.api_route("/prototype/lane2", **ASSET, response_class=HTMLResponse)
async def prototype_lane2() -> FileResponse:
    """Lane 2 of the surface mockups (#659): the campaign core."""
    return _asset("prototype", "lane2.html", media_type="text/html; charset=utf-8")


@app.api_route("/prototype/lane2b", **ASSET, response_class=HTMLResponse)
async def prototype_lane2b() -> FileResponse:
    """Lane 2b (#659): the seven settings sections lane 2 did not draw."""
    return _asset("prototype", "lane2b.html", media_type="text/html; charset=utf-8")


@app.api_route("/prototype/lane2c", **ASSET, response_class=HTMLResponse)
async def prototype_lane2c() -> FileResponse:
    """Lane 2c (#659, #696): the rest of a campaign, CAMP-4 to CAMP-7 and SH-7."""
    return _asset("prototype", "lane2c.html", media_type="text/html; charset=utf-8")


@app.api_route("/prototype/lane3", **ASSET, response_class=HTMLResponse)
async def prototype_lane3() -> FileResponse:
    """Lane 3 (#659): the session lifecycle, SESS-1 to SESS-7."""
    return _asset("prototype", "lane3.html", media_type="text/html; charset=utf-8")


@app.api_route("/prototype/lane4", **ASSET, response_class=HTMLResponse)
async def prototype_lane4() -> FileResponse:
    """Lane 4 (#659): Table mode and recording, TABLE-1 to TABLE-5."""
    return _asset("prototype", "lane4.html", media_type="text/html; charset=utf-8")


@app.api_route("/prototype/lane5", **ASSET, response_class=HTMLResponse)
async def prototype_lane5() -> FileResponse:
    """Lane 5 (#659): Prep, PREP-1 to PREP-3."""
    return _asset("prototype", "lane5.html", media_type="text/html; charset=utf-8")


@app.api_route("/prototype/lane6", **ASSET, response_class=HTMLResponse)
async def prototype_lane6() -> FileResponse:
    """Lane 6a (#659, #696): talking -- CAMP-18 to CAMP-20, WIKI-4, SESS-6."""
    return _asset("prototype", "lane6.html", media_type="text/html; charset=utf-8")


@app.api_route("/prototype/lane6b", **ASSET, response_class=HTMLResponse)
async def prototype_lane6b() -> FileResponse:
    """Lane 6b (#659, #696): reading the wiki -- WIKI-1 to WIKI-3, WIKI-5, WIKI-6, WIKI-17, WIKI-18."""
    return _asset("prototype", "lane6b.html", media_type="text/html; charset=utf-8")


@app.api_route("/prototype/lane6c", **ASSET, response_class=HTMLResponse)
async def prototype_lane6c() -> FileResponse:
    """Lane 6c (#659, #696): writing the wiki -- WIKI-7 to WIKI-10, WIKI-16."""
    return _asset("prototype", "lane6c.html", media_type="text/html; charset=utf-8")


@app.api_route("/prototype/lane6d", **ASSET, response_class=HTMLResponse)
async def prototype_lane6d() -> FileResponse:
    """Lane 6d (#659, #696): the party and its world -- WIKI-11 to WIKI-15."""
    return _asset("prototype", "lane6d.html", media_type="text/html; charset=utf-8")


@app.api_route("/prototype/lane6e", **ASSET, response_class=HTMLResponse)
async def prototype_lane6e() -> FileResponse:
    """Lane 6e (#1240): browsing the rules, stage 1 -- WIKI-15b."""
    return _asset("prototype", "lane6e.html", media_type="text/html; charset=utf-8")


@app.api_route("/prototype/lane6f", **ASSET, response_class=HTMLResponse)
async def prototype_lane6f() -> FileResponse:
    """Lane 6f (#1241): browsing the rules, stage 2 -- the rules library, ADMIN-11b."""
    return _asset("prototype", "lane6f.html", media_type="text/html; charset=utf-8")


@app.api_route("/prototype/lane6g", **ASSET, response_class=HTMLResponse)
async def prototype_lane6g() -> FileResponse:
    """Lane 6g (#1242): browsing the rules, stage 3 -- each system's filters, WIKI-15c."""
    return _asset("prototype", "lane6g.html", media_type="text/html; charset=utf-8")


@app.api_route("/prototype/lane6h", **ASSET, response_class=HTMLResponse)
async def prototype_lane6h() -> FileResponse:
    """Lane 6h (#1243): browsing the rules, stage 4 -- browse where it is used, WIKI-15d."""
    return _asset("prototype", "lane6h.html", media_type="text/html; charset=utf-8")


@app.api_route("/prototype/lane6i", **ASSET, response_class=HTMLResponse)
async def prototype_lane6i() -> FileResponse:
    """Lane 6i (#1279): the wiki page's infobox -- suggested facts by type, a caption, a map as the picture."""
    return _asset("prototype", "lane6i.html", media_type="text/html; charset=utf-8")


@app.api_route("/prototype/lane6j", **ASSET, response_class=HTMLResponse)
async def prototype_lane6j() -> FileResponse:
    """Lane 6j (#1280): facts a session may have changed, suggested for the GM to use."""
    return _asset("prototype", "lane6j.html", media_type="text/html; charset=utf-8")


@app.api_route("/prototype/lane6k", **ASSET, response_class=HTMLResponse)
async def prototype_lane6k() -> FileResponse:
    """Lane 6k (#1328): fill it in, roll a page's facts and the pages they point to."""
    return _asset("prototype", "lane6k.html", media_type="text/html; charset=utf-8")


@app.api_route("/prototype/lane6l", **ASSET, response_class=HTMLResponse)
async def prototype_lane6l() -> FileResponse:
    """Lane 6l (#1257): Prep's Names drawer, names from Wayside Table's own lists."""
    return _asset("prototype", "lane6l.html", media_type="text/html; charset=utf-8")


@app.api_route("/prototype/lane6m", **ASSET, response_class=HTMLResponse)
async def prototype_lane6m() -> FileResponse:
    """Lane 6m (#1825): a wiki page's History, read, compared and restored."""
    return _asset("prototype", "lane6m.html", media_type="text/html; charset=utf-8")


@app.api_route("/prototype/lane7", **ASSET, response_class=HTMLResponse)
async def prototype_lane7() -> FileResponse:
    """Lane 7 (#659): Admin -- ADMIN-1 to ADMIN-14."""
    return _asset("prototype", "lane7.html", media_type="text/html; charset=utf-8")


@app.api_route("/prototype/lane8", **ASSET, response_class=HTMLResponse)
async def prototype_lane8() -> FileResponse:
    """Lane 8 (#659): outside the app -- EXT-1 to EXT-8."""
    return _asset("prototype", "lane8.html", media_type="text/html; charset=utf-8")

@app.api_route("/prototype/lane9", **ASSET, response_class=HTMLResponse)
async def prototype_lane9() -> FileResponse:
    """Lane 9: stat blocks and character sheets (#659, D73 to D85)."""
    return _asset("prototype", "lane9.html", media_type="text/html; charset=utf-8")


@app.api_route("/prototype/lane1c", **ASSET, response_class=HTMLResponse)
async def prototype_lane1c() -> FileResponse:
    """Lane 1c (#659): the public pages -- PUB-1 to PUB-10."""
    return _asset("prototype", "lane1c.html", media_type="text/html; charset=utf-8")


@app.api_route("/prototype/lane1d", **ASSET, response_class=HTMLResponse)
async def prototype_lane1d() -> FileResponse:
    """Lane 1d (#1148): signing in with an emailed code or a passkey."""
    return _asset("prototype", "lane1d.html", media_type="text/html; charset=utf-8")


# static/prototype/shared/ grows on its own (three look directions' tokens,
# the custom icon set) independently of the round-two mockups, so it gets one
# route rather than one per file. ``name`` must be a bare lowercase filename
# -- no path separators, so no way out of the folder -- with an extension on
# the whitelist below; the resolved path is also checked to stay inside the
# folder, as a second line of defence against whatever the name regex misses.
_PROTOTYPE_SHARED_NAME_RE = re.compile(r"^[a-z0-9][a-z0-9._-]*$")
_PROTOTYPE_SHARED_MEDIA_TYPES = {
    ".css": "text/css; charset=utf-8",
    ".js": "application/javascript; charset=utf-8",
    ".svg": "image/svg+xml",
    ".json": "application/json; charset=utf-8",
}


@app.api_route("/prototype/shared/{name}", **ASSET)
async def prototype_shared(name: str) -> FileResponse:
    media_type = _PROTOTYPE_SHARED_MEDIA_TYPES.get(Path(name).suffix)
    if not media_type or not _PROTOTYPE_SHARED_NAME_RE.match(name):
        raise HTTPException(404, "not found")
    folder = (STATIC_DIR / "prototype" / "shared").resolve()
    path = (folder / name).resolve()
    if path.parent != folder or not path.is_file():
        raise HTTPException(404, "not found")
    return FileResponse(path, media_type=media_type)


@app.api_route("/health", methods=["GET", "HEAD"], response_class=PlainTextResponse)
async def health() -> str:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    return "ok"


# ── API ──────────────────────────────────────────────────────────────────────

@app.get("/api/responses/{audience}/{rid}")
async def read_one(audience: str, rid: str, x_share_key: str | None = Header(default=None)) -> Response:
    require_share(x_share_key)
    p = _path(audience, rid)
    if not p.exists():
        raise HTTPException(404, "no answers saved yet")
    return Response(p.read_text(encoding="utf-8"), media_type="application/json")


def _write_record(audience: str, rid: str, record: dict, source: str) -> dict:
    p = _path(audience, rid)
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    existing = {}
    if p.exists():
        try:
            existing = json.loads(p.read_text(encoding="utf-8"))
        except ValueError:
            existing = {}
    record["id"] = rid
    # The latest link wins: someone who answered through one link and edits
    # through another is counted under the one they used last.
    record["source"] = source
    record["firstSeenAt"] = existing.get("firstSeenAt", now)
    record["receivedAt"] = now
    tmp = p.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(record, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(p)
    return {"ok": True, "receivedAt": now}


# Registered before the generic route below so that "names" matches here and
# is validated as a NamesDoc rather than a ResponseDoc.
@app.put("/api/responses/names/{rid}")
async def write_names(
    rid: str, doc: NamesDoc, request: Request,
    x_share_key: str | None = Header(default=None),
) -> dict:
    source = require_share(x_share_key)
    rate_limit(request)
    return _write_record(NAMES_AUDIENCE, rid, doc.model_dump(), source)


@app.put("/api/responses/companies/{rid}")
async def write_companies(
    rid: str, doc: CompaniesDoc, request: Request,
    x_share_key: str | None = Header(default=None),
) -> dict:
    source = require_share(x_share_key)
    rate_limit(request)
    return _write_record(COMPANIES_AUDIENCE, rid, doc.model_dump(), source)


@app.put("/api/responses/{audience}/{rid}")
async def write_one(
    audience: str, rid: str, doc: ResponseDoc, request: Request,
    x_share_key: str | None = Header(default=None),
) -> dict:
    source = require_share(x_share_key)
    rate_limit(request)
    if doc.audience != audience:
        raise HTTPException(400, "audience mismatch")
    if audience == "round2" and doc.choice not in ROUND2_CHOICES:
        raise HTTPException(400, "choice (a, b, or both) is required")
    return _write_record(audience, rid, doc.model_dump(), source)


@app.get("/api/responses")
async def read_all(
    x_admin_key: str | None = Header(default=None), key: str | None = Query(default=None)
) -> JSONResponse:
    require_admin(x_admin_key, key)
    # Responses saved before labelled keys existed carry no source. They all
    # came through the one key there was, which is now the "group" key.
    return JSONResponse([{**d, "source": d.get("source") or LEGACY_SOURCE} for d in _load_all()])


def _cells(row: list) -> list:
    """A row for a CSV, with no answer in it that a spreadsheet would run.

    A cell beginning with one of these is a formula to Excel and its kin, and
    the answers are typed by whoever holds the link. The apostrophe makes it text.
    """
    return [
        "'" + v if isinstance(v, str) and v.startswith(("=", "+", "-", "@", "\t", "\r")) else v
        for v in row
    ]


@app.get("/api/export.csv")
async def export_csv(
    x_admin_key: str | None = Header(default=None), key: str | None = Query(default=None)
) -> Response:
    require_admin(x_admin_key, key)
    buf = io.StringIO()
    w = csv.writer(buf)
    # Round-one columns keep their original names and order so nothing that
    # already reads this file by position breaks; round-two columns are
    # appended at the end and left blank on round-one rows (and vice versa).
    w.writerow(["audience", "name", "received_at", *[f"rating_{c}" for c in CONCEPTS],
                "top_picks", *[f"comment_{c}" for c in CONCEPTS], "q1", "q2", "q3", "q4",
                "choice", *[f"rating_{k}" for k in ROUND2_RATINGS], "comment_a", "comment_b", "round2_change", "round2_wiki", "source"])
    # The names (#1257) and companies (#1328) documents have no place in these
    # columns and are left out; they are read through GET /api/responses and the
    # admin page, and the companies marks have their own CSV below.
    for d in _load_all():
        if d.get("audience") in (NAMES_AUDIENCE, COMPANIES_AUDIENCE):
            continue
        r, c, a = d.get("ratings", {}), d.get("comments", {}), d.get("answers", {})
        w.writerow(_cells([d.get("audience"), d.get("name"), d.get("receivedAt"),
                    *[r.get(k, "") for k in CONCEPTS], " ".join(d.get("top", [])),
                    *[c.get(k, "") for k in CONCEPTS], a.get("q1", ""), a.get("q2", ""), a.get("q3", ""), a.get("q4", ""),
                    d.get("choice") or "", *[r.get(k, "") for k in ROUND2_RATINGS],
                    c.get("a", ""), c.get("b", ""), a.get("change", ""), a.get("wiki", ""),
                    d.get("source") or LEGACY_SOURCE]))
    return Response(buf.getvalue(), media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": "attachment; filename=quest-board-feedback.csv"})


@app.get("/api/export-companies.csv")
async def export_companies_csv(
    x_admin_key: str | None = Header(default=None), key: str | None = Query(default=None)
) -> Response:
    """One row per trade a rater marked or wrote a note on (#1328)."""
    require_admin(x_admin_key, key)
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["rater", "source", "trade", "mark", "note", "received_at"])
    for d in _load_all():
        if d.get("audience") != COMPANIES_AUDIENCE:
            continue
        marks, notes = d.get("marks", {}), d.get("notes", {})
        # In the page's own order, so rows from different raters line up.
        for trade in COMPANY_TRADES:
            if trade in marks or notes.get(trade):
                w.writerow(_cells([d.get("name"), d.get("source") or LEGACY_SOURCE, trade,
                                   marks.get(trade, ""), notes.get(trade, ""), d.get("receivedAt")]))
    return Response(buf.getvalue(), media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": "attachment; filename=quest-board-companies.csv"})
