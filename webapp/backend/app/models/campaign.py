"""ORM models for campaigns and campaign membership.

A Campaign is the top-level grouping for TTRPG play.  Each campaign has
one or more CampaignMembers — GMs who run the game and any number of
players — and exactly one owner (#644), who is always one of those members.
A campaign may have no GM at all; it can never have no owner.
"""

import enum
import uuid
from datetime import datetime

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    Enum as SAEnum,
    ForeignKey,
    Index,
    Integer,
    Text,
    UniqueConstraint,
    func,
    text,
    ColumnElement,
    or_,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.ext.hybrid import hybrid_property
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base
from app.models.content_pack import _in_list


#: Values ``campaigns.default_scheduling_mode`` may hold (#727, lane 1). The
#: same three words as :class:`app.models.session.SchedulingMode`, kept as a
#: literal tuple rather than derived from it: the column is TEXT + CHECK per
#: the house rule, and a test compares this against the migration's CHECK.
DEFAULT_SCHEDULING_MODES: tuple[str, ...] = ("vote", "direct", "tentative")

#: How early before a session's confirmed start a recording may begin (D123),
#: unless the campaign says otherwise, and the most it may say: a day.
RECORDING_START_WINDOW_DEFAULT_MINUTES = 30
RECORDING_START_WINDOW_MAX_MINUTES = 1440

#: Who may edit the wiki (#779, IS-053, lane 2b's Settings → Wiki):
#: ``gm_only`` "Only me"; ``own_pages`` "Players write their own pages" (their
#: character, their notes, anything they made — the default, and how it
#: worked before); ``everyone`` "Players write anything"; ``suggest``
#: "Players suggest, I decide" (a player's writing arrives as a suggestion).
#: TEXT + CHECK; a test compares this with the migration's CHECK.
WIKI_EDIT_MODES: tuple[str, ...] = ("gm_only", "own_pages", "everyone", "suggest")
WIKI_EDIT_MODE_DEFAULT = "own_pages"

#: Who may add pictures and files to a campaign (#1181): everyone who may edit
#: the page they go on, or only the GMs. Applies to an upload and to a picture
#: brought in from a web address alike. TEXT + CHECK; a test compares this with
#: the migration's CHECK.
MEDIA_ADD_MODES: tuple[str, ...] = ("editors", "gm_only")

#: How characters level (D204, lane 11): by the XP ledger or by milestone
#: (Settings → General, lane 11 PR 16). TEXT + CHECK; a test compares this
#: with the migration's CHECK.
ADVANCEMENT_MODES: tuple[str, ...] = ("xp", "milestone")
#: Which D&D 5e rules a campaign plays by (D371): the 2024 rules (SRD 5.2.1)
#: or the 2014 rules (SRD 5.1). Read only for a 5e campaign; the rules
#: library, the builder and Foundry lookups try this edition first.
DND5E_RULES: tuple[str, ...] = ("2024", "2014")

#: Who picks a session's line of the night (#1191): the GM, or the table by
#: vote. TEXT + CHECK, default the GM.
LINE_OF_THE_NIGHT_MODES: tuple[str, ...] = ("gm", "vote")

#: How long a campaign's summaries are (#1869). TEXT + CHECK.
SUMMARY_LENGTHS: tuple[str, ...] = ("short", "standard", "long")


class MemberRole(str, enum.Enum):
    """Role a user holds within a campaign."""

    gm = "gm"  # Game Master — full administrative access
    player = "player"  # Regular player — read/vote access only


class AttendanceAutofillMode(str, enum.Enum):
    """How the recording pipeline treats auto-generated attendance (#114)."""

    propose = "propose"  # generate proposals for GM review (default)
    auto_apply = "auto_apply"  # also insert attendance for matched members
    off = "off"  # never generate proposals


class Campaign(Base):
    """A TTRPG campaign with its members, sessions, and optional Discord integration."""

    __tablename__ = "campaigns"
    __table_args__ = (
        Index("ix_campaigns_live", "id", postgresql_where=text("deleted_at IS NULL")),
        Index(
            "ix_campaigns_deleted_at",
            "deleted_at",
            postgresql_where=text("deleted_at IS NOT NULL"),
        ),
        UniqueConstraint(
            "analytics_share_token", name="uq_campaigns_analytics_share_token"
        ),
        CheckConstraint(
            "rsvp_nudge_minutes IS NULL OR rsvp_nudge_minutes > 0",
            name="ck_campaigns_rsvp_nudge_minutes",
        ),
        CheckConstraint(
            "default_scheduling_mode IS NULL OR "
            + _in_list("default_scheduling_mode", DEFAULT_SCHEDULING_MODES),
            name="ck_campaigns_default_scheduling_mode",
        ),
        CheckConstraint(
            "recording_start_window_minutes BETWEEN "
            f"0 AND {RECORDING_START_WINDOW_MAX_MINUTES}",
            name="ck_campaigns_recording_start_window_minutes",
        ),
        CheckConstraint(
            _in_list("wiki_edit_mode", WIKI_EDIT_MODES),
            name="ck_campaigns_wiki_edit_mode",
        ),
        CheckConstraint(
            _in_list("media_add_mode", MEDIA_ADD_MODES),
            name="ck_campaigns_media_add_mode",
        ),
        CheckConstraint(
            _in_list("advancement", ADVANCEMENT_MODES),
            name="ck_campaigns_advancement",
        ),
        CheckConstraint(
            _in_list("dnd5e_rules", DND5E_RULES),
            name="ck_campaigns_dnd5e_rules",
        ),
        CheckConstraint(
            _in_list("summary_length", SUMMARY_LENGTHS),
            name="ck_campaigns_summary_length",
        ),
        CheckConstraint(
            _in_list("line_of_the_night_mode", LINE_OF_THE_NIGHT_MODES),
            name="ck_campaigns_line_of_the_night_mode",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    name: Mapped[str] = mapped_column(Text, nullable=False)
    # The one account accountable for the campaign (#644). A property of the
    # campaign, not a role: the owner is always a member, as a `player` or a
    # `gm`, and owning grants **no content access** — an owner who is a player
    # sees exactly what players see. Owner-only: setting roles, archive and
    # un-archive, trash and untrash, transferring ownership (and billing, once
    # hosted, #642). RESTRICT, so deleting the account that owns a campaign
    # fails at the database even if the account-deletion gate is bypassed.
    owner_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=False,
    )
    game_system: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Optional link into the game system registry (#133). Never overwritten by
    # linking — the free-text `game_system` column above is left untouched;
    # see app.services.game_system_service.resolve_effective_system_name for
    # how the two are reconciled for display.
    game_system_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey(
            "game_systems.id", ondelete="SET NULL", name="fk_campaigns_game_system_id"
        ),
        nullable=True,
    )
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    discord_webhook_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    guild_id: Mapped[str | None] = mapped_column(Text, nullable=True)
    notification_channel_id: Mapped[str | None] = mapped_column(Text, nullable=True)
    # The campaign's Discord voice channel (D159), a snowflake like the one
    # above. Stored and shown to the GM; what it is for ("Where" on posts, DMs
    # and calendar events, and which channel a recording started from the web
    # joins) is built by the later lane 10 PRs that draw those (#736).
    voice_channel_id: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Last thing the bot could say about delivering to notification_channel_id
    # (#369). A wrong channel ID used to swallow every notification for ever
    # with no error anywhere, so the bot now writes what happened back here and
    # the campaign page shows it. Shape:
    #   {"state": "failing" | "ok", "reason": "not_found" | "forbidden" |
    #    "not_text" | "invalid_id" | "cannot_send" | "cannot_react" |
    #    "unknown",
    #    "channel_id": str, "event_type": str, "at": iso8601,
    #    "message": "human sentence"}
    # NULL means "nothing has been tried yet", which is deliberately different
    # from "ok" — an untested channel has not earned a green light.
    discord_delivery_status: Mapped[dict | None] = mapped_column(
        JSONB(astext_type=Text()), nullable=True
    )
    # Whether a redeemed invite adds a player straight away (false) or queues a
    # `CampaignJoinRequest` for a GM to approve (true) (#643). The invites
    # themselves live in `campaign_invites`; this campaign had a single
    # never-expiring `invite_code` column until then.
    join_requires_approval: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="false"
    )
    timezone: Mapped[str | None] = mapped_column(Text, nullable=True)
    # ISO 639-1 code for the language this table speaks, or NULL to detect it
    # from the audio (#419). NULL is the default and must stay that way: a
    # default of "en" would silently mistranscribe every non-English group
    # until someone found this setting, trading a loud failure for a quiet one.
    transcription_language: Mapped[str | None] = mapped_column(Text, nullable=True)
    reminder_offsets_minutes: Mapped[list[int] | None] = mapped_column(
        JSONB(astext_type=Text()), nullable=True
    )
    # How long before a confirmed session the automatic "who hasn't answered"
    # nudge goes (#1158, D303). NULL is off. 2880 (48 hours) for every
    # campaign, new or existing, until a GM changes it.
    rsvp_nudge_minutes: Mapped[int | None] = mapped_column(
        Integer, nullable=True, default=2880, server_default="2880"
    )
    # ── What the templates set, and what the one-shot preset is (#727, lane 1) ─
    # `is_one_shot` marks a campaign created from the "A one-shot" choice on
    # New campaign (IS-223): one session, pencilled in, trimmed reminders, no
    # storyline. A flag on an ordinary campaign rather than a second kind of
    # row — everything a one-shot is, a campaign already does — so nothing
    # downstream has to learn a new shape. Nothing in the backend branches on
    # it yet; it is returned so the UI can say what this campaign is.
    is_one_shot: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="false"
    )
    # When the GM answered the one-shot's single "archive it?" suggestion (#125,
    # Q191). The suggestion is a "Needs you" item that exists while a one-shot
    # has a played session, is not archived, and this is NULL; dismissing it
    # (or archiving) ends it for good. NULL on every campaign that was not one.
    one_shot_archive_dismissed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    # The campaign's preferred scheduling mode for a *new* session (IS-222).
    # Sessions have always carried their own `scheduling_mode` and still do —
    # this is a default for the form to offer, not a constraint on the session.
    # NULL means "no preference", which is every campaign that existed before
    # this column and is exactly today's behaviour. Written by the campaign
    # templates; **read by nothing in the backend yet** and settable only by
    # them (it is deliberately absent from CampaignCreate and CampaignUpdate
    # until there is a form for it). TEXT + CHECK rather than reusing the
    # `schedulingmode` PG enum, per the house rule.
    default_scheduling_mode: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Vote notification mode: "each_vote" | "all_voted" | None (disabled)
    vote_notification_mode: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Auto-close voting after this many hours (None = never auto-close)
    vote_auto_close_hours: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # Minimum players expected for a confirmed session to go ahead. When set, the
    # poll_session_at_risk beat task warns the GM if likely attendance falls
    # below this. None = feature off (a session is never flagged at-risk).
    quorum_min_players: Mapped[int | None] = mapped_column(Integer, nullable=True)
    recap_email_enabled: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="false"
    )
    journal_entry_enabled: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="false"
    )
    # When true, players (not just the GM) may add loot / XP / gold ledger
    # entries. They can still only edit or delete entries they created (#112).
    players_can_add_loot: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="false"
    )
    # Who may edit the wiki (lane 8 PR 2a); see WIKI_EDIT_MODES. Enforced in
    # every wiki write path by app.services.wiki_edit.
    wiki_edit_mode: Mapped[str] = mapped_column(
        Text,
        nullable=False,
        default=WIKI_EDIT_MODE_DEFAULT,
        server_default=WIKI_EDIT_MODE_DEFAULT,
    )
    # Who may add pictures and files, uploaded or brought in from a web address
    # (#1181); see MEDIA_ADD_MODES. Enforced on every route that stores one.
    media_add_mode: Mapped[str] = mapped_column(
        Text, nullable=False, default="editors", server_default="editors"
    )
    # How its summaries are written (#1869); see app.services.summary_style.
    # The instructions are the GMs' alone: they can name what players don't know.
    summary_length: Mapped[str] = mapped_column(
        Text, nullable=False, default="standard", server_default="standard"
    )
    summary_instructions: Mapped[str | None] = mapped_column(Text, nullable=True)
    # How characters level (D204, lane 11); see ADVANCEMENT_MODES.
    advancement: Mapped[str] = mapped_column(
        Text, nullable=False, default="xp", server_default="xp"
    )
    # Which D&D 5e rules the game uses (D371); see DND5E_RULES.
    dnd5e_rules: Mapped[str] = mapped_column(
        Text, nullable=False, default="2024", server_default="2024"
    )
    # The optional rules the GM turned on for the campaign's sheets (#1513):
    # ``{option key: bool}`` for the options its sheet definition declares.
    sheet_options: Mapped[dict] = mapped_column(
        JSONB(astext_type=Text()),
        nullable=False,
        default=dict,
        server_default=text("'{}'::jsonb"),
    )
    # The mix generated people's pronouns are rolled from (#1376, D378): the
    # weights for she/her, he/him, they/them and mixed sets, and the opt-in
    # sets (neopronouns, sets the GM typed in five forms). NULL is the default
    # mix (she/her 40, he/him 40, they 20, Q284 (b)); ``app.names.pronouns``
    # reads it, and a row it cannot read rolls the default.
    pronoun_mix: Mapped[dict | None] = mapped_column(
        JSONB(astext_type=Text()), nullable=True
    )
    # Quote board / session highlights (#116). Max quotes the extraction LLM may
    # keep per session, and whether the approved top quote is echoed to Discord.
    highlights_max_quotes: Mapped[int] = mapped_column(
        Integer, nullable=False, default=5, server_default="5"
    )
    highlights_in_discord: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default="true"
    )
    # Whether the bot plays soft chimes in the voice channel when a recording
    # is ready, stops or runs into trouble (#1502). On by default. A cue for
    # the table, never a consent gate.
    recording_chime: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default="true"
    )
    # Whether the campaign uses AI (#1857). While it is off, nothing from it goes
    # to any AI, and pages don't show what needs one. ``ai_switch`` changes it.
    ai_enabled: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="false"
    )
    # Who picks the line of the night (#1191): "gm" or "vote". See
    # LINE_OF_THE_NIGHT_MODES.
    line_of_the_night_mode: Mapped[str] = mapped_column(
        Text, nullable=False, default="gm", server_default="gm"
    )
    # Attendance auto-fill from recording speakers (#114). Controls whether the
    # audio pipeline proposes attendance and whether matched members are
    # auto-applied. Existing manual attendance rows are never overwritten.
    attendance_autofill: Mapped[AttendanceAutofillMode] = mapped_column(
        SAEnum(AttendanceAutofillMode, name="attendanceautofillmode"),
        nullable=False,
        server_default=text("'propose'"),
    )
    analytics_share_token: Mapped[str | None] = mapped_column(Text, nullable=True)
    is_archived: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="false"
    )
    archived_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    # Set while the campaign can be read and not changed (#1143,
    # ``app.services.campaign_access``). The reason is a sentence for members.
    read_only_since: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    read_only_reason: Mapped[str | None] = mapped_column(Text, nullable=True)

    @hybrid_property
    def is_quiet(self) -> bool:
        """Archived or read-only: Wayside Table starts nothing here by itself."""
        return self.is_archived or self.read_only_since is not None

    @is_quiet.inplace.expression
    @classmethod
    def _is_quiet_sql(cls) -> ColumnElement[bool]:
        return or_(cls.is_archived, cls.read_only_since.is_not(None))

    # Soft delete (#405). Deleting a campaign used to be `db.delete(campaign)`,
    # and 17 child tables are ON DELETE CASCADE — so every session, transcript,
    # summary, wiki entry, note and ledger row the group had built went in one
    # statement, behind a single browser confirm().
    #
    # NOT the same thing as `is_archived` above, and the two must not be
    # conflated. Archiving is a lifecycle state a GM chooses and can see: an
    # archived campaign is still fully readable, exportable, and joinable-ish.
    # `deleted_at` means *gone* — invisible to every API surface, silent on
    # Discord, and destined for permanent deletion once the grace elapses.
    #
    # NULL means live. Reads do not filter this column one-by-one the way the
    # wiki trash does (#408); campaigns have children reachable without ever
    # selecting a Campaign, so the gate is at the authorisation dependencies
    # instead — see `app/auth/dependencies.py`. Read that before adding a new
    # campaign read path.
    deleted_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    deleted_by_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    # Pre-generated next-session title suggestions (#23). Regenerated in the
    # background after a transcript is approved so the session-create form can
    # show them instantly with no LLM wait. Most recent generated set only —
    # a list of {"title": ..., "description": ...} objects.
    next_session_title_suggestions: Mapped[list[dict] | None] = mapped_column(
        JSONB(astext_type=Text()), nullable=True
    )
    next_session_title_suggestions_generated_at: Mapped[datetime | None] = (
        mapped_column(DateTime(timezone=True), nullable=True)
    )
    # When true (default), the FINAL pre-session reminder includes a
    # "Previously on..." recap block — the last approved session summary plus
    # a few open (player-visible) quests (#110). Harmless when on with no
    # approved summary yet: the recap block is simply skipped.
    recap_in_reminder: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default="true"
    )
    # ── Data retention overrides (#119) ────────────────────────────────────────
    # Per-campaign retention policy overrides. Null on any field inherits the
    # instance-level default (see settings_service.get_effective_retention).
    #   audio_retention_mode: trash_after_approval | retain_days |
    #                         retain_indefinitely
    #   transcript_retention_mode: retain_indefinitely | retain_months
    audio_retention_mode: Mapped[str | None] = mapped_column(Text, nullable=True)
    audio_retention_days: Mapped[int | None] = mapped_column(Integer, nullable=True)
    transcript_retention_mode: Mapped[str | None] = mapped_column(Text, nullable=True)
    transcript_retention_months: Mapped[int | None] = mapped_column(
        Integer, nullable=True
    )
    # How many minutes before a session's confirmed start a recording may
    # begin (D123, lane 5, #731), from the web page's Start or Discord's
    # ``/record start``. A session already in progress can always record. 0
    # means "not before the start"; at most a day.
    recording_start_window_minutes: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=RECORDING_START_WINDOW_DEFAULT_MINUTES,
        server_default=text(str(RECORDING_START_WINDOW_DEFAULT_MINUTES)),
    )
    # The number the campaign's next session gets (#760, D86). A counter rather
    # than ``max(number) + 1``: deleting the newest session must not hand its
    # number to the next one. Advanced only by
    # ``app.services.session_numbering``, under the row lock its UPDATE takes.
    next_session_number: Mapped[int] = mapped_column(
        Integer, nullable=False, default=1, server_default="1"
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    # ── Relationships ──────────────────────────────────────────────────────────
    members: Mapped[list["CampaignMember"]] = relationship(
        back_populates="campaign", cascade="all, delete-orphan"
    )
    sessions: Mapped[list["Session"]] = relationship(  # noqa: F821
        back_populates="campaign", cascade="all, delete-orphan"
    )
    milestones: Mapped[list["Milestone"]] = relationship(  # noqa: F821
        back_populates="campaign", cascade="all, delete-orphan"
    )
    lore_entries: Mapped[list["LoreEntry"]] = relationship(  # noqa: F821
        back_populates="campaign", cascade="all, delete-orphan"
    )
    storyline: Mapped["CampaignStoryline | None"] = relationship(  # noqa: F821
        back_populates="campaign", cascade="all, delete-orphan", uselist=False
    )
    unlinked_members: Mapped[list["UnlinkedMember"]] = relationship(  # noqa: F821
        back_populates="campaign", cascade="all, delete-orphan"
    )
    npcs: Mapped[list["NPC"]] = relationship(  # noqa: F821
        back_populates="campaign", cascade="all, delete-orphan"
    )
    arcs: Mapped[list["CampaignArc"]] = relationship(  # noqa: F821
        back_populates="campaign",
        cascade="all, delete-orphan",
        order_by="CampaignArc.sort_order",
    )
    plot_threads: Mapped[list["PlotThread"]] = relationship(  # noqa: F821
        back_populates="campaign", cascade="all, delete-orphan"
    )
    # Linked game system registry row (#133) — not cascade-deleted with the
    # campaign; the FK is ON DELETE SET NULL on the game_systems side and
    # this relationship is intentionally not a delete-orphan owner.
    game_system_ref: Mapped["GameSystem | None"] = relationship(  # noqa: F821
        back_populates="campaigns"
    )


class CampaignMember(Base):
    """Join table linking a User to a Campaign with a role.

    The primary key is (campaign_id, user_id) — a user can only hold one
    role per campaign.
    """

    __tablename__ = "campaign_members"

    campaign_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("campaigns.id", ondelete="CASCADE"),
        primary_key=True,
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        primary_key=True,
    )
    role: Mapped[MemberRole] = mapped_column(
        SAEnum(MemberRole, name="memberrole"), nullable=False
    )
    joined_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    # ── Relationships ──────────────────────────────────────────────────────────
    campaign: Mapped["Campaign"] = relationship(back_populates="members")
    user: Mapped["User"] = relationship(  # noqa: F821
        back_populates="campaign_memberships"
    )
    characters: Mapped[list["CampaignCharacter"]] = relationship(  # noqa: F821
        back_populates="member",
        cascade="all, delete-orphan",
        order_by="CampaignCharacter.position, CampaignCharacter.created_at",
        # Eager by default. Every `member.character_name` read below goes
        # through this collection, and a lazy load under asyncio raises
        # MissingGreenlet rather than returning a wrong answer — so the choice
        # is between loading it always or auditing two dozen query sites for
        # a selectinload they must never forget. A campaign has a handful of
        # members; the extra SELECT is not worth that risk.
        lazy="selectin",
    )

    # ── The single-character view (#330) ───────────────────────────────────────
    #
    # These five names were columns until #330 moved characters into their own
    # table. They are kept as read-only properties over the *active* character
    # so the ~24 sites that read `member.character_name` keep working and, more
    # importantly, cannot disagree with the table. Writes go through
    # `campaign_character_service`, which is the only place that may set them.

    @property
    def active_character(self) -> "CampaignCharacter | None":  # noqa: F821
        """The character this member is currently playing, if any.

        Falls back to the first character when none is flagged active. A
        membership with characters but no active one should be impossible —
        the service always flags one — but returning ``None`` there would drop
        a player out of the transcript legend entirely, which is a worse
        failure than picking their first character.
        """
        if not self.characters:
            return None
        for character in self.characters:
            if character.is_active:
                return character
        return self.characters[0]

    @property
    def character_name(self) -> str | None:
        active = self.active_character
        return active.name if active is not None else None

    @property
    def character_pronouns(self) -> str | None:
        active = self.active_character
        return active.pronouns if active is not None else None

    @property
    def character_lore_entry_id(self) -> uuid.UUID | None:
        active = self.active_character
        return active.lore_entry_id if active is not None else None

    @property
    def character_sheet_url(self) -> str | None:
        active = self.active_character
        return active.sheet_url if active is not None else None

    @property
    def character_sheet_notes(self) -> str | None:
        active = self.active_character
        return active.sheet_notes if active is not None else None

    @property
    def character_names(self) -> list[str]:
        """Every character this member runs, active first.

        What the speaker legend lists and the beat validator accepts as a valid
        actor for this member's lines (#330). With one character this is the
        single name the pipeline always used.
        """
        active = self.active_character
        names = [c.name for c in self.characters if c.name]
        if active is not None and active.name in names:
            names.remove(active.name)
            names.insert(0, active.name)
        return names
