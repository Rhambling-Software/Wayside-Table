"""The shared screen (#1552): making one, pairing it, and what it may show.

``docs/design/shared-screen.md`` is the contract. A screen has no user; it holds
a secret token whose sha256 is the only thing stored. **Never log a token or a
code.**
"""

import hashlib
import secrets
import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.campaign import Campaign
from app.models.session import Session, SessionStatus
from app.models.shelf_reveal import REVEAL_TARGET_SCREEN, ShelfReveal
from app.models.table_screen import TableScreen

#: No 0/O/1/I/L: read across a room, typed on a phone.
CODE_ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"
CODE_LENGTH = 6
CODE_LIFETIME = timedelta(minutes=10)
#: A screen is let go this long after its session is played or called off.
ENDED_GRACE = timedelta(hours=12)
#: A screen never paired whose code lapsed this long ago is deleted.
UNPAIRED_KEEP = timedelta(days=1)
TOUCH_EVERY = timedelta(minutes=1)
# A backstop under the per-address rate limit (30 an hour, so at most about 60
# with two workers counting apart): no more than this many screens can wait to
# be paired from the last hour, which takes many addresses to reach, not one.
# A real table makes one or two (#1552 security review).
MAX_UNPAIRED_PER_HOUR = 5000

WRONG_CODE = (
    "Wayside Table can't find a screen showing that code. Check the code on the screen."
)
SCREEN_GONE = "This screen is not paired any more."
NO_SCREEN = "No screen is paired with this session."
WRONG_STATUS = "A screen can be paired once the session is confirmed."
NOT_ON = "You can only pause a session that is confirmed or being played."
#: A session the table is at, or about to be.
ON = (SessionStatus.confirmed, SessionStatus.in_progress)


class ScreenError(Exception):
    """A refusal with its status and sentence."""

    def __init__(self, status_code: int, detail: str):
        super().__init__(detail)
        self.status_code = status_code
        self.detail = detail


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def normalise_code(raw: str) -> str:
    return "".join(c for c in raw.upper() if c.isalnum())


def _new_code() -> str:
    return "".join(secrets.choice(CODE_ALPHABET) for _ in range(CODE_LENGTH))


async def _assign_code(db: AsyncSession, screen: TableScreen, now: datetime) -> None:
    """Give the screen a code no stored screen holds."""
    for _ in range(20):
        code = _new_code()
        taken = await db.scalar(select(TableScreen.id).where(TableScreen.code == code))
        if taken is None:
            screen.code = code
            screen.code_expires_at = now + CODE_LIFETIME
            return
    raise ScreenError(503, "Wayside Table could not make a pairing code. Try again.")


async def create_screen(db: AsyncSession) -> tuple[TableScreen, str]:
    now = datetime.now(timezone.utc)
    waiting = await db.scalar(
        select(func.count())
        .select_from(TableScreen)
        .where(
            TableScreen.session_id.is_(None),
            TableScreen.created_at >= now - timedelta(hours=1),
        )
    )
    if (waiting or 0) >= MAX_UNPAIRED_PER_HOUR:
        raise ScreenError(
            429,
            "Wayside Table has too many screens waiting to be paired. "
            "Try again in a few minutes.",
        )
    token = secrets.token_urlsafe(32)
    screen = TableScreen(token_hash=hash_token(token))
    await _assign_code(db, screen, now)
    db.add(screen)
    await db.flush()
    return screen, token


async def screen_for_token(db: AsyncSession, token: str) -> TableScreen | None:
    return await db.scalar(
        select(TableScreen).where(
            TableScreen.token_hash == hash_token(token),
            TableScreen.revoked_at.is_(None),
        )
    )


async def touch(db: AsyncSession, screen: TableScreen, now: datetime) -> None:
    if screen.last_seen_at is None or now - screen.last_seen_at >= TOUCH_EVERY:
        screen.last_seen_at = now
        await db.flush()


async def live_code(db: AsyncSession, screen: TableScreen, now: datetime) -> None:
    """An unpaired screen whose code has lapsed gets a fresh one."""
    if screen.session_id is None and (
        screen.code is None
        or screen.code_expires_at is None
        or screen.code_expires_at <= now
    ):
        screen.code = None
        await db.flush()
        await _assign_code(db, screen, now)
        await db.flush()


async def pair(db: AsyncSession, session: Session, raw_code: str, user_id: uuid.UUID):
    if session.status not in ON:
        raise ScreenError(409, WRONG_STATUS)
    now = datetime.now(timezone.utc)
    code = normalise_code(raw_code)
    screen = await db.scalar(
        select(TableScreen)
        .where(
            TableScreen.code == code,
            TableScreen.session_id.is_(None),
            TableScreen.revoked_at.is_(None),
            TableScreen.code_expires_at > now,
        )
        .with_for_update()
    )
    if not code or screen is None:
        raise ScreenError(404, WRONG_CODE)
    # The lowest number no paired screen holds: after an unpair, the next
    # screen is Screen 1 again rather than Screen 6 (rc2 test).
    held = set(
        (
            await db.scalars(
                select(TableScreen.number).where(
                    TableScreen.session_id == session.id,
                    TableScreen.revoked_at.is_(None),
                    TableScreen.number.is_not(None),
                )
            )
        ).all()
    )
    screen.session_id = session.id
    screen.paired_at = now
    screen.paired_by_id = user_id
    screen.number = next(n for n in range(1, len(held) + 2) if n not in held)
    screen.code = None
    screen.code_expires_at = None
    await db.flush()
    return screen


async def list_screens(db: AsyncSession, session_id: uuid.UUID) -> list[TableScreen]:
    rows = await db.execute(
        select(TableScreen)
        .where(TableScreen.session_id == session_id, TableScreen.revoked_at.is_(None))
        .order_by(TableScreen.number)
    )
    return list(rows.scalars().all())


async def has_paired_screen(db: AsyncSession, session_id: uuid.UUID) -> bool:
    return (
        await db.scalar(
            select(TableScreen.id)
            .where(
                TableScreen.session_id == session_id,
                TableScreen.revoked_at.is_(None),
            )
            .limit(1)
        )
    ) is not None


async def unpair(db: AsyncSession, session_id: uuid.UUID, screen_id: uuid.UUID) -> bool:
    screen = await db.scalar(
        select(TableScreen).where(
            TableScreen.id == screen_id,
            TableScreen.session_id == session_id,
            TableScreen.revoked_at.is_(None),
        )
    )
    if screen is None:
        return False
    screen.revoked_at = datetime.now(timezone.utc)
    await db.flush()
    return True


async def session_and_campaign(
    db: AsyncSession, screen: TableScreen
) -> tuple[Session, Campaign] | None:
    """The paired session and its campaign, or None when the campaign is in
    the trash (#405): a screen of a trashed campaign sees nothing."""
    row = (
        await db.execute(
            select(Session, Campaign)
            .join(Campaign, Campaign.id == Session.campaign_id)
            .where(Session.id == screen.session_id, Campaign.deleted_at.is_(None))
        )
    ).first()
    return (row[0], row[1]) if row else None


async def showing(db: AsyncSession, session_id: uuid.UUID) -> ShelfReveal | None:
    """The newest reveal made to the screen, or None once it has been taken
    back: that clears the screen rather than putting the one before it up again
    (D410). Only frozen title and player text are ever read from it."""
    rows = await db.execute(
        select(ShelfReveal)
        .where(
            ShelfReveal.session_id == session_id,
            ShelfReveal.targets.contains([REVEAL_TARGET_SCREEN]),
        )
        .order_by(ShelfReveal.revealed_at.desc())
        .limit(1)
    )
    newest = rows.scalar_one_or_none()
    return None if newest is None or newest.revoked_at is not None else newest


def paused(session: Session, reveal: ShelfReveal | None) -> bool:
    """Whether the screen says the table is paused (#1555): while the break is
    the newest thing the GM did there. A card or the lines and veils put up
    during a break are shown, as the GM asked for them."""
    since = session.break_started_at
    if since is None or session.status not in ON:
        return False
    later = [session.screen_lines_shown_at, reveal.revealed_at if reveal else None]
    return not any(at is not None and at > since for at in later)


async def sweep(db: AsyncSession, now: datetime) -> dict[str, int]:
    """Delete screens never paired whose code lapsed over a day ago, and revoke
    screens whose session ended 12 hours ago. Idempotent."""
    deleted = (
        await db.execute(
            TableScreen.__table__.delete().where(
                TableScreen.session_id.is_(None),
                TableScreen.code_expires_at < now - UNPAIRED_KEEP,
            )
        )
    ).rowcount
    # ``sessions`` has no completed_at: a played session ended when it was
    # scheduled to (the anchor session_feedback_service uses); a cancelled one
    # when it was cancelled.
    played = func.coalesce(
        Session.end_time, Session.confirmed_time, Session.started_at, Session.updated_at
    )
    called_off = func.coalesce(Session.cancelled_at, Session.updated_at)
    cutoff = now - ENDED_GRACE
    ended = (
        select(Session.id)
        .where(
            ((Session.status == SessionStatus.completed) & (played <= cutoff))
            | ((Session.status == SessionStatus.cancelled) & (called_off <= cutoff))
        )
        .scalar_subquery()
    )
    revoked = (
        await db.execute(
            update(TableScreen)
            .where(TableScreen.revoked_at.is_(None), TableScreen.session_id.in_(ended))
            .values(revoked_at=now)
        )
    ).rowcount
    return {"deleted": deleted or 0, "revoked": revoked or 0}
