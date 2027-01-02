"""Writing the demo campaigns: every row, directly, through the ORM.

The seed writes rows rather than calling the services that would normally make
them, because those services notify: creating a session queues a Celery task,
confirming one publishes to the bot, a join emails the GM. The only app code
called here is pure — ``series_service.iter_series_occurrences`` and
``compute_occurrence_times`` for dates, ``transcript_assembly.render_transcript_from_rows``
for the transcript text — and the tripwires in :mod:`demo.tripwires` prove the
run stays quiet anyway. Lane 11's sheets are the one exception: they are made
through the sheet services, which write rows and notify nobody
(:mod:`demo.engine_sheets`).

Scope is six campaigns and the invented people in them:

* **The Amberwake Accord** — the big one, owned and run by Dana, where the
  owner's account (``--member-user-id``) is an ordinary player;
* **The Amberwake Accord (GM copy)** — the same campaign again, written by the
  same code under its own ids (:class:`Variant`, #951), with the seats
  swapped: the owner's account owns and runs it, and Dana plays the owner's
  character — so every GM-only surface can be reviewed on the same data;
* **The Tuesday Tide** — a small one the owner's account *owns* and plays in
  (D93), with Dana as its GM;
* **The Salt Crown** and **Brinewatch** — two thin ones for Admin's pages;
* **Hollow & Ash** — a thin D&D 5e one (lane 11, D248), where the owner's
  account plays the drawing's 5e character.

Nothing else is read or written, with three exceptions that are read-only: the
member's own ``users`` row (to check it exists; it is never modified), the
built-in ``pf2e`` and ``dnd5e`` game systems (to link the campaigns and their
packs), and the built-in sheet definitions the sheets are made under.
"""

from __future__ import annotations

import uuid
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal
from zoneinfo import ZoneInfo

from sqlalchemy import delete, func, inspect as sa_inspect, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.attendance_proposal import AttendanceProposal, AttendanceProposalSource
from app.models.audit_log import AuditLog
from app.models.campaign import (
    AttendanceAutofillMode,
    Campaign,
    CampaignMember,
    MemberRole,
)
from app.models.campaign_arc import ArcStatus, CampaignArc
from app.models.campaign_character import CampaignCharacter, SessionCharacterOverride
from app.models.campaign_invite import (
    CampaignInvite,
    CampaignJoinRequest,
    InviteRedemption,
)
from app.models.campaign_ownership_offer import CampaignOwnershipOffer
from app.models.campaign_storyline import CampaignStoryline
from app.models.content_notice import ContentNotice
from app.models.content_pack import ContentPack
from app.models.discussion import (
    DiscussionAudiencePerson,
    DiscussionFollow,
    DiscussionPost,
    DiscussionRead,
    DiscussionThread,
)
from app.models.game_system import GameSystem
from app.models.generation_result import GenerationResult
from app.models.loot import GoldLedgerEntry, LootEntry, XpAward, XpAwardScope
from app.models.lore_entry import (
    LoreEntry,
    LoreEntryAlias,
    LoreEntryOwner,
    LoreEntryOwnerRole,
    LoreRelationship,
    LoreSessionAppearance,
    LoreType,
)
from app.models.lore_entry_draft import LoreDraftMode, LoreDraftStatus, LoreEntryDraft
from app.models.lore_entry_version import LoreEntryVersion
from app.models.milestone import Milestone
from app.models.notification import CampaignMute, Notification, NotificationSetting
from app.models.npc import NPC, NPCAppearance
from app.models.plot_thread import PlotThread, QuestStatus
from app.models.prep_item import PrepItem
from app.models.prep_sheet import PrepSheet
from app.models.reference_entry import ReferenceEntry
from app.models.safety import SafetyEntry, SafetySubmission
from app.models.scene import Scene
from app.models.session import (
    AudioProcessingStatus,
    LoreGenerationStatus,
    SchedulingMode,
    Session,
    SessionStatus,
)
from app.models.session_at_risk_notified import SessionAtRiskNotified
from app.models.session_attendance import RsvpStatus, SessionAttendance
from app.models.session_beat import SessionBeat, SummarisationRun
from app.models.session_feedback import SessionFeedback
from app.models.session_highlight import HighlightKind, SessionHighlight
from app.models.session_note import SessionNote, SessionNoteVersion
from app.models.session_pending_correction import SessionPendingCorrection
from app.models.session_reminder_sent import SessionReminderSent
from app.models.session_series import SeriesCadence, SessionSeries
from app.models.session_summary_version import SessionSummaryVersion
from app.models.session_usage import SessionUsage
from app.models.shelf_card import ShelfCard
from app.models.shelf_pin import ShelfPin
from app.models.shelf_reveal import ShelfReveal
from app.models.timeslot import TimeSlot
from app.models.transcript_feedback import TranscriptFeedback, TranscriptRating
from app.models.transcript_segment import TranscriptSegment
from app.models.user import User
from app.models.user_availability import UserAbsence, UserWeeklyAvailability
from app.models.vote import Availability, Vote
from app.services import wiki_text
from demo import world
from demo.content import Content, SessionScript, WikiArticle
from demo.engine_sheets import HOLLOW_ID, SheetsMixin
from demo.engine_wiki import WikiMixin
from demo.filler import Segment, expand
from demo.ids import DEMO_ISSUER, did, rng


@dataclass(frozen=True)
class Variant:
    """Which Amberwake Accord a :class:`Builder` is writing (#951).

    The seed writes The Amberwake Accord twice from the same code: once as
    itself, and once as **the GM copy**, a full mirror in which the owner's
    account sits in Dana's GM seat and Dana sits in the owner's player seat,
    so the owner can review every GM-only surface against the same data.

    * ``salt`` — ``None`` for the original. For a mirror, every id key but a
      person's (``user:…``) is prefixed with it before hashing, so every row
      the mirror writes has its own id and none collides with the original's.
      The invented people are shared: the same user rows, other memberships.
    * ``swap_seats`` — the owner takes the GM's seat (and everything the GM
      did); Dana takes the owner's seat (and their character, and everything
      they did).
    """

    salt: str | None
    name: str
    swap_seats: bool

    def did(self, key: str) -> uuid.UUID:
        if self.salt is None or key.startswith("user:"):
            return did(key)
        return did(f"{self.salt}:{key}")

    @property
    def campaign_id(self) -> uuid.UUID:
        return self.did(f"campaign:{world.CAMPAIGN_KEY}")


AMBERWAKE = Variant(salt=None, name="The Amberwake Accord", swap_seats=False)
GM_COPY = Variant(
    salt="gm-copy", name="The Amberwake Accord (GM copy)", swap_seats=True
)

MAIN_ID = AMBERWAKE.campaign_id
TUESDAY_ID = did(f"campaign:{world.TUESDAY_KEY}")
SALT_CROWN_ID = did(f"campaign:{world.SALT_CROWN_KEY}")
BRINEWATCH_ID = did(f"campaign:{world.BRINEWATCH_KEY}")
GM_COPY_ID = GM_COPY.campaign_id
CAMPAIGN_IDS = (
    MAIN_ID,
    TUESDAY_ID,
    SALT_CROWN_ID,
    BRINEWATCH_ID,
    GM_COPY_ID,
    HOLLOW_ID,
)

#: `content_notices` has no foreign key to a campaign at all (a notice must
#: outlive whatever it names — see the model's own docstring), so unlike
#: everything else the seed writes, a campaign's cascade never reaches these
#: on ``--reset``. Named explicitly here so :func:`delete_demo` can find them.
ADMIN_NOTICE_IDS = (
    did("notice:house-rules-received"),
    did("notice:house-rules-reviewing"),
    did("notice:salt-crown-marginalia"),
    did("notice:house-rules-rejected"),
)

#: Fake Discord ids for the transcript tracks. Below 2**22, so their snowflake
#: timestamp is the Discord epoch itself: no real account has one.
TRACKS: dict[str, str] = {
    key: str(3_000_001 + index)
    for index, key in enumerate(
        ["dana", *[p.key for p in world.PLAYERS], world.MEMBER, "jun"]
    )
}

#: The model name every scripted run records, so nobody mistakes it for a real one.
SCRIPTED_MODEL = "demo-seed (scripted, no AI)"

#: Reminder offsets the campaign uses; every future confirmed session gets a
#: "sent" row for each, so the reminder poller never posts about demo sessions.
REMINDER_OFFSETS = (1440, 60)


class SeedError(RuntimeError):
    """The seed refused to run (a missing member, a guard that failed)."""


def demo_user_ids() -> list[uuid.UUID]:
    return [did(f"user:{p.key}") for p in world.ALL_PEOPLE]


@dataclass
class SeedReport:
    """What a run wrote, for the CLI's summary and the tests."""

    ids: dict[str, set] = field(default_factory=lambda: defaultdict(set))
    missing_articles: list[str] = field(default_factory=list)
    missing_scripts: list[int] = field(default_factory=list)
    articles_written: int = 0
    scripts_written: int = 0
    tripwires_armed: list[str] = field(default_factory=list)
    tripwire_attempts: list[str] = field(default_factory=list)
    #: Files to write under ``settings.media_root`` once the transaction has
    #: committed: ``(path relative to media_root, bytes)`` (see write_media).
    files: list[tuple[str, bytes]] = field(default_factory=list)

    @property
    def counts(self) -> dict[str, int]:
        return {table: len(ids) for table, ids in sorted(self.ids.items())}


# ── Finding and deleting ──────────────────────────────────────────────────────


async def demo_exists(db: AsyncSession) -> bool:
    found = await db.scalar(
        select(func.count()).select_from(Campaign).where(Campaign.id.in_(CAMPAIGN_IDS))
    )
    return bool(found)


async def delete_demo(db: AsyncSession) -> None:
    """Delete every demo campaign, everything under it, and the invented people.

    Refuses if an invented person has been added to some other campaign since
    the last run: deleting them would reach into that campaign, which the seed
    must never do.
    """
    people = demo_user_ids()
    elsewhere = await db.scalar(
        select(func.count())
        .select_from(CampaignMember)
        .where(
            CampaignMember.user_id.in_(people),
            CampaignMember.campaign_id.notin_(CAMPAIGN_IDS),
        )
    )
    owned = await db.scalar(
        select(func.count())
        .select_from(Campaign)
        .where(Campaign.owner_id.in_(people), Campaign.id.notin_(CAMPAIGN_IDS))
    )
    if elsewhere or owned:
        raise SeedError(
            "An invented demo person is a member or owner of a campaign outside the "
            "demo. Remove them from it by hand first; the seed will not touch it."
        )
    await db.execute(delete(AuditLog).where(AuditLog.campaign_id.in_(CAMPAIGN_IDS)))
    # content_notices has no foreign key to a campaign (see ADMIN_NOTICE_IDS'
    # comment), so it is the one table the cascade below never reaches.
    await db.execute(
        delete(ContentNotice).where(ContentNotice.id.in_(ADMIN_NOTICE_IDS))
    )
    # Every child table cascades from campaigns (sessions, lore, loot, notes,
    # notifications, packs, invites, …) — the same cascade trash-purge uses.
    await db.execute(delete(Campaign).where(Campaign.id.in_(CAMPAIGN_IDS)))
    await db.execute(
        delete(User).where(User.id.in_(people), User.oidc_issuer == DEMO_ISSUER)
    )
    await db.flush()
    # The cascade ran in the database; drop the session's now-stale copies so
    # the rebuild can reuse the same ids.
    db.expunge_all()


def write_media(files: list[tuple[str, bytes]], media_root: str | None = None) -> int:
    """Replace the demo campaigns' files under the media root with *files*.

    Called by the CLI only **after** the transaction has committed (and never
    for ``--dry-run``), so a run that fails or is rolled back leaves the disk
    as it was. First removes every demo campaign's own directory — private,
    and the public one a picture used before #894 — so ``--reset`` leaves no
    file from the last run behind; then writes *files*. Every path must lie
    under ``private/campaigns/<a demo campaign>/``: nothing else on the
    server's media volume is ever touched. Returns how many files it wrote.
    """
    import shutil
    from pathlib import Path

    from app.config import settings

    root = Path(media_root or settings.media_root).resolve()
    allowed = [root / "private" / "campaigns" / str(cid) for cid in CAMPAIGN_IDS]
    for rel, _data in files:
        target = (root / rel).resolve()
        if not any(target.is_relative_to(base) for base in allowed):
            raise SeedError(f"refusing to write {rel}: not a demo campaign's file")
    for cid in CAMPAIGN_IDS:
        for base in (
            root / "private" / "campaigns" / str(cid),
            root / "campaigns" / str(cid),
        ):
            shutil.rmtree(base, ignore_errors=True)
    for rel, data in files:
        target = root / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
    return len(files)


# ── The builder ───────────────────────────────────────────────────────────────


class Builder(WikiMixin, SheetsMixin):
    def __init__(
        self,
        db: AsyncSession,
        member: User,
        now: datetime,
        content: Content,
        variant: Variant = AMBERWAKE,
        report: SeedReport | None = None,
    ) -> None:
        self.db = db
        self.member = member
        self.variant = variant
        #: The Amberwake campaign this builder writes: the original, or the GM
        #: copy. Everything below keys off it, never off ``MAIN_ID``.
        self.main_id = variant.campaign_id
        self.now = now.astimezone(timezone.utc)
        self.content = content
        self.report = report if report is not None else SeedReport()
        self.tz = ZoneInfo(world.CAMPAIGN_TZ)
        # The two seats (#951). ``gm`` is whoever sits in the GM's chair and
        # is credited with everything the GM did; ``member_id`` whoever sits
        # in the owner's player chair (``world.MEMBER``), with its character.
        dana = did("user:dana")
        if variant.swap_seats:
            self.gm, self.member_id = member.id, dana
            self.gm_name = member.effective_display_name
            self.member_name = world.GM.name
        else:
            self.gm, self.member_id = dana, member.id
            self.gm_name = world.GM.name
            self.member_name = member.effective_display_name
        #: How the GM signs an edit note ("Edited by Dana: …").
        self.gm_short = self.gm_name.split()[0] if self.gm_name.strip() else "the GM"
        self.pf2e: GameSystem | None = None
        self.lore_ids: dict[str, uuid.UUID] = {}  # slug -> id, present articles only
        self.last_date = self._last_session_date()
        self.sessions: dict[int, Session] = {}  # main campaign's played, by number
        self.pending: list = []

    # — bookkeeping —

    def add(self, obj) -> None:
        """Queue *obj* for the next :meth:`flush`, and record its id."""
        self.pending.append(obj)
        mapper = sa_inspect(obj).mapper
        key = tuple(getattr(obj, col.key) for col in mapper.primary_key)
        self.report.ids[mapper.local_table.name].add(key if len(key) > 1 else key[0])

    async def flush(self) -> None:
        """Insert what is queued, one table at a time in foreign-key order.

        Most of these models have no ORM relationship between them, only
        foreign keys, and the unit of work orders inserts by relationships —
        so a batch left to it can insert a child before its parent. Within a
        table, rows go in the order they were queued (a recomposed run after
        the run it came from).
        """
        from app.database import Base

        order = {
            table.name: index for index, table in enumerate(Base.metadata.sorted_tables)
        }
        groups: dict[str, list] = defaultdict(list)
        for obj in self.pending:
            groups[sa_inspect(obj).mapper.local_table.name].append(obj)
        self.pending = []
        for table in sorted(groups, key=order.__getitem__):
            self.db.add_all(groups[table])
            await self.db.flush()
        await self.db.flush()

    def did(self, key: str) -> uuid.UUID:
        """The id for *key* in this builder's campaign (see :class:`Variant`)."""
        return self.variant.did(key)

    def uid(self, key: str) -> uuid.UUID:
        """The account in *key*'s seat: the member's and Dana's swap in the
        GM copy; everybody else is themselves."""
        if key == world.MEMBER:
            return self.member_id
        if key == world.GM.key:
            return self.gm
        return did(f"user:{key}")

    def sid(self, number: int, campaign: str = world.CAMPAIGN_KEY) -> uuid.UUID:
        return self.did(f"session:{campaign}:{number}")

    # — time —

    def _last_session_date(self) -> date:
        """The latest evening whose session had finished 30 minutes before now.

        So the most recent session is always inside the star-and-wish window
        (36 hours from its end) for at least half a day after a run.
        """
        local = self.now.astimezone(self.tz)
        day = local.date()
        while True:
            start = datetime.combine(day, time(world.SESSION_HOUR)).replace(
                tzinfo=self.tz
            )
            if start + timedelta(minutes=world.SESSION_MINUTES) <= self.now - timedelta(
                minutes=30
            ):
                return day
            day -= timedelta(days=1)

    def session_date(self, number: int) -> date:
        return self.last_date - timedelta(days=7 * (world.LAST_PLAYED - number))

    def times(
        self, day: date, hour: int = world.SESSION_HOUR
    ) -> tuple[datetime, datetime]:
        from app.services.series_service import compute_occurrence_times

        return compute_occurrence_times(
            day, time(hour), world.CAMPAIGN_TZ, world.SESSION_MINUTES
        )

    def start_of(self, number: int) -> datetime:
        return self.times(self.session_date(number))[0]

    # — entry point —

    async def build(self) -> SeedReport:
        """Every demo campaign: the original Amberwake and the rest, then the
        GM copy (#951) from the same code with the seats swapped."""
        if self.variant is not AMBERWAKE:
            raise SeedError("build() writes the original; a mirror is mirror()'s")
        self.pf2e = await self.db.scalar(
            select(GameSystem).where(GameSystem.key == "pf2e")
        )
        await self._build_original()
        mirror = Builder(
            self.db,
            self.member,
            self.now,
            self.content,
            variant=GM_COPY,
            report=self.report,
        )
        await mirror.mirror(self.pf2e)
        self.report.missing_articles = self.content.missing_articles
        self.report.missing_scripts = self.content.missing_scripts
        self.report.articles_written = len(self.content.articles)
        self.report.scripts_written = len(self.content.scripts)
        return self.report

    async def mirror(self, pf2e: GameSystem | None) -> None:
        """The Amberwake Accord again, as this builder's :class:`Variant`: the
        same steps as the original's, minus the people (shared) and the other
        campaigns (not mirrored). Run after the original is complete."""
        self.pf2e = pf2e
        await self.main_campaign()
        await self.flush()
        await self.prep_and_planning()
        await self.flush()
        await self.lane8()
        await self.sheets()
        from app.services.party_service import ensure_main_party

        await ensure_main_party(self.db, self.main_id)
        await self.flush()

    async def _build_original(self) -> None:
        await self.people()
        await self.main_campaign()
        await self.tuesday_campaign()
        await self.admin_campaigns()
        await self.flush()
        # Last: a sheet names sessions in both campaigns, and runs, rules and
        # articles made above.
        await self.prep_and_planning()
        await self.flush()
        # Lane 8 (#734): parties, items, handouts, pictures, maps, the link
        # index and the wiki's feed, now every page and person exists.
        await self.lane8()
        # Lane 11 (#737): sheets and blocks, now every page, pack and party
        # exists; then Hollow & Ash, the 5e table (D248).
        await self.sheets()
        await self.hollow_and_ash()
        await self.flush()
        # Every campaign has its main party (D168) with every active character
        # in one; the rows above already make it so, and this proves it — it
        # would add a party or a member only if the seed had missed one.
        from app.services.party_service import ensure_main_party

        for campaign_id in (self.main_id, TUESDAY_ID, HOLLOW_ID):
            await ensure_main_party(self.db, campaign_id)
        await self.flush()

    # ── People ────────────────────────────────────────────────────────────────

    async def people(self) -> None:
        start = self.start_of(1) - timedelta(days=30)
        for person in world.ALL_PEOPLE:
            user_id = self.did(f"user:{person.key}")
            self.add(
                User(
                    id=user_id,
                    oidc_sub=f"demo-{person.key}",
                    oidc_issuer=DEMO_ISSUER,
                    display_name=person.name,
                    email=f"{person.key}@demo.invalid",
                    pronouns=person.pronouns,
                    timezone=person.timezone,
                    created_at=(
                        self.now - timedelta(days=person.created_days_ago)
                        if person.created_days_ago is not None
                        else start
                    ),
                    # NULL ("never signed in") for everyone except Rook, whose
                    # story needs a stale owner (#879, D145).
                    last_login_at=(
                        self.now - timedelta(days=person.last_login_days_ago)
                        if person.last_login_days_ago is not None
                        else None
                    ),
                )
            )
            for weekday, begin, end in person.free:
                self.add(
                    UserWeeklyAvailability(
                        id=self.did(f"free:{person.key}:{weekday}"),
                        user_id=user_id,
                        weekday=weekday,
                        start_time=time.fromisoformat(begin),
                        end_time=time.fromisoformat(end),
                    )
                )
            for days, length, note in person.away:
                first = self.last_date + timedelta(days=days)
                self.add(
                    UserAbsence(
                        id=self.did(f"away:{person.key}:{days}"),
                        user_id=user_id,
                        start_date=first,
                        end_date=first + timedelta(days=length - 1),
                        note=note,
                    )
                )
            # Every external channel explicitly off. The default is off too;
            # these rows say so, so a later change of default cannot make an
            # invented person start receiving (undeliverable) email.
            for category, channel in (
                ("sessions", "email"),
                ("recaps", "email"),
                ("sessions", "discord_dm"),
            ):
                self.add(
                    NotificationSetting(
                        user_id=user_id,
                        category=category,
                        channel=channel,
                        enabled=False,
                    )
                )
        await self.flush()

    # ── The Amberwake Accord ─────────────────────────────────────────────────

    async def main_campaign(self) -> None:
        created = self.start_of(1) - timedelta(days=14)
        self.add(
            Campaign(
                id=self.main_id,
                name=self.variant.name,
                ai_enabled=True,
                owner_id=self.gm,
                game_system="Pathfinder 2e",
                game_system_id=self.pf2e.id if self.pf2e else None,
                description="A chartered company, a drowned road, and nine people who should not have opened that ledger.",
                timezone=world.CAMPAIGN_TZ,
                transcription_language="en",
                reminder_offsets_minutes=list(REMINDER_OFFSETS),
                quorum_min_players=6,
                players_can_add_loot=True,
                summary_instructions="Write in this style: an in-world historian",
                join_requires_approval=True,
                default_scheduling_mode="vote",
                highlights_in_discord=False,
                recap_in_reminder=True,
                attendance_autofill=AttendanceAutofillMode.propose,
                audio_retention_mode="retain_indefinitely",
                transcript_retention_mode="retain_indefinitely",
                next_session_number=29,
                # D123: this table lets the bot in three quarters of an hour
                # before the start, not the default half hour.
                recording_start_window_minutes=world.RECORDING_START_WINDOW_MINUTES,
                next_session_title_suggestions=[
                    {
                        "title": "The Provost's Door",
                        "description": "Through the door, or back up the stair.",
                    },
                    {
                        "title": "Slack Water",
                        "description": "One hour, and the sluice refills.",
                    },
                    {
                        "title": "A Room With No Windows",
                        "description": "Where Mercy Adlam keeps what she keeps dry.",
                    },
                ],
                next_session_title_suggestions_generated_at=self.start_of(
                    world.LAST_PLAYED
                )
                + timedelta(hours=2),
                created_at=created,
            )
        )
        await self.flush()
        self.add(
            CampaignMember(
                campaign_id=self.main_id,
                user_id=self.gm,
                role=MemberRole.gm,
                joined_at=created,
            )
        )
        for index, person in enumerate(world.PLAYERS):
            self.add(
                CampaignMember(
                    campaign_id=self.main_id,
                    user_id=self.did(f"user:{person.key}"),
                    role=MemberRole.player,
                    joined_at=created + timedelta(days=1 + index),
                )
            )
        self.add(
            CampaignMember(
                campaign_id=self.main_id,
                user_id=self.member_id,
                role=MemberRole.player,
                joined_at=created + timedelta(days=5),
            )
        )
        await self.flush()

        await self.series()
        await self.past_sessions()
        await self.upcoming_sessions()
        await self.flush()
        await self.wiki()
        # Lane 11: the NPC page Hesper's old sheet becomes a block on.
        self.hesper_block_page()
        await self.characters()
        await self.flush()
        await self.session_content()
        await self.party_ledgers()
        await self.quests_npcs_story()
        # The rules first: Session 24's shelf has cards made from them.
        await self.house_rules()
        await self.shelf_and_workbench()
        await self.talking()
        await self.table_rules()
        await self.membership_paperwork()
        await self.notifications()
        await self.audit()
        # Lane 10 (D124, D227): Dana's bot tests, and what they spent.
        await self.recording_tests(self.main_id)

    # — sessions —

    async def series(self) -> None:
        first = self.session_date(world.SERIES_FIRST)
        self.add(
            SessionSeries(
                id=self.did("series:amberwake"),
                campaign_id=self.main_id,
                cadence=SeriesCadence.weekly,
                weekday=first.weekday(),
                time_of_day=time(world.SESSION_HOUR),
                start_date=first,
                count=world.SERIES_COUNT,
                default_duration_minutes=world.SESSION_MINUTES,
                title_template=None,
                created_by=self.gm,
                active=True,
                created_at=self.start_of(world.SERIES_FIRST) - timedelta(days=9),
            )
        )
        await self.flush()

    def _series_fields(self, number: int, is_series: bool) -> dict:
        if not is_series:
            return {}
        return {
            "series_id": self.did("series:amberwake"),
            "series_occurrence_date": self.session_date(number)
            if number <= world.LAST_PLAYED
            else self.last_date + timedelta(days=7 * (number - world.LAST_PLAYED)),
        }

    async def past_sessions(self) -> None:
        for cancelled in world.CANCELLED_PAST:
            start, end = self.times(self.session_date(cancelled.number))
            self.add(
                Session(
                    id=self.sid(cancelled.number),
                    campaign_id=self.main_id,
                    number=cancelled.number,
                    title=cancelled.title,
                    scheduling_mode=SchedulingMode.direct,
                    status=SessionStatus.cancelled,
                    confirmed_time=start,
                    end_time=end,
                    created_by=self.gm,
                    created_at=start - timedelta(days=10),
                    updated_at=start - timedelta(days=2),
                    cancel_reason=cancelled.reason,
                    cancelled_at=start - timedelta(days=2),
                    cancelled_by_id=self.gm,
                )
            )
            self._slot(cancelled.number, start)
        for played in world.PLAYED:
            self._played_session(played)

    def _slot(
        self,
        number: int,
        when: datetime,
        index: int = 0,
        campaign: str = world.CAMPAIGN_KEY,
    ) -> uuid.UUID:
        slot_id = self.did(f"slot:{campaign}:{number}:{index}")
        self.add(
            TimeSlot(
                id=slot_id,
                session_id=self.sid(number, campaign),
                proposed_time=when,
                created_at=when - timedelta(days=10),
            )
        )
        return slot_id

    def _played_session(self, played: world.Played) -> None:
        start, end = self.times(self.session_date(played.number))
        processed = end + timedelta(minutes=25)
        approved_at = end + timedelta(days=1, hours=3)
        fields: dict = dict(
            recorded_seconds=3600,
            audio_processed_at=processed,
            transcript_updated_at=processed,
            audio_processing_status=AudioProcessingStatus.approved,
            audio_trashed_at=approved_at,
            audio_trashed_by_id=self.gm,
            audio_deleted_at=approved_at,
            content_approved_at=approved_at,
            content_approved_by_id=self.gm,
            post_session_tasks={
                "campaign_storyline": {
                    "status": "succeeded",
                    "error": None,
                    "at": processed.isoformat(),
                },
                "journal_entry": {
                    "status": "skipped",
                    "error": None,
                    "at": processed.isoformat(),
                },
                "title_suggestions": {
                    "status": "succeeded",
                    "error": None,
                    "at": processed.isoformat(),
                },
                "recap_email": {
                    "status": "skipped",
                    "error": None,
                    "at": processed.isoformat(),
                },
            },
        )
        if played.after == world.AFTER_AUDIO_IN_BIN:
            fields.update(
                audio_processing_status=AudioProcessingStatus.trashed,
                audio_deleted_at=None,
                audio_deletion_warned_at=approved_at + timedelta(hours=1),
            )
        if played.after == world.AFTER_AWAITING_REVIEW:
            fields.update(
                audio_processing_status=AudioProcessingStatus.ready,
                audio_trashed_at=None,
                audio_trashed_by_id=None,
                audio_deleted_at=None,
                content_approved_at=None,
                content_approved_by_id=None,
                lore_generation_status=LoreGenerationStatus.ready,
                lore_generation_progress_at=processed + timedelta(minutes=6),
                attendance_unmatched_speakers=["Sam (at Tomás's place)"],
                post_session_tasks=None,
            )
        if played.number == world.LAST_PLAYED:
            # D116: when play began — the recording's start, a few minutes
            # after the confirmed time. The quick note's stamps count from it.
            fields["started_at"] = start + timedelta(
                minutes=world.LAST_PLAYED_STARTED_LATE_MINUTES
            )
        if played.number <= world.HESPER.last:
            fields["erasure_notes"] = [
                {
                    "note": f"Contributions from a former member were removed on {(self.start_of(7) + timedelta(days=2)).date().isoformat()}",
                    "member_user_id": str(self.did("user:jun")),
                    "erased_at": (self.start_of(7) + timedelta(days=2)).isoformat(),
                }
            ]
        session = Session(
            id=self.sid(played.number),
            campaign_id=self.main_id,
            number=played.number,
            title=played.title,
            description=played.line,
            scheduling_mode=SchedulingMode.direct,
            status=SessionStatus.completed,
            confirmed_time=start,
            end_time=end,
            created_by=self.gm,
            created_at=start - timedelta(days=10),
            updated_at=processed,
            # canonical_names holds the name generator's picks
            # ({category, prompt, selected_name, ...}), not who was there; a
            # bare name here makes the session fail to load.
            canonical_names=[],
            beat_notes=f"Want: {played.line} Keep it moving; let {', '.join(world.CHAR_BY_KEY[k].short for k in played.shines)} carry it.",
            **self._series_fields(played.number, played.series),
            **fields,
        )
        self.sessions[played.number] = session
        self.add(session)
        self._slot(played.number, start)

    async def upcoming_sessions(self) -> None:
        for upcoming in world.UPCOMING:
            day = self.last_date + timedelta(days=7 * upcoming.weeks)
            start, end = self.times(day)
            base = dict(
                id=self.sid(upcoming.number),
                campaign_id=self.main_id,
                number=upcoming.number,
                title=upcoming.title,
                description=upcoming.line or None,
                created_by=self.gm,
                created_at=self.now - timedelta(days=6 - upcoming.weeks % 3),
                updated_at=self.now - timedelta(days=1),
                **self._series_fields(upcoming.number, upcoming.series),
                # The prep sheet's Beats (lane 6): one a line.
                beat_notes=upcoming.beats or None,
            )
            if upcoming.state in ("confirmed", "at_risk"):
                extra = {}
                if upcoming.number == 24:
                    extra = dict(
                        cancel_reason=world.SESSION_24_UNCANCELLED_REASON,
                        cancelled_at=self.now - timedelta(days=4),
                        cancelled_by_id=self.gm,
                        uncancelled_at=self.now - timedelta(days=3),
                    )
                self.add(
                    Session(
                        scheduling_mode=SchedulingMode.direct,
                        status=SessionStatus.confirmed,
                        confirmed_time=start,
                        end_time=end,
                        **base,
                        **extra,
                    )
                )
                self._slot(upcoming.number, start)
                for offset in REMINDER_OFFSETS:
                    # Claimed in advance so the live reminder poller never posts
                    # about a demo session (it may fall back to a real webhook).
                    self.add(
                        SessionReminderSent(
                            id=self.did(f"reminder:{upcoming.number}:{offset}"),
                            session_id=self.sid(upcoming.number),
                            offset_minutes=offset,
                            sent_at=self.now,
                        )
                    )
                if upcoming.state == "at_risk":
                    self.add(
                        SessionAtRiskNotified(
                            id=self.did(f"at-risk:{upcoming.number}"),
                            session_id=self.sid(upcoming.number),
                            confirmed_time=start,
                            notified_at=self.now - timedelta(hours=5),
                        )
                    )
            elif upcoming.state == "vote":
                self.add(
                    Session(
                        scheduling_mode=SchedulingMode.vote,
                        status=SessionStatus.proposed,
                        vote_reminder_sent_at=self.now - timedelta(hours=20),
                        **base,
                    )
                )
                for index, (days, hour) in enumerate(
                    ((0, 19), (1, 19), (2, 19), (5, 13))
                ):
                    self._slot(
                        upcoming.number,
                        self.times(day + timedelta(days=days), hour)[0],
                        index,
                    )
            elif upcoming.state == "pencilled":
                self.add(
                    Session(
                        scheduling_mode=SchedulingMode.tentative,
                        status=SessionStatus.proposed,
                        **base,
                    )
                )
                self._slot(upcoming.number, start)
            elif upcoming.state == "cancelled":
                self.add(
                    Session(
                        scheduling_mode=SchedulingMode.direct,
                        status=SessionStatus.cancelled,
                        confirmed_time=start,
                        end_time=end,
                        cancel_reason=world.SESSION_28_CANCEL_REASON,
                        cancelled_at=self.now - timedelta(days=1),
                        cancelled_by_id=self.gm,
                        **base,
                    )
                )
                self._slot(upcoming.number, start)
        await self.flush()
        await self._upcoming_answers()

    async def _upcoming_answers(self) -> None:
        players = [p.key for p in world.PLAYERS]
        # RSVPs. The owner's account answers nothing: "Are you in?" waits on it.
        rsvps = {
            24: dict(
                priya="yes",
                marcus="yes",
                tomas="yes",
                ines="maybe",
                ade="yes",
                yusuf="yes",
                meilin="yes",
            ),
            25: dict(
                priya="yes",
                marcus="no",
                tomas="yes",
                ines="no",
                ade="yes",
                yusuf="maybe",
                meilin="no",
            ),
            27: dict(
                priya="maybe", marcus="yes", tomas="maybe", ade="maybe", yusuf="yes"
            ),
        }
        for number, answers in rsvps.items():
            for key in players:
                answer = answers.get(key)
                if answer is None:
                    continue
                self.add(
                    SessionAttendance(
                        id=self.did(f"attendance:amberwake:{number}:{key}"),
                        session_id=self.sid(number),
                        user_id=self.uid(key),
                        attended=False,
                        rsvp_status=RsvpStatus(answer),
                        rsvp_at=self.now - timedelta(days=2, hours=players.index(key)),
                        noted_at=self.now - timedelta(days=2, hours=players.index(key)),
                    )
                )
        # The vote: a tie between the first two evenings, and everyone but the
        # owner's account has voted (their vote is waiting on them).
        grid = {
            "dana": "yyym",
            "priya": "yyym",
            "marcus": "nnym",
            "tomas": "yyny",
            "ines": "mnny",
            "ade": "nymn",
            "yusuf": "ymny",
            "meilin": "yynm",
        }
        letters = {"y": Availability.yes, "m": Availability.maybe, "n": Availability.no}
        for key, row in grid.items():
            for index, letter in enumerate(row):
                self.add(
                    Vote(
                        id=self.did(f"vote:26:{key}:{index}"),
                        time_slot_id=self.did(f"slot:{world.CAMPAIGN_KEY}:26:{index}"),
                        user_id=self.uid(key),
                        availability=letters[letter],
                        updated_at=self.now - timedelta(days=1, hours=len(key)),
                    )
                )

    # — the wiki —

    async def wiki(self) -> None:
        for slug, article in self.content.articles.items():
            self.lore_ids[slug] = self.did(f"lore:amberwake:{slug}")
        appearances: dict[str, set[int]] = defaultdict(set)
        for played in world.PLAYED:
            for slug in played.wiki:
                appearances[slug].add(played.number)
        for slug, article in self.content.articles.items():
            sessions = sorted(appearances[slug] | set(article.sessions))
            self._article(article, sessions)
        self.lore_ids[world.RING[0]] = self.ring_page(self.main_id)
        await self.flush()
        # The rest of the article's rows, now every entry exists.
        for slug, article in self.content.articles.items():
            self._article_extras(
                article, sorted(appearances[slug] | set(article.sessions))
            )
        self._trashed_entry()
        self._proposals()
        await self.flush()
        self._drafts()

    def _private_header(self, article: WikiArticle) -> str:
        """Who a character page's private notes are for: its character, when
        a player owns the page (the migration's rule), else the GMs."""
        if article.kind == "player_character" and self._author(article) != self.gm:
            character = next(
                (c for c in world.CHARACTERS if c.slug == article.slug), None
            )
            if character is not None:
                return wiki_text.header_for(character_names=(character.name,))
        return ":::gm"

    def _author(self, article: WikiArticle) -> uuid.UUID:
        if article.kind == "player_character":
            character = next(
                (
                    c
                    for c in (*world.CHARACTERS, world.HESPER)
                    if c.slug == article.slug
                ),
                None,
            )
            if character is not None:
                return self.uid(character.player)
        return self.gm

    def _structured(self, article: WikiArticle) -> tuple[list[dict], list[dict]]:
        sidebar = [
            {
                "id": str(self.did(f"sidebar:{article.slug}:{i}")),
                "label": f.label,
                "value": f.value,
                "visibility": f.visibility,
                "related_entry_id": None,
                "start_session_id": None,
                "end_session_id": None,
            }
            for i, f in enumerate(article.sidebar)
        ]
        timeline = [
            {
                "id": str(self.did(f"event:{article.slug}:{i}")),
                "title": e.title,
                "details": e.details,
                "visibility": e.visibility,
                "related_entry_id": None,
                "session_id": str(self.sid(e.session)) if e.session else None,
                "milestone_id": None,
                "start_session_id": None,
                "end_session_id": None,
            }
            for i, e in enumerate(article.timeline)
        ]
        return sidebar, timeline

    def _article(self, article: WikiArticle, sessions: list[int]) -> None:
        first = sessions[0] if sessions else None
        created = (
            self.start_of(first) + timedelta(days=1)
            if first
            else self.start_of(1) - timedelta(days=7)
        )
        sidebar, timeline = self._structured(article)
        stats = None
        if article.stats is not None and self.pf2e is not None:
            stats = {
                "system": "pf2e",
                "schema_version": 1,
                "values": article.stats,
                "visibility": article.stats_visibility,
            }
        self.add(
            LoreEntry(
                id=self.lore_ids[article.slug],
                campaign_id=self.main_id,
                entry_type=LoreType(article.kind),
                title=article.title,
                pronouns=article.pronouns,
                # Lane 8: the notes are blocks in the text, where the
                # migration (8a1b2c3d4e5f) would have put them; footnotes
                # (IS-130) at the foot of the page's own text.
                body=self._article_body(article),
                # Who sees the page (D166), and its private picture (#894).
                **self._page_audience(article.slug),
                image_url=self._picture_url(self.main_id, article.slug),
                version_id=self.did(f"version-id:{world.CAMPAIGN_KEY}:{article.slug}"),
                summary=article.summary,
                linked_session_id=self.sid(first) if first else None,
                created_by=self._author(article),
                created_at=created,
                updated_at=self.start_of(sessions[-1]) + timedelta(days=1)
                if sessions
                else created,
                sidebar_fields=sidebar,
                timeline_events=timeline,
                stats=stats,
            )
        )

    def _article_body(self, article: WikiArticle) -> str:
        return wiki_text.compose_legacy(
            article.gm_notes,
            article.body + self.footnotes(article.slug),
            article.player_notes,
            self._private_header(article),
        )

    def _article_extras(self, article: WikiArticle, sessions: list[int]) -> None:
        entry_id = self.lore_ids[article.slug]
        if article.slug == world.GM_ONLY_EDIT:
            self.gm_only_edit(
                article, self._article_body(article), *self._structured(article)
            )
        for alias in article.aliases:
            self.add(
                LoreEntryAlias(
                    id=self.did(f"alias:{article.slug}:{alias}"),
                    lore_entry_id=entry_id,
                    alias=alias,
                )
            )
        for number in sessions:
            self.add(
                LoreSessionAppearance(
                    lore_entry_id=entry_id, session_id=self.sid(number)
                )
            )
        for index, rel in enumerate(article.relationships):
            target = self.lore_ids.get(rel.target)
            if target is None:
                continue  # the target's article is not written yet
            self.add(
                LoreRelationship(
                    id=self.did(f"relationship:{article.slug}:{index}"),
                    campaign_id=self.main_id,
                    from_entry_id=entry_id,
                    to_entry_id=target,
                    relation_label=rel.label,
                    inverse_label=rel.inverse,
                    created_by=self.gm,
                )
            )
        if article.kind == "player_character":
            player = self._author(article)
            if player != self.gm:
                self.add(
                    LoreEntryOwner(
                        lore_entry_id=entry_id,
                        user_id=player,
                        owner_role=LoreEntryOwnerRole.primary,
                    )
                )
        # Earlier versions: the article as it stood, a paragraph shorter each
        # time, going back. How a wiki page actually grows.
        paragraphs = [p for p in article.body.split("\n\n") if p.strip()]
        versions = 1 + (int(did(article.slug).hex[:4], 16) % 3)
        editors = [self.gm, self.uid("priya"), self.uid("marcus"), self.gm]
        for step in range(versions):
            keep = max(1, len(paragraphs) - (versions - step))
            anchor = (
                self.start_of(sessions[min(step, len(sessions) - 1)])
                if sessions
                else self.start_of(1)
            )
            self.add(
                LoreEntryVersion(
                    id=self.did(f"lore-version:{article.slug}:{step}"),
                    lore_entry_id=entry_id,
                    entry_type=article.kind,
                    title=article.title,
                    pronouns=article.pronouns,
                    body=wiki_text.compose_legacy(
                        article.gm_notes if step else None,
                        "\n\n".join(paragraphs[:keep]),
                    ),
                    sidebar_fields=[],
                    timeline_events=[],
                    edited_by=editors[step % len(editors)],
                    created_at=anchor + timedelta(days=1, hours=step),
                )
            )

    def _trashed_entry(self) -> None:
        self.add(
            LoreEntry(
                id=self.did("lore:amberwake:trashed-quill-duplicate"),
                campaign_id=self.main_id,
                entry_type=LoreType.npc,
                title="Quill (duplicate)",
                body="Made twice by accident after Session 14. The real page is Sister Quill.",
                created_by=self.uid("ade"),
                created_at=self.start_of(14) + timedelta(days=1),
                deleted_at=self.start_of(15),
                deleted_by_id=self.gm,
            )
        )
        # Lane 8: a second one, going soon — two days inside the default
        # 30-day trash window, so the page says so. The nightly purge deletes
        # it for real if the seed is not re-run; ``--reset`` writes it back.
        self.add(
            LoreEntry(
                id=self.did("lore:amberwake:trashed-old-tally"),
                campaign_id=self.main_id,
                entry_type=LoreType.document,
                title="Ferry tally (old draft)",
                body="Superseded by the ferrymen's tally sheet.",
                created_by=self.gm,
                created_at=self.start_of(11),
                deleted_at=self.now - timedelta(days=28),
                deleted_by_id=self.gm,
            )
        )

    def _proposals(self) -> None:
        proposed_at = self.start_of(world.LAST_PLAYED) + timedelta(hours=1, minutes=40)
        for key, kind, title, body, target in world.PROPOSALS:
            target_id = self.lore_ids.get(target) if target else None
            if target and target_id is None:
                continue  # proposes an update to an article not written yet
            self.add(
                LoreEntry(
                    id=self.did(f"proposal:amberwake:{key}"),
                    campaign_id=self.main_id,
                    entry_type=LoreType(kind),
                    title=title,
                    body=body,
                    linked_session_id=self.sid(world.LAST_PLAYED),
                    proposed_for_entry_id=target_id,
                    proposed_by_bot=True,
                    bot_proposed_at=proposed_at,
                    created_at=proposed_at,
                )
            )

    def _drafts(self) -> None:
        for slug, mode, status, directive, added in world.DRAFTS:
            article = self.content.articles.get(slug)
            if article is None:
                continue
            body = f"{article.body}\n\n{added}".strip() if added else article.body
            self.add(
                LoreEntryDraft(
                    id=self.did(f"draft:{slug}"),
                    lore_entry_id=self.lore_ids[slug],
                    status=LoreDraftStatus(status),
                    mode=LoreDraftMode(mode),
                    current_title=article.title,
                    current_pronouns=article.pronouns,
                    current_body=body,
                    iteration_count=1 if status != "generating" else 0,
                    last_directive=directive,
                    last_error="The model did not answer in time."
                    if status == "failed"
                    else None,
                    requested_by=self.gm,
                    requested_at=self.now - timedelta(days=1),
                )
            )

    # — characters —

    async def characters(self) -> None:
        by_player: dict[str, int] = defaultdict(int)
        for character in world.CHARACTERS:
            position = by_player[character.player]
            by_player[character.player] += 1
            self.add(
                CampaignCharacter(
                    id=self.did(f"character:{character.key}"),
                    campaign_id=self.main_id,
                    user_id=self.uid(character.player),
                    name=character.name,
                    pronouns=character.pronouns,
                    lore_entry_id=self.lore_ids.get(character.slug),
                    sheet_notes=f"{character.cls} 7",
                    heard_as=list(character.heard_as),
                    is_active=character.last is None,
                    position=position,
                    created_at=self.start_of(character.first) - timedelta(days=3),
                )
            )
        await self.flush()
        # The character pin (#422): Yusuf ran Aldous until Session 15, and those
        # sessions say so, so making Idra active did not relabel them.
        for played in world.PLAYED:
            if played.number <= 15:
                self.add(
                    SessionCharacterOverride(
                        session_id=self.sid(played.number),
                        user_id=self.uid("yusuf"),
                        character_id=self.did("character:aldous"),
                        created_at=self.start_of(16),
                    )
                )

    # — what happened at each played session —

    def _present(self, number: int) -> list[world.Character]:
        played = world.PLAYED_BY_NUMBER[number]
        return [c for c in world.characters_at(number) if c.key not in played.absent]

    async def session_content(self) -> None:
        for played in world.PLAYED:
            script = self.content.scripts.get(played.number)
            self._attendance(played)
            segments = None
            if script is not None:
                segments = self._transcript(played, script)
                self._highlight_rows(played, script, segments)
            self._summary(played, script, segments)
            self._notes(played, script)
            self._stars(played, script)
            await self.flush()
        self._review_answers()

    def _attendance(self, played: world.Played) -> None:
        start = self.start_of(played.number)
        in_play = {c.player: c for c in world.characters_at(played.number)}
        for person_key, character in in_play.items():
            attended = character.key not in played.absent
            self.add(
                SessionAttendance(
                    id=self.did(f"attendance:amberwake:{played.number}:{person_key}"),
                    session_id=self.sid(played.number),
                    user_id=self.uid(person_key),
                    attended=attended,
                    rsvp_status=RsvpStatus.yes if attended else RsvpStatus.no,
                    rsvp_at=start - timedelta(days=3),
                    noted_at=start + timedelta(hours=2),
                    attended_set_at=start + timedelta(hours=2),
                )
            )
        if played.number <= world.HESPER.last:
            self.add(
                SessionAttendance(
                    id=self.did(f"attendance:amberwake:{played.number}:jun"),
                    session_id=self.sid(played.number),
                    user_id=self.did("user:jun"),
                    attended=True,
                    rsvp_status=RsvpStatus.yes,
                    rsvp_at=start - timedelta(days=3),
                    noted_at=start + timedelta(hours=2),
                    attended_set_at=start + timedelta(hours=2),
                )
            )
        if played.after == world.AFTER_AWAITING_REVIEW:
            for character in self._present(played.number):
                source = (
                    AttendanceProposalSource.spoke
                    if character.key != "idra"
                    else AttendanceProposalSource.in_channel_silent
                )
                self.add(
                    AttendanceProposal(
                        id=self.did(
                            f"attendance-proposal:{played.number}:{character.key}"
                        ),
                        session_id=self.sid(played.number),
                        user_id=self.uid(character.player),
                        source=source,
                        created_at=self.start_of(played.number)
                        + timedelta(hours=1, minutes=20),
                    )
                )

    def _label(self, key: str | None) -> str:
        return "GM" if key is None else world.CHAR_BY_KEY[key].name

    def _track(self, key: str | None) -> str:
        return TRACKS["dana"] if key is None else TRACKS[world.CHAR_BY_KEY[key].player]

    def _transcript(
        self, played: world.Played, script: SessionScript
    ) -> list[tuple[Segment, TranscriptSegment]]:
        from app.services.transcript_assembly import render_transcript_from_rows

        present = [c.key for c in self._present(played.number)]
        names = {None: "Dana", **{k: world.CHAR_BY_KEY[k].short for k in present}}
        segments = expand(script, present, names, rng(f"filler:{played.number}"))
        rows: list[tuple[Segment, TranscriptSegment]] = []
        for seq, segment in enumerate(segments):
            row = TranscriptSegment(
                id=self.did(f"segment:amberwake:{played.number}:{seq:04d}"),
                session_id=self.sid(played.number),
                seq=seq,
                track_owner_id=self._track(segment.speaker),
                speaker_label=self._label(segment.speaker),
                start_seconds=segment.start,
                end_seconds=segment.end,
                text=segment.text,
            )
            self.add(row)
            rows.append((segment, row))
        session = self._session_obj(played.number)
        session.transcript = render_transcript_from_rows([r for _, r in rows])
        return rows

    def _session_obj(self, number: int) -> Session:
        return self.sessions[number]

    def _legend(self, played: world.Played) -> list[dict]:
        legend = [
            {
                "owner_id": TRACKS["dana"],
                "label": "GM",
                "role": "gm",
                "display_name": self.gm_name,
                "characters": [],
            }
        ]
        for character in self._present(played.number):
            person = next((p for p in world.PLAYERS if p.key == character.player), None)
            legend.append(
                {
                    "owner_id": TRACKS[character.player],
                    "label": character.name,
                    "role": "player",
                    "display_name": person.name if person else self.member_name,
                    "characters": [character.name],
                }
            )
        return legend

    def _summary(
        self, played: world.Played, script: SessionScript | None, rows
    ) -> None:
        number = played.number
        session = self._session_obj(number)
        end = self.start_of(number) + timedelta(minutes=world.SESSION_MINUTES)
        final = script.recap if script is not None else played.outline
        session.summary = final
        if rows is None:
            # No script yet: the bible's outline stands in for the recap.
            self.add(
                SessionSummaryVersion(
                    id=self.did(f"summary-version:{number}:0"),
                    session_id=session.id,
                    text=final,
                    source="legacy",
                    created_at=end + timedelta(minutes=30),
                )
            )
            return
        run_id = self.did(f"run:{number}:0")
        beats = self._run(played, rows, run_id, end + timedelta(minutes=20))
        if played.after == world.AFTER_REWRITTEN:
            self._rewrite(played, script, run_id, beats, end)
            return
        self.add(
            SessionSummaryVersion(
                id=self.did(f"summary-version:{number}:0"),
                session_id=session.id,
                run_id=run_id,
                text=final,
                source="pipeline",
                created_at=end + timedelta(minutes=24),
            )
        )
        if played.after == world.AFTER_AWAITING_REVIEW:
            self._pending_corrections(played, run_id, beats)
        elif number % 2:
            # The GM tidied the draft before approving it.
            tidied = f"{final}\n\n(Edited by {self.gm_short}: names checked against the wiki.)"
            self.add(
                SessionSummaryVersion(
                    id=self.did(f"summary-version:{number}:1"),
                    session_id=session.id,
                    text=tidied,
                    source="gm_edit",
                    created_by=self.gm,
                    created_at=end + timedelta(days=1),
                )
            )
            session.summary = tidied

    def _run(
        self, played: world.Played, rows, run_id: uuid.UUID, at: datetime
    ) -> list[SessionBeat]:
        number = played.number
        starts = {int(row.start_seconds) for _, row in rows}
        beats: list[SessionBeat] = []
        script = self.content.scripts[number]
        for segment, row in rows:
            if segment.scripted is None:
                continue
            line = script.lines[segment.scripted]
            for index, event in enumerate(line.events):
                if event.failed:
                    cited = int(row.start_seconds) + 7
                    while cited in starts:
                        cited += 1
                    hh, rem = divmod(cited, 3600)
                    stamp = f"{hh:02d}:{rem // 60:02d}:{rem % 60:02d}"
                    problems = [f"cites {stamp}, which is not in the transcript"]
                    evidence = [cited]
                else:
                    problems = []
                    evidence = [int(row.start_seconds)]
                beat = SessionBeat(
                    id=self.did(f"beat:{number}:{row.seq}:{index}"),
                    run_id=run_id,
                    t_start=row.start_seconds,
                    t_end=row.end_seconds,
                    actors=event.actors,
                    kind=event.kind,
                    summary=event.summary,
                    evidence_seconds=evidence,
                    narrated=event.kind != "table_admin" and not event.failed,
                    problems=problems,
                    repairs=["range re-anchored onto its citation"]
                    if index == 0 and row.seq % 5 == 0 and not problems
                    else [],
                )
                beats.append(beat)
        heard = {
            c.name: 1 + len(c.heard_as) for c in self._present(number) if c.heard_as
        }
        self.add(
            SummarisationRun(
                id=run_id,
                session_id=self.sid(number),
                model=SCRIPTED_MODEL,
                speaker_legend=self._legend(played),
                beats_extracted=len(beats),
                beats_valid=sum(1 for b in beats if not b.problems),
                extraction_passes=1,
                used_beats=True,
                unsupported_sentences=0,
                capability_gaps=[],
                hallucination_drops={
                    "artefact": 3 + number % 4,
                    "repetition": number % 3,
                },
                windows_failed=[],
                name_snaps=heard,
                vocabulary_style="initial_prompt",
                beats_collapsed=number % 3,
                created_at=at,
            )
        )
        for beat in beats:
            self.add(beat)
        self._usage(played, at)
        return beats

    def _usage(self, played: world.Played, at: datetime) -> None:
        present = len(self._present(played.number)) + 1
        self.add(
            SessionUsage(
                id=self.did(f"usage:{played.number}"),
                session_id=self.sid(played.number),
                campaign_id=self.main_id,
                started_at=at - timedelta(minutes=17),
                finished_at=at,
                wall_clock_seconds=1020.0,
                retry_count=0,
                audio_seconds_submitted=3600.0 * present,
                audio_seconds_transcribed=1400.0 * present,
                asr_provider="whisper-local",
                asr_model="large-v3",
                asr_endpoint_host="whisper.demo.invalid",
                asr_seconds=610.0,
                llm_provider="openai-compatible",
                llm_model=SCRIPTED_MODEL,
                llm_endpoint_host="llm.demo.invalid",
                llm_calls=14,
                llm_prompt_tokens=182_000,
                llm_completion_tokens=9_400,
                llm_seconds=330.0,
                cost_is_estimate=True,
                status="succeeded",
            )
        )

    def _rewrite(
        self,
        played: world.Played,
        script: SessionScript,
        run_id,
        beats: list[SessionBeat],
        end: datetime,
    ) -> None:
        """Session 2's history: a draft with a mistake, a hand edit, then the
        GM corrected the events (D31) and had the summary rewritten."""
        number = played.number
        session = self._session_obj(number)
        absent = [world.CHAR_BY_KEY[k].name for k in played.absent] or ["Pike"]
        draft = f"{script.recap}\n\n{absent[0]} kept watch at the door all night."
        edited = draft.replace(
            f"{absent[0]} kept watch at the door all night.", "Nobody kept watch."
        )
        run2 = self.did(f"run:{number}:1")
        rewritten_at = end + timedelta(days=1, hours=2)
        self.add(
            SummarisationRun(
                id=run2,
                session_id=session.id,
                model=SCRIPTED_MODEL,
                speaker_legend=self._legend(played),
                beats_extracted=len(beats),
                beats_valid=sum(1 for b in beats if not b.problems),
                used_beats=True,
                recomposed_from_run_id=run_id,
                corrected_by_id=self.gm,
                previous_summary=edited,
                created_at=rewritten_at,
            )
        )
        story = [b for b in beats if b.kind != "table_admin" and not b.problems]
        for index, beat in enumerate(beats):
            copy = SessionBeat(
                id=self.did(f"beat:{number}:recomposed:{index}"),
                run_id=run2,
                t_start=beat.t_start,
                t_end=beat.t_end,
                actors=list(beat.actors),
                kind=beat.kind,
                summary=beat.summary,
                evidence_seconds=list(beat.evidence_seconds),
                narrated=beat.narrated,
                problems=list(beat.problems),
                repairs=list(beat.repairs),
            )
            if story and beat is story[0]:
                copy.gm_action = "rewritten"
                copy.gm_original_summary = beat.summary
                copy.summary = (
                    beat.summary.rstrip(".") + f", as {self.gm_short} tells it."
                )
            elif len(story) > 1 and beat is story[1]:
                copy.gm_action = "struck"
                copy.gm_original_summary = beat.summary
                copy.narrated = False
            elif len(story) > 2 and beat is story[2]:
                copy.gm_original_kind = beat.kind
                copy.kind = "reveal" if beat.kind != "reveal" else "decision"
            elif len(story) > 3 and beat is story[3]:
                copy.gm_emphasised = True
            self.add(copy)
        versions = [
            ("pipeline", draft, run_id, None, None, end + timedelta(minutes=24)),
            ("gm_edit", edited, None, self.gm, None, end + timedelta(days=1)),
            ("rewrite", script.recap, run2, self.gm, 2, rewritten_at),
        ]
        for index, (source, text, run, author, corrections, at) in enumerate(versions):
            self.add(
                SessionSummaryVersion(
                    id=self.did(f"summary-version:{number}:{index}"),
                    session_id=session.id,
                    run_id=run,
                    correction_count=corrections,
                    text=text,
                    source=source,
                    created_by=author,
                    created_at=at,
                )
            )
        session.summary = script.recap
        session.summary_recompose_status = "done"
        session.summary_recompose_requested_at = rewritten_at - timedelta(minutes=3)
        session.summary_recompose_run_id = run2

    def _pending_corrections(
        self, played: world.Played, run_id, beats: list[SessionBeat]
    ) -> None:
        story = [b for b in beats if b.kind != "table_admin" and not b.problems]
        plan = [
            ("strike", None, None),
            (
                "rewrite",
                f"Rewritten by {self.gm_short}: the timing was Nix's, not the ledger's.",
                None,
            ),
            ("relabel", None, "decision"),
        ]
        for (action, summary, kind), beat in zip(plan, story[1:4]):
            self.add(
                SessionPendingCorrection(
                    id=self.did(f"correction:{played.number}:{action}"),
                    session_id=self.sid(played.number),
                    base_run_id=run_id,
                    beat_id=beat.id,
                    action=action,
                    summary=summary,
                    kind=kind,
                    created_by=self.gm,
                    created_at=self.now - timedelta(hours=3),
                    updated_at=self.now - timedelta(hours=3),
                )
            )

    # — notes and feedback —

    def _notes(self, played: world.Played, script: SessionScript | None) -> None:
        number = played.number
        start = self.start_of(number)
        present = self._present(number)
        loot = [
            item.name
            for item in world.LOOT
            if item.session == number and not item.deleted
        ]
        table_text = (script.table_note if script and script.table_note else None) or (
            f"Loot: {', '.join(loot) if loot else 'nothing worth writing down'}. "
            f"XP {played.xp} each. Next time: pick up from {played.title.lower()}."
        )
        first_author = self.uid(present[number % len(present)].player)
        second_author = self.uid(present[(number + 3) % len(present)].player)
        table_versions = [
            (
                table_text.split(". ")[0] + ".",
                first_author,
                start + timedelta(hours=1, minutes=5),
            ),
            (table_text, second_author, start + timedelta(days=1)),
        ]
        self._shared_note(number, "table", first_author, table_versions)
        gm_text = (script.gm_note if script and script.gm_note else None) or (
            f"Prep for next time: {played.line} Who shone: "
            f"{', '.join(world.CHAR_BY_KEY[k].short for k in played.shines)}."
        )
        gm_versions = [(gm_text, self.gm, start - timedelta(days=2))]
        if number % 3 == 0:
            gm_versions.append(
                (
                    gm_text + " Remember the tideline clause.",
                    self.gm,
                    start + timedelta(hours=2),
                )
            )
        sources: dict[int, str] = {}
        if number == world.LAST_PLAYED:
            # Table mode's quick note (IS-381, D112): its lines are appended to
            # the GMs' note, and a night's run of them is one version.
            sources[len(gm_versions)] = "quick_note"
            gm_versions.append(
                (
                    gm_versions[-1][0] + "\n\n" + "\n".join(world.QUICK_NOTE_LINES),
                    self.gm,
                    start + timedelta(hours=1, minutes=4),
                )
            )
        self._shared_note(number, "gm", self.gm, gm_versions, sources=sources)
        private = dict(script.private_notes) if script else {}
        if not private:
            pick = rng(f"private-notes:{number}")
            for character in pick.sample(present, min(2, len(present))):
                private[character.key] = pick.choice(_PRIVATE_NOTES).format(
                    title=played.title
                )
            if number % 4 == 1:
                private.setdefault(
                    "hollis", f"{played.title}: ask Petronella about the half-mark."
                )
        for key, text in private.items():
            if key not in {c.key for c in present}:
                continue
            author = self.uid(world.CHAR_BY_KEY[key].player)
            self.add(
                SessionNote(
                    id=self.did(f"note:{number}:mine:{key}"),
                    session_id=self.sid(number),
                    user_id=author,
                    content=text,
                    visibility="mine",
                    updated_by_id=author,
                    created_at=start + timedelta(hours=2),
                    updated_at=start + timedelta(hours=2),
                )
            )

    def _shared_note(
        self,
        number: int,
        audience: str,
        creator: uuid.UUID,
        versions,
        campaign: str = world.CAMPAIGN_KEY,
        sources: dict[int, str] | None = None,
    ) -> None:
        """A shared note and its versions. ``sources`` names the versions that
        were not a plain save, by index (``quick_note``)."""
        note_id = self.did(f"note:{campaign}:{number}:{audience}")
        last_text, last_author, last_at = versions[-1]
        self.add(
            SessionNote(
                id=note_id,
                session_id=self.sid(number, campaign),
                user_id=creator,
                content=last_text,
                visibility=audience,
                updated_by_id=last_author,
                created_at=versions[0][2],
                updated_at=last_at,
            )
        )
        for index, (text, author, at) in enumerate(versions):
            self.add(
                SessionNoteVersion(
                    id=self.did(f"note-version:{campaign}:{number}:{audience}:{index}"),
                    note_id=note_id,
                    text=text,
                    source=(sources or {}).get(index, "edit"),
                    created_by=author,
                    created_at=at,
                )
            )

    def _highlight_rows(
        self, played: world.Played, script: SessionScript, rows
    ) -> None:
        number = played.number
        approved = played.after != world.AFTER_AWAITING_REVIEW
        by_line = {
            segment.scripted: row
            for segment, row in rows
            if segment.scripted is not None
        }
        for index, line in enumerate(script.lines):
            row = by_line.get(index)
            stamp = None
            if row is not None:
                total = int(row.start_seconds)
                stamp = (
                    f"[{total // 3600:02d}:{total % 3600 // 60:02d}:{total % 60:02d}]"
                )
            if line.quote:
                self.add(
                    SessionHighlight(
                        id=self.did(f"highlight:{number}:{index}:quote"),
                        session_id=self.sid(number),
                        campaign_id=self.main_id,
                        kind=HighlightKind.quote,
                        speaker=self._label(line.character),
                        text=line.text,
                        timestamp_ref=stamp,
                        approved=approved,
                        created_at=self.start_of(number)
                        + timedelta(hours=1, minutes=30),
                    )
                )
            if line.moment:
                self.add(
                    SessionHighlight(
                        id=self.did(f"highlight:{number}:{index}:moment"),
                        session_id=self.sid(number),
                        campaign_id=self.main_id,
                        kind=HighlightKind.moment,
                        text=line.moment,
                        timestamp_ref=stamp,
                        approved=approved,
                        edited_by_id=self.gm if approved else None,
                        created_at=self.start_of(number)
                        + timedelta(hours=1, minutes=30),
                    )
                )

    def _stars(self, played: world.Played, script: SessionScript | None) -> None:
        number = played.number
        present = self._present(number)
        answers = list(script.stars) if script and script.stars else []
        if not answers:
            pick = rng(f"stars:{number}")
            chosen = pick.sample(present, min(4, len(present)))
            for i, character in enumerate(chosen):
                state = ("signed", "unsigned", "signed", "dismissed")[i % 4]
                star = None if state == "dismissed" else pick.choice(_STARS)
                wish = None if state == "dismissed" else pick.choice(_WISHES)
                answers.append((character.key, star, wish, state))
        for key, star, wish, state in answers:
            if number == world.LAST_PLAYED and key == "hollis":
                continue  # the owner's prompt stays open for them to answer
            self.add(
                SessionFeedback(
                    id=self.did(f"feedback:{number}:{key}"),
                    session_id=self.sid(number),
                    user_id=self.uid(world.CHAR_BY_KEY[key].player),
                    star=star,
                    wish=wish,
                    signed=state == "signed",
                    dismissed=state == "dismissed",
                    created_at=self.start_of(number) + timedelta(hours=14),
                )
            )

    def _review_answers(self) -> None:
        """'Does this look right?' — answered by most of the table on the
        session awaiting review, never by the owner's account; and the older
        reaction-era answers on the two sessions before it."""
        ratings = [
            TranscriptRating.accurate,
            TranscriptRating.issues,
            TranscriptRating.accurate,
            TranscriptRating.wrong,
            TranscriptRating.accurate,
        ]
        for number in (world.LAST_PLAYED - 2, world.LAST_PLAYED - 1, world.LAST_PLAYED):
            people = [c for c in self._present(number) if c.player != world.MEMBER]
            for index, character in enumerate(people[:5]):
                self.add(
                    TranscriptFeedback(
                        id=self.did(f"transcript-feedback:{number}:{character.key}"),
                        session_id=self.sid(number),
                        user_id=self.uid(character.player),
                        rating=ratings[(index + number) % len(ratings)],
                        created_at=self.start_of(number) + timedelta(hours=3 + index),
                    )
                )

    # — loot, gold, XP —

    async def party_ledgers(self) -> None:
        for item in world.LOOT:
            at = self.start_of(item.session) + timedelta(minutes=50)
            holder = (
                self.uid(world.CHAR_BY_KEY[item.holder].player) if item.holder else None
            )
            # D198: a character holds it; the player's column is written too.
            # Lane 8: or an NPC or a place does (IS-120), and a notable item
            # has its own page (IS-119).
            held_by = world.ITEM_HOLDERS.get(item.key)
            page = world.ITEM_PAGES.get(item.key)
            self.add(
                LootEntry(
                    holder_kind=held_by[0]
                    if held_by
                    else ("character" if item.holder else "pool"),
                    holder_character_id=self.did(f"character:{item.holder}")
                    if item.holder
                    else None,
                    holder_entry_id=self.lore_ids[held_by[1]] if held_by else None,
                    lore_entry_id=self.lore_ids.get(page) if page else None,
                    id=self.did(f"loot:{item.key}"),
                    campaign_id=self.main_id,
                    session_id=self.sid(item.session),
                    name=item.name,
                    qty=item.qty,
                    est_value=item.value,
                    currency=item.currency if item.value else None,
                    holder_user_id=holder,
                    notes=item.notes,
                    created_by_id=holder or self.gm,
                    created_at=at,
                    updated_at=at,
                    deleted_at=at + timedelta(days=1) if item.deleted else None,
                )
            )
        # The unidentified ring (IS-122): the pool's, read by players as the
        # page's ``player_title`` until Dana identifies it.
        slug, _title, player_title, _body, found = world.RING
        at = self.start_of(found) + timedelta(minutes=50)
        self.add(
            LootEntry(
                id=self.did("loot:ring"),
                campaign_id=self.main_id,
                session_id=self.sid(found),
                name=player_title,
                holder_kind="pool",
                lore_entry_id=self.lore_ids[slug],
                notes="Unidentified. On the drowned sexton's hand.",
                created_by_id=self.gm,
                created_at=at,
                updated_at=at,
            )
        )
        for index, gold in enumerate(world.GOLD):
            member = (
                self.uid(world.CHAR_BY_KEY[gold.holder].player) if gold.holder else None
            )
            self.add(
                GoldLedgerEntry(
                    character_id=self.did(f"character:{gold.holder}")
                    if gold.holder
                    else None,
                    id=self.did(f"gold:{index}"),
                    campaign_id=self.main_id,
                    session_id=self.sid(gold.session),
                    amount=Decimal(gold.amount),
                    currency=gold.currency,
                    description=gold.description,
                    member_user_id=member,
                    created_by_id=member or self.gm,
                    created_at=self.start_of(gold.session)
                    + timedelta(minutes=55, seconds=index),
                )
            )
        for played in world.PLAYED:
            self.add(
                XpAward(
                    id=self.did(f"xp:party:{played.number}"),
                    campaign_id=self.main_id,
                    session_id=self.sid(played.number),
                    amount=played.xp,
                    scope=XpAwardScope.party,
                    note=f"{played.title}",
                    created_by_id=self.gm,
                    created_at=self.start_of(played.number) + timedelta(hours=1),
                )
            )
        for index, bonus in enumerate(world.XP_BONUSES):
            self.add(
                XpAward(
                    id=self.did(f"xp:member:{index}"),
                    campaign_id=self.main_id,
                    session_id=self.sid(bonus.session),
                    amount=bonus.amount,
                    scope=XpAwardScope.member,
                    member_user_id=self.uid(world.CHAR_BY_KEY[bonus.character].player),
                    character_id=self.did(f"character:{bonus.character}"),
                    note=bonus.note,
                    created_by_id=self.gm,
                    created_at=self.start_of(bonus.session)
                    + timedelta(hours=1, minutes=1),
                )
            )
        await self.flush()

    # — quests, NPCs, milestones, arcs, storyline —

    async def quests_npcs_story(self) -> None:
        opened: dict[str, int] = {}
        closed: dict[str, int] = {}
        for played in world.PLAYED:
            for key in played.opens:
                opened.setdefault(key, played.number)
            for key in played.closes:
                closed[key] = played.number
        for quest in world.QUESTS:
            intro = opened.get(quest.key)
            resolved = (
                closed.get(quest.key)
                if quest.status in ("completed", "failed", "abandoned")
                else None
            )
            anchor = (
                self.start_of(intro)
                if intro
                else self.start_of(world.LAST_PLAYED) - timedelta(days=3)
            )
            self.add(
                PlotThread(
                    id=self.did(f"quest:{quest.key}"),
                    campaign_id=self.main_id,
                    title=quest.title,
                    notes=quest.notes or None,
                    status=QuestStatus(quest.status),
                    player_visible=quest.visible,
                    player_summary=quest.summary or None,
                    introduced_session_id=self.sid(intro) if intro else None,
                    resolved_session_id=self.sid(resolved) if resolved else None,
                    linked_lore_entry_id=self.lore_ids.get(quest.lore)
                    if quest.lore
                    else None,
                    created_at=anchor + timedelta(hours=2),
                    updated_at=(self.start_of(resolved) if resolved else anchor)
                    + timedelta(hours=2),
                )
            )
        appearances: dict[str, list[int]] = defaultdict(list)
        for played in world.PLAYED:
            for key in played.npcs:
                appearances[key].append(played.number)
        for card in world.NPC_CARDS:
            npc_id = self.did(f"npc:{card.key}")
            self.add(
                NPC(
                    id=npc_id,
                    campaign_id=self.main_id,
                    name=card.name,
                    pronouns=card.pronouns,
                    description=card.description,
                    tags=list(card.tags),
                    created_by=self.gm,
                    created_at=self.start_of(1) - timedelta(days=5),
                    updated_at=self.start_of(world.LAST_PLAYED),
                )
            )
        await self.flush()
        for card in world.NPC_CARDS:
            for number in appearances.get(card.key, []):
                self.add(
                    NPCAppearance(
                        npc_id=self.did(f"npc:{card.key}"),
                        session_id=self.sid(number),
                        created_at=self.start_of(number),
                    )
                )
        for milestone in world.MILESTONES:
            self.add(
                Milestone(
                    id=self.did(f"milestone:{milestone.key}"),
                    campaign_id=self.main_id,
                    title=milestone.title,
                    description=milestone.description,
                    session_id=self.sid(milestone.session),
                    created_by=self.gm,
                    created_at=self.start_of(milestone.session) + timedelta(days=1),
                    milestone_date=self.start_of(milestone.session),
                    icon=milestone.icon,
                )
            )
        # Made in the order they are defined; ordered on Planning as the GM
        # left them (IS-351), which is not the same. The deleted one keeps a
        # place after them and is in no list (its Undo would bring it back).
        arcs = [*world.ARCS, world.DELETED_ARC]
        for index, arc in enumerate(arcs):
            deleted = arc is world.DELETED_ARC
            made = self.start_of(1) + timedelta(days=7 * index)
            self.add(
                CampaignArc(
                    id=self.did(f"arc:{arc.key}"),
                    campaign_id=self.main_id,
                    title=arc.title,
                    status=ArcStatus(arc.status),
                    sort_order=len(world.ARC_ORDER)
                    if deleted
                    else world.ARC_ORDER.index(arc.key),
                    notes=arc.notes,
                    deleted_at=self.now - timedelta(days=2) if deleted else None,
                    created_at=made,
                    updated_at=self.now - timedelta(days=2) if deleted else made,
                )
            )
        self.add(
            CampaignStoryline(
                id=self.did("storyline:amberwake"),
                campaign_id=self.main_id,
                body="\n\n".join(world.STORYLINE_CHAPTERS),
                last_updated_session_id=self.sid(world.LAST_PLAYED - 1),
                generated_at=self.start_of(world.LAST_PLAYED - 1) + timedelta(hours=2),
            )
        )
        await self.flush()
        # Lane 8 (#925): every thread above is also a quest page, as the
        # migration would have made it, with details and objectives.
        self.quest_pages(self.main_id, opened, closed)
        await self.flush()
        self.quest_objectives()
        await self.flush()

    # — the shelf and the workbench —

    async def shelf_and_workbench(self) -> None:
        for key, tool, params, output, _kept, session in world.GENERATIONS:
            self.add(
                GenerationResult(
                    id=self.did(f"generation:{key}"),
                    campaign_id=self.main_id,
                    tool_id=tool,
                    params=params,
                    output=output,
                    status="ready",
                    # History's keep-pin is gone (D39, P12): a kept run is
                    # kept by its item (``prep_and_planning``), as P4(a)'s
                    # migration leaves it.
                    session_id=self.sid(session) if session else None,
                    created_by=self.gm,
                    created_at=self.now - timedelta(days=2, hours=len(key)),
                )
            )
        await self.flush()
        # The campaign's scenes (#689), in the bar's order: the ones the cards
        # are filed in, one made in prep and still empty, and one deleted with
        # a card still filed in it (it reads as Unfiled until an undo).
        scene_ids: dict[str, uuid.UUID] = {}
        for sort, (name, state) in enumerate(world.SCENES):
            scene_ids[name] = self.did(f"scene:{name}")
            self.add(
                Scene(
                    id=scene_ids[name],
                    campaign_id=self.main_id,
                    name=name,
                    sort=sort,
                    deleted_at=self.now - timedelta(days=1)
                    if state == "deleted"
                    else None,
                    # Made on a sheet, for that session (IS-349, lane 6).
                    session_id=self.sid(world.SCENE_MADE_FOR[name])
                    if name in world.SCENE_MADE_FOR
                    else None,
                    created_by=self.gm,
                    created_at=self.now - timedelta(days=2, minutes=sort),
                )
            )
        await self.flush()
        open_pins: dict[str, uuid.UUID] = {}
        for key, slug, start, end, note in world.SHELF_PINS:
            lore_id = self.lore_ids.get(slug) if slug else None
            if slug and lore_id is None:
                continue
            pin_id = self.did(f"pin:{key}")
            self.add(
                ShelfPin(
                    id=pin_id,
                    campaign_id=self.main_id,
                    card_kind="lore" if slug else "note",
                    lore_entry_id=lore_id,
                    snapshot=self._lore_snapshot(slug)
                    if slug
                    else {"kind": "note", "title": "Tide rule", "summary": note},
                    # A carried card arrives filed in its scene.
                    scene_id=scene_ids.get(world.SHELF_PIN_SCENES.get(key, "")),
                    start_session_id=self.sid(start),
                    # Pinned at the table: on the shelves from its session
                    # (lane 6, P3).
                    shelf_start_session_id=self.sid(start),
                    end_session_id=self.sid(end) if end else None,
                    created_by=self.gm,
                    created_at=self.start_of(start) - timedelta(days=1),
                )
            )
            if end is None and slug:
                open_pins[slug] = pin_id
        await self.flush()
        for index, (
            key,
            kind,
            slug,
            generation,
            scene,
            tonight,
            player_text,
        ) in enumerate(world.SHELF_CARDS):
            lore_id = self.lore_ids.get(slug) if slug else None
            if kind == "lore" and lore_id is None:
                continue
            if kind == "lore":
                snapshot = self._lore_snapshot(slug)
            elif kind == "generation":
                gen = next(g for g in world.GENERATIONS if g[0] == generation)
                output = gen[3]
                title = (
                    output.get("title")
                    or output.get("name")
                    or gen[1].replace("_", " ").title()
                )
                snapshot = {
                    "kind": "generation",
                    "tool_id": gen[1],
                    "title": title,
                    "output": output,
                }
            else:
                snapshot = {"kind": "note", "title": "Slack water", "summary": tonight}
            self.add(
                ShelfCard(
                    id=self.did(f"card:24:{key}"),
                    session_id=self.sid(24),
                    card_kind=kind,
                    generation_result_id=self.did(f"generation:{generation}")
                    if generation
                    else None,
                    lore_entry_id=lore_id,
                    snapshot=snapshot,
                    position=self._position(key),
                    tonight_notes=tonight or None,
                    scene_id=scene_ids.get(scene),
                    player_text=player_text or None,
                    pin_id=open_pins.get(slug) if slug else None,
                    created_by=self.gm,
                    created_at=self.now - timedelta(days=1, minutes=index),
                )
            )
        self._rule_cards(scene_ids)
        # Notes written on the shelf (D119): a title and text, text alone,
        # and one filed in the deleted scene.
        for index, (key, title, text, scene) in enumerate(world.SHELF_WRITTEN_NOTES):
            snapshot = {"kind": "note"}
            if title:
                snapshot["title"] = title
            snapshot["summary"] = text
            self.add(
                ShelfCard(
                    id=self.did(f"card:24:{key}"),
                    session_id=self.sid(24),
                    card_kind="note",
                    snapshot=snapshot,
                    position=self._position(key),
                    scene_id=scene_ids.get(scene),
                    created_by=self.gm,
                    created_at=self.now - timedelta(hours=20, minutes=index),
                )
            )
        # Taken off the shelf this afternoon (D12): the server keeps it, so it
        # can be put back, and no pin brings it back on its own.
        key, title, text = world.SHELF_REMOVED_NOTE
        self.add(
            ShelfCard(
                id=self.did(f"card:24:{key}"),
                session_id=self.sid(24),
                card_kind="note",
                snapshot={"kind": "note", "title": title, "summary": text},
                position={},
                removed_at=self.now - timedelta(hours=3),
                created_by=self.gm,
                created_at=self.now - timedelta(days=1, hours=2),
            )
        )
        # What the table was shown, each from a card on that night's shelf.
        for key, number, title, text, targets in world.SHELF_REVEALS:
            card_id = self.did(f"card:{number}:{key}")
            at = self.start_of(number) + timedelta(minutes=20)
            self.add(
                ShelfCard(
                    id=card_id,
                    session_id=self.sid(number),
                    card_kind="note",
                    snapshot={"kind": "note", "title": title, "summary": text},
                    position={},
                    scene_id=scene_ids.get(world.SHELF_REVEAL_SCENES.get(key, "")),
                    player_text=text,
                    created_by=self.gm,
                    created_at=at - timedelta(days=1),
                )
            )
        await self.flush()
        for key, number, title, text, targets in world.SHELF_REVEALS:
            at = self.start_of(number) + timedelta(minutes=20)
            self.add(
                ShelfReveal(
                    id=self.did(f"reveal:{key}"),
                    session_id=self.sid(number),
                    shelf_card_id=self.did(f"card:{number}:{key}"),
                    title=title,
                    player_text=text,
                    targets=list(targets),
                    revealed_by=self.gm,
                    revealed_at=at,
                    revoked_at=at + timedelta(minutes=2) if key == "revoked" else None,
                )
            )
        await self.flush()

    @staticmethod
    def _position(key: str) -> dict:
        """Where a Session 24 card sits on the board (D37), or ``{}`` to
        cascade like a card nobody has moved."""
        placed = world.SHELF_POSITIONS.get(key)
        if placed is None:
            return {}
        x, y, w, h = placed
        return {"x": x, "y": y, "w": w, "h": h}

    def _rule_cards(self, scene_ids: dict[str, uuid.UUID]) -> None:
        """Session 24's rules cards (IS-177), from the house rules pack, with
        the snapshot ``shelf_service._rule_snapshot`` takes. None without the
        pack, which needs the pf2e system."""
        if self.pf2e is None:
            return
        for index, (key, name, scene, player_text) in enumerate(world.SHELF_RULE_CARDS):
            self.add(
                ShelfCard(
                    id=self.did(f"card:24:{key}"),
                    session_id=self.sid(24),
                    card_kind="rule",
                    reference_entry_id=self._rule_id(name),
                    snapshot=self._rule_snapshot(name),
                    position=self._position(key),
                    scene_id=scene_ids.get(scene),
                    player_text=player_text or None,
                    # D207: a rules creature's fight is kept on its card.
                    resources=world.SHELF_RULE_CARD_RESOURCES.get(key),
                    created_by=self.gm,
                    created_at=self.now - timedelta(hours=22, minutes=index),
                )
            )

    def _rule_stats(self, name: str) -> dict | None:
        """A house-rules creature's ``stats``, as the importer stores a
        record's (lane 11, D207); None for every other rule."""
        creature = world.HOUSE_RULE_CREATURES.get(name)
        if creature is None:
            return None
        return {
            "system": "pf2e",
            "schema_version": 1,
            "values": dict(creature["stats"]),
        }

    def _rule_id(self, name: str) -> uuid.UUID:
        """A house rule's reference entry, by its name."""
        return self.did(f"reference:{name.lower().replace(' ', '-')}")

    def _rule_snapshot(self, name: str) -> dict:
        """A house rule as ``shelf_service._rule_snapshot`` keeps it: what a
        shelf card, a pin and a prep sheet's block render from."""
        kind, summary = next((k, s) for k, n, s, _ in world.HOUSE_RULES if n == name)
        slug = name.lower().replace(" ", "-")
        return {
            "kind": "rule",
            "title": name,
            "summary": summary,
            "entry_kind": kind,
            "level": None,
            "traits": ["homebrew"],
            "stats": self._rule_stats(name),
            "system": self.pf2e.short_name,
            "source": "Amberwake house rules",
            "pack_id": str(self.did("pack:amberwake-house-rules")),
            "slug": slug,
        }

    def _lore_snapshot(self, slug: str) -> dict:
        article = self.content.articles[slug]
        return {
            "kind": "lore",
            "entry_type": article.kind,
            "title": article.title,
            "summary": article.summary[:500],
        }

    # — talking: discussions (lane 7, #733) —

    def _thread_sees(self, thread: world.Thread, who: str) -> bool:
        """Whether *who* (a Person key or MEMBER) can read *thread* — the
        audience rule, simplified to this cast: Dana is the only GM, and every
        current player has a character in play."""
        if who == "dana":
            return True
        if thread.deleted:
            return False
        if thread.audience in ("table", "party"):
            return True
        if thread.audience == "mine":
            return thread.by == who
        if thread.audience == "chosen":
            return who in thread.people
        return False

    async def talking(self) -> None:
        """The board: questions, discussions and rumours across every kind,
        state and audience, with their posts, follows, reads and bell rows.

        Rows only, as everywhere else: no discussion service runs, so nobody
        is told of anything and nothing is sent. The owner (Hollis's player)
        can see eleven of the fifteen threads; the four they cannot — Priya's
        and Tomás's own, the GMs', and the deleted one — show the audience
        filter working on dev.
        """
        latest = self.now - timedelta(minutes=1)

        def at(stamp: datetime) -> datetime:
            return min(stamp, latest)

        threads: dict[str, DiscussionThread] = {}
        posts: dict[str, list[tuple[DiscussionPost, world.Post]]] = {}
        for thread in world.THREADS:
            end = self.start_of(thread.after) + timedelta(minutes=world.SESSION_MINUTES)
            start = at(end + timedelta(minutes=thread.minutes))
            stamps = [at(start + timedelta(minutes=p.minutes)) for p in thread.posts]
            last = max(stamps)
            thread_id = self.did(f"thread:{thread.key}")
            row = DiscussionThread(
                id=thread_id,
                campaign_id=self.main_id,
                kind=thread.kind,
                title=thread.title,
                started_by=self.uid(thread.by),
                session_id=self.sid(thread.session) if thread.session else None,
                # A rumour about a quest names its page (lane 8, #925), as the
                # quests migration repointed every such thread.
                lore_entry_id=(
                    self.lore_ids.get(thread.article)
                    if thread.article
                    else self.quest_ids[thread.quest]
                    if thread.quest
                    else None
                ),
                audience_kind=thread.audience,
                audience_user_id=(
                    self.uid(thread.by) if thread.audience == "mine" else None
                ),
                verdict=thread.verdict,
                verdict_by=self.gm if thread.verdict else None,
                verdict_at=last if thread.verdict else None,
                locked_at=at(last + timedelta(minutes=2)) if thread.locked else None,
                locked_by=self.gm if thread.locked else None,
                deleted_at=at(last + timedelta(days=1)) if thread.deleted else None,
                created_at=start,
                last_post_at=last,
            )
            self.add(row)
            threads[thread.key] = row
            for who in thread.people:
                self.add(
                    DiscussionAudiencePerson(
                        id=self.did(f"thread-person:{thread.key}:{who}"),
                        thread_id=thread_id,
                        user_id=self.uid(who),
                    )
                )
            posts[thread.key] = []
            for index, (post, stamp) in enumerate(zip(thread.posts, stamps)):
                post_id = self.did(f"post:{thread.key}:{index}")
                canon = thread.canon if index == thread.answer else None
                row_post = DiscussionPost(
                    id=post_id,
                    thread_id=thread_id,
                    author_id=self.uid(post.who),
                    body=post.body,
                    audience_kind=post.note,
                    hidden_at=at(stamp + timedelta(minutes=5)) if post.hidden else None,
                    hidden_by=self.gm if post.hidden else None,
                    edited_at=(
                        at(stamp + timedelta(minutes=10)) if post.edited_by else None
                    ),
                    edited_by=self.uid(post.edited_by) if post.edited_by else None,
                    canon_lore_entry_id=self.lore_ids.get(canon) if canon else None,
                    canon_at=at(stamp + timedelta(days=1)) if canon else None,
                    canon_by=self.gm if canon else None,
                    created_at=stamp,
                )
                self.add(row_post)
                posts[thread.key].append((row_post, post))
                for who in post.people:
                    self.add(
                        DiscussionAudiencePerson(
                            id=self.did(f"post-person:{thread.key}:{index}:{who}"),
                            post_id=post_id,
                            user_id=self.uid(who),
                        )
                    )
        await self.flush()
        # The answer points at a post, and the post at its thread: set once
        # both are in.
        for thread in world.THREADS:
            if thread.answer is not None:
                threads[thread.key].answer_post_id = posts[thread.key][thread.answer][
                    0
                ].id
        await self.db.flush()

        m = world.MEMBER
        for key, following in world.MEMBER_FOLLOWS:
            self.add(
                DiscussionFollow(
                    user_id=self.member_id,
                    thread_id=threads[key].id,
                    following=following,
                    updated_at=threads[key].last_post_at,
                )
            )
        # Read up to date on most of what they can see, so the Contents count
        # is small and true: the question for them is new, and two replies
        # in Marcus's question.
        for thread in world.THREADS:
            if not self._thread_sees(thread, m) or thread.key == "ferrymen":
                continue
            rows = posts[thread.key]
            unread = world.MEMBER_UNREAD.get(thread.key, 0)
            read_to = rows[len(rows) - 1 - unread][0].created_at
            self.add(
                DiscussionRead(
                    user_id=self.member_id,
                    thread_id=threads[thread.key].id,
                    read_at=read_to,
                )
            )
        # Dana has read all but the two newest.
        for thread in world.THREADS:
            if thread.key in ("provosts-door", "signatories-copy"):
                continue
            self.add(
                DiscussionRead(
                    user_id=self.gm,
                    thread_id=threads[thread.key].id,
                    read_at=threads[thread.key].last_post_at,
                )
            )

        # The bell, as rows. The owner's: two replies in Marcus's question
        # and the question for them (unread), a verdict (read). Dana's: the
        # new question and the new rumour.
        door = posts["provosts-door"]
        bell = [
            (m, "thread_reply", "discussion_post", door[-2][0], False),
            (m, "thread_reply", "discussion_post", door[-1][0], False),
            (m, "thread_started", "discussion_thread", threads["ferrymen"], False),
            (m, "rumour_decided", "discussion_thread", threads["crate-bound"], True),
            (
                "dana",
                "thread_started",
                "discussion_thread",
                threads["provosts-door"],
                False,
            ),
            (
                "dana",
                "thread_started",
                "discussion_thread",
                threads["signatories-copy"],
                False,
            ),
        ]
        for index, (who, kind, subject_type, subject, read) in enumerate(bell):
            stamp = getattr(subject, "created_at")
            if kind == "rumour_decided":
                stamp = subject.verdict_at
            self.add(
                Notification(
                    id=self.did(f"notification:talk:{index}"),
                    user_id=self.uid(who),
                    campaign_id=self.main_id,
                    kind=kind,
                    subject_type=subject_type,
                    subject_id=subject.id,
                    created_at=stamp,
                    read_at=at(stamp + timedelta(hours=1)) if read else None,
                )
            )

    # — Table rules & safety (lane 7, #121) —

    async def table_rules(self) -> None:
        """Three lines and three veils (the drawing's), one line removed, and
        three things waiting in the GMs' queue — with no author, because the
        table has nowhere to put one — and Dana's one bell row about them."""
        agreed = self.start_of(3) + timedelta(days=1)
        for kind, texts in (("line", world.LINES), ("veil", world.VEILS)):
            for index, text in enumerate(texts):
                self.add(
                    SafetyEntry(
                        id=self.did(f"safety:{kind}:{index}"),
                        campaign_id=self.main_id,
                        kind=kind,
                        text=text,
                        sort=index,
                        created_by=self.gm,
                        created_at=agreed,
                        updated_at=agreed,
                    )
                )
        self.add(
            SafetyEntry(
                id=self.did("safety:line:removed"),
                campaign_id=self.main_id,
                kind="line",
                text=world.REMOVED_LINE,
                sort=len(world.LINES),
                created_by=self.gm,
                created_at=agreed,
                updated_at=self.start_of(10),
                removed_at=self.start_of(10),
            )
        )
        today = self.now.astimezone(self.tz).date()
        newest = None
        for index, (kind, text, days, session) in enumerate(world.SUBMISSIONS):
            day = today - timedelta(days=days)
            newest = day if newest is None or day > newest else newest
            self.add(
                SafetySubmission(
                    id=self.did(f"safety:submission:{index}"),
                    campaign_id=self.main_id,
                    kind=kind,
                    text=text,
                    session_id=self.sid(session) if session else None,
                    submitted_on=day,
                )
            )
        # "Something is waiting": one row however many wait, dated to the day
        # rather than the moment, as the queue itself is.
        self.add(
            Notification(
                id=self.did("notification:safety-waiting"),
                user_id=self.gm,
                campaign_id=self.main_id,
                kind="safety_waiting",
                subject_type="campaign",
                subject_id=self.main_id,
                created_at=datetime.combine(newest, time(0), tzinfo=self.tz),
                read_at=None,
            )
        )

    # — prep and Planning (lane 6, #732, D38–D41) —

    @staticmethod
    def _generation_snapshot(tool: str, output: dict) -> dict:
        """``shelf_service._generation_snapshot_fields``: the title is the
        output's own, or the tool's name."""
        title = (
            output.get("title") or output.get("name") or tool.replace("_", " ").title()
        )
        return {"kind": "generation", "tool_id": tool, "title": title, "output": output}

    @staticmethod
    def _workbench_run(key: str) -> tuple[str, dict | None]:
        """A Workbench run's tool and output, from either list."""
        for entry in world.GENERATIONS:
            if entry[0] == key:
                return entry[1], entry[3]
        for entry in world.PREP_RUNS:
            if entry[0] == key:
                return entry[1], entry[3]
        raise KeyError(key)

    def _headline(self, text: str, limit: int = 60) -> str:
        """``prep_service._headline``: a note card's title from a plan's line."""
        text = " ".join(text.split())
        if len(text) <= limit:
            return text
        return text[:limit].rsplit(" ", 1)[0].rstrip(",;:.") + "…"

    def _plan(
        self, output: dict, number: int, on_shelf: tuple[tuple[str, int], ...], at
    ) -> dict:
        """``prep_service.plan_from_output``, with the parts the GM put on the
        shelf already there (IS-330): each a note card on this session's
        shelf, named in the plan by ``shelf_card_id``."""
        titles = {
            self.content.articles[slug].title.strip().lower(): entry_id
            for slug, entry_id in self.lore_ids.items()
            if slug in self.content.articles
        }
        plan = {
            "strong_start": output.get("strong_start") or "",
            "scenes": [{"text": t, "shelf_card_id": None} for t in output["scenes"]],
            "secrets": [
                {"text": t, "shelf_card_id": None} for t in output["secrets_and_clues"]
            ],
            "npcs": [
                {
                    "name": n["name"],
                    "note": n.get("note") or "",
                    "lore_entry_id": str(titles[n["name"].strip().lower()])
                    if n["name"].strip().lower() in titles
                    else None,
                    "shelf_card_id": None,
                }
                for n in output["npcs"]
            ],
            "loose_ends": list(output["loose_ends"]),
        }
        for part, index in on_shelf:
            entry = plan[part][index]
            text = entry.get("text") or entry.get("name")
            card_id = self.did(f"card:{number}:plan-{part}-{index}")
            self.add(
                ShelfCard(
                    id=card_id,
                    session_id=self.sid(number),
                    card_kind="note",
                    snapshot={
                        "kind": "note",
                        "title": self._headline(text),
                        "summary": text,
                    },
                    position={},
                    created_by=self.gm,
                    created_at=at + timedelta(minutes=10 + index),
                )
            )
            entry["shelf_card_id"] = str(card_id)
        return plan

    def _item_source(self, kind: str, source: str) -> dict | None:
        """An item's (or its pin's) source ids and snapshot; None when the
        source is not in this seed (an unwritten article, no rules pack)."""
        if kind == "generation":
            tool, output = self._workbench_run(source)
            return {
                "generation_result_id": self.did(f"generation:{source}"),
                "snapshot": self._generation_snapshot(tool, output or {}),
            }
        if kind == "lore":
            entry_id = self.lore_ids.get(source)
            if entry_id is None:
                return None
            return {"lore_entry_id": entry_id, "snapshot": self._lore_snapshot(source)}
        if self.pf2e is None:
            return None
        return {
            "reference_entry_id": self._rule_id(source),
            "snapshot": self._rule_snapshot(source),
        }

    async def prep_and_planning(self) -> None:
        """Lane 6's rows (#732): the runs History lists, the prep sheets in
        their states, what they keep, the pins made on them, and the plan's
        parts on Session 24's shelf. Nothing is queued, so nothing reaches the
        model."""
        # — the runs: in a sheet, replaced, clearing soon, failed, loose —
        for key, tool, params, output, status, error, session, days in world.PREP_RUNS:
            self.add(
                GenerationResult(
                    id=self.did(f"generation:{key}"),
                    campaign_id=self.main_id,
                    tool_id=tool,
                    params=params,
                    output=output,
                    status=status,
                    error=error,
                    session_id=self.sid(session) if session else None,
                    created_by=self.gm,
                    created_at=self.now - timedelta(days=days),
                )
            )
        await self.flush()

        # — the sheets (D38–D40) —
        for (
            campaign,
            number,
            want,
            plan_key,
            drafted,
            changed,
            parts,
        ) in world.PREP_SHEETS:
            main = campaign == world.CAMPAIGN_KEY
            if not main and self.variant is not AMBERWAKE:
                continue  # the Tuesday Tide's sheet: not mirrored
            played = main and number <= world.LAST_PLAYED
            # A played session's sheet was written the week before it; an
            # upcoming one's this week.
            made = (
                self.start_of(number) - timedelta(days=8)
                if played
                else self.now - timedelta(days=6)
            )
            drafted_at = self.now - timedelta(days=drafted) if drafted else None
            plan = None
            if plan_key:
                _tool, output = self._workbench_run(plan_key)
                plan = self._plan(output, number, parts, drafted_at)
            touched = [
                t
                for t in (
                    drafted_at,
                    self.now - timedelta(days=changed) if changed else None,
                )
                if t
            ]
            self.add(
                PrepSheet(
                    id=self.did(f"prep-sheet:{campaign}:{number}"),
                    campaign_id=self.main_id if main else TUESDAY_ID,
                    session_id=self.sid(number, campaign),
                    want=want or None,
                    plan=plan,
                    plan_result_id=self.did(f"generation:{plan_key}")
                    if plan_key
                    else None,
                    plan_drafted_at=drafted_at,
                    inputs_changed_at=self.now - timedelta(days=changed)
                    if changed
                    else None,
                    # Each save the GM made moved it (D40); a blank sheet was
                    # saved once, emptied.
                    version=3 if want else 1,
                    updated_by=self.gm,
                    created_at=made,
                    updated_at=max([made, *touched]),
                )
            )
        await self.flush()

        # — the pins made on sheets (D39, P3) —
        pin_ids: dict[str, uuid.UUID] = {}
        for key, start, shelf_start, end in world.PREP_PINS:
            _k, _n, _s, kind, source, *_ = next(
                i for i in world.PREP_ITEMS if i[5] == key
            )
            found = self._item_source(kind, source)
            if found is None:
                continue
            pin_ids[key] = self.did(f"pin:prep:{key}")
            self.add(
                ShelfPin(
                    id=pin_ids[key],
                    campaign_id=self.main_id,
                    card_kind=kind,
                    start_session_id=self.sid(start),
                    shelf_start_session_id=self.sid(shelf_start)
                    if shelf_start
                    else None,
                    end_session_id=self.sid(end) if end else None,
                    created_by=self.gm,
                    created_at=self.start_of(start) - timedelta(days=3),
                    **found,
                )
            )
        await self.flush()
        # A pin that reached the shelves has its card on each shelf it rides,
        # as a shelf read leaves it (``shelf_service.reconcile_pins``).
        for key, start, shelf_start, end in world.PREP_PINS:
            if key not in pin_ids or shelf_start is None:
                continue
            _k, _n, _s, kind, source, *_ = next(
                i for i in world.PREP_ITEMS if i[5] == key
            )
            found = self._item_source(kind, source)
            self.add(
                ShelfCard(
                    id=self.did(f"card:{shelf_start}:pin-{key}"),
                    session_id=self.sid(shelf_start),
                    card_kind=kind,
                    position={},
                    pin_id=pin_ids[key],
                    created_by=self.gm,
                    created_at=self.now - timedelta(days=2),
                    **found,
                )
            )

        # — what the sheets keep, and For later (D39, IS-352) —
        sort: dict[tuple[int | None, str], int] = defaultdict(int)
        for (
            key,
            number,
            section,
            kind,
            source,
            pin_key,
            removed,
            days,
        ) in world.PREP_ITEMS:
            found = self._item_source(kind, source)
            if found is None or (pin_key and pin_key not in pin_ids):
                continue
            self.add(
                PrepItem(
                    id=self.did(f"prep-item:{key}"),
                    campaign_id=self.main_id,
                    session_id=self.sid(number) if number else None,
                    section=section,
                    kind=kind,
                    pin_id=pin_ids.get(pin_key) if pin_key else None,
                    sort=sort[(number, section)],
                    removed_at=self.now - timedelta(hours=20) if removed else None,
                    created_by=self.gm,
                    created_at=self.now - timedelta(days=days),
                    **found,
                )
            )
            sort[(number, section)] += 1
        await self.flush()

    # — the house rules pack —

    async def house_rules(self) -> None:
        if self.pf2e is None:
            return  # no pf2e system on this instance; nothing to attach a pack to
        from app.reference import affirmation

        pack_id = self.did("pack:amberwake-house-rules")
        imported = self.start_of(12)
        by_kind: dict[str, int] = defaultdict(int)
        for kind, *_ in world.HOUSE_RULES:
            by_kind[kind] += 1
        self.add(
            ContentPack(
                id=pack_id,
                scope="campaign",
                campaign_id=self.main_id,
                system_id=self.pf2e.id,
                key="amberwake-house-rules",
                name="Amberwake house rules",
                version="3",
                publisher=self.gm_name,
                description="Tide-gates, name-debts and the rules the table made up along the way.",
                language="en",
                format="questboard",
                source={
                    "filename": "amberwake-house-rules.json",
                    "bytes": 4210,
                    "sha256": did("pack-bytes").hex * 2,
                },
                licence={
                    "id": "custom",
                    "name": "Table use only",
                    "url": None,
                    "notice": f"Written by {self.gm_name} for this table.",
                    "redistributable": False,
                },
                counts={
                    "records": len(world.HOUSE_RULES),
                    "by_kind": dict(sorted(by_kind.items())),
                    "warnings": 0,
                },
                status="active",
                default_visibility="members",
                affirmation={
                    "version": affirmation.AFFIRMATION_VERSION,
                    "accepted_at": imported.isoformat(),
                    "user_id": str(self.gm),
                    "text_sha256": affirmation.AFFIRMATION_TEXT_SHA256,
                },
                imported_by=self.gm,
                imported_at=imported,
                created_at=imported,
                updated_at=imported,
            )
        )
        await self.flush()
        for kind, name, summary, body in world.HOUSE_RULES:
            slug = name.lower().replace(" ", "-")
            # A creature carries its numbers (lane 11, D207): a rules card's
            # hit points come from its stats, its block from its fields.
            creature = world.HOUSE_RULE_CREATURES.get(name) or {}
            self.add(
                ReferenceEntry(
                    id=self.did(f"reference:{slug}"),
                    pack_id=pack_id,
                    system_id=self.pf2e.id,
                    kind=kind,
                    slug=slug,
                    name=name,
                    level=(creature.get("fields") or {}).get("level"),
                    stats=self._rule_stats(name),
                    fields=dict(creature.get("fields") or {}),
                    summary=summary,
                    body_md=body,
                    traits=["homebrew"],
                    visibility="members",
                    source_ref={
                        "format": "questboard",
                        "id": slug,
                        "path": "amberwake-house-rules.json",
                    },
                    created_at=imported,
                    updated_at=imported,
                )
            )

    # — invites, join requests, ownership —

    async def membership_paperwork(self) -> None:
        created = self.start_of(1) - timedelta(days=14)
        for key, label, state, max_uses, uses in world.INVITES:
            at = {
                "old": created,
                "autumn": created + timedelta(days=2),
                "table": created + timedelta(days=3),
            }.get(key, self.now - timedelta(days=3))
            expires = {
                "never_expires": None,
                "active": self.now + timedelta(days=4),
                "used_up": self.now + timedelta(days=10),
                "expired": created + timedelta(days=16),
                "revoked": created + timedelta(days=30),
            }[state]
            self.add(
                CampaignInvite(
                    id=self.did(f"invite:{key}"),
                    campaign_id=self.main_id,
                    code="demo-" + self.did(f"invite-code:{key}").hex[:12],
                    label=label,
                    created_by=self.gm,
                    created_at=at,
                    expires_at=expires,
                    max_uses=max_uses,
                    use_count=uses,
                    revoked_at=created + timedelta(days=4)
                    if state == "revoked"
                    else None,
                )
            )
        await self.flush()
        for person, invite, outcome in world.REDEMPTIONS:
            self.add(
                InviteRedemption(
                    id=self.did(f"redemption:{person}"),
                    invite_id=self.did(f"invite:{invite}"),
                    user_id=self.uid(person),
                    campaign_id=self.main_id,
                    redeemed_at=created + timedelta(days=3, hours=len(person)),
                    outcome=outcome,
                )
            )
            if outcome == "requested":
                self.add(
                    CampaignJoinRequest(
                        id=self.did(f"join-request:{person}"),
                        campaign_id=self.main_id,
                        user_id=self.uid(person),
                        invite_id=self.did(f"invite:{invite}"),
                        created_at=self.now - timedelta(days=1, hours=len(person)),
                    )
                )
        for key, sender, recipient, outcome, days in world.OWNERSHIP_OFFERS:
            at = self.now - timedelta(days=days)
            expires = at + timedelta(days=7)
            resolved = None
            if outcome == "expired":
                resolved = expires
            elif outcome:
                resolved = at + timedelta(days=1)
            self.add(
                CampaignOwnershipOffer(
                    id=self.did(f"offer:{key}"),
                    campaign_id=self.main_id,
                    from_user_id=self.uid(sender),
                    to_user_id=self.uid(recipient),
                    created_at=at,
                    expires_at=expires,
                    resolved_at=resolved,
                    outcome=outcome,
                )
            )
        await self.flush()

    # — the bell —

    async def notifications(self) -> None:
        """Rows only. Nothing here is delivered: no delivery task is queued and
        no ``notification_deliveries`` row is written."""
        m = world.MEMBER
        rows = [
            # The owner's account: several kinds, the newest unread.
            (m, "session_confirmed", "session", self.sid(24), 3, True),
            (m, "rsvp_requested", "session", self.sid(24), 2, False),
            (m, "rsvp_requested", "session", self.sid(25), 1, False),
            (m, "vote_opened", "session", self.sid(26), 1, False),
            (m, "session_scheduled", "session", self.sid(27), 0.5, False),
            (m, "session_cancelled", "session", self.sid(28), 0.3, False),
            (m, "summary_ready", "session", self.sid(world.LAST_PLAYED - 1), 6, True),
            (m, "summary_ready", "session", self.sid(world.LAST_PLAYED - 2), 13, True),
            (m, "calendar_invite", "session", self.sid(24), 3, True),
            # The GM's queue.
            (
                "dana",
                "transcript_ready",
                "session",
                self.sid(world.LAST_PLAYED),
                0.1,
                False,
            ),
            (
                "dana",
                "wiki_suggestions",
                "session",
                self.sid(world.LAST_PLAYED),
                0.1,
                False,
            ),
            ("dana", "member_joined", "membership", self.did("user:meilin"), 150, True),
            (
                "dana",
                "ownership_answered",
                "ownership_offer",
                self.did("offer:marcus-1"),
                59,
                True,
            ),
            (
                "dana",
                "transcript_failed",
                "session",
                self.sid(world.LAST_PLAYED - 3),
                20,
                True,
            ),
            # The rest of the table.
            (
                "marcus",
                "ownership_offer",
                "ownership_offer",
                self.did("offer:marcus-2"),
                2,
                False,
            ),
            ("priya", "vote_opened", "session", self.sid(26), 1, True),
            ("ines", "session_confirmed", "session", self.sid(24), 3, False),
            (
                "ade",
                "summary_ready",
                "session",
                self.sid(world.LAST_PLAYED - 1),
                6,
                False,
            ),
        ]
        # Older write-ups, already read, so the owner's bell holds more than
        # one page of twenty and "Show older" (#1000) has something to reach.
        rows += [
            (m, "summary_ready", "session", self.sid(number), 14 + 3 * i, True)
            for i, number in enumerate(
                range(world.LAST_PLAYED - 3, world.LAST_PLAYED - 16, -1)
            )
        ]
        if self.variant.swap_seats:
            # The GM copy (#951) is for reviewing the GM's side, so its GM
            # also has the two GM-only warnings the original's bell has no
            # row for (D151), both drawn from sessions already in this state:
            # the one short of players, and the recording in the bin.
            short = next(u for u in world.UPCOMING if u.state == "at_risk")
            binned = next(
                p for p in world.PLAYED if p.after == world.AFTER_AUDIO_IN_BIN
            )
            rows += [
                (
                    "dana",
                    "session_at_risk",
                    "session",
                    self.sid(short.number),
                    0.2,
                    False,
                ),
                (
                    "dana",
                    "audio_deletion_pending",
                    "session",
                    self.sid(binned.number),
                    0.4,
                    False,
                ),
            ]
        for index, (who, kind, subject_type, subject_id, days, read) in enumerate(rows):
            at = self.now - timedelta(days=days)
            self.add(
                Notification(
                    id=self.did(f"notification:{index}"),
                    user_id=self.uid(who),
                    campaign_id=self.main_id,
                    kind=kind,
                    subject_type=subject_type,
                    subject_id=subject_id,
                    created_at=at,
                    read_at=at + timedelta(hours=2) if read else None,
                )
            )

    async def audit(self) -> None:
        events = [
            (
                "campaign.ownership.transferred",
                "ines",
                f"Ownership moved to {self.gm_name}",
                "campaign",
                self.main_id,
                169,
            ),
            (
                "campaign.invite.created",
                "dana",
                "Invite link created: The table's standing link",
                "invite",
                self.did("invite:table"),
                150,
            ),
            (
                "campaign.invite.revoked",
                "dana",
                "Invite link revoked: Old link from the first poster",
                "invite",
                self.did("invite:old"),
                148,
            ),
            (
                "campaign.ownership.offer_declined",
                "marcus",
                "Marcus Vane declined ownership",
                "offer",
                self.did("offer:marcus-1"),
                59,
            ),
            (
                "campaign.ownership.offer_cancelled",
                "dana",
                "Ownership offer to Tomás Ferreira withdrawn",
                "offer",
                self.did("offer:tomas"),
                44,
            ),
            (
                "lore.entry_trashed",
                "dana",
                "Wiki entry moved to the bin: Quill (duplicate)",
                "lore_entry",
                self.did("lore:amberwake:trashed-quill-duplicate"),
                60,
            ),
            (
                "campaign.ownership.offered",
                "dana",
                "Ownership offered to Marcus Vane",
                "offer",
                self.did("offer:marcus-2"),
                2,
            ),
        ]
        for index, (event, actor, text, target_type, target, days) in enumerate(events):
            self.add(
                AuditLog(
                    id=self.did(f"audit:{index}"),
                    created_at=self.now - timedelta(days=days),
                    actor_id=self.uid(actor),
                    event=event,
                    description=text,
                    context={"demo_seed": True},
                    campaign_id=self.main_id,
                    target_type=target_type,
                    target_id=str(target),
                )
            )

    # ── The Tuesday Tide: the owner owns it and plays in it (D93) ─────────────

    async def tuesday_campaign(self) -> None:
        key = world.TUESDAY_KEY
        local = self.now.astimezone(self.tz).date()
        created = self.now - timedelta(days=40)
        self.add(
            Campaign(
                id=TUESDAY_ID,
                name=world.TUESDAY_NAME,
                ai_enabled=True,
                owner_id=self.member_id,
                game_system="Pathfinder 2e",
                game_system_id=self.pf2e.id if self.pf2e else None,
                description=world.TUESDAY_BLURB,
                timezone=world.CAMPAIGN_TZ,
                transcription_language="en",
                reminder_offsets_minutes=list(REMINDER_OFFSETS),
                audio_retention_mode="retain_indefinitely",
                transcript_retention_mode="retain_indefinitely",
                highlights_in_discord=False,
                next_session_number=len(world.TUESDAY_SESSIONS) + 1,
                # Lane 8: "Players suggest, I decide" (IS-054), so the owner
                # sees the other setting, and players' suggestions wait here.
                wiki_edit_mode="suggest",
                created_at=created,
            )
        )
        await self.flush()
        self.add(
            CampaignMember(
                campaign_id=TUESDAY_ID,
                user_id=self.gm,
                role=MemberRole.gm,
                joined_at=created,
            )
        )
        self.add(
            CampaignMember(
                campaign_id=TUESDAY_ID,
                user_id=self.member_id,
                role=MemberRole.player,
                joined_at=created,
            )
        )
        for person in ("jun", "ines"):
            self.add(
                CampaignMember(
                    campaign_id=TUESDAY_ID,
                    user_id=self.did(f"user:{person}"),
                    role=MemberRole.player,
                    joined_at=created + timedelta(days=1),
                )
            )
        await self.flush()
        lore: dict[str, uuid.UUID] = {}
        for slug, title, kind, body in world.TUESDAY_WIKI:
            lore[slug] = self.did(f"lore:{key}:{slug}")
            self.add(
                LoreEntry(
                    id=lore[slug],
                    campaign_id=TUESDAY_ID,
                    entry_type=LoreType(kind),
                    title=title,
                    body=body,
                    summary=body.split(". ")[0] + ".",
                    created_by=self.gm,
                    created_at=created + timedelta(days=2),
                    version_id=self.did(f"version-id:{key}:{slug}"),
                )
            )
        await self.flush()
        for char_key, name, pronouns, player, cls in world.TUESDAY_CAST:
            slug = name.lower().replace(" ", "-")
            self.add(
                CampaignCharacter(
                    id=self.did(f"character:{key}:{char_key}"),
                    campaign_id=TUESDAY_ID,
                    user_id=self.uid(player),
                    name=name,
                    pronouns=pronouns,
                    lore_entry_id=lore.get(slug),
                    sheet_notes=f"{cls} 3",
                    is_active=True,
                    created_at=created + timedelta(days=1),
                )
            )
            if slug in lore and player != "dana":
                self.add(
                    LoreEntryOwner(
                        lore_entry_id=lore[slug],
                        user_id=self.uid(player),
                        owner_role=LoreEntryOwnerRole.primary,
                    )
                )
        for session in world.TUESDAY_SESSIONS:
            start, end = self.times(local - timedelta(days=session.days_ago))
            if session.live:
                # Being played now, whatever the hour of the run: confirmed
                # forty minutes ago, with no end time, so the lifecycle poller
                # completes it eight hours after it started (D116).
                start = self.now.replace(second=0, microsecond=0) - timedelta(
                    minutes=40
                )
                end = None
            sid = self.sid(session.number, key)
            common = dict(
                id=sid,
                campaign_id=TUESDAY_ID,
                number=session.number,
                title=session.title,
                scheduling_mode=SchedulingMode.direct,
                confirmed_time=start,
                end_time=end,
                created_by=self.gm,
                created_at=start - timedelta(days=7),
                updated_at=start - timedelta(days=1),
            )
            if session.played:
                self.add(
                    Session(
                        status=SessionStatus.completed,
                        summary=session.summary,
                        recorded_seconds=3600,
                        audio_processing_status=AudioProcessingStatus.approved,
                        audio_processed_at=end + timedelta(minutes=20),
                        audio_deleted_at=end + timedelta(days=1),
                        content_approved_at=end + timedelta(days=1),
                        content_approved_by_id=self.gm,
                        **common,
                    )
                )
            elif session.live:
                # D116: the recording started three minutes after the time,
                # and starting it started the session.
                self.add(
                    Session(
                        status=SessionStatus.in_progress,
                        started_at=start + timedelta(minutes=3),
                        **common,
                    )
                )
            else:
                self.add(Session(status=SessionStatus.confirmed, **common))
            await self.flush()
            self._slot(session.number, start, campaign=key)
            if session.played:
                self.add(
                    SessionSummaryVersion(
                        id=self.did(f"summary-version:{key}:{session.number}"),
                        session_id=sid,
                        text=session.summary,
                        source="legacy",
                        created_at=end + timedelta(minutes=30),
                    )
                )
                # The latest played session bills like a hosted deployment
                # would: the one costed row, so "the cost/time split both
                # draw" beside the main campaign's self-hosted rows. It sits
                # here, not on the Salt Crown, because AI usage & speed reports
                # the last 30 days only and the Salt Crown ended months ago.
                if session.number == max(
                    t.number for t in world.TUESDAY_SESSIONS if t.played
                ):
                    processed = end + timedelta(minutes=20)
                    self.add(
                        SessionUsage(
                            id=self.did(f"usage:{key}:{session.number}:hosted"),
                            session_id=sid,
                            campaign_id=TUESDAY_ID,
                            started_at=processed - timedelta(minutes=15),
                            finished_at=processed,
                            wall_clock_seconds=900.0,
                            audio_seconds_submitted=3600.0,
                            audio_seconds_transcribed=3600.0,
                            asr_provider="openai",
                            asr_model="whisper-large-v3-turbo",
                            asr_endpoint_host="api.groq.com",
                            asr_seconds=180.0,
                            asr_cost_usd=Decimal("0.41"),
                            llm_provider="openai",
                            llm_model="gpt-4o-mini",
                            llm_endpoint_host="api.openai.com",
                            llm_calls=6,
                            llm_prompt_tokens=41_000,
                            llm_completion_tokens=2_100,
                            llm_seconds=95.0,
                            llm_cost_usd=Decimal("0.09"),
                            cost_is_estimate=True,
                            pricing_as_of=end.date(),
                            status="succeeded",
                        )
                    )
                for person in ("member", "jun", "ines"):
                    self.add(
                        SessionAttendance(
                            id=self.did(f"attendance:{key}:{session.number}:{person}"),
                            session_id=sid,
                            user_id=self.uid(person),
                            attended=not (person == "ines" and session.number == 2),
                            attended_set_at=end,
                            rsvp_status=RsvpStatus.yes,
                            rsvp_at=start - timedelta(days=2),
                            noted_at=end,
                        )
                    )
                self._shared_note(
                    session.number,
                    "table",
                    self.member_id,
                    [
                        (
                            f"Tuesday, session {session.number}: {session.title}. Jory owes us for the last run.",
                            self.member_id,
                            end,
                        )
                    ],
                    campaign=key,
                )
            else:
                for offset in REMINDER_OFFSETS:
                    self.add(
                        SessionReminderSent(
                            id=self.did(f"reminder:{key}:{session.number}:{offset}"),
                            session_id=sid,
                            offset_minutes=offset,
                            sent_at=self.now,
                        )
                    )
                self.add(
                    SessionAttendance(
                        id=self.did(f"attendance:{key}:{session.number}:jun"),
                        session_id=sid,
                        user_id=self.did("user:jun"),
                        rsvp_status=RsvpStatus.yes,
                        rsvp_at=self.now - timedelta(days=1),
                        noted_at=self.now - timedelta(days=1),
                    )
                )
                self.add(
                    Notification(
                        id=self.did(f"notification:{key}:{session.number}"),
                        user_id=self.member_id,
                        campaign_id=TUESDAY_ID,
                        kind="session_confirmed",
                        subject_type="session",
                        subject_id=sid,
                        created_at=self.now - timedelta(days=2),
                    )
                )
        loot = (
            (
                "tuesday-cutlass",
                "Borrowed cutlass",
                1,
                "Weapon · Jory's. He wants it back.",
                self.member_id,
            ),
            (
                "tuesday-rods",
                "Two survey rods",
                2,
                "Custom · tide-gate keys, unmanifested cargo",
                None,
            ),
            (
                "tuesday-archive-key",
                "Archive stair key",
                3,
                "Treasure · iron, heavy, warm",
                self.did("user:jun"),
            ),
        )
        played_by = {
            self.uid(player): self.did(f"character:{key}:{char_key}")
            for char_key, _name, _pronouns, player, _cls in world.TUESDAY_CAST
        }
        for loot_key, name, number, notes, holder in loot:
            self.add(
                LootEntry(
                    id=self.did(f"loot:{loot_key}"),
                    campaign_id=TUESDAY_ID,
                    session_id=self.sid(number, key),
                    name=name,
                    notes=notes,
                    holder_user_id=holder,
                    holder_kind="character" if holder in played_by else "pool",
                    holder_character_id=played_by.get(holder),
                    created_by_id=self.gm,
                )
            )
        for quest_key, title, status, intro, resolved in (
            ("tuesday-run", "One Run to Gullrock", "completed", 1, 2),
            ("tuesday-reading-room", "The Locked Reading Room", "active", 3, None),
        ):
            self.add(
                PlotThread(
                    id=self.did(f"quest:{quest_key}"),
                    campaign_id=TUESDAY_ID,
                    title=title,
                    status=QuestStatus(status),
                    player_visible=True,
                    player_summary=title + ".",
                    introduced_session_id=self.sid(intro, key),
                    resolved_session_id=self.sid(resolved, key) if resolved else None,
                )
            )
            self.tuesday_quest(quest_key, title, status, intro, resolved, created)
        self.add(
            CampaignMute(
                user_id=self.did("user:ines"),
                campaign_id=TUESDAY_ID,
                muted_at=created + timedelta(days=3),
            )
        )
        # A second GM (#879, D145): "2 GMs" has nowhere to draw from otherwise.
        # Priya sits at both tables, the same way Jun and Ines already do.
        self.add(
            CampaignMember(
                campaign_id=TUESDAY_ID,
                user_id=self.did("user:priya"),
                role=MemberRole.gm,
                joined_at=created + timedelta(days=35),
            )
        )

    # ── Admin's own surfaces (#879, D145) ────────────────────────────────────
    #
    # The Salt Crown (archived) and Brinewatch (binned), both owned and GM'd
    # by Rook Tallis, who has not signed in since. See the comment beside
    # ``SALT_CROWN_KEY`` in world.py for why these stay this thin: nobody
    # plays these tables, they exist so Admin's own pages — Campaigns, Users,
    # Recording & retention, Instance health, the audit log, Content notices —
    # have more than one live row to show.

    def _admin_session(
        self,
        campaign_id: uuid.UUID,
        key: str,
        session: world.SaltCrownSession,
        owner_id: uuid.UUID,
    ) -> None:
        when = self.now - timedelta(weeks=session.weeks_ago)
        start, end = self.times(when.astimezone(self.tz).date())
        sid = self.sid(session.number, key)
        common = dict(
            id=sid,
            campaign_id=campaign_id,
            number=session.number,
            title=session.title,
            scheduling_mode=SchedulingMode.direct,
            confirmed_time=start,
            end_time=end,
            created_by=owner_id,
            created_at=start - timedelta(days=7),
            updated_at=start,
        )
        if session.failed:
            self.add(
                Session(
                    status=SessionStatus.completed,
                    recorded_seconds=3600,
                    audio_processing_status=AudioProcessingStatus.failed,
                    audio_received_at=end + timedelta(minutes=5),
                    audio_processing_error=(
                        "The transcriber answered with an error: model not loaded"
                    ),
                    **common,
                )
            )
            self.add(
                SessionUsage(
                    id=self.did(f"usage:admin:{key}:{session.number}"),
                    session_id=sid,
                    campaign_id=campaign_id,
                    started_at=start + timedelta(minutes=5),
                    finished_at=start + timedelta(minutes=6),
                    wall_clock_seconds=60.0,
                    retry_count=1,  # "Failed after 2 tries"
                    audio_seconds_submitted=3600.0,
                    audio_seconds_transcribed=0.0,
                    asr_provider="whisper-local",
                    asr_model="large-v3",
                    asr_endpoint_host="whisper.demo.invalid",
                    asr_seconds=6.0,
                    cost_is_estimate=True,
                    status="failed",
                )
            )
            return
        processed = end + timedelta(minutes=20)
        self.add(
            Session(
                status=SessionStatus.completed,
                summary=session.summary,
                recorded_seconds=3600,
                audio_processing_status=AudioProcessingStatus.approved,
                audio_processed_at=processed,
                transcript=session.transcript,
                transcript_updated_at=processed,
                audio_deleted_at=processed + timedelta(days=1),
                content_approved_at=processed + timedelta(days=1),
                content_approved_by_id=owner_id,
                **common,
            )
        )
        self.add(
            SessionSummaryVersion(
                id=self.did(f"summary-version:admin:{key}:{session.number}"),
                session_id=sid,
                text=session.summary,
                source="legacy",
                created_at=processed + timedelta(minutes=30),
            )
        )

    async def salt_crown_campaign(self) -> None:
        key = world.SALT_CROWN_KEY
        rook = self.did("user:rook")
        created = self.now - timedelta(
            weeks=world.SALT_CROWN_SESSIONS[0].weeks_ago, days=7
        )
        # Archived a little after the last session, about when Rook's own
        # last sign-in was (D145: "an archived one whose owner has been gone
        # seven months").
        archived_at = (
            self.now
            - timedelta(weeks=world.SALT_CROWN_SESSIONS[-1].weeks_ago)
            + timedelta(days=2)
        )
        self.add(
            Campaign(
                id=SALT_CROWN_ID,
                name=world.SALT_CROWN_NAME,
                ai_enabled=True,
                owner_id=rook,
                game_system="Pathfinder 2e",
                game_system_id=self.pf2e.id if self.pf2e else None,
                description=world.SALT_CROWN_BLURB,
                timezone=world.CAMPAIGN_TZ,
                transcription_language="en",
                reminder_offsets_minutes=list(REMINDER_OFFSETS),
                # The retention override the survey asks for — "keep
                # transcripts for good" — so a stricter instance cap has a
                # real campaign to newly catch in the cap-confirm (IS-311).
                transcript_retention_mode="retain_indefinitely",
                is_archived=True,
                archived_at=archived_at,
                next_session_number=len(world.SALT_CROWN_SESSIONS) + 1,
                created_at=created,
            )
        )
        await self.flush()
        self.add(
            CampaignMember(
                campaign_id=SALT_CROWN_ID,
                user_id=rook,
                role=MemberRole.gm,
                joined_at=created,
            )
        )
        for person in world.SALT_CROWN_MEMBERS:
            self.add(
                CampaignMember(
                    campaign_id=SALT_CROWN_ID,
                    user_id=self.did(f"user:{person}"),
                    role=MemberRole.player,
                    joined_at=created + timedelta(days=1),
                )
            )
        await self.flush()
        for session in world.SALT_CROWN_SESSIONS:
            self._admin_session(SALT_CROWN_ID, key, session, rook)

        if self.pf2e is not None:
            self._salt_crown_pack(rook)

    def _salt_crown_pack(self, rook: uuid.UUID) -> None:
        """A second campaign pack, purely so a rightsholder notice and a
        disable/enable pair have something real to name (#879, D145)."""
        from app.reference import affirmation

        pack_id = self.did("pack:salt-crown-marginalia")
        imported = self.now - timedelta(weeks=world.SALT_CROWN_SESSIONS[0].weeks_ago)
        self.add(
            ContentPack(
                id=pack_id,
                scope="campaign",
                campaign_id=SALT_CROWN_ID,
                system_id=self.pf2e.id,
                key="salt-crown-marginalia",
                name="Salt Crown marginalia",
                version="1",
                publisher="Rook Tallis",
                description="Notes in the margins of the Signatories' own ledger — a homebrew hazard and an item.",
                language="en",
                format="questboard",
                source={
                    "filename": "salt-crown-marginalia.json",
                    "bytes": 980,
                    "sha256": self.did("pack-bytes:salt-crown").hex * 2,
                },
                licence={
                    "id": "custom",
                    "name": "Table use only",
                    "url": None,
                    "notice": "Written by Rook Tallis for this table.",
                    "redistributable": False,
                },
                counts={
                    "records": 2,
                    "by_kind": {"hazard": 1, "item": 1},
                    "warnings": 0,
                },
                # Disabled below, by the notice the audit log names — content
                # notices reads this back as "acted on" (#879, D145).
                status="disabled",
                status_detail="Disabled per a rightsholder notice — see Content notices.",
                default_visibility="members",
                affirmation={
                    "version": affirmation.AFFIRMATION_VERSION,
                    "accepted_at": imported.isoformat(),
                    "user_id": str(rook),
                    "text_sha256": affirmation.AFFIRMATION_TEXT_SHA256,
                },
                imported_by=rook,
                imported_at=imported,
                disabled_at=self.now - timedelta(days=14),
                disabled_by=rook,
                created_at=imported,
                updated_at=self.now - timedelta(days=14),
            )
        )
        self.add(
            ReferenceEntry(
                id=self.did("reference:salt-crown:tide-locked-hatch"),
                pack_id=pack_id,
                system_id=self.pf2e.id,
                kind="hazard",
                slug="tide-locked-hatch",
                name="Tide-locked hatch",
                summary="Opens only at low tide, and only from the outside.",
                body_md="Opens only at low tide, and only from the outside.",
                traits=["homebrew"],
                visibility="members",
                source_ref={
                    "format": "questboard",
                    "id": "tide-locked-hatch",
                    "path": "salt-crown-marginalia.json",
                },
                created_at=imported,
                updated_at=imported,
            )
        )
        self.add(
            ReferenceEntry(
                id=self.did("reference:salt-crown:signatory-seal"),
                pack_id=pack_id,
                system_id=self.pf2e.id,
                kind="item",
                slug="signatory-seal",
                name="Signatory's seal",
                summary="Opens the Salt Archive's reading room. There are five. Nobody knows where the sixth went.",
                body_md="Opens the Salt Archive's reading room. There are five. Nobody knows where the sixth went.",
                traits=["homebrew"],
                visibility="members",
                source_ref={
                    "format": "questboard",
                    "id": "signatory-seal",
                    "path": "salt-crown-marginalia.json",
                },
                created_at=imported,
                updated_at=imported,
            )
        )

    async def brinewatch_campaign(self) -> None:
        key = world.BRINEWATCH_KEY
        rook = self.did("user:rook")
        session = world.BRINEWATCH_SESSION
        when = self.now - timedelta(weeks=session.weeks_ago)
        start, _ = self.times(when.astimezone(self.tz).date())
        created = start - timedelta(days=10)
        # In the bin recently — "a one-shot in the bin (deleted_at recent)".
        binned_at = self.now - timedelta(days=5)
        self.add(
            Campaign(
                id=BRINEWATCH_ID,
                name=world.BRINEWATCH_NAME,
                ai_enabled=True,
                owner_id=rook,
                game_system="Pathfinder 2e",
                game_system_id=self.pf2e.id if self.pf2e else None,
                description=world.BRINEWATCH_BLURB,
                timezone=world.CAMPAIGN_TZ,
                transcription_language="en",
                reminder_offsets_minutes=list(REMINDER_OFFSETS),
                is_one_shot=True,
                next_session_number=2,
                deleted_at=binned_at,
                deleted_by_id=rook,
                created_at=created,
            )
        )
        await self.flush()
        self.add(
            CampaignMember(
                campaign_id=BRINEWATCH_ID,
                user_id=rook,
                role=MemberRole.gm,
                joined_at=created,
            )
        )
        for person in world.SALT_CROWN_MEMBERS[:2]:
            self.add(
                CampaignMember(
                    campaign_id=BRINEWATCH_ID,
                    user_id=self.did(f"user:{person}"),
                    role=MemberRole.player,
                    joined_at=created,
                )
            )
        await self.flush()
        self._admin_session(BRINEWATCH_ID, key, session, rook)

    def _admin_audit(self) -> None:
        """Eight more audit-log events, all about the two campaigns above or
        the people in them — none touches Amberwake or the Tuesday Tide."""
        rook = self.did("user:rook")
        events = [
            (
                "campaign.archived",
                rook,
                "The Salt Crown archived",
                SALT_CROWN_ID,
                "campaign",
                SALT_CROWN_ID,
                212,
            ),
            (
                "campaign.trashed",
                rook,
                "Brinewatch moved to the bin",
                BRINEWATCH_ID,
                "campaign",
                BRINEWATCH_ID,
                5,
            ),
            (
                "campaign.owner.reassigned",
                self.did("user:yusuf"),
                "Ownership of Brinewatch moved to Rook Tallis",
                BRINEWATCH_ID,
                "user",
                rook,
                60,
            ),
            (
                "campaign.member.removed",
                rook,
                "Ade Bankole left the Salt Crown",
                SALT_CROWN_ID,
                "user",
                self.did("user:ade"),
                90,
            ),
            (
                "content_pack.disable",
                rook,
                "Disabled content pack 'Salt Crown marginalia': a rightsholder notice named it",
                SALT_CROWN_ID,
                "content_pack",
                self.did("pack:salt-crown-marginalia"),
                14,
            ),
            (
                "content_pack.enable",
                None,
                "Re-enabled content pack 'Amberwake house rules' after review",
                self.main_id,
                "content_pack",
                self.did("pack:amberwake-house-rules"),
                200,
            ),
            (
                "content_notice.create",
                None,
                "Rightsholder notice filed against 'Salt Crown marginalia'",
                SALT_CROWN_ID,
                "content_notice",
                self.did("notice:salt-crown-marginalia"),
                16,
            ),
            (
                "content_notice.update",
                None,
                "Notice against 'Amberwake house rules' moved to reviewing",
                self.main_id,
                "content_notice",
                self.did("notice:house-rules-reviewing"),
                9,
            ),
            (
                "retention.enforced",
                None,
                "Retention sweep cleared 3 transcript(s) older than the instance cap",
                SALT_CROWN_ID,
                None,
                None,
                1,
            ),
        ]
        for index, (
            event,
            actor,
            text,
            campaign_id,
            target_type,
            target,
            days,
        ) in enumerate(events):
            self.add(
                AuditLog(
                    id=self.did(f"audit:admin:{index}"),
                    created_at=self.now - timedelta(days=days),
                    actor_id=actor,
                    event=event,
                    description=text,
                    context={"demo_seed": True},
                    campaign_id=campaign_id,
                    target_type=target_type,
                    target_id=str(target) if target is not None else None,
                )
            )

    async def _admin_content_notices(self) -> None:
        """Four notices, all about the seed's own campaign packs — never an
        instance pack, which would appear in a friend's real campaign's
        look-ups (#879, D145)."""
        house_rules = self.did("pack:amberwake-house-rules")
        marginalia = self.did("pack:salt-crown-marginalia")
        rook = self.did("user:rook")
        dana = self.did("user:dana")
        self.add(
            ContentNotice(
                id=self.did("notice:house-rules-received"),
                reporter_name="Aldric Voss",
                reporter_organisation="Voss Tabletop Licensing",
                reporter_contact="legal@voss-licensing.demo.invalid",
                claim="Says the tide-gate house rule copies a published supplement's wording.",
                targets={
                    "pack_ids": [str(house_rules)],
                    "record_ids": [],
                    "text": None,
                },
                received_at=self.now - timedelta(days=6),
                status="received",
                created_at=self.now - timedelta(days=6),
                updated_at=self.now - timedelta(days=6),
            )
        )
        self.add(
            ContentNotice(
                id=self.did("notice:house-rules-reviewing"),
                reporter_name="Wynn Caskett",
                reporter_contact="wcaskett@demo.invalid",
                claim="A second claim against the same pack's name-debt rule.",
                targets={
                    "pack_ids": [str(house_rules)],
                    "record_ids": [],
                    "text": None,
                },
                received_at=self.now - timedelta(days=9),
                status="reviewing",
                reviewer_id=dana,
                created_at=self.now - timedelta(days=9),
                updated_at=self.now - timedelta(days=9),
            )
        )
        self.add(
            ContentNotice(
                id=self.did("notice:salt-crown-marginalia"),
                reporter_name="Aldric Voss",
                reporter_organisation="Voss Tabletop Licensing",
                reporter_contact="legal@voss-licensing.demo.invalid",
                claim="Says the tide-locked hatch hazard is lifted from the same supplement.",
                targets={"pack_ids": [str(marginalia)], "record_ids": [], "text": None},
                received_at=self.now - timedelta(days=16),
                status="actioned",
                reviewer_id=rook,
                actioned_at=self.now - timedelta(days=14),
                actions_taken=[
                    {
                        "op": "pack_disabled",
                        "pack_id": str(marginalia),
                        "pack_name": "Salt Crown marginalia",
                        "scope": "campaign",
                        "records_removed": 0,
                        "at": (self.now - timedelta(days=14)).isoformat(),
                        "actor_id": str(rook),
                    }
                ],
                notes="Disabled the pack rather than remove the two records; nobody had used them at the table.",
                created_at=self.now - timedelta(days=16),
                updated_at=self.now - timedelta(days=14),
            )
        )
        self.add(
            ContentNotice(
                id=self.did("notice:house-rules-rejected"),
                reporter_name="Unaffiliated reporter",
                reporter_contact="anon@demo.invalid",
                claim="Says the whole pack should come down; names no specific record.",
                targets={
                    "pack_ids": [str(house_rules)],
                    "record_ids": [],
                    "text": "Take it all down.",
                },
                received_at=self.now - timedelta(days=40),
                status="rejected",
                reviewer_id=dana,
                actioned_at=self.now - timedelta(days=38),
                notes="No specific claim named; declined without action.",
                created_at=self.now - timedelta(days=40),
                updated_at=self.now - timedelta(days=38),
            )
        )

    async def admin_campaigns(self) -> None:
        await self.salt_crown_campaign()
        await self.brinewatch_campaign()
        self._admin_audit()
        await self._admin_content_notices()


_PRIVATE_NOTES = (
    "{title}: don't tell the others about the marker yet.",
    "{title}: I think Odile knew before we did.",
    "{title}: ask Dana whether the bell rang twice or three times.",
    "{title}: owe Jory a favour now. Don't love that.",
    "{title}: my character would not have trusted the ferryman. I did anyway.",
    "{title}: write down the Tidewright's exact words next time.",
    "{title}: the half-mark matters. Keep the page.",
)

_STARS = (
    "The moment the tide turned and everybody went quiet.",
    "Pike stealing the scene again.",
    "Dana's voice for the clerk.",
    "Finally reading the ledger properly.",
    "The reveal at the end. Did not see it coming.",
    "Everyone getting a moment.",
)

_WISHES = (
    "A bit more time to talk to NPCs.",
    "A map of the landings, please.",
    "Shorter break in the middle.",
    "More Pike.",
    "I'd like to know what my character's debt is actually worth.",
    "One fewer rules argument.",
)
