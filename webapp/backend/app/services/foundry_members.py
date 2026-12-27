"""Foundry member sync: the world's player characters and who they are (#7, #8).

Contract: ``docs/design/foundry-members.md``. The holder's module sends a
snapshot of the world's player characters; this module validates it again (the
browser is not trusted), replaces the world's rows in one transaction, links
each actor to a character by name, and answers the three routes and the
members list.

Nothing in here logs a name, an owner or a value: only counts.
"""

from __future__ import annotations

import logging
import math
import re
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any
from urllib.parse import quote, urlsplit

from redis.exceptions import RedisError
from sqlalchemy import delete, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.addons import policy
from app.foundry.adapters import MemberField, MemberSummary
from app.foundry.text import clean_text
from app.models.campaign import CampaignMember, MemberRole
from app.models.campaign_character import CampaignCharacter
from app.models.foundry import FoundryActor, FoundryUser, FoundryWorld
from app.models.lore_entry import LoreEntry
from app.models.user import User
from app.services import foundry_push, image_service, media_limits

logger = logging.getLogger(__name__)

# ── Caps from the contract ───────────────────────────────────────────────────

MAX_ACTORS = 50
MAX_FIELDS = 20
MAX_OWNERS = 10
ID_MAX = 64
#: A Foundry user's id: plain alphanumeric, never a UUID.
USER_ID_RE = re.compile(r"^[A-Za-z0-9]{1,64}$")
NAME_MAX = 200
OWNER_MAX = 100
MAX_USERS = 50
USER_NAME_MAX = 100
VALUE_MAX = 200
WANT_TTL_SECONDS = 300

#: The shape of a path the module may read. The module checks it again.
PATH_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_.]{0,99}$")

MSG_NOT_OPEN = (
    "The Foundry world isn't open. Open it, and the characters refresh by themselves."
)
MSG_ASKED = "Wayside Table asked the Foundry world for its characters."
MSG_UNSUPPORTED = "This campaign's game system can't list its Foundry characters yet."


class MemberError(Exception):
    def __init__(self, status_code: int, detail: str) -> None:
        super().__init__(detail)
        self.status_code = status_code
        self.detail = detail


def want_actors_key(campaign_id: uuid.UUID | str) -> str:
    return f"qb:foundry:want-actors:{campaign_id}"


# ── The request ──────────────────────────────────────────────────────────────


def request_frame(fields: list[MemberField]) -> dict | None:
    """The ``request`` frame for the holder, or None when there is nothing to
    ask (no fields, too many, or a path that fails the shape check)."""
    if not fields or len(fields) > MAX_FIELDS:
        return None
    if any(not PATH_RE.match(f.path) for f in fields):
        return None
    return {
        "type": "request",
        "name": "actors",
        "fields": [{"key": f.key, "path": f.path} for f in fields],
    }


async def ask_for_actors(redis, campaign_id: uuid.UUID) -> None:
    """A Refresh: leave a note for whichever worker holds the socket, and wake it.
    Raises ``RedisError`` if the note cannot be left."""
    await redis.set(want_actors_key(campaign_id), "1", ex=WANT_TTL_SECONDS)
    await foundry_push.publish_nudge(redis, campaign_id)


async def take_want(redis, campaign_id: uuid.UUID) -> bool:
    """The holder's drain: was a Refresh asked for? Clears the note."""
    try:
        return await redis.getdel(want_actors_key(campaign_id)) is not None
    except RedisError:
        logger.warning("Foundry actors request note could not be read")
        return False


# ── Validating what the module sent ──────────────────────────────────────────


def _clean_value(value: Any) -> tuple[bool, Any]:
    """(keep, value): a string (cut), a finite number or null; nothing else."""
    if value is None:
        return True, None
    if isinstance(value, bool):
        return False, None
    if isinstance(value, str):
        return True, clean_text(value)[:VALUE_MAX]
    if isinstance(value, (int, float)):
        if isinstance(value, float) and not math.isfinite(value):
            return False, None
        return True, value
    return False, None


def validate_snapshot(data: Any, field_keys: set[str]) -> list[dict] | None:
    """The actors in an ``actors`` event's data, cleaned; None when the event
    as a whole is malformed or too big (nothing is stored then). An actor entry
    that is itself unusable is skipped, the rest are kept."""
    if not isinstance(data, dict):
        return None
    raw = data.get("actors")
    if not isinstance(raw, list) or len(raw) > MAX_ACTORS:
        return None
    out: list[dict] = []
    seen: set[str] = set()
    for item in raw:
        if not isinstance(item, dict):
            continue
        doc_id, name = item.get("id"), item.get("name")
        if not isinstance(doc_id, str) or not isinstance(name, str):
            continue
        doc_id, name = clean_text(doc_id), clean_text(name)
        if not 0 < len(doc_id) <= ID_MAX:
            continue
        if not name.strip() or doc_id in seen:
            continue
        owners: list[str] = []
        raw_owners = item.get("owners")
        if isinstance(raw_owners, list):
            for o in raw_owners:
                if isinstance(o, str) and len(owners) < MAX_OWNERS:
                    o = clean_text(o)
                    if o.strip():
                        owners.append(o[:OWNER_MAX])
        owner_ids: list[str] = []
        raw_ids = item.get("owner_ids")
        if isinstance(raw_ids, list):
            for oid in raw_ids:
                if (
                    isinstance(oid, str)
                    and USER_ID_RE.match(oid)
                    and oid not in owner_ids
                    and len(owner_ids) < MAX_OWNERS
                ):
                    owner_ids.append(oid)
        values: dict[str, Any] = {}
        raw_values = item.get("values")
        if isinstance(raw_values, dict):
            for key in field_keys:
                if key in raw_values:
                    keep, v = _clean_value(raw_values[key])
                    if keep:
                        values[key] = v
        img = item.get("img")
        img = clean_text(img).strip() if isinstance(img, str) else ""
        seen.add(doc_id)
        out.append(
            {
                "document_id": doc_id,
                "name": name.strip()[:NAME_MAX],
                "owners": owners,
                "owner_ids": owner_ids,
                "values": values,
                # Not stored: only read once, to fetch a portrait (#1428).
                "img": img if 0 < len(img) <= IMG_MAX else None,
            }
        )
    return out


# ── A linked character's portrait (#1428, D354) ──────────────────────────────

IMG_MAX = 300
PORTRAIT_EXTENSIONS = (".png", ".jpg", ".jpeg", ".webp", ".gif")
#: A page is not tried again for this long after a snapshot asked for it.
PORTRAIT_RETRY_SECONDS = 3600

# ── A portrait the module sends (#1494) ──────────────────────────────────────
# A world behind a sign-in serves its pictures only to a signed-in browser, so
# the server's fetch gets a login page. From this module version the server
# asks the holder's module instead, which reads the actor's picture inside
# Foundry and sends the bytes back in one frame. Older modules keep the fetch.

#: The first module that answers a ``portrait`` request.
PORTRAIT_MODULE_MIN = "5.2.0-rc1"
#: The largest picture the module sends, decoded: its base64 (60,000
#: characters) and the envelope fit one 64 KB frame. The module downscales to
#: fit rather than chunking, so the server keeps no reassembly state.
PORTRAIT_MAX_BYTES = 45_000
#: How long a request waits for the module's answer.
PORTRAIT_ASK_SECONDS = 120
#: What the module may say when it sends nothing; logged, never shown.
PORTRAIT_UNAVAILABLE = frozenset(
    {
        "not_linked",
        "no_image",
        "off_origin",
        "changed",
        "not_image",
        "unreadable",
        "too_large",
        "bad_type",
    }
)
_PORTRAIT_TOKEN_RE = re.compile(r"^[A-Za-z0-9_-]{16,64}$")


def module_sends_portraits(module_version: str | None) -> bool:
    """Whether the holder's module answers a ``portrait`` request."""
    from app.services.foundry_sheets import _version_key

    return _version_key(module_version or "") >= _version_key(PORTRAIT_MODULE_MIN)


def portrait_ask_key(campaign_id: uuid.UUID | str, document_id: str) -> str:
    return f"qb:foundry:portrait-ask:{campaign_id}:{document_id}"


def portrait_request_frame(document_id: str, token: str, url: str) -> dict:
    """The request for one actor's picture. *url* is the address the server
    checked (``portrait_url``) and will record as the source: the module reads
    only it, only while it is still the actor's picture, and echoes it back."""
    return {
        "type": "request",
        "name": "portrait",
        "actor": document_id,
        "token": token,
        "url": url,
        "max_bytes": PORTRAIT_MAX_BYTES,
    }


def portrait_reply_ids(data: Any) -> tuple[str, str] | None:
    """(actor id, token) of a ``portrait`` or ``portrait_unavailable`` event,
    or None when either is missing or malformed."""
    if not isinstance(data, dict):
        return None
    doc, token = data.get("actor"), data.get("token")
    if not isinstance(doc, str) or not 0 < len(doc) <= ID_MAX:
        return None
    if not isinstance(token, str) or not _PORTRAIT_TOKEN_RE.match(token):
        return None
    return doc, token


def read_portrait_bytes(data: Any) -> bytes | None:
    """The picture in a ``portrait`` event: an allowed media type and base64
    that decodes to at most ``PORTRAIT_MAX_BYTES``; None for anything else.
    The bytes are only *claimed* to be a picture here: ``stage_picture``
    decides, from their content."""
    import base64
    import binascii

    if not isinstance(data, dict):
        return None
    kind, body = data.get("type"), data.get("data")
    if kind not in image_service._ALLOWED_MIME_TYPES:
        return None
    # 4 base64 characters per 3 bytes: anything longer is over the cap.
    if not isinstance(body, str) or not 0 < len(body) <= (
        (PORTRAIT_MAX_BYTES + 2) // 3 * 4
    ):
        return None
    try:
        raw = base64.b64decode(body, validate=True)
    except (binascii.Error, ValueError):
        return None
    if not 0 < len(raw) <= PORTRAIT_MAX_BYTES:
        return None
    return raw


def socket_origin(raw: str | None) -> tuple[str, str] | None:
    """(``https://host[:port]``, ``host[:port]``) of the Origin the socket
    reported, or None: only a plain https origin is ever fetched from."""
    try:
        parsed = urlsplit((raw or "").strip())
        port = parsed.port
    except ValueError:
        return None
    host = (parsed.hostname or "").lower()
    if parsed.scheme != "https" or not host or parsed.username or parsed.password:
        return None
    if parsed.path not in ("", "/") or parsed.query or parsed.fragment:
        return None
    where = f"{host}:{port}" if port else host
    return f"https://{where}", where


def portrait_url(origin_raw: str | None, img: str | None) -> tuple[str, str] | None:
    """(url, host) of a portrait the server may fetch, or None. A relative path
    is resolved against the world's own origin; an absolute URL must be on
    that exact origin. Only picture extensions, no ``..``, no query."""
    origin = socket_origin(origin_raw)
    if origin is None or not img:
        return None
    base, where = origin
    if any(ord(c) < 32 or c in "\\?#" for c in img) or img != img.strip():
        return None
    if "://" in img or img.startswith("//"):
        try:
            parsed = urlsplit(img)
        except ValueError:
            return None
        if (
            not parsed.scheme
            or socket_origin(f"{parsed.scheme}://{parsed.netloc}") != origin
        ):
            return None
        path = parsed.path
    else:
        path = "/" + img.lstrip("/")
    segments = path.split("/")
    if any(s in ("..", ".") for s in segments):
        return None
    if not path.lower().endswith(PORTRAIT_EXTENSIONS):
        return None
    return f"{base}{quote(path, safe='/')}", where


async def portrait_jobs(
    db: AsyncSession,
    campaign_id: uuid.UUID,
    actors: list[dict],
    world_origin: str | None,
    socket_origin_raw: str | None = None,
) -> list[tuple[uuid.UUID, str, str, str]]:
    """(wiki page id, url, host, actor id) for each linked character whose
    actor sent a fetchable portrait and whose page has none. A page with a
    picture, however it got it, is never in the list. The same list decides
    which actors a module is asked to send (#1494).

    Fetched only from *world_origin*, the one a GM's pairing recorded; when the
    live socket reports a different origin nothing is fetched. Who may bring a
    picture in follows the campaign's setting: a GM-made link always; an
    automatic (by name) link only when the campaign lets editors add pictures
    and the actor's Foundry owners include the character's own player."""
    stored = socket_origin(world_origin)
    live = socket_origin(socket_origin_raw)
    if stored is None or live != stored:
        return []
    by_doc = {}
    for a in actors:
        found = portrait_url(stored[0], a.get("img"))
        if found:
            by_doc[a["document_id"]] = (found, {_norm(o) for o in a.get("owners", [])})
    if not by_doc:
        return []
    gm_only = await media_limits.media_add_mode(db, campaign_id) == "gm_only"
    rows = (
        await db.execute(
            select(
                CampaignCharacter.foundry_document_id,
                CampaignCharacter.foundry_link_source,
                LoreEntry.id,
                User.display_name,
                User.display_name_override,
            )
            .join(LoreEntry, LoreEntry.id == CampaignCharacter.lore_entry_id)
            .join(User, User.id == CampaignCharacter.user_id)
            .where(
                CampaignCharacter.campaign_id == campaign_id,
                CampaignCharacter.foundry_document_id.in_(list(by_doc)),
                LoreEntry.campaign_id == campaign_id,
                LoreEntry.deleted_at.is_(None),
                (LoreEntry.image_url.is_(None)) | (LoreEntry.image_url == ""),
            )
        )
    ).all()
    jobs = []
    for doc_id, source, entry_id, name, override in rows:
        (url, host), owners = by_doc[doc_id]
        if source != "gm":
            if gm_only or _norm(override or name) not in owners:
                continue
        jobs.append((entry_id, url, host, doc_id))
    return jobs


async def set_portrait(
    entry_id: uuid.UUID, campaign_id: uuid.UUID, url: str, host: str
) -> bool:
    """Fetch *url* and, if the page still has no picture, store it as its
    picture. Returns whether it was set. Never logs the address."""
    from app.database import task_session

    empty = (LoreEntry.image_url.is_(None)) | (LoreEntry.image_url == "")
    live = (
        LoreEntry.id == entry_id,
        LoreEntry.campaign_id == campaign_id,
        LoreEntry.deleted_at.is_(None),
    )
    async with task_session() as db:
        found = await db.scalar(select(LoreEntry.id).where(*live, empty))
        world = (
            await db.execute(
                select(
                    FoundryWorld.paired_by_user_id,
                    FoundryWorld.origin,
                    FoundryWorld.local_network_trusted_at,
                    FoundryWorld.local_network_trusted_origin,
                ).where(FoundryWorld.campaign_id == campaign_id)
            )
        ).first()
    if found is None or world is None:
        return False
    added_by, world_origin, trusted_at, trusted_origin = world
    # A private address is allowed only for this world's own recorded host, and
    # only when an administrator trusted this world. Decided here, from stored
    # values, never from what the task was handed or the module sent.
    bound = socket_origin(world_origin)
    private_host = None
    if (
        bound is not None
        and trusted_at is not None
        and trusted_origin == world_origin
        and bound[1] == host
    ):
        private_host = host.split(":", 1)[0]
    # Nothing a reader is served changes until the page is claimed: the
    # picture is checked and re-encoded into a staging file first.
    try:
        data = await image_service.fetch_remote_image(
            url, only_host=host, allow_private_host=private_host
        )
        if not await _may_store(campaign_id, data, added_by):
            return False
        staged, ext, version = await image_service.run_off_loop(
            image_service.stage_picture, data
        )
    except image_service.ImageError as err:
        # A warning, with why: a world whose pictures never arrive (an address
        # this server can't resolve, an untrusted private host) is otherwise
        # invisible (#1440). The reason names no secret; the URL is not logged.
        logger.warning("Foundry portrait refused: %s", str(err)[:160])
        return False
    return await _claim_picture(
        campaign_id, entry_id, staged, ext, version, url, added_by
    )


async def store_portrait(
    entry_id: uuid.UUID,
    campaign_id: uuid.UUID,
    document_id: str,
    data: bytes,
    source_url: str,
) -> bool:
    """A portrait the holder's module sent (#1494) becomes the page's picture,
    if the actor is still linked to that page in this campaign and the page
    still has none. The bytes pass the same checks as an upload: allowed type,
    size, decoded and re-encoded, metadata stripped (``stage_picture``).
    *source_url* is the address the server built from the paired origin when
    it asked, so the picture is marked as brought in from this world just as a
    fetched one is (``foundry_sheets._from_foundry``)."""
    from app.database import task_session

    empty = (LoreEntry.image_url.is_(None)) | (LoreEntry.image_url == "")
    async with task_session() as db:
        found = await db.scalar(
            select(LoreEntry.id)
            .join(CampaignCharacter, CampaignCharacter.lore_entry_id == LoreEntry.id)
            .where(
                LoreEntry.id == entry_id,
                LoreEntry.campaign_id == campaign_id,
                LoreEntry.deleted_at.is_(None),
                empty,
                CampaignCharacter.campaign_id == campaign_id,
                CampaignCharacter.foundry_document_id == document_id,
            )
        )
        added_by = await db.scalar(
            select(FoundryWorld.paired_by_user_id).where(
                FoundryWorld.campaign_id == campaign_id
            )
        )
    if found is None or len(data) > PORTRAIT_MAX_BYTES:
        return False
    if not await _may_store(campaign_id, data, added_by):
        return False
    try:
        staged, ext, version = await image_service.run_off_loop(
            image_service.stage_picture, data
        )
    except image_service.ImageError as err:
        logger.warning("Foundry portrait refused: %s", str(err)[:160])
        return False
    return await _claim_picture(
        campaign_id, entry_id, staged, ext, version, source_url, added_by
    )


async def _may_store(
    campaign_id: uuid.UUID, data: bytes, added_by: uuid.UUID | None
) -> bool:
    """The add-on's answer. Nobody is waiting here, so a no only leaves the page
    without a picture, as one that can't be read does."""
    from app.database import task_session

    try:
        async with task_session() as db:
            await policy.require_for(
                db, "file.store", campaign_id, actor_id=added_by, size=len(data)
            )
    except (policy.AddonRefused, policy.AddonUnavailable):
        logger.warning("Foundry portrait not stored: the add-on said no")
        return False
    return True


async def _claim_picture(
    campaign_id: uuid.UUID,
    entry_id: uuid.UUID,
    staged: Any,
    ext: str,
    version: str,
    url: str,
    added_by: uuid.UUID | None,
) -> bool:
    """Make a staged picture the page's, only while the page is live and still
    has none. *url* is recorded as where it came from. Always consumes
    *staged*."""
    from app.database import task_session

    empty = (LoreEntry.image_url.is_(None)) | (LoreEntry.image_url == "")
    live = (
        LoreEntry.id == entry_id,
        LoreEntry.campaign_id == campaign_id,
        LoreEntry.deleted_at.is_(None),
    )
    now = datetime.now(timezone.utc)
    try:
        async with task_session() as db:
            # The claim: only a live page still without a picture. The row is
            # locked until the commit, so the file moves in under the claim.
            result = await db.execute(
                update(LoreEntry)
                .where(*live, empty)
                .values(
                    image_url=image_service.image_route_url(
                        campaign_id, entry_id, version
                    ),
                    image_source_url=url,
                    image_fetched_at=now,
                    image_added_by_id=added_by,
                    image_added_at=now,
                )
            )
            if result.rowcount == 0:
                return False
            if not await image_service.run_off_loop(
                image_service.promote_staged, staged, ext, campaign_id, entry_id
            ):
                # A file is already there: not ours to replace. Undo the claim.
                await db.execute(
                    update(LoreEntry)
                    .where(*live, LoreEntry.image_source_url == url)
                    .values(
                        image_url=None,
                        image_source_url=None,
                        image_fetched_at=None,
                        image_added_by_id=None,
                        image_added_at=None,
                    )
                )
                await db.commit()
                return False
            await db.commit()
            return True
    finally:
        staged.unlink(missing_ok=True)


def validate_users(data: Any) -> list[dict] | None:
    """The world's users in an ``actors`` event's data, cleaned. None when the
    event carries none (an older module: the stored users are left alone) or
    too many to trust. A user entry that is itself unusable is skipped."""
    if not isinstance(data, dict):
        return None
    raw = data.get("users")
    if not isinstance(raw, list) or len(raw) > MAX_USERS:
        return None
    out: list[dict] = []
    seen: set[str] = set()
    for item in raw:
        if not isinstance(item, dict):
            continue
        uid, name = item.get("id"), item.get("name")
        if not isinstance(uid, str) or not USER_ID_RE.match(uid) or uid in seen:
            continue
        if not isinstance(name, str):
            continue
        name = clean_text(name).strip()
        if not name:
            continue
        seen.add(uid)
        out.append(
            {
                "user_id": uid,
                "name": name[:USER_NAME_MAX],
                "is_gm": item.get("isGM") is True,
            }
        )
    return out


# ── Storing it ───────────────────────────────────────────────────────────────


def _norm(name: str | None) -> str:
    return (name or "").strip().casefold()


async def store_snapshot(
    db: AsyncSession,
    campaign_id: uuid.UUID,
    world_id: uuid.UUID,
    actors: list[dict],
    now: datetime,
    users: list[dict] | None = None,
) -> int:
    """Replace the world's rows with *actors* (and *users*, when sent) and
    auto-link. Does not commit. Returns how many characters were linked by this
    snapshot."""
    ids = [a["document_id"] for a in actors]
    gone = delete(FoundryActor).where(FoundryActor.world_id == world_id)
    if ids:
        gone = gone.where(FoundryActor.document_id.not_in(ids))
    await db.execute(gone)
    if actors:
        stmt = pg_insert(FoundryActor).values(
            [
                {
                    "id": uuid.uuid4(),
                    "campaign_id": campaign_id,
                    "world_id": world_id,
                    "document_id": a["document_id"],
                    "name": a["name"],
                    "owners": a["owners"],
                    "owner_ids": a.get("owner_ids", []),
                    "values": a["values"],
                    "synced_at": now,
                }
                for a in actors
            ]
        )
        stmt = stmt.on_conflict_do_update(
            constraint="uq_foundry_actors_world_document",
            set_={
                "campaign_id": stmt.excluded.campaign_id,
                "name": stmt.excluded.name,
                "owners": stmt.excluded.owners,
                "owner_ids": stmt.excluded.owner_ids,
                "values": stmt.excluded["values"],
                "synced_at": stmt.excluded.synced_at,
            },
        )
        await db.execute(stmt)
    linked = await auto_link(db, campaign_id, actors)
    if users is not None:
        await _store_users(db, campaign_id, world_id, users, now)
    await relink_users(db, campaign_id)
    return linked


async def _store_users(
    db: AsyncSession,
    campaign_id: uuid.UUID,
    world_id: uuid.UUID,
    users: list[dict],
    now: datetime,
) -> None:
    """Replace the world's users, keeping each remaining user's link."""
    ids = [u["user_id"] for u in users]
    gone = delete(FoundryUser).where(FoundryUser.world_id == world_id)
    if ids:
        gone = gone.where(FoundryUser.user_id.not_in(ids))
    await db.execute(gone)
    if not users:
        return
    stmt = pg_insert(FoundryUser).values(
        [
            {
                "id": uuid.uuid4(),
                "campaign_id": campaign_id,
                "world_id": world_id,
                "user_id": u["user_id"],
                "name": u["name"],
                "is_gm": u["is_gm"],
                "synced_at": now,
            }
            for u in users
        ]
    )
    stmt = stmt.on_conflict_do_update(
        constraint="uq_foundry_users_world_user",
        set_={
            "campaign_id": stmt.excluded.campaign_id,
            "name": stmt.excluded.name,
            "is_gm": stmt.excluded.is_gm,
            "synced_at": stmt.excluded.synced_at,
        },
    )
    await db.execute(stmt)


async def relink_users(db: AsyncSession, campaign_id: uuid.UUID) -> int:
    """Work out which member each Foundry user is (D368), without ever touching
    a link a GM set.

    * A non-GM Foundry user who owns (level OWNER) a character actor that is
      linked to a campaign character is the member whose character it is, when
      that is one member. Owning characters of two members links to none.
    * A GM's Foundry user is matched to a GM member by name (casefolded display
      name), only when exactly one GM member matches.

    ``auto`` links are recomputed every time, so one that no longer holds is
    cleared. Returns the number of users with a member afterwards. Does not
    commit."""
    users = (
        (
            await db.execute(
                select(FoundryUser)
                .where(FoundryUser.campaign_id == campaign_id)
                .execution_options(populate_existing=True)
            )
        )
        .scalars()
        .all()
    )
    if not users:
        return 0
    owners_of: dict[str, list[str]] = {
        a.document_id: [str(i) for i in (a.owner_ids or [])]
        for a in await snapshot_rows(db, campaign_id)
    }
    # Only a one-to-one tie counts: an actor with several owners says nothing
    # about which of them is whose character (D368).
    by_owner: dict[str, set[uuid.UUID]] = {}
    erasable: dict[str, set[uuid.UUID]] = {}
    gm_chain: dict[str, bool] = {}  # every character behind the link is GM-linked
    for doc, member, source in (
        await db.execute(
            select(
                CampaignCharacter.foundry_document_id,
                CampaignCharacter.user_id,
                CampaignCharacter.foundry_link_source,
            ).where(
                CampaignCharacter.campaign_id == campaign_id,
                CampaignCharacter.foundry_document_id.is_not(None),
            )
        )
    ).all():
        ids = owners_of.get(doc, [])
        # Every owner is a candidate for erasing this character's member,
        # however ambiguous the link: it never grants anything else.
        for oid in ids:
            erasable.setdefault(oid, set()).add(member)
        if len(ids) != 1:
            continue
        by_owner.setdefault(ids[0], set()).add(member)
        gm_chain[ids[0]] = gm_chain.get(ids[0], True) and source == "gm"
    gms: dict[str, list[uuid.UUID]] = {}
    for uid, user in (
        await db.execute(
            select(CampaignMember.user_id, User)
            .join(User, User.id == CampaignMember.user_id)
            .where(
                CampaignMember.campaign_id == campaign_id,
                CampaignMember.role == MemberRole.gm,
            )
        )
    ).all():
        gms.setdefault(_norm(user.effective_display_name), []).append(uid)
    candidate: dict[str, tuple[uuid.UUID, bool]] = {}
    for row in users:
        if row.link_source == "gm":
            continue
        if row.is_gm:
            matches = gms.get(_norm(row.name), [])
            if len(matches) == 1:
                # Matched by a name alone: never trusted with whispers.
                candidate[row.user_id] = (matches[0], False)
        else:
            owned = by_owner.get(row.user_id, set())
            if len(owned) == 1:
                candidate[row.user_id] = (
                    next(iter(owned)),
                    gm_chain.get(row.user_id, False),
                )
    # A member who would get two automatic Foundry users gets neither: which is
    # theirs is for a GM to say.
    # (A user a GM linked counts too: a second, automatic one is ambiguous.)
    taken: dict[uuid.UUID, int] = {
        u.member_user_id: 1
        for u in users
        if u.link_source == "gm" and u.member_user_id is not None
    }
    for member, _ in candidate.values():
        taken[member] = taken.get(member, 0) + 1
    count = 0
    for row in users:
        # Who this user's chat is erased with (D368): the members whose
        # characters they own, ambiguous or not, and any member a GM linked.
        row.erasure_member_user_ids = sorted(
            str(m) for m in erasable.get(row.user_id, set())
        )
        if row.link_source == "gm":
            # A Foundry GM's user never opens a whisper for a member (D368).
            row.whisper_access = row.member_user_id is not None and not row.is_gm
            count += 1 if row.member_user_id else 0
            continue
        found, trusted = candidate.get(row.user_id, (None, False))
        if found is not None and taken[found] > 1:
            found, trusted = None, False
        row.member_user_id = found
        row.link_source = "auto" if found else None
        row.whisper_access = bool(found and trusted)
        count += 1 if found else 0
    await db.flush()
    return count


async def set_user_link(
    db: AsyncSession,
    campaign_id: uuid.UUID,
    foundry_user_id: str,
    member_user_id: uuid.UUID | None,
) -> None:
    """Link a Foundry user to a member (source ``gm``, which a refresh never
    overrides) or, with None, unlink it. Does not commit."""
    row = (
        await db.execute(
            select(FoundryUser)
            .where(
                FoundryUser.campaign_id == campaign_id,
                FoundryUser.user_id == foundry_user_id,
            )
            .execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()
    if row is None:
        raise MemberError(422, "That user isn't in the Foundry world now.")
    if member_user_id is None:
        row.member_user_id = None
        row.link_source = None
        row.whisper_access = False
    else:
        member = await db.get(CampaignMember, (campaign_id, member_user_id))
        if member is None:
            raise MemberError(404, "That person isn't a member of this campaign.")
        row.member_user_id = member_user_id
        row.link_source = "gm"
        # The link may exist for attribution and erasure; a Foundry GM's user
        # never opens a whisper (what was whispered to the GM is the GMs').
        row.whisper_access = not row.is_gm
    await db.flush()


async def linked_users(
    db: AsyncSession, campaign_id: uuid.UUID
) -> dict[str, uuid.UUID]:
    """``Foundry user id -> member user id`` for the campaign's linked users,
    read only while that user is still a member."""
    rows = await db.execute(
        select(FoundryUser.user_id, FoundryUser.member_user_id)
        .join(
            CampaignMember,
            (CampaignMember.campaign_id == FoundryUser.campaign_id)
            & (CampaignMember.user_id == FoundryUser.member_user_id),
        )
        .where(FoundryUser.campaign_id == campaign_id)
    )
    return {uid: member for uid, member in rows.all()}


async def member_foundry_user_ids(
    db: AsyncSession,
    campaign_id: uuid.UUID,
    member_user_id: uuid.UUID,
    *,
    ambiguous: bool = False,
) -> list[str]:
    """The Foundry user ids currently linked to a member (D368). Read when an
    erase is queued, so a member removed before the task runs is still found.

    With *ambiguous*, instead the unlinked users who own one of the member's
    characters (a character with two owners, a member with two candidates):
    candidates, never linked, whose lines are erased only when spoken as the
    member's actor."""
    query = select(FoundryUser.user_id).where(FoundryUser.campaign_id == campaign_id)
    if ambiguous:
        query = query.where(
            FoundryUser.member_user_id.is_(None),
            FoundryUser.erasure_member_user_ids.contains([str(member_user_id)]),
        )
    else:
        query = query.where(FoundryUser.member_user_id == member_user_id)
    return sorted((await db.execute(query)).scalars().all())


async def user_members(
    db: AsyncSession, campaign_id: uuid.UUID
) -> dict[str, uuid.UUID | None]:
    """``Foundry user id -> the member it is linked to now`` (None: unlinked)."""
    rows = await db.execute(
        select(FoundryUser.user_id, FoundryUser.member_user_id).where(
            FoundryUser.campaign_id == campaign_id
        )
    )
    return {uid: member for uid, member in rows.all()}


async def ingest_identities(
    db: AsyncSession, campaign_id: uuid.UUID
) -> dict[str, tuple[uuid.UUID, bool]]:
    """``Foundry user id -> (member, may open a whisper)`` for the links valid
    right now, for stamping on an event as it is stored (D368). A user whose
    member has left is absent; a Foundry GM's user never opens a whisper."""
    rows = await db.execute(
        select(
            FoundryUser.user_id,
            FoundryUser.member_user_id,
            FoundryUser.whisper_access,
            FoundryUser.is_gm,
        )
        .join(
            CampaignMember,
            (CampaignMember.campaign_id == FoundryUser.campaign_id)
            & (CampaignMember.user_id == FoundryUser.member_user_id),
        )
        .where(FoundryUser.campaign_id == campaign_id)
    )
    return {uid: (m, bool(wa) and not gm) for uid, m, wa, gm in rows.all()}


async def forget_member(
    db: AsyncSession, campaign_id: uuid.UUID | None, member_user_id: uuid.UUID
) -> None:
    """A member left or was removed: their Foundry users stand for nobody, and
    are no candidate for anyone's erasure. Rejoining restores nothing; a GM
    links again. Without a *campaign_id*, in every campaign: their account is
    being deleted (#1585). Does not commit (the caller's removal does)."""
    here = [] if campaign_id is None else [FoundryUser.campaign_id == campaign_id]
    await db.execute(
        update(FoundryUser)
        .where(*here, FoundryUser.member_user_id == member_user_id)
        .values(member_user_id=None, link_source=None, whisper_access=False)
    )
    member = str(member_user_id)
    await db.execute(
        update(FoundryUser)
        .where(*here, FoundryUser.erasure_member_user_ids.contains([member]))
        .values(
            erasure_member_user_ids=FoundryUser.erasure_member_user_ids.op("-")(member)
        )
        .execution_options(synchronize_session=False)
    )


async def users_view(db: AsyncSession, campaign_id: uuid.UUID) -> list[dict]:
    """The world's users as the GM's Members block lists them. A link to someone
    who has left the campaign reads as unlinked."""
    rows = (
        (
            await db.execute(
                select(FoundryUser)
                .where(FoundryUser.campaign_id == campaign_id)
                .order_by(
                    FoundryUser.is_gm.desc(), FoundryUser.name, FoundryUser.user_id
                )
                .execution_options(populate_existing=True)
            )
        )
        .scalars()
        .all()
    )
    live = set(
        (
            await db.execute(
                select(CampaignMember.user_id).where(
                    CampaignMember.campaign_id == campaign_id
                )
            )
        )
        .scalars()
        .all()
    )
    out = []
    for r in rows:
        member = r.member_user_id if r.member_user_id in live else None
        out.append(
            {
                "user_id": r.user_id,
                "name": r.name,
                "is_gm": r.is_gm,
                "member_id": str(member) if member else None,
                "link_source": r.link_source if member else None,
            }
        )
    return out


async def auto_link(
    db: AsyncSession, campaign_id: uuid.UUID, actors: list[dict]
) -> int:
    """Link each actor no character holds yet to the one character whose name
    (or a "heard as" name) equals the actor's, ignoring case and surrounding
    spaces. Two characters for one actor, or two actors for one character, mean
    no link. Never touches a link that exists (so never a ``gm`` link)."""
    chars = (
        (
            await db.execute(
                select(CampaignCharacter)
                .where(CampaignCharacter.campaign_id == campaign_id)
                .execution_options(populate_existing=True)
            )
        )
        .scalars()
        .all()
    )
    taken = {c.foundry_document_id for c in chars if c.foundry_document_id}
    free = [c for c in chars if not c.foundry_document_id]
    names = {
        c.id: {n for n in [_norm(c.name), *(_norm(h) for h in c.heard_as or [])] if n}
        for c in free
    }
    todo = [a for a in actors if a["document_id"] not in taken]
    matches: dict[str, list[CampaignCharacter]] = {}
    for a in todo:
        key = _norm(a["name"])
        matches[a["document_id"]] = [c for c in free if key and key in names[c.id]]
    claims: dict[uuid.UUID, int] = {}
    for found in matches.values():
        for c in found:
            claims[c.id] = claims.get(c.id, 0) + 1
    linked = 0
    for a in todo:
        found = matches[a["document_id"]]
        if len(found) == 1 and claims[found[0].id] == 1:
            found[0].foundry_document_id = a["document_id"]
            found[0].foundry_link_source = "auto"
            linked += 1
    if linked:
        await db.flush()
    return linked


async def clear_links(db: AsyncSession, campaign_id: uuid.UUID) -> None:
    """Unpairing: the campaign's characters no longer point at any actor."""
    await db.execute(
        update(CampaignCharacter)
        .where(
            CampaignCharacter.campaign_id == campaign_id,
            CampaignCharacter.foundry_document_id.is_not(None),
        )
        .values(foundry_document_id=None, foundry_link_source=None)
    )
    # And the world's users no longer stand for any member (D368).
    await db.execute(delete(FoundryUser).where(FoundryUser.campaign_id == campaign_id))


async def in_world(
    db: AsyncSession,
    campaign_id: uuid.UUID,
    document_id: str,
    since: datetime | None = None,
) -> bool:
    """Whether the paired world still has this actor, as its last list says.
    True while no list says otherwise: there is none, or none since *since*
    (an actor just made is in the next one)."""
    listed = select(FoundryActor.id).where(FoundryActor.campaign_id == campaign_id)
    if await db.scalar(listed.where(FoundryActor.document_id == document_id).limit(1)):
        return True
    if since is not None:
        listed = listed.where(FoundryActor.synced_at > since)
    return await db.scalar(listed.limit(1)) is None


async def actor_gone(db: AsyncSession, world_id: uuid.UUID, document_id: str) -> None:
    """The module says an actor was deleted. The caller commits."""
    await db.execute(
        delete(FoundryActor).where(
            FoundryActor.world_id == world_id, FoundryActor.document_id == document_id
        )
    )


async def snapshot_rows(db: AsyncSession, campaign_id: uuid.UUID) -> list[FoundryActor]:
    return list(
        (
            await db.execute(
                select(FoundryActor)
                .where(FoundryActor.campaign_id == campaign_id)
                .order_by(FoundryActor.name, FoundryActor.document_id)
                .execution_options(populate_existing=True)
            )
        )
        .scalars()
        .all()
    )


# ── Linking by hand ──────────────────────────────────────────────────────────


async def set_link(
    db: AsyncSession,
    campaign_id: uuid.UUID,
    character_id: uuid.UUID,
    document_id: str | None,
) -> uuid.UUID | None:
    """Link the character to an actor (source ``gm``) or, with None, unlink it.
    One actor links to at most one character: the old one is unlinked, and its
    id returned. Does not commit."""
    from app.services import foundry_sheets

    character = await db.get(CampaignCharacter, character_id)
    if character is None or character.campaign_id != campaign_id:
        raise MemberError(404, "That character isn't in this campaign")
    # A new actor (or none) means the sheet's first-link choice starts again.
    await foundry_sheets.reset_link(db, character_id)
    if document_id is None:
        character.foundry_document_id = None
        character.foundry_link_source = None
        await db.flush()
        await relink_users(db, campaign_id)
        return None
    actor = (
        await db.execute(
            select(FoundryActor.id).where(
                FoundryActor.campaign_id == campaign_id,
                FoundryActor.document_id == document_id,
            )
        )
    ).first()
    if actor is None:
        raise MemberError(422, "That character isn't in the Foundry world now.")
    others = (
        (
            await db.execute(
                select(CampaignCharacter)
                .where(
                    CampaignCharacter.campaign_id == campaign_id,
                    CampaignCharacter.foundry_document_id == document_id,
                    CampaignCharacter.id != character_id,
                )
                .execution_options(populate_existing=True)
            )
        )
        .scalars()
        .all()
    )
    unlinked: uuid.UUID | None = None
    for other in others:
        other.foundry_document_id = None
        other.foundry_link_source = None
        await foundry_sheets.reset_link(db, other.id)
        unlinked = other.id
    character.foundry_document_id = document_id
    character.foundry_link_source = "gm"
    await db.flush()
    await relink_users(db, campaign_id)
    return unlinked


# ── What the routes and the members list show ────────────────────────────────


def summary_out(summary: MemberSummary | None) -> dict | None:
    """The summary as JSON: only the parts the actor had."""
    if summary is None:
        return None
    out: dict[str, Any] = {}
    if summary.level is not None:
        out["level"] = summary.level
    if summary.class_name:
        out["class"] = summary.class_name
    if summary.ancestry:
        out["ancestry"] = summary.ancestry
    if summary.heritage:
        out["heritage"] = summary.heritage
    if summary.hp is not None:
        out["hp"] = {"value": summary.hp[0], "max": summary.hp[1]}
    if summary.ac is not None:
        out["ac"] = summary.ac
    if summary.bear is not None:
        out["bear"] = summary.bear
    if summary.criminal is not None:
        out["criminal"] = summary.criminal
    return out


def _summary_of(adapter: Any, row: FoundryActor) -> dict | None:
    if adapter is None or not hasattr(adapter, "actor_to_member"):
        return None
    try:
        return summary_out(adapter.actor_to_member(dict(row.values or {})))
    except Exception:
        return None


def supports_members(adapter: Any) -> bool:
    return adapter is not None and hasattr(adapter, "member_fields")


def fields_for(adapter: Any) -> list[MemberField]:
    return list(adapter.member_fields()) if supports_members(adapter) else []


async def actors_view(
    db: AsyncSession, redis, campaign_id: uuid.UUID, ready: Any
) -> dict:
    """The body of ``GET /api/campaigns/{id}/foundry/actors``."""
    supported = (
        supports_members(ready.adapter)
        and ready.world is not None
        and not ready.mismatch
    )
    rows = await snapshot_rows(db, campaign_id) if ready.world is not None else []
    linked = {
        c.foundry_document_id: c.id
        for c in (
            (
                await db.execute(
                    select(CampaignCharacter).where(
                        CampaignCharacter.campaign_id == campaign_id,
                        CampaignCharacter.foundry_document_id.is_not(None),
                    )
                )
            )
            .scalars()
            .all()
        )
    }
    return {
        "synced_at": (max(r.synced_at for r in rows).isoformat() if rows else None),
        "connected": await foundry_push.holder_connected(redis, campaign_id),
        "supported": supported,
        "users": await users_view(db, campaign_id) if ready.world is not None else [],
        "actors": [
            {
                "document_id": r.document_id,
                "name": r.name,
                "owners": list(r.owners or []),
                "summary": _summary_of(ready.adapter, r),
                "character_id": (
                    str(linked[r.document_id]) if r.document_id in linked else None
                ),
            }
            for r in rows
        ],
    }


@dataclass
class MemberLinks:
    """What the members list needs to fill ``foundry`` on a character."""

    rows: dict[str, FoundryActor]
    adapter: Any
    synced_at: datetime | None

    def for_character(self, character: CampaignCharacter) -> dict | None:
        doc = character.foundry_document_id
        if not doc:
            return None
        row = self.rows.get(doc)
        return {
            "document_id": doc,
            "summary": _summary_of(self.adapter, row) if row is not None else None,
            "synced_at": (row.synced_at if row is not None else self.synced_at),
            "in_world": row is not None,
        }


async def load_member_links(db: AsyncSession, campaign_id: uuid.UUID) -> MemberLinks:
    from app.services.foundry_push import readiness

    ready = await readiness(db, campaign_id)
    rows = await snapshot_rows(db, campaign_id) if ready.world is not None else []
    return MemberLinks(
        rows={r.document_id: r for r in rows},
        adapter=ready.adapter,
        synced_at=max((r.synced_at for r in rows), default=None),
    )
