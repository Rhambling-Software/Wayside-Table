"""The Foundry connection: pairing, tokens, holder election, status, the socket (#5, #6).

Contract: ``docs/design/foundry-connection.md``. Read it before changing a
message, a Redis key, a close code or a timing here.

Three rules this module keeps:

* **The token is a secret.** ``secrets.token_urlsafe(32)``, stored only as its
  sha256 hex, found by hash lookup, never logged, and sent exactly once, in the
  ``paired`` frame. Nothing else in this module returns or logs it.
* **No frame contents in logs.** A frame carries a token or a pairing code.
  Only a message's ``type`` may be logged, and only at debug level.
* **Redis is DB 0** through :mod:`app.redis_pool`; DB 1 and 2 are Celery's.

The socket's behaviour lives in :class:`FoundrySession`, which is driven by any
object with ``receive_text()``, ``send_text()`` and ``close(code, reason)``, a
Redis client and a session factory, so the tests need no network. Its timings
are a :class:`Timings` value for the same reason.
"""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import io
import json
import logging
import secrets
import uuid
import zipfile
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Protocol
from urllib.parse import urlparse

from redis.exceptions import RedisError
from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.websockets import WebSocketDisconnect

from app import redis_pool
from app.models.campaign import Campaign, CampaignMember, MemberRole
from app.models.foundry import FoundryToken, FoundryWorld
from app.models.user import User
from app.foundry.adapters import foundry_system_id
from app.services import (
    foundry_clock,
    foundry_handouts,
    foundry_members,
    foundry_play,
    foundry_push,
    foundry_scenes,
    foundry_sheets,
    turns_service,
)
from app.version import APP_VERSION

logger = logging.getLogger(__name__)

# ── Constants from the contract ──────────────────────────────────────────────

PAIR_ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"
PAIR_CODE_LENGTH = 8
PAIR_CODE_TTL_SECONDS = 600
MAX_FRAME_BYTES = 64 * 1024
GM_ROLE = 4

CLOSE_PROTOCOL = 4400
CLOSE_UNPAIRED = 4401
CLOSE_NOT_GM = 4403
CLOSE_OTHER_WORLD = 4409
CLOSE_TOO_BIG = 1009
CLOSE_GOING_AWAY = 1001
CLOSE_SERVER_ERROR = 1011

MSG_BAD_CODE = "That code didn't work. Make a new one in Wayside Table."
MSG_READ_ONLY = "This campaign is read-only for now."
MSG_UNPAIRED = "This world isn't paired with Wayside Table anymore. Pair it again from the campaign's settings."
MSG_NOT_GM = "Only a Gamemaster can connect this world to Wayside Table."


def pair_key(code: str) -> str:
    return f"qb:foundry:pair:{code}"


def holder_key(campaign_id: uuid.UUID | str) -> str:
    return f"qb:foundry:holder:{campaign_id}"


def standby_key(campaign_id: uuid.UUID | str) -> str:
    return f"qb:foundry:standby:{campaign_id}"


# Compare-and-set refresh and compare-and-delete release, on the holder's
# ``conn`` id. The key's value is JSON; ``cjson`` is built into Redis.
REFRESH_SCRIPT = (
    "local v = redis.call('GET', KEYS[1])\n"
    "if v then\n"
    "  local d = cjson.decode(v)\n"
    "  if d.conn == ARGV[1] then\n"
    "    redis.call('EXPIRE', KEYS[1], tonumber(ARGV[2]))\n"
    "    return 1\n"
    "  end\n"
    "end\n"
    "return 0\n"
)
RELEASE_SCRIPT = (
    "local v = redis.call('GET', KEYS[1])\n"
    "if v then\n"
    "  local d = cjson.decode(v)\n"
    "  if d.conn == ARGV[1] then\n"
    "    return redis.call('DEL', KEYS[1])\n"
    "  end\n"
    "end\n"
    "return 0\n"
)


def redis_client():
    """The Redis client (DB 0). A seam: tests replace this function."""
    return redis_pool.client()


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


# ── Tokens ───────────────────────────────────────────────────────────────────


def new_token() -> str:
    return secrets.token_urlsafe(32)


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


# ── Pairing codes ────────────────────────────────────────────────────────────


def normalise_code(raw: Any) -> str:
    """The module accepts a code with or without the dash, in any case."""
    if not isinstance(raw, str):
        return ""
    return raw.replace("-", "").replace(" ", "").upper()


def _display_code(code: str) -> str:
    return f"{code[:4]}-{code[4:]}"


async def create_pairing_code(
    redis, campaign_id: uuid.UUID, user_id: uuid.UUID
) -> tuple[str, datetime]:
    """A fresh single-use code, good for ten minutes. Older codes stay valid."""
    payload = json.dumps({"campaign_id": str(campaign_id), "user_id": str(user_id)})
    for _ in range(10):
        code = "".join(secrets.choice(PAIR_ALPHABET) for _ in range(PAIR_CODE_LENGTH))
        if await redis.set(pair_key(code), payload, nx=True, ex=PAIR_CODE_TTL_SECONDS):
            expires = _utcnow() + timedelta(seconds=PAIR_CODE_TTL_SECONDS)
            return _display_code(code), expires
    raise RuntimeError("could not allocate a pairing code")


async def consume_pairing_code(redis, raw_code: Any) -> dict | None:
    """Spend a code (once). ``None`` when it is wrong, used or expired."""
    code = normalise_code(raw_code)
    if len(code) != PAIR_CODE_LENGTH or any(c not in PAIR_ALPHABET for c in code):
        return None
    value = await redis.getdel(pair_key(code))
    if value is None:
        return None
    if isinstance(value, bytes):
        value = value.decode()
    try:
        data = json.loads(value)
        return {
            "campaign_id": uuid.UUID(data["campaign_id"]),
            "user_id": uuid.UUID(data["user_id"]),
        }
    except (ValueError, KeyError, TypeError):
        return None


# ── Worlds and tokens (database) ─────────────────────────────────────────────


async def revoke_token(db: AsyncSession, token: FoundryToken) -> None:
    token.revoked_at = _utcnow()
    await db.flush()


async def unpair_world(db: AsyncSession, campaign_id: uuid.UUID) -> None:
    """Delete the campaign's world; its tokens go with it (ON DELETE CASCADE).
    Open sockets notice at their next heartbeat and close with 4401."""
    await db.execute(
        delete(FoundryWorld).where(FoundryWorld.campaign_id == campaign_id)
    )
    # What was waiting for this world is not for the next one (links go with
    # the world, by cascade).
    await foundry_push.cancel_all_for_unpair(db, campaign_id, _utcnow())
    # Its scenes were paired with the old world's maps (#1776).
    await foundry_scenes.clear_pairings(db, campaign_id)
    # The characters' links to the old world's actors (its snapshot cascades).
    await foundry_members.clear_links(db, campaign_id)
    # A combat it was running has nobody left to end it (#1640).
    await turns_service.end_foundry_fights(db, campaign_id)
    await db.flush()


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value else None


def _parse_holder(raw: Any) -> dict | None:
    if raw is None:
        return None
    if isinstance(raw, bytes):
        raw = raw.decode()
    try:
        data = json.loads(raw)
    except (ValueError, TypeError):
        return None
    return data if isinstance(data, dict) else None


async def _live_session(db: AsyncSession, redis, campaign_id: uuid.UUID) -> dict | None:
    live = await foundry_push.live_session(db, redis, campaign_id)
    return {"number": live.number} if live is not None else None


async def build_status(
    db: AsyncSession, redis, campaign_id: uuid.UUID, *, can_unpair: bool
) -> dict:
    """The body of ``GET /api/campaigns/{id}/foundry``. Holds no token."""
    world = (
        await db.execute(
            select(FoundryWorld).where(FoundryWorld.campaign_id == campaign_id)
        )
    ).scalar_one_or_none()

    gms: list[dict] = []
    if world is not None:
        rows = (
            await db.execute(
                select(FoundryToken, User)
                .outerjoin(User, User.id == FoundryToken.paired_by_user_id)
                .where(
                    FoundryToken.world_id == world.id,
                    FoundryToken.revoked_at.is_(None),
                )
                .order_by(FoundryToken.created_at, FoundryToken.id)
            )
        ).all()
        for token, paired_by in rows:
            gms.append(
                {
                    "id": str(token.id),
                    "foundry_user_name": token.foundry_user_name,
                    "paired_by": (
                        {
                            "id": str(paired_by.id),
                            "display_name": paired_by.effective_display_name,
                        }
                        if paired_by is not None
                        else None
                    ),
                    "created_at": _iso(token.created_at),
                    "last_seen_at": _iso(token.last_seen_at),
                }
            )

    holder = None
    standby = 0
    try:
        holder = _parse_holder(await redis.get(holder_key(campaign_id)))
        standby = int(await redis.scard(standby_key(campaign_id)) or 0)
    except RedisError:
        logger.warning("Foundry status: Redis unavailable; reporting not connected")
        holder, standby = None, 0

    return {
        "world": (
            {
                "world_id": world.world_id,
                "world_title": world.world_title,
                "system_id": world.system_id,
                "system_version": world.system_version,
                "core_version": world.core_version,
                "module_version": world.module_version,
                "paired_at": _iso(world.paired_at),
                "last_seen_at": _iso(world.last_seen_at),
            }
            if world is not None
            else None
        ),
        "link": {
            "state": "connected" if holder else "not_connected",
            "holder": (
                {
                    "foundry_user_name": holder.get("foundry_user_name"),
                    "since": holder.get("since"),
                }
                if holder
                else None
            ),
            "standby": standby,
        },
        "gms": gms,
        # "Send to the live scene" (D384, #152): set only while a session is
        # being played and a GM's Foundry is connected.
        "live_session": await _live_session(db, redis, campaign_id),
        "module": {"manifest_url": manifest_url(), "version": APP_VERSION},
        "can_unpair": can_unpair,
        **await foundry_push.status_extras(db, campaign_id),
    }


# ── The module: manifest and zip ─────────────────────────────────────────────

MODULE_DIR = Path(__file__).resolve().parent.parent / "foundry" / "module"

_zip_cache: dict[tuple[str, str, str], bytes] = {}


def _app_url() -> str:
    from app.config import settings

    return settings.app_url.rstrip("/")


def manifest_url() -> str:
    return f"{_app_url()}/api/foundry/module.json"


def socket_url() -> str:
    parsed = urlparse(_app_url())
    scheme = "wss" if parsed.scheme == "https" else "ws"
    return f"{scheme}://{parsed.netloc}/api/foundry/ws"


def build_manifest() -> dict:
    base = _app_url()
    return {
        "id": "quest-board",
        "title": "Wayside Table",
        "description": "Connects this world to your Wayside Table campaign.",
        "version": APP_VERSION,
        "compatibility": {"minimum": "14", "verified": "14.369", "maximum": "14"},
        "url": base,
        "manifest": f"{base}/api/foundry/module.json",
        "download": f"{base}/api/foundry/quest-board.zip",
        # The module's socket channel: a player's bookmark reaches the holder.
        "socket": True,
        "esmodules": ["scripts/main.js"],
        "styles": ["styles/quest-board.css"],
        "languages": [{"lang": "en", "name": "English", "path": "lang/en.json"}],
    }


def build_config_js() -> str:
    return (
        f"export const QB = {{ server: {json.dumps(socket_url())}, "
        f"origin: {json.dumps(_app_url())}, "
        f"version: {json.dumps(APP_VERSION)} }};\n"
    )


_GENERATED = {"module.json", "scripts/config.js"}


def build_module_zip() -> bytes:
    """The module directory plus the generated manifest and config. Cached per
    process; ``tests/`` folders and dotfiles are left out."""
    key = (_app_url(), APP_VERSION, str(MODULE_DIR))
    cached = _zip_cache.get(key)
    if cached is not None:
        return cached

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        if MODULE_DIR.is_dir():
            for path in sorted(MODULE_DIR.rglob("*")):
                if not path.is_file():
                    continue
                rel = path.relative_to(MODULE_DIR)
                if any(
                    p == "tests" or p.startswith(".") or p == "__pycache__"
                    for p in rel.parts
                ):
                    continue
                name = rel.as_posix()
                if name in _GENERATED:
                    continue
                zf.write(path, name)
        zf.writestr("module.json", json.dumps(build_manifest(), indent=2))
        zf.writestr("scripts/config.js", build_config_js())
    data = buf.getvalue()
    _zip_cache.clear()
    _zip_cache[key] = data
    return data


def clear_zip_cache() -> None:
    _zip_cache.clear()


# ── The socket session ───────────────────────────────────────────────────────


class SocketLike(Protocol):
    async def receive_text(self) -> str: ...
    async def send_text(self, data: str) -> None: ...
    async def close(self, code: int = 1000, reason: str | None = None) -> None: ...


@dataclass(frozen=True)
class Timings:
    first_message: float = 10.0
    heartbeat: float = 10.0
    takeover_poll: float = 2.0
    ping: float = 30.0
    holder_ttl: int = 30
    standby_ttl: int = 30
    touch_interval: float = 60.0
    #: A sent command with no result in this long goes back to the queue.
    command_timeout: float = foundry_push.SENT_TIMEOUT_SECONDS


class _Close(Exception):
    def __init__(self, code: int, reason: str = "") -> None:
        self.code = code
        self.reason = reason


class _Gone(Exception):
    """The peer went away; nothing more to send."""


@dataclass
class _Ident:
    campaign_id: uuid.UUID
    token_id: uuid.UUID
    user_name: str


def _text(value: Any, limit: int = 200) -> str:
    return value[:limit] if isinstance(value, str) else ""


class FoundrySession:
    """One module connection, from its first frame to its close."""

    def __init__(
        self,
        ws: SocketLike,
        *,
        session_factory: Callable[[], Any],
        redis,
        timings: Timings | None = None,
        now: Callable[[], datetime] = _utcnow,
        origin: str | None = None,
    ) -> None:
        self.ws = ws
        self._session_factory = session_factory
        self.redis = redis
        self.t = timings or Timings()
        self._now = now
        self.origin = origin
        self.conn = uuid.uuid4().hex
        self.is_holder = False
        self._ident: _Ident | None = None
        self._db_lock = asyncio.Lock()
        # Commands this session has sent (the only ones it may take a result for).
        self._sent: set[str] = set()
        self._wake = asyncio.Event()
        # Database work in flight, shielded from cancellation (see ``_shield``).
        self._pending: set[asyncio.Future] = set()
        # Set by a fresh pairing; the holder's browser whispers it once.
        self._pending_paired: str | None = None
        # What this holder was last told about capturing play events: True after
        # ``events``, False after ``events_off``, None before either.
        self._play_on: bool | None = None

    # -- plumbing -------------------------------------------------------------

    @contextlib.asynccontextmanager
    async def _db(self):
        # One connection serves the receiver, heartbeat and takeover tasks.
        async with self._db_lock:
            async with self._session_factory() as session:
                yield session

    async def _recv(self) -> str:
        try:
            text = await self.ws.receive_text()
        except WebSocketDisconnect:
            raise _Gone()
        except Exception:
            # A binary frame, or a transport error: not our protocol.
            raise _Close(CLOSE_PROTOCOL, "Text frames only.")
        if len(text.encode("utf-8")) > MAX_FRAME_BYTES:
            raise _Close(CLOSE_TOO_BIG, "Frame too large.")
        return text

    async def _send(self, obj: dict) -> None:
        try:
            await self.ws.send_text(json.dumps(obj))
        except Exception:
            raise _Gone()

    async def _reject(self, code: str, message: str, close_code: int) -> None:
        await self._send({"type": "error", "code": code, "message": message})
        raise _Close(close_code, code)

    async def _shield(self, coro):
        """Run database work that a closing session must not interrupt: a task
        cancelled in the middle of a query leaves its connection unusable, and a
        claim that committed must reach ``_sent`` so that closing requeues it.
        ``_cleanup`` waits for whatever is still running."""
        task = asyncio.ensure_future(coro)
        self._pending.add(task)
        task.add_done_callback(self._pending.discard)
        return await asyncio.shield(task)

    @staticmethod
    def _parse(raw: str) -> dict:
        try:
            msg = json.loads(raw)
        except ValueError:
            raise _Close(CLOSE_PROTOCOL, "Not JSON.")
        if not isinstance(msg, dict) or not isinstance(msg.get("type"), str):
            raise _Close(CLOSE_PROTOCOL, "Not a message.")
        return msg

    async def _close(self, code: int, reason: str) -> None:
        with contextlib.suppress(Exception):
            await self.ws.close(code=code, reason=reason)

    # -- entry point ----------------------------------------------------------

    async def run(self) -> None:
        try:
            try:
                raw = await asyncio.wait_for(self._recv(), self.t.first_message)
            except asyncio.TimeoutError:
                raise _Close(CLOSE_PROTOCOL, "No first message.")
            msg = self._parse(raw)
            kind = msg["type"]
            if kind == "pair":
                ident = await self._pair(msg)
            elif kind == "hello":
                ident = await self._hello(msg)
            else:
                raise _Close(CLOSE_PROTOCOL, "Expected pair or hello.")
            self._ident = ident
            await self._serve(ident)
        except _Close as c:
            await self._close(c.code, c.reason)
        except _Gone:
            pass
        except asyncio.CancelledError:
            await self._close(CLOSE_GOING_AWAY, "Server going away.")
            raise
        except Exception:
            logger.exception("Foundry socket failed")
            await self._close(CLOSE_SERVER_ERROR, "Server error.")
        finally:
            await self._cleanup()

    # -- first message --------------------------------------------------------

    def _identity(self, msg: dict) -> tuple[dict, dict, str]:
        world, user = msg.get("world"), msg.get("user")
        if not isinstance(world, dict) or not isinstance(user, dict):
            raise _Close(CLOSE_PROTOCOL, "Missing world or user.")
        w = {
            "id": _text(world.get("id")),
            "title": _text(world.get("title")),
            "system_id": _text(world.get("system_id")),
            "system_version": _text(world.get("system_version")),
            "core_version": _text(world.get("core_version")),
        }
        u = {
            "id": _text(user.get("id")),
            "name": _text(user.get("name")),
            "role": user.get("role"),
        }
        if not w["id"] or not u["id"]:
            raise _Close(CLOSE_PROTOCOL, "Missing world or user id.")
        return w, u, _text(msg.get("module_version"))

    async def _pair(self, msg: dict) -> _Ident:
        world, user, module_version = self._identity(msg)
        # Role first, so a player's attempt does not spend the code.
        if user["role"] != GM_ROLE:
            raise _Close(CLOSE_NOT_GM, MSG_NOT_GM)

        spent = await consume_pairing_code(self.redis, msg.get("code"))
        if spent is None:
            await self._reject("bad_code", MSG_BAD_CODE, CLOSE_UNPAIRED)

        token = new_token()
        bad = False
        other_title: str | None = None
        ident: _Ident | None = None
        campaign_name = ""
        async with self._db() as db:
            campaign = await db.get(Campaign, spent["campaign_id"])
            read_only = campaign is not None and campaign.read_only_since is not None
            still_gm = False
            if campaign is not None and campaign.deleted_at is None and not read_only:
                still_gm = (
                    await db.execute(
                        select(CampaignMember).where(
                            CampaignMember.campaign_id == campaign.id,
                            CampaignMember.user_id == spent["user_id"],
                            CampaignMember.role == MemberRole.gm,
                        )
                    )
                ).scalar_one_or_none() is not None
            if not still_gm:
                bad = True
            else:
                now = self._now()
                paired_world = select(FoundryWorld).where(
                    FoundryWorld.campaign_id == campaign.id
                )
                existing = (await db.execute(paired_world)).scalar_one_or_none()
                if existing is None:
                    try:
                        async with db.begin_nested():
                            existing = FoundryWorld(
                                campaign_id=campaign.id,
                                world_id=world["id"],
                                world_title=world["title"],
                                system_id=world["system_id"],
                                system_version=world["system_version"],
                                core_version=world["core_version"],
                                module_version=module_version,
                                paired_at=now,
                                paired_by_user_id=spent["user_id"],
                            )
                            db.add(existing)
                    except IntegrityError:
                        # Another GM paired the campaign in the same moment.
                        existing = (await db.execute(paired_world)).scalar_one()
                if existing.world_id != world["id"]:
                    other_title = existing.world_title
                else:
                    other_title = None
                    self._apply_world(existing, world, module_version)
                    # The origin is bound here, by a GM's pairing code, and
                    # nowhere else (#1428): a later socket cannot move it.
                    bound = foundry_members.socket_origin(self.origin)
                    existing.origin = bound[0] if bound else None
                    # An administrator's local-network approval was for the
                    # world as it was paired then; pairing again starts over.
                    existing.local_network_trusted_at = None
                    existing.local_network_trusted_by_id = None
                    existing.local_network_trusted_origin = None
                    # Re-pairing replaces the same Foundry user's earlier token
                    # only when this code's user made it, or owns the campaign.
                    # foundry_user_id is client-supplied, so it must never let
                    # one GM knock out a colleague's pairing.
                    replace = FoundryToken.world_id == existing.id
                    replace = (
                        replace
                        & (FoundryToken.foundry_user_id == user["id"])
                        & FoundryToken.revoked_at.is_(None)
                    )
                    if campaign.owner_id != spent["user_id"]:
                        replace = replace & (
                            FoundryToken.paired_by_user_id == spent["user_id"]
                        )
                    await db.execute(delete(FoundryToken).where(replace))
                    row = FoundryToken(
                        world_id=existing.id,
                        campaign_id=campaign.id,
                        token_hash=hash_token(token),
                        foundry_user_id=user["id"],
                        foundry_user_name=user["name"],
                        paired_by_user_id=spent["user_id"],
                        created_at=now,
                        last_seen_at=now,
                    )
                    existing.last_seen_at = now
                    db.add(row)
                    await db.flush()
                    await db.commit()
                    ident = _Ident(campaign.id, row.id, user["name"])
                    campaign_name = campaign.name
        if bad:
            why = MSG_READ_ONLY if read_only else MSG_BAD_CODE
            await self._reject("bad_code", why, CLOSE_UNPAIRED)
        if other_title is not None:
            await self._reject(
                "other_world", _other_world_message(other_title), CLOSE_OTHER_WORLD
            )

        assert ident is not None
        self._pending_paired = campaign_name
        # The one place the token leaves this process.
        await self._send(
            {
                "type": "paired",
                "token": token,
                "campaign": {"id": str(ident.campaign_id), "name": campaign_name},
            }
        )
        return ident

    @staticmethod
    def _apply_world(row: FoundryWorld, world: dict, module_version: str) -> None:
        row.world_title = world["title"]
        row.system_id = world["system_id"]
        row.system_version = world["system_version"]
        row.core_version = world["core_version"]
        row.module_version = module_version

    async def _hello(self, msg: dict) -> _Ident:
        world, user, module_version = self._identity(msg)
        # The same rule as pairing: only a Gamemaster holds a link.
        if user["role"] != GM_ROLE:
            raise _Close(CLOSE_NOT_GM, MSG_NOT_GM)
        token = msg.get("token")
        if not isinstance(token, str) or not token:
            await self._reject("unpaired", MSG_UNPAIRED, CLOSE_UNPAIRED)
        digest = hash_token(token)
        other_title: str | None = None
        ident: _Ident | None = None
        async with self._db() as db:
            row = (
                await db.execute(
                    select(FoundryToken, FoundryWorld, Campaign)
                    .join(FoundryWorld, FoundryWorld.id == FoundryToken.world_id)
                    .join(Campaign, Campaign.id == FoundryToken.campaign_id)
                    .where(
                        FoundryToken.token_hash == digest,
                        FoundryToken.revoked_at.is_(None),
                    )
                    .execution_options(populate_existing=True)
                )
            ).first()
            # A token is bound to the Foundry user it was made for.
            if row is not None and row[0].foundry_user_id != user["id"]:
                row = None
            if row is not None and not await _token_authorised(db, row[0], row[2]):
                row = None
            if row is not None:
                tok, w, _campaign = row
                if w.world_id != world["id"]:
                    other_title = w.world_title
                else:
                    self._apply_world(w, world, module_version)
                    if user["name"]:
                        tok.foundry_user_name = user["name"]
                    now = self._now()
                    tok.last_seen_at = now
                    w.last_seen_at = now
                    await db.commit()
                    ident = _Ident(tok.campaign_id, tok.id, tok.foundry_user_name)
        if row is None:
            await self._reject("unpaired", MSG_UNPAIRED, CLOSE_UNPAIRED)
        if other_title is not None:
            await self._reject(
                "other_world", _other_world_message(other_title), CLOSE_OTHER_WORLD
            )
        assert ident is not None
        return ident

    # -- holder election ------------------------------------------------------

    def _holder_value(self, ident: _Ident) -> str:
        return json.dumps(
            {
                "conn": self.conn,
                "token_id": str(ident.token_id),
                "foundry_user_name": ident.user_name,
                "since": self._now().isoformat(),
            }
        )

    async def _try_hold(self, ident: _Ident) -> bool:
        won = await self.redis.set(
            holder_key(ident.campaign_id),
            self._holder_value(ident),
            nx=True,
            ex=self.t.holder_ttl,
        )
        if won:
            self.is_holder = True
            await self.redis.srem(standby_key(ident.campaign_id), self.conn)
            self._wake.set()  # drain what waited while nobody held
            return True
        return False

    async def _enter_standby(self, ident: _Ident) -> None:
        self.is_holder = False
        self._play_on = None
        await self._requeue_mine(ident)
        held = _parse_holder(await self.redis.get(holder_key(ident.campaign_id))) or {}
        await self._send(
            {"type": "standby", "held_by": held.get("foundry_user_name") or ""}
        )
        await self._mark_standby(ident)

    async def _mark_standby(self, ident: _Ident) -> None:
        key = standby_key(ident.campaign_id)
        await self.redis.sadd(key, self.conn)
        await self.redis.expire(key, self.t.standby_ttl)

    async def _serve(self, ident: _Ident) -> None:
        if await self._try_hold(ident):
            await self._now_holder(ident)
        else:
            await self._enter_standby(ident)

        tasks = [
            asyncio.create_task(self._receiver(ident)),
            asyncio.create_task(self._heartbeat(ident)),
            asyncio.create_task(self._takeover(ident)),
            asyncio.create_task(self._delivery(ident)),
        ]
        foundry_push.HUB.register(ident.campaign_id, self)
        try:
            done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
            for task in done:
                task.result()  # re-raise _Close / _Gone
        finally:
            foundry_push.HUB.unregister(ident.campaign_id, self)
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)

    async def _receiver(self, ident: _Ident) -> None:
        while True:
            msg = self._parse(await self._recv())
            kind = msg["type"]
            if kind == "result":
                await self._on_result(ident, msg)
            elif kind == "progress":
                await self._on_progress(ident, msg)
            elif kind == "event":
                name = msg.get("name")
                if name == "actors":
                    await self._on_actors(ident, msg)
                elif name == "play":
                    await self._on_play(ident, msg)
                elif name == "combat":
                    await self._on_combat(ident, msg)
                elif name in ("scenes", "scene_activated"):
                    await self._on_scenes(ident, name, msg)
                elif name in ("clock", "handout_shown"):
                    await self._on_clock_or_handout(ident, name, msg)
                elif name == "portrait":
                    await self._on_portrait(ident, msg)
                elif name == "portrait_unavailable":
                    await self._on_portrait_unavailable(ident, msg)
                elif name in ("character_build", "character_play", "character_gone"):
                    await self._on_character(ident, name, msg)
                else:
                    # Stored by no one. The name only, never the data.
                    logger.info(
                        "Foundry event: name=%s",
                        name[:40] if isinstance(name, str) else "",
                    )
            elif kind != "pong":
                logger.debug("Foundry frame ignored: type=%s", kind[:40])

    # -- the command queue (docs/design/foundry-push.md) -----------------------

    def wake(self) -> None:
        """A nudge: something may be waiting for this campaign's holder."""
        self._wake.set()

    async def _delivery(self, ident: _Ident) -> None:  # also re-checks the token
        while True:
            await self._wake.wait()
            self._wake.clear()
            await self._drain(ident)

    async def _drain(self, ident: _Ident) -> None:
        """Holder only: fail what expired, requeue what got no answer, claim
        what is next, and send it."""
        claimed, revoked = await self._shield(self._claim(ident))
        if revoked:
            await self._unpaired()
        for row in claimed:
            await self._send(
                {
                    "type": "command",
                    "id": str(row.id),
                    "kind": row.kind,
                    "payload": row.payload,
                    "label": row.label,
                    "created_at": row.created_at.isoformat(),
                }
            )
        # A Refresh was asked for on some worker (docs/design/foundry-members.md).
        if self.is_holder and await foundry_members.take_want(
            self.redis, ident.campaign_id
        ):
            await self._ask_for_actors(ident)
            await self._send_watch(ident)
        # A session started or stopped being played (docs/design/foundry-play-record.md).
        # Checked on every drain, so a transition nobody nudged for costs one tick.
        if self.is_holder:
            nudged = await foundry_play.take_nudge(self.redis, ident.campaign_id)
            await self._sync_events(ident, force=nudged)

    async def _claim(self, ident: _Ident) -> tuple[list, bool]:
        claimed: list = []
        revoked = False
        async with self._db() as db:
            # Every drain, nudged or on the heartbeat, re-checks the token first:
            # a revoked or unpaired socket is sent nothing while it waits for
            # its next heartbeat to notice.
            tok = await self._authorised_token(db, ident)
            if tok is None:
                revoked = True
            elif self.is_holder:
                now = self._now()
                await foundry_push.expire_commands(db, now, ident.campaign_id)
                await foundry_push.requeue_commands(
                    db,
                    ident.campaign_id,
                    now,
                    stale_before=now - timedelta(seconds=self.t.command_timeout),
                )
                claimed = await foundry_push.claim_commands(
                    db, ident.campaign_id, now, world_id=tok.world_id
                )
                claimed = await foundry_push.freshen_claimed(
                    db, ident.campaign_id, claimed, now
                )
                claimed = await foundry_sheets.drop_stale_resets(
                    db, ident.campaign_id, claimed, now
                )
                await db.commit()
        for row in claimed:
            self._sent.add(str(row.id))
        return claimed, revoked

    async def _on_result(self, ident: _Ident, msg: dict) -> None:
        raw = msg.get("id")
        # Trusted only from the current holder, for a command it was sent.
        if not self.is_holder or not isinstance(raw, str) or raw not in self._sent:
            logger.debug("Foundry result ignored")
            return
        try:
            command_id = uuid.UUID(raw)
        except ValueError:
            return
        done = await self._shield(self._apply(ident, command_id, msg))
        self._sent.discard(raw)
        if done is not None:
            logger.info("Foundry command %s: %s", raw, done)
            self._wake.set()  # the in-flight cap may have room again

    async def _on_progress(self, ident: _Ident, msg: dict) -> None:
        """The module is still applying a command (a character can take a while,
        and Foundry may be asking the GM a question, D370): its answer is not
        overdue, so it is neither sent again nor failed (#1443). Trusted only
        from the holder, for a command it was sent."""
        raw = msg.get("id")
        if not self.is_holder or not isinstance(raw, str) or raw not in self._sent:
            return
        try:
            command_id = uuid.UUID(raw)
        except ValueError:
            return
        async with self._db() as db:
            await foundry_push.touch_command(
                db, ident.campaign_id, command_id, self._now()
            )
            await db.commit()

    async def _apply(self, ident: _Ident, command_id: uuid.UUID, msg: dict):
        async with self._db() as db:
            done = await foundry_push.apply_result(
                db, ident.campaign_id, command_id, msg, self._now()
            )
            await db.commit()
            return done.status if done is not None else None

    # -- the world's characters (docs/design/foundry-members.md) ---------------

    async def _member_fields(self, ident: _Ident) -> list:
        """The campaign's adapter's member fields, for this session's world; empty
        when there is no adapter, or it is for a different system."""
        try:
            async with self._db() as db:
                ready = await foundry_push.readiness(db, ident.campaign_id)
        except Exception:
            logger.warning("Foundry members: could not read the campaign's system")
            return []
        if ready.world is None or ready.mismatch:
            return []
        return foundry_members.fields_for(ready.adapter)

    async def _ask_for_actors(self, ident: _Ident) -> None:
        """Holder only: ask the module for the world's player characters."""
        if not self.is_holder:
            return
        frame = foundry_members.request_frame(await self._member_fields(ident))
        if frame is not None:
            await self._send(frame)

    async def _on_actors(self, ident: _Ident, msg: dict) -> None:
        # Trusted only from the current holder.
        if not self.is_holder:
            logger.debug("Foundry actors event ignored: not the holder")
            return
        try:
            stored = await self._shield(self._store_actors(ident, msg.get("data")))
        except Exception:  # noqa: BLE001 - a bad snapshot must not drop the socket
            # Raising here would close the connection, the module would
            # reconnect and send the same frame, and the campaign's link would
            # loop. Refuse it instead; never log the data.
            logger.warning("Foundry actors event could not be stored")
            return
        if stored is None:
            logger.info("Foundry actors event refused")
        else:
            logger.info("Foundry actors stored: count=%d linked=%d", *stored)

    async def _on_combat(self, ident: _Ident, msg: dict) -> None:
        """The world's combat (#1553, D398): becomes the turn order of the
        session being played. Trusted only from the current holder."""
        if not self.is_holder:
            logger.debug("Foundry combat event ignored: not the holder")
            return
        try:
            stored = await self._shield(self._store_combat(ident, msg.get("data")))
        except Exception:  # noqa: BLE001 - a bad frame must not drop the socket
            logger.warning("Foundry combat event could not be stored")
            return
        logger.info("Foundry combat: %s", stored)

    async def _store_combat(self, ident: _Ident, data: Any) -> str:
        async with self._db() as db:
            tok = await self._authorised_token(db, ident)
            if tok is None:
                return "refused"
            world = await db.get(FoundryWorld, tok.world_id)
            if world is None or world.campaign_id != ident.campaign_id:
                return "refused"
            report = turns_service.validate_combat(data)
            if report is None:
                return "refused"
            session = await foundry_play.playing_session(db, ident.campaign_id)
            if session is None:
                if report.get("ended"):
                    await turns_service.end_foundry_fights(db, ident.campaign_id)
                    await db.commit()
                    return "ended"
                return "no session being played"
            result = await turns_service.apply_foundry(db, session, report)
            await db.commit()
            return result

    async def _on_scenes(self, ident: _Ident, name: str, msg: dict) -> None:
        """The world's maps, or the map Foundry just activated (#689, D383).
        Trusted only from the current holder; stored, never acted on."""
        if not self.is_holder:
            logger.debug("Foundry scenes event ignored: not the holder")
            return
        try:
            stored = await self._shield(
                self._store_scenes(ident, name, msg.get("data"))
            )
        except Exception:  # noqa: BLE001 - a bad frame must not drop the socket
            logger.warning("Foundry scenes event could not be stored")
            return
        logger.info("Foundry %s: stored=%s", name, stored)

    async def _queue_recap(self, ident: _Ident) -> None:
        """The holder just connected: "Previously on..." for a session already in
        progress, once per session (D390). Never raises."""
        try:
            async with self._db() as db:
                await foundry_handouts.maybe_queue_recap(
                    db, self.redis, ident.campaign_id, now=self._now()
                )
        except Exception:  # noqa: BLE001 - the link must not drop for this
            logger.warning("Foundry recap could not be queued")

    async def _on_clock_or_handout(self, ident: _Ident, name: str, msg: dict) -> None:
        """The world's clock (D387), or something the GM showed the players in
        Foundry (D389). Trusted only from the current holder."""
        if not self.is_holder:
            logger.debug("Foundry %s event ignored: not the holder", name)
            return
        try:
            stored = await self._shield(
                self._store_clock_or_handout(ident, name, msg.get("data"))
            )
        except Exception:  # noqa: BLE001 - a bad frame must not drop the socket
            logger.warning("Foundry %s event could not be stored", name)
            return
        logger.info("Foundry %s: stored=%s", name, stored)

    async def _store_clock_or_handout(
        self, ident: _Ident, name: str, data: Any
    ) -> bool:
        async with self._db() as db:
            tok = await self._authorised_token(db, ident)
            if tok is None:
                return False
            world = await db.get(FoundryWorld, tok.world_id)
            if world is None or world.campaign_id != ident.campaign_id:
                return False
            if name == "clock":
                parsed = foundry_clock.validate_clock(data)
                if parsed is None:
                    return False
                await foundry_clock.store_report(db, world, *parsed, self._now())
                await db.commit()
                return True
            shown = foundry_handouts.validate_shown(data)
            if shown is None:
                return False
            added = await foundry_handouts.add_shown(
                db, ident.campaign_id, shown, self._now()
            )
            return added is not None

    async def _store_scenes(self, ident: _Ident, name: str, data: Any) -> bool:
        async with self._db() as db:
            tok = await self._authorised_token(db, ident)
            if tok is None:
                return False
            world = await db.get(FoundryWorld, tok.world_id)
            if world is None or world.campaign_id != ident.campaign_id:
                return False
            if name == "scenes":
                scenes = foundry_scenes.validate_scenes(data)
                if scenes is None:
                    return False
                await foundry_scenes.store_scenes(db, world, scenes)
            else:
                active = foundry_scenes.validate_activated(data)
                if active is None:
                    return False
                foundry_scenes.store_activated(world, active, self._now())
            await db.commit()
            return True

    async def _store_actors(self, ident: _Ident, data: Any) -> tuple[int, int] | None:
        async with self._db() as db:
            tok = await self._authorised_token(db, ident)
            if tok is None:
                return None
            ready = await foundry_push.readiness(db, ident.campaign_id)
            if ready.world is None or ready.world.id != tok.world_id or ready.mismatch:
                return None
            fields = foundry_members.fields_for(ready.adapter)
            if not fields:
                return None
            actors = foundry_members.validate_snapshot(data, {f.key for f in fields})
            if actors is None:
                return None
            linked = await foundry_members.store_snapshot(
                db,
                ident.campaign_id,
                tok.world_id,
                actors,
                self._now(),
                users=foundry_members.validate_users(data),
            )
            # Only the origin a GM's pairing recorded; the live header is
            # compared with it, never trusted on its own.
            jobs = await foundry_members.portrait_jobs(
                db, ident.campaign_id, actors, ready.world.origin, self.origin
            )
            charged_to = ready.world.paired_by_user_id
            # A module that can read the picture inside Foundry is asked for
            # it (#1494): a world behind a sign-in gives a fetch a login page.
            modern = foundry_members.module_sends_portraits(ready.world.module_version)
            await db.commit()
        await self._queue_portraits(
            ident.campaign_id, charged_to, jobs, ask=ident if modern else None
        )
        return len(actors), linked

    async def _queue_portraits(
        self,
        campaign_id: uuid.UUID,
        user_id: uuid.UUID | None,
        jobs: list,
        *,
        ask: _Ident | None = None,
    ) -> None:
        """Hand each portrait to the worker (#1428): the fetch is never made on
        the socket. With *ask*, the holder's module is asked to send it instead
        (#1494). A page already tried lately is not asked again, and each job
        is charged to the campaign's picture-fetch budget first; over it, the
        rest are skipped. Failures are logged without the address."""
        from app.enqueue import enqueue
        from app.services import media_limits
        from app.tasks.foundry_tasks import set_character_portrait

        for entry_id, url, host, document_id in jobs:
            try:
                fresh = await self.redis.set(
                    f"qb:foundry:portrait:{entry_id}",
                    "1",
                    nx=True,
                    ex=foundry_members.PORTRAIT_RETRY_SECONDS,
                )
                if fresh:
                    try:
                        await media_limits.charge_fetch(
                            campaign_id, user_id or campaign_id
                        )
                    except Exception:  # noqa: BLE001 - over budget or counter down
                        logger.info("Foundry portraits skipped: fetch budget")
                        return
                    if ask is not None:
                        await self._ask_portrait(ask, entry_id, document_id, url)
                        continue
                    await enqueue(
                        set_character_portrait,
                        str(campaign_id),
                        str(entry_id),
                        url,
                        host,
                    )
            except Exception:  # noqa: BLE001 - a portrait is never worth the socket
                logger.warning("Foundry portrait could not be queued")

    # -- a portrait the module sends (#1494) ------------------------------------

    async def _ask_portrait(
        self,
        ident: _Ident,
        entry_id: uuid.UUID,
        document_id: str,
        url: str,
    ) -> None:
        """Ask the holder's module for one actor's picture. The request is
        remembered under a random token for ``PORTRAIT_ASK_SECONDS``: a
        ``portrait`` event is accepted only as the answer to it, so a module
        cannot push pictures nobody asked for."""
        if not self.is_holder:
            return
        token = secrets.token_urlsafe(24)
        await self.redis.set(
            foundry_members.portrait_ask_key(ident.campaign_id, document_id),
            json.dumps(
                {
                    "entry_id": str(entry_id),
                    "url": url,
                    "token": token,
                    "token_id": str(ident.token_id),
                }
            ),
            ex=foundry_members.PORTRAIT_ASK_SECONDS,
        )
        await self._send(
            foundry_members.portrait_request_frame(document_id, token, url)
        )

    async def _take_ask(
        self, ident: _Ident, data: Any, *, echo_url: bool = False
    ) -> dict | None:
        """The pending request a ``portrait`` or ``portrait_unavailable``
        event answers, consumed; None unless it is this campaign's, asked of
        this session's token, and the event carries its token. With
        *echo_url*, the event must also name the exact address asked for: the
        picture stored is the one the recorded source names."""
        ids = foundry_members.portrait_reply_ids(data)
        if ids is None:
            return None
        document_id, token = ids
        key = foundry_members.portrait_ask_key(ident.campaign_id, document_id)
        raw = await self.redis.get(key)
        if raw is None:
            return None
        try:
            ask = json.loads(raw)
        except ValueError:
            return None
        if not isinstance(ask, dict) or not secrets.compare_digest(
            str(ask.get("token", "")), token
        ):
            return None
        if ask.get("token_id") != str(ident.token_id):
            return None
        if echo_url and (
            not isinstance(data.get("url"), str) or data["url"] != ask.get("url")
        ):
            return None
        # Consumed only once it matched: a wrong guess cannot cancel the ask.
        await self.redis.delete(key)
        ask["document_id"] = document_id
        return ask

    async def _on_portrait(self, ident: _Ident, msg: dict) -> None:
        # Trusted only from the current holder, as the answer to its request.
        if not self.is_holder:
            logger.debug("Foundry portrait ignored: not the holder")
            return
        data = msg.get("data")
        try:
            ask = await self._take_ask(ident, data, echo_url=True)
            if ask is None:
                logger.info("Foundry portrait refused: not asked for")
                return
            picture = foundry_members.read_portrait_bytes(data)
            if picture is None:
                logger.info("Foundry portrait refused: not a usable picture")
                return
            if not await self._shield(self._portrait_allowed(ident)):
                logger.info("Foundry portrait refused: not authorised")
                return
            from app.enqueue import enqueue
            from app.tasks.foundry_tasks import store_character_portrait

            await enqueue(
                store_character_portrait,
                str(ident.campaign_id),
                ask["entry_id"],
                ask["document_id"],
                data["data"],
                ask["url"],
            )
        except Exception:  # noqa: BLE001 - a portrait is never worth the socket
            logger.warning("Foundry portrait could not be stored")

    async def _portrait_allowed(self, ident: _Ident) -> bool:
        """The session's token still works and is for the paired world."""
        async with self._db() as db:
            tok = await self._authorised_token(db, ident)
            if tok is None:
                return False
            world = await db.scalar(
                select(FoundryWorld.id).where(
                    FoundryWorld.campaign_id == ident.campaign_id
                )
            )
            return world is not None and world == tok.world_id

    async def _on_portrait_unavailable(self, ident: _Ident, msg: dict) -> None:
        """The module sent no picture, and says why. The page is tried again
        after ``PORTRAIT_RETRY_SECONDS``, as a failed fetch is."""
        if not self.is_holder:
            return
        data = msg.get("data")
        try:
            if await self._take_ask(ident, data) is None:
                return
        except Exception:  # noqa: BLE001
            return
        reason = data.get("reason") if isinstance(data, dict) else None
        logger.info(
            "Foundry portrait not sent: %s",
            reason if reason in foundry_members.PORTRAIT_UNAVAILABLE else "other",
        )

    # -- character sheets (docs/design/foundry-sheets.md) ----------------------

    async def _read_watch(self, ident: _Ident) -> dict | None:
        async with self._db() as db:
            ready = await foundry_push.readiness(db, ident.campaign_id)
            if (
                ready.world is None
                or ready.mismatch
                or foundry_sheets.module_for(ready.system_key) is None
                or ready.world.system_id != foundry_system_id(ready.system_key)
                or not foundry_sheets.module_ok(
                    ready.world.module_version, ready.system_key
                )
            ):
                return None
            ids = await foundry_sheets.watched_ids(db, ident.campaign_id)
            return foundry_sheets.watch_frame(True, ids, ready.system_key)

    async def _send_watch(self, ident: _Ident) -> None:
        """Holder only: tell the module which linked actors to watch and which
        paths to read. Sent when it becomes the holder and on a Refresh."""
        if not self.is_holder:
            return
        try:
            frame = await self._shield(self._read_watch(ident))
        except Exception:  # noqa: BLE001 - asked again on the next trigger
            logger.warning("Foundry sheets: could not read the linked characters")
            return
        if frame is not None:
            await self._send(frame)

    async def _on_character(self, ident: _Ident, name: str, msg: dict) -> None:
        # Trusted only from the current holder.
        if not self.is_holder:
            logger.debug("Foundry character event ignored: not the holder")
            return
        try:
            stored = await self._shield(
                self._store_character(ident, name, msg.get("data"))
            )
        except Exception:  # noqa: BLE001 - a bad frame must not drop the socket
            logger.warning("Foundry character event could not be stored")
            return
        logger.info("Foundry %s: stored=%s", name, stored)

    async def _store_character(self, ident: _Ident, name: str, data: Any):
        async with self._db() as db:
            tok = await self._authorised_token(db, ident)
            if tok is None:
                return None
            ready = await foundry_push.readiness(db, ident.campaign_id)
            if (
                ready.world is None
                or ready.world.id != tok.world_id
                or ready.mismatch
                or foundry_sheets.module_for(ready.system_key) is None
                or ready.world.system_id != foundry_system_id(ready.system_key)
            ):
                return None
            now = self._now()
            if name == "character_build":
                out = await foundry_sheets.store_build(
                    db,
                    ident.campaign_id,
                    tok.world_id,
                    data,
                    now,
                    system_key=ready.system_key,
                )
            elif name == "character_play":
                received, written = await foundry_sheets.apply_play(
                    db,
                    ident.campaign_id,
                    tok.world_id,
                    data,
                    now,
                    system_key=ready.system_key,
                )
                out = f"{received}/{written}"
            else:  # character_gone
                out = None
                gone = data.get("id") if isinstance(data, dict) else None
                if isinstance(gone, str):
                    await foundry_members.actor_gone(db, tok.world_id, gone)
            await db.commit()
            return out

    # -- the play record (docs/design/foundry-play-record.md) ------------------

    async def _read_play_state(self, ident: _Ident) -> tuple[bool, Any]:
        """(is a session being played, the campaign's adapter). Shielded by the
        caller: a task cancelled mid-query would leave its connection unusable."""
        async with self._db() as db:
            ready = await foundry_push.readiness(db, ident.campaign_id)
            playing = (
                ready.world is not None
                and not ready.mismatch
                and await foundry_play.playing_session(db, ident.campaign_id)
                is not None
            )
            return playing, ready.adapter

    async def _sync_events(self, ident: _Ident, *, force: bool = False) -> None:
        """Holder only: tell the module to capture play events while the
        campaign has a session in progress, and to stop when it has not. Sends
        only a change (or, with *force* while a session is played, the request again)."""
        if not self.is_holder:
            return
        try:
            playing, adapter = await self._shield(self._read_play_state(ident))
        except Exception:  # noqa: BLE001 - checked again on the next drain
            logger.warning("Foundry play: could not read the campaign's session")
            return
        if playing and (self._play_on is not True or force):
            self._play_on = True
            await self._send(foundry_play.request_frame(adapter, True))
        elif not playing:
            was_on = self._play_on is True
            self._play_on = False
            # Only a change: a stale note after the stop was already seen must
            # not send a second ``events_off``.
            if was_on:
                await self._send(foundry_play.request_frame(adapter, False))

    async def _on_play(self, ident: _Ident, msg: dict) -> None:
        # Trusted only from the current holder.
        if not self.is_holder:
            logger.debug("Foundry play event ignored: not the holder")
            return
        try:
            result = await self._shield(self._store_play(ident, msg.get("data")))
        except Exception:  # noqa: BLE001 - a bad batch must not drop the socket
            # Raising here would close the connection, the module would
            # reconnect and send the same batch, and the link would loop.
            # Refuse it instead; never log the data.
            logger.warning("Foundry play event could not be stored")
            return
        if result is None:
            logger.info("Foundry play event refused")
        else:
            logger.info(
                "Foundry play stored: received=%d stored=%d",
                result.received,
                result.stored,
            )

    async def _store_play(self, ident: _Ident, data: Any):
        async with self._db() as db:
            tok = await self._authorised_token(db, ident)
            if tok is None:
                return None
            ready = await foundry_push.readiness(db, ident.campaign_id)
            if ready.world is None or ready.world.id != tok.world_id or ready.mismatch:
                return None
            result = await foundry_play.store_events(
                db, ident.campaign_id, tok.world_id, ready.adapter, data, self._now()
            )
            if result is not None:
                await db.commit()
            return result

    async def _requeue_mine(self, ident: _Ident) -> None:
        """This session no longer holds (or is closing): what it sent and has no
        answer for goes back in the queue."""
        if not self._sent:
            return
        ids = [uuid.UUID(i) for i in self._sent]
        self._sent.clear()
        async with self._db() as db:
            await foundry_push.requeue_commands(
                db, ident.campaign_id, self._now(), ids=ids
            )
            await db.commit()

    async def _now_holder(self, ident: _Ident) -> None:
        """This browser has just taken the link, on connecting or from one that
        went quiet: everything a new holder is told and asked."""
        await self._announce_holder()
        await self._ask_for_actors(ident)
        await self._send_watch(ident)
        await self._sync_events(ident)
        await self._queue_recap(ident)

    async def _announce_holder(self) -> None:
        await self._send({"type": "holder"})
        if self._pending_paired is not None:
            name, self._pending_paired = self._pending_paired, None
            await self._send(
                {"type": "notice", "kind": "paired", "data": {"campaign": name}}
            )

    async def _takeover(self, ident: _Ident) -> None:
        while True:
            await asyncio.sleep(self.t.takeover_poll)
            if not self.is_holder and await self._try_hold(ident):
                await self._now_holder(ident)

    async def _heartbeat(self, ident: _Ident) -> None:
        loop = asyncio.get_running_loop()
        last_ping = loop.time()
        while True:
            await asyncio.sleep(self.t.heartbeat)
            if not await self._shield(self._token_still_good(ident)):
                if self.is_holder:
                    await self._send({"type": "notice", "kind": "unpaired", "data": {}})
                await self._send(
                    {"type": "error", "code": "unpaired", "message": MSG_UNPAIRED}
                )
                raise _Close(CLOSE_UNPAIRED, "unpaired")
            if self.is_holder:
                ok = await self.redis.eval(
                    REFRESH_SCRIPT,
                    1,
                    holder_key(ident.campaign_id),
                    self.conn,
                    self.t.holder_ttl,
                )
                if not ok and not await self._try_hold(ident):
                    await self._enter_standby(ident)
                else:
                    # A lost nudge costs at most one tick.
                    await self._drain(ident)
            else:
                await self._mark_standby(ident)
            if loop.time() - last_ping >= self.t.ping:
                last_ping = loop.time()
                # ``t`` is the server's clock in ms: the module measures its own
                # offset from it for the play record's timestamps (#1382).
                await self._send(
                    {
                        "type": "ping",
                        "t": int(self._now().timestamp() * 1000),
                    }
                )

    async def _authorised_token(
        self, db: AsyncSession, ident: _Ident
    ) -> FoundryToken | None:
        """The session's token row if it still works: it exists (so its world is
        still the paired one, tokens cascade from it), is not revoked, its
        campaign is live and its pairer is still a GM. Read fresh."""
        row = (
            await db.execute(
                select(FoundryToken, Campaign, FoundryWorld.id)
                .join(Campaign, Campaign.id == FoundryToken.campaign_id)
                .outerjoin(FoundryWorld, FoundryWorld.id == FoundryToken.world_id)
                .where(FoundryToken.id == ident.token_id)
                .execution_options(populate_existing=True)
            )
        ).first()
        if row is None:
            return None
        tok, campaign, world_id = row
        if world_id is None or tok.revoked_at is not None:
            return None
        if not await _token_authorised(db, tok, campaign):
            return None
        return tok

    async def _unpaired(self) -> None:
        """Tell the module, then close 4401 (as the heartbeat does)."""
        if self.is_holder:
            await self._send({"type": "notice", "kind": "unpaired", "data": {}})
        await self._send({"type": "error", "code": "unpaired", "message": MSG_UNPAIRED})
        raise _Close(CLOSE_UNPAIRED, "unpaired")

    async def _token_still_good(self, ident: _Ident) -> bool:
        async with self._db() as db:
            tok = await self._authorised_token(db, ident)
            if tok is None:
                return False
            now = self._now()
            if (
                tok.last_seen_at is None
                or (now - tok.last_seen_at).total_seconds() >= self.t.touch_interval
            ):
                tok.last_seen_at = now
                world = await db.get(FoundryWorld, tok.world_id)
                if world is not None:
                    world.last_seen_at = now
                await db.commit()
            return True

    async def _cleanup(self) -> None:
        ident = self._ident
        if ident is None:
            return
        try:
            if self._pending:
                await asyncio.gather(*list(self._pending), return_exceptions=True)
            try:
                await self._requeue_mine(ident)
            except Exception:
                logger.warning("Foundry socket cleanup could not requeue commands")
            if self.is_holder:
                await self.redis.eval(
                    RELEASE_SCRIPT, 1, holder_key(ident.campaign_id), self.conn
                )
            await self.redis.srem(standby_key(ident.campaign_id), self.conn)
        except Exception:
            logger.warning("Foundry socket cleanup could not reach Redis")
        self.is_holder = False


async def _token_authorised(
    db: AsyncSession, token: FoundryToken, campaign: Campaign
) -> bool:
    """A token works only while its campaign is live and the person whose code
    paired it is still a GM of the campaign. Otherwise it is treated as
    revoked. A NULL pairer (their user was deleted) is not a GM."""
    if campaign.deleted_at is not None:
        return False
    if campaign.read_only_since is not None:
        # Not "unpaired", which makes the module forget its token: it tries
        # again later, and is let in once the campaign can change.
        raise _Close(CLOSE_GOING_AWAY, MSG_READ_ONLY)
    pairer = token.paired_by_user_id
    if pairer is None:
        return False
    # Owning the campaign is not enough: an owner who plays grants no content
    # (require_owner), and pairing itself needs the GM role, so the token keeps
    # working only while its pairer is still a GM.
    member = (
        await db.execute(
            select(CampaignMember)
            .where(
                CampaignMember.campaign_id == campaign.id,
                CampaignMember.user_id == pairer,
                CampaignMember.role == MemberRole.gm,
            )
            .execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()
    return member is not None


def _other_world_message(title: str) -> str:
    return (
        f"This campaign is paired with another world ({title}). "
        "Its owner can unpair it in Wayside Table."
    )
