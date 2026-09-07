"""Quest Board redesign feedback site.

A deliberately small service: two static review pages (players, GMs) with a
form, an admin readout, and a JSON-file store. It exists so that beta testers
without accounts can answer, and so the owner (and Claude, over SSH) can read
the answers directly. Nothing here is part of Quest Board itself.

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
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, PlainTextResponse, Response
from pydantic import BaseModel, Field, field_validator

DATA_DIR = Path(os.environ.get("DATA_DIR", "/data"))
STATIC_DIR = Path(__file__).parent / "static"
SHARE_KEY = os.environ.get("SHARE_KEY", "")
ADMIN_KEY = os.environ.get("ADMIN_KEY", "")
AUDIENCES = ("players", "gms")
CONCEPTS = ("C0", "C1", "C2", "C3", "C4", "C5", "C6", "C7")
RID_RE = re.compile(r"^[a-z0-9]{6,40}$")

app = FastAPI(title="Quest Board feedback", docs_url=None, redoc_url=None, openapi_url=None)

CSP = (
    "default-src 'self'; script-src 'self' 'unsafe-inline'; "
    "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
    "font-src https://fonts.gstatic.com; img-src 'self' data:; connect-src 'self'; "
    "frame-ancestors 'none'; base-uri 'none'; form-action 'self'"
)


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
    def _ratings(cls, v: dict[str, int]) -> dict[str, int]:
        for k, n in v.items():
            if k not in CONCEPTS or not 1 <= int(n) <= 5:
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
    def _top(cls, v: list[str]) -> list[str]:
        if any(k not in CONCEPTS for k in v) or len(v) > 2:
            raise ValueError("bad top picks")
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


# GET and HEAD: link previewers and uptime checks probe with HEAD, and a 405
# there reads as a dead link in some clients.
PAGE = {"methods": ["GET", "HEAD"], "response_class": HTMLResponse}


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
    w.writerow(["audience", "name", "received_at", *[f"rating_{c}" for c in CONCEPTS],
                "top_picks", *[f"comment_{c}" for c in CONCEPTS], "q1", "q2", "q3", "q4"])
    for d in _load_all():
        r, c, a = d.get("ratings", {}), d.get("comments", {}), d.get("answers", {})
        w.writerow([d.get("audience"), d.get("name"), d.get("receivedAt"),
                    *[r.get(k, "") for k in CONCEPTS], " ".join(d.get("top", [])),
                    *[c.get(k, "") for k in CONCEPTS], a.get("q1", ""), a.get("q2", ""), a.get("q3", ""), a.get("q4", "")])
    return Response(buf.getvalue(), media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": "attachment; filename=quest-board-feedback.csv"})
