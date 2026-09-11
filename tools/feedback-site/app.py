"""Quest Board redesign feedback site.

A deliberately small service: static review pages (round one's players and
GMs concept pages; round two's two full-scale mockups plus a short reaction
form) with an admin readout and a JSON-file store. It exists so that beta
testers without accounts can answer, and so the owner (and Claude, over SSH)
can read the answers directly. Nothing here is part of Quest Board itself.

Keys, both from the environment:

- ``SHARE_KEY`` rides on the links given to testers (``?k=…``). It gates
  writing. Without it the pages still render, but cannot save.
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
from pydantic import BaseModel, Field, ValidationInfo, field_validator

DATA_DIR = Path(os.environ.get("DATA_DIR", "/data"))
STATIC_DIR = Path(__file__).parent / "static"
SHARE_KEY = os.environ.get("SHARE_KEY", "")
ADMIN_KEY = os.environ.get("ADMIN_KEY", "")
AUDIENCES = ("players", "gms", "round2")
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
    title="Quest Board feedback",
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


# A trailing slash must not bounce the reader out of the site. The app is
# served behind a proxy that strips /feedback before the request arrives, so
# Starlette's own slash redirect builds its Location from the stripped path and
# sends /feedback/mockups/ to /mockups -- which on questboard-dev is the Quest
# Board app and its login page. Redirect with a *relative* Location instead:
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

def _check(key: str | None, expected: str, what: str) -> None:
    if not expected:
        raise HTTPException(503, f"{what} key is not configured on the server")
    if not key or not secrets.compare_digest(key, expected):
        raise HTTPException(403, f"{what} key is missing or wrong")


def require_share(key: str | None) -> None:
    _check(key, SHARE_KEY, "Share")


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
    updatedAt: str | None = None
    version: int = 2

    @field_validator("audience")
    @classmethod
    def _aud(cls, v: str) -> str:
        if v not in AUDIENCES:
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


@app.put("/api/responses/{audience}/{rid}")
async def write_one(
    audience: str, rid: str, doc: ResponseDoc, request: Request,
    x_share_key: str | None = Header(default=None),
) -> dict:
    require_share(x_share_key)
    rate_limit(request)
    if doc.audience != audience:
        raise HTTPException(400, "audience mismatch")
    if audience == "round2" and doc.choice not in ROUND2_CHOICES:
        raise HTTPException(400, "choice (a, b, or both) is required")
    p = _path(audience, rid)
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    existing = {}
    if p.exists():
        try:
            existing = json.loads(p.read_text(encoding="utf-8"))
        except ValueError:
            existing = {}
    record = doc.model_dump()
    record["id"] = rid
    record["firstSeenAt"] = existing.get("firstSeenAt", now)
    record["receivedAt"] = now
    tmp = p.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(record, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(p)
    return {"ok": True, "receivedAt": now}


@app.get("/api/responses")
async def read_all(
    x_admin_key: str | None = Header(default=None), key: str | None = Query(default=None)
) -> JSONResponse:
    require_admin(x_admin_key, key)
    return JSONResponse(_load_all())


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
                "choice", *[f"rating_{k}" for k in ROUND2_RATINGS], "comment_a", "comment_b", "round2_change", "round2_wiki"])
    for d in _load_all():
        r, c, a = d.get("ratings", {}), d.get("comments", {}), d.get("answers", {})
        w.writerow([d.get("audience"), d.get("name"), d.get("receivedAt"),
                    *[r.get(k, "") for k in CONCEPTS], " ".join(d.get("top", [])),
                    *[c.get(k, "") for k in CONCEPTS], a.get("q1", ""), a.get("q2", ""), a.get("q3", ""), a.get("q4", ""),
                    d.get("choice") or "", *[r.get(k, "") for k in ROUND2_RATINGS],
                    c.get("a", ""), c.get("b", ""), a.get("change", ""), a.get("wiki", "")])
    return Response(buf.getvalue(), media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": "attachment; filename=quest-board-feedback.csv"})
