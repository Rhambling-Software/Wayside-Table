import re
import uuid
from datetime import date, datetime
from typing import Annotated, Literal

from pydantic import (
    AfterValidator,
    BaseModel,
    Field,
    field_validator,
    model_validator,
)

from app.models.campaign import (
    RECORDING_START_WINDOW_DEFAULT_MINUTES,
    RECORDING_START_WINDOW_MAX_MINUTES,
    AttendanceAutofillMode,
    MemberRole,
)
from app.schemas.checks import INT_MAX, never_null
from app.services.campaign_character_service import normalise_heard_as
from app.services.settings_service import (
    AUDIO_RETENTION_MODES,
    MAX_RETENTION_DAYS,
    MAX_RETENTION_MONTHS,
    TRANSCRIPT_RETENTION_MODES,
    normalise_audio_retention_mode,
)
from app.services.summary_style import MAX_INSTRUCTIONS_CHARS, clean_instructions
from app.services.url_policy_service import validate_discord_webhook_url
from app.time_zones import known_zone_or_none


def _validate_webhook(v: str | None) -> str | None:
    """Reject any webhook URL that is not a Discord webhook — prevents SSRF."""
    return validate_discord_webhook_url(v)


# ── Input schemas ─────────────────────────────────────────────────────────────

_VOTE_NOTIFICATION_MODES = {"each_vote", "all_voted"}
_MAX_REMINDER_OFFSETS = 4
# Thirty days, as far ahead as the RSVP nudge goes too.
_MAX_REMINDER_OFFSET_MINUTES = 43200


def _validate_vote_notification_mode(v: str | None) -> str | None:
    if v is not None and v not in _VOTE_NOTIFICATION_MODES:
        raise ValueError(
            "vote_notification_mode must be 'each_vote', 'all_voted', or null"
        )
    return v


def _validate_transcription_language(v: str | None) -> str | None:
    """Accept a language transcription can align, or null to detect it (#419).

    Refused at the boundary rather than at transcription time: an unalignable
    code is a hard 500 on every span of every future session, which is exactly
    the failure #347 fixed. Better a validation error while the GM is looking
    at the form than a lost recording three weeks later.
    """
    from app.services import language_service

    if v is None or not v.strip():
        return None
    code = language_service.normalise(v)
    if not language_service.is_supported(code):
        supported = ", ".join(sorted(language_service.ALIGNABLE_LANGUAGES))
        raise ValueError(
            f"'{v}' is not a language the transcription service can align. "
            f"Leave it empty to detect automatically, or choose one of: {supported}"
        )
    return code


def _validate_reminder_offsets(v: list[int] | None) -> list[int] | None:
    if v is None:
        return None
    if len(v) > _MAX_REMINDER_OFFSETS:
        raise ValueError(
            f"reminder_offsets_minutes can contain at most {_MAX_REMINDER_OFFSETS} values"
        )
    if any(offset <= 0 for offset in v):
        raise ValueError("reminder_offsets_minutes values must be positive")
    if any(offset > _MAX_REMINDER_OFFSET_MINUTES for offset in v):
        raise ValueError("A reminder can be at most 30 days before the session")
    return v


def _validate_audio_retention_mode(v: str | None) -> str | None:
    """Accept a legacy mode name, but store the canonical one (#427, #834).

    A GM's browser may still be holding a pre-rename Admin form, and existing
    campaign rows carry ``delete_after_processing`` or ``trash_after_processing``.
    All three are normalised here so an old spelling cannot be written back
    after a rename.
    """
    if v is None:
        return None
    canonical = normalise_audio_retention_mode(v)
    if canonical is None:
        raise ValueError(
            "audio_retention_mode must be one of "
            f"{sorted(AUDIO_RETENTION_MODES)} or null"
        )
    return canonical


def _validate_transcript_retention_mode(v: str | None) -> str | None:
    if v is not None and v not in TRANSCRIPT_RETENTION_MODES:
        raise ValueError(
            "transcript_retention_mode must be one of "
            f"{sorted(TRANSCRIPT_RETENTION_MODES)} or null"
        )
    return v


#: An optional sheet rule's key, as a definition declares it (#1513).
SHEET_OPTION_KEY = re.compile(r"[a-z][a-z0-9_]{0,40}")


class OneShotSpec(BaseModel):
    """``one_shot`` — the preset behind "A one-shot" on New campaign (IS-223).

    Every field is optional and all may be null: "a one-shot with no date yet"
    is a thing the form can produce, and it still creates the pencilled-in
    session.

    The form asks for a calendar day and an optional time (R1-7, D107), in
    place of the free text it used to take:

    * ``when`` — the day and the time, as an instant (the client converts the
      wall clock from the campaign's zone, as the session form does). The
      session is pencilled in at it.
    * ``day`` — the day alone, when no time has been chosen yet. A day is not
      an instant, so no slot is made for it; the day is kept on the session in
      words until the GM sets the time.
    * ``when_text`` — the free text the form used to send, still honoured for a
      client that sends it.
    """

    when: datetime | None = None
    day: date | None = None
    when_text: str | None = Field(default=None, max_length=200)


def _named(value: str) -> str:
    if not value.strip():
        raise ValueError("Give the campaign a name.")
    return value.strip()


CampaignName = Annotated[str, Field(max_length=200), AfterValidator(_named)]


class CampaignCreate(BaseModel):
    name: CampaignName
    game_system: str | None = Field(default=None, max_length=100)
    game_system_id: uuid.UUID | None = None
    description: str | None = Field(default=None, max_length=5000)
    discord_webhook_url: str | None = Field(default=None, max_length=500)
    guild_id: str | None = Field(default=None, max_length=30)
    notification_channel_id: str | None = Field(default=None, max_length=30)
    timezone: str | None = Field(default=None, max_length=100)
    reminder_offsets_minutes: list[int] | None = None
    vote_notification_mode: str | None = None
    vote_auto_close_hours: int | None = Field(default=None, ge=1, le=INT_MAX)
    recap_email_enabled: bool | None = None
    journal_entry_enabled: bool | None = None
    transcription_language: str | None = Field(default=None, max_length=20)
    # Whether it uses AI features (#1857). Off unless whoever makes it says so.
    ai_enabled: bool = False
    # ── How the campaign starts (#727, lane 1) ────────────────────────────────
    # Both absent is today's behaviour, exactly: a blank campaign with whatever
    # settings the body carried. Anything a template sets can still be
    # overridden by naming that field in the same request — the preset is a
    # starting point, not a lock.
    template: Literal["weekly", "biweekly_vote"] | None = None
    one_shot: OneShotSpec | None = None

    @field_validator("one_shot", mode="before")
    @classmethod
    def one_shot_may_be_a_flag(cls, v):
        """``one_shot: true`` is a one-shot with no date yet (Q191); ``false``
        is none. The object form carries the date the form picked."""
        if v is True:
            return {}
        if v is False:
            return None
        return v

    @field_validator("timezone")
    @classmethod
    def _known_zone(cls, v: str | None) -> str | None:
        return known_zone_or_none(v)

    @field_validator("discord_webhook_url")
    @classmethod
    def validate_webhook_url(cls, v: str | None) -> str | None:
        return _validate_webhook(v)

    @field_validator("vote_notification_mode")
    @classmethod
    def validate_vote_notification_mode(cls, v: str | None) -> str | None:
        return _validate_vote_notification_mode(v)

    @field_validator("transcription_language")
    @classmethod
    def validate_transcription_language(cls, v: str | None) -> str | None:
        return _validate_transcription_language(v)

    @field_validator("reminder_offsets_minutes")
    @classmethod
    def validate_reminder_offsets(cls, v: list[int] | None) -> list[int] | None:
        return _validate_reminder_offsets(v)

    @field_validator("guild_id", "notification_channel_id")
    @classmethod
    def validate_discord_snowflake(cls, v: str | None) -> str | None:
        if v is not None and not v.isdigit():
            raise ValueError("A Discord ID is numbers only.")
        return v

    @model_validator(mode="after")
    def validate_start_choice(self) -> "CampaignCreate":
        """One starting point, not two.

        "How do you want to start?" is a set of radio buttons — blank, from a
        template, a one-shot, import a file — so a body naming both a template
        and the one-shot preset did not come from the form, and there is no
        honest answer to "a one-shot from a weekly template". Refused here
        rather than silently resolved by ordering.
        """
        if self.template is not None and self.one_shot is not None:
            raise ValueError(
                "Choose one starting point: 'template' or 'one_shot', not both"
            )
        return self


class CampaignUpdate(BaseModel):
    name: CampaignName | None = None
    game_system: str | None = Field(default=None, max_length=100)
    game_system_id: uuid.UUID | None = None
    description: str | None = Field(default=None, max_length=5000)
    discord_webhook_url: str | None = Field(default=None, max_length=500)
    guild_id: str | None = Field(default=None, max_length=30)
    notification_channel_id: str | None = Field(default=None, max_length=30)
    # The campaign's Discord voice channel (D159). Null clears it.
    voice_channel_id: str | None = Field(default=None, max_length=30)
    timezone: str | None = Field(default=None, max_length=100)
    reminder_offsets_minutes: list[int] | None = None
    vote_notification_mode: str | None = None
    vote_auto_close_hours: int | None = Field(default=None, ge=1, le=INT_MAX)
    quorum_min_players: int | None = Field(default=None, ge=1, le=INT_MAX)
    # D303 (#1158): minutes before a confirmed session the automatic "who has
    # not answered" nudge goes. Null turns it off, so absent leaves it alone
    # (``exclude_unset``) and an explicit null is a choice.
    rsvp_nudge_minutes: int | None = Field(default=None, ge=1, le=43200)
    recap_email_enabled: bool | None = None
    journal_entry_enabled: bool | None = None
    players_can_add_loot: bool | None = None
    highlights_max_quotes: int | None = Field(default=None, ge=0, le=20)
    highlights_in_discord: bool | None = None
    # Who picks the line of the night (#1191); null is refused.
    line_of_the_night_mode: Literal["gm", "vote"] | None = None
    attendance_autofill: AttendanceAutofillMode | None = None
    # How its summaries are written (#1869). Absent leaves each alone; empty or
    # null instructions are none, and a null length is refused.
    summary_length: Literal["short", "standard", "long"] | None = None
    summary_instructions: str | None = Field(
        default=None, max_length=MAX_INSTRUCTIONS_CHARS
    )
    transcription_language: str | None = Field(default=None, max_length=20)
    # The bot's chimes in the voice channel (#1502). Absent leaves it alone.
    recording_chime: bool | None = None
    recap_in_reminder: bool | None = None
    # D204 (IS-461): levels by XP from the ledger, or by milestone. Absent
    # leaves it alone; null is refused (the column has no "unset").
    advancement: Literal["xp", "milestone"] | None = None
    # D371: which D&D 5e rules the game uses. Absent leaves it alone; null is
    # refused.
    dnd5e_rules: Literal["2024", "2014"] | None = None
    # #1513: the optional sheet rules the GM turned on, ``{key: bool}``.
    # Absent leaves them alone; null is refused.
    sheet_options: dict[str, bool] | None = None
    # #1376: the mix generated people's pronouns are rolled from. Null puts
    # the default back. GM only, as every field of this body is.
    pronoun_mix: dict | None = None
    audio_retention_mode: str | None = None
    audio_retention_days: int | None = Field(default=None, ge=1, le=MAX_RETENTION_DAYS)
    transcript_retention_mode: str | None = None
    transcript_retention_months: int | None = Field(
        default=None, ge=1, le=MAX_RETENTION_MONTHS
    )
    # D123: minutes before the confirmed start a recording may begin. Absent
    # leaves it alone; null is refused (the column has no "unset").
    recording_start_window_minutes: int | None = Field(
        default=None, ge=0, le=RECORDING_START_WINDOW_MAX_MINUTES
    )

    _given = never_null(
        "name",
        "recap_email_enabled",
        "journal_entry_enabled",
        "players_can_add_loot",
        "highlights_max_quotes",
        "highlights_in_discord",
        "attendance_autofill",
        "recording_chime",
        "recap_in_reminder",
        "summary_length",
    )

    @field_validator("summary_instructions")
    @classmethod
    def clean_summary_instructions(cls, v: str | None) -> str | None:
        return clean_instructions(v)

    @field_validator("recording_start_window_minutes")
    @classmethod
    def validate_recording_start_window(cls, v: int | None) -> int:
        # Runs only for a value the request sent, so None here is an explicit
        # null rather than "not given".
        if v is None:
            raise ValueError(
                "Say how many minutes before the start a recording may begin "
                f"(0 to {RECORDING_START_WINDOW_MAX_MINUTES})."
            )
        return v

    @field_validator("line_of_the_night_mode")
    @classmethod
    def validate_line_of_the_night_mode(cls, v: str | None) -> str:
        if v is None:
            raise ValueError("Say whether the GM or the table picks the line.")
        return v

    @field_validator("advancement")
    @classmethod
    def validate_advancement(cls, v: str | None) -> str:
        # Runs only for a value the request sent: None is an explicit null.
        if v is None:
            raise ValueError("Say whether characters level by XP or by milestone.")
        return v

    @field_validator("dnd5e_rules")
    @classmethod
    def validate_dnd5e_rules(cls, v: str | None) -> str:
        if v is None:
            raise ValueError("Say whether the game uses the 2024 or the 2014 rules.")
        return v

    @field_validator("sheet_options")
    @classmethod
    def validate_sheet_options(cls, v: dict[str, bool] | None) -> dict[str, bool]:
        if v is None:
            raise ValueError("Say which optional rules are on.")
        if len(v) > 32:
            raise ValueError("That's more optional rules than a sheet has.")
        for key in v:
            if not SHEET_OPTION_KEY.fullmatch(key):
                raise ValueError("That isn't an optional rule of this game.")
        return v

    @field_validator("pronoun_mix")
    @classmethod
    def validate_pronoun_mix(cls, v: dict | None) -> dict | None:
        # Stored as only what differs from the default: the default is NULL.
        from app.names.pronouns import MixError, parse_mix, stored_mix

        try:
            return stored_mix(parse_mix(v, strict=True))
        except MixError as exc:
            raise ValueError(str(exc)) from None

    @field_validator("timezone")
    @classmethod
    def _known_zone(cls, v: str | None) -> str | None:
        return known_zone_or_none(v)

    @field_validator("discord_webhook_url")
    @classmethod
    def validate_webhook_url(cls, v: str | None) -> str | None:
        return _validate_webhook(v)

    @field_validator("vote_notification_mode")
    @classmethod
    def validate_vote_notification_mode(cls, v: str | None) -> str | None:
        return _validate_vote_notification_mode(v)

    @field_validator("transcription_language")
    @classmethod
    def validate_transcription_language(cls, v: str | None) -> str | None:
        return _validate_transcription_language(v)

    @field_validator("reminder_offsets_minutes")
    @classmethod
    def validate_reminder_offsets(cls, v: list[int] | None) -> list[int] | None:
        return _validate_reminder_offsets(v)

    @field_validator("audio_retention_mode")
    @classmethod
    def validate_audio_retention_mode(cls, v: str | None) -> str | None:
        return _validate_audio_retention_mode(v)

    @field_validator("transcript_retention_mode")
    @classmethod
    def validate_transcript_retention_mode(cls, v: str | None) -> str | None:
        return _validate_transcript_retention_mode(v)

    @field_validator("guild_id", "notification_channel_id", "voice_channel_id")
    @classmethod
    def validate_discord_snowflake(cls, v: str | None) -> str | None:
        if v is not None and not v.isdigit():
            raise ValueError("A Discord ID is numbers only.")
        return v


class JoinRequest(BaseModel):
    # Bounded like the `/join/<code>` pattern the login flow accepts.
    invite_code: str = Field(min_length=1, max_length=64)


class JoinResponse(BaseModel):
    """What redeeming an invite did (#643).

    Not a `CampaignResponse`: a person whose request is waiting for approval is
    not a member, and must not be handed the campaign's webhook URL, share
    token or Discord IDs. The name is safe to return — the invite preview
    already shows it to anyone holding the code.
    """

    outcome: Literal["joined", "requested", "already_member"]
    campaign_id: uuid.UUID
    campaign_name: str


class InviteCreate(BaseModel):
    """A new invite link (#643). The UI offers 1/7/30/never days and 1/5/10/unlimited uses."""

    label: str | None = Field(default=None, max_length=100)
    # None = never expires (D92).
    expires_in_days: int | None = Field(default=7, ge=1, le=30)
    # None = unlimited.
    max_uses: int | None = Field(default=None, ge=1, le=100)


class InviteResponse(BaseModel):
    """One invite in a GM's list."""

    id: uuid.UUID
    code: str
    label: str | None
    created_at: datetime
    expires_at: datetime | None
    max_uses: int | None
    use_count: int
    # False once expired or used up. Revoked invites are not listed at all.
    is_live: bool
    # What the holder becomes: "player", or "gm" on the invitation a clone made
    # for one of the old campaign's GMs (#125).
    invited_role: str = "player"


class JoinApprovalUpdate(BaseModel):
    join_requires_approval: bool


class JoinRequestResponse(BaseModel):
    """A pending join request, for the member list's Approve / Decline row."""

    id: uuid.UUID
    user_id: uuid.UUID
    display_name: str
    avatar_url: str | None
    requested_at: datetime
    # The label of the invite they used, if it had one and still exists.
    invite_label: str | None


class AddMemberRequest(BaseModel):
    user_id: uuid.UUID


class CampaignOwnerRef(BaseModel):
    """A person named in an ownership context (#644): the owner, or either side
    of a transfer offer."""

    id: uuid.UUID
    display_name: str


class MemberRoleUpdate(BaseModel):
    """PUT /{campaign_id}/members/{user_id}/role — owner only (#644)."""

    role: MemberRole


class OwnershipOfferCreate(BaseModel):
    """POST /{campaign_id}/ownership/offer — the member to offer ownership to."""

    user_id: uuid.UUID


class OwnershipOfferResponse(BaseModel):
    """An open offer to transfer ownership (#644)."""

    id: uuid.UUID
    campaign_id: uuid.UUID
    from_user: CampaignOwnerRef
    to_user: CampaignOwnerRef
    created_at: datetime
    expires_at: datetime


class AdminOwnerUpdate(BaseModel):
    """PUT /api/admin/campaigns/{campaign_id}/owner — recovery (#644)."""

    user_id: uuid.UUID


class AssignUnlinkedMemberRequest(BaseModel):
    user_id: uuid.UUID


class MemberRecordingsCount(BaseModel):
    """What erasing a member's recordings would remove (#778, CA-203).

    Counted by the erase's own plan, so it is the erase's number rather than an
    estimate beside it. One session can be in both ``recordings`` and
    ``transcripts``; ``sessions`` counts it once.
    """

    sessions: int
    recordings: int
    # Room recordings they are in: one track of everybody, so all of it goes.
    room_recordings: int
    transcripts: int
    quotes: int
    foundry_chat: int
    # What it would leave for a person to look at (#1584).
    quotes_withheld: int
    sessions_to_review: int
    foundry_chat_withheld: int
    recordings_not_ready: int


class RetentionPreviewSession(BaseModel):
    """One session a proposed retention window would take something from."""

    id: uuid.UUID
    title: str | None
    # When it was played, or when it was made if it never had a time.
    date: datetime


class RetentionPreviewResponse(BaseModel):
    """What a proposed retention pair would take, per side (#778, IS-313).

    ``audio`` is the sessions whose recordings would go to the bin, and
    ``transcripts`` those whose transcripts would (#680), the next time the
    nightly sweep runs — decided by the sweep's own selection. Newest first.
    Neither list holds what is already in its bin: a window cannot take that
    twice.

    ``bin_days`` is how long either bin keeps what goes into it before the
    sweep deletes it for good — the instance's ``audio_trash_retention_days``,
    one grace for both — so the page can say when that would be.
    """

    audio: list[RetentionPreviewSession]
    transcripts: list[RetentionPreviewSession]
    bin_days: int


# ── Output schemas ────────────────────────────────────────────────────────────


class GameSystemRef(BaseModel):
    """Minimal reference to a campaign's linked registry GameSystem (#133)."""

    id: uuid.UUID
    key: str
    name: str
    short_name: str

    model_config = {"from_attributes": True}


class PrepSessionRef(BaseModel):
    """The session a GM would prep next: the Contents' "Prep · Session 14"."""

    id: uuid.UUID
    number: int | None = None
    title: str | None = None


class CampaignSummary(BaseModel):
    """Returned in list views; includes the calling user's role."""

    id: uuid.UUID
    name: str
    # Resolved effective display name — the linked system's short_name if
    # game_system_id is set, else the free-text game_system column.
    game_system: str | None
    game_system_ref: GameSystemRef | None = None
    description: str | None
    is_archived: bool = False
    archived_at: datetime | None = None
    # Why the campaign can only be read, or null (#1143).
    read_only_reason: str | None = None
    # In the summary as well as the detail response (#727): the dashboard's
    # campaign card wants to say what this is without a second request.
    is_one_shot: bool = False
    # Which D&D 5e rules the campaign plays (D371): a character sheet reads it
    # from this list to draw the 2014 or the 2024 paper sheet (#1513).
    dnd5e_rules: str = "2024"
    # Every page reads this one: with AI off, nothing that needs it is drawn (#1857).
    ai_enabled: bool = False
    created_at: datetime
    my_role: MemberRole
    # Relative to the caller, as on the detail response (#644, D93). The owner
    # may hold the Player role and Settings' Ownership and Archive sections are
    # still theirs; the shell's Contents reads this row rather than the detail,
    # so without it an owner who only plays had no door to either.
    is_owner: bool = False
    # "Prep · Session n" in the Contents (lane 6): the session a GM would prep
    # next, by the rule that orders Planning's Sessions ahead
    # (``planning_service.ahead_order``). Null for a player, for an archived
    # campaign (which has no this week either), and when nothing is ahead.
    prep_session: PrepSessionRef | None = None


class RetentionCaps(BaseModel):
    """The instance's absolute retention cap, as a campaign reads it (D24).

    Read-only, and on the campaign rather than behind an admin route because
    CAMP-13 draws the retention form "naming both, so a GM can see the room
    they have before they use it" (`IS-312`) — and the campaign's own settings
    payload is where a settings form already looks.

    Not redacted for players. It is not a secret: it is the rule the GM is
    being held to, and the privacy page already prints this server's retention
    posture to anyone who asks, signed in or not.

    A cap whose mode carries no number leaves that number ``None``, and
    ``retain_indefinitely`` on both sides is what an instance that has never
    set a cap reads as — no cap.
    """

    audio_mode: str
    audio_days: int | None = None
    transcript_mode: str
    transcript_months: int | None = None


class CampaignResponse(BaseModel):
    """Returned for detail views; includes all fields."""

    id: uuid.UUID
    name: str
    # Ownership (#644). Visible to every member: who is accountable for the
    # campaign is not a secret, and the member list badges them anyway.
    owner: CampaignOwnerRef
    # Relative to the caller. The page uses it to show the owner-only controls;
    # the routes enforce them regardless.
    is_owner: bool = False
    # False when nobody holds the GM role, which #644 allows. The owner's page
    # turns it into "This campaign has no GM. Assign one."
    has_gm: bool = True
    # Resolved effective display name — see CampaignSummary.game_system.
    game_system: str | None
    game_system_ref: GameSystemRef | None = None
    description: str | None
    # GM-only, and None for every other member (#671). A webhook URL is a
    # credential, not a setting: anyone holding it can post to the group's
    # channel as Wayside Table with no authentication and no audit trail. The two
    # Discord ids go with it because nothing member-facing reads them. The
    # redaction lives in `campaign_service.to_campaign_response`, the only
    # place this model is built.
    discord_webhook_url: str | None
    guild_id: str | None
    notification_channel_id: str | None
    # The campaign's Discord voice channel (D159), GM-only like the two ids
    # above. Nothing member-facing reads the id: the "Where" that uses it is
    # built by the lanes that draw posts, DMs and calendar events.
    voice_channel_id: str | None = None
    # Whether the bot can actually reach notification_channel_id (#369).
    # Written by the bot, read by the campaign page's warning banner. Contains
    # no secrets — a channel ID, a reason code and a sentence — so it is
    # visible to every member, not just the GM: a player wondering why the
    # reminders stopped deserves the same answer.
    discord_delivery_status: dict | None = None
    # Invites themselves are listed by `GET /campaigns/{id}/invites` (#643).
    join_requires_approval: bool = False
    timezone: str | None
    reminder_offsets_minutes: list[int] | None
    # The automatic nudge to people who have not answered (D303); null is off.
    rsvp_nudge_minutes: int | None = 2880
    # What a new session in this campaign should default to — "vote",
    # "direct", "tentative", or null for no preference (#727). Set by the
    # campaign templates and **read by nothing in the backend yet**: it is
    # returned so the New session form can offer the right default, and there
    # is no way to change it on its own until that form exists.
    default_scheduling_mode: str | None = None
    vote_notification_mode: str | None
    vote_auto_close_hours: int | None
    quorum_min_players: int | None = None
    # True for a campaign created from the one-shot preset (IS-223).
    is_one_shot: bool = False
    recap_email_enabled: bool
    journal_entry_enabled: bool
    players_can_add_loot: bool = False
    highlights_max_quotes: int = 5
    transcription_language: str | None = None
    recording_chime: bool = True
    # Changed with ``PUT /campaigns/{id}/ai-features``, never by PATCH (#1857).
    ai_enabled: bool = False
    highlights_in_discord: bool = True
    line_of_the_night_mode: str = "gm"
    attendance_autofill: AttendanceAutofillMode = AttendanceAutofillMode.propose
    summary_length: str = "standard"
    # GM-only: null for everyone else (#1869).
    summary_instructions: str | None = None
    # D204: "xp" (from the campaign's XP ledger) or "milestone" (IS-461).
    advancement: str = "xp"
    # D371: "2024" (SRD 5.2.1) or "2014" (SRD 5.1); read for a 5e campaign.
    dnd5e_rules: str = "2024"
    # #1513: the optional sheet rules the GM turned on.
    sheet_options: dict[str, bool] = Field(default_factory=dict)
    # #1376: the pronoun mix, always in full (the default when the column is
    # NULL), so the settings form shows what a roll uses.
    pronoun_mix: dict | None = None
    recap_in_reminder: bool = True
    # D123: how many minutes before a session's confirmed start a recording
    # may begin (Settings → Recording, retention & AI).
    recording_start_window_minutes: int = RECORDING_START_WINDOW_DEFAULT_MINUTES
    audio_retention_mode: str | None = None
    audio_retention_days: int | None = None
    transcript_retention_mode: str | None = None
    transcript_retention_months: int | None = None
    # What the four above may not exceed (D24, `IS-312`). The instance's, not
    # the campaign's, and read-only here — it is set in Admin -> Recording &
    # retention. Required rather than defaulted so it cannot quietly go
    # missing: `to_campaign_response` is the one place this is built.
    retention_caps: RetentionCaps
    # Who "Add someone" / "Attach to an account" can find (D56, `IS-382`,
    # #729): "anyone" on the server, or only "played_with" — people the GM has
    # played with. The instance's setting, not the campaign's, and read-only
    # here — Admin writes it (lane 9). Carried on the campaign payload rather
    # than the search response because the line explaining it sits under an
    # *empty* box, before anything is typed.
    member_search_scope: str = "anyone"
    # GM-only too (#671): the link it builds is public and carries every
    # member's name and attendance rate, so handing the token to the people
    # named in it lets any of them republish the rest.
    analytics_share_token: str | None
    # The one part of that a player is owed. Whether a public link to their own
    # attendance exists is their business; being able to hand it out is not, so
    # this is a boolean and not the token.
    analytics_share_link_exists: bool = False
    is_archived: bool = False
    archived_at: datetime | None = None
    # Why the campaign can only be read, or null (#1143).
    read_only_reason: str | None = None
    created_at: datetime
    # How long a deleted campaign waits in the bin before it is purged for
    # good (#408). The instance's setting, read-only here — the same value
    # `settings_service.get_trash_retention_days` returns, floored at 7 days.
    # Carried on the campaign payload the Archive & delete page already reads,
    # rather than left as a page-local constant nothing kept in sync with it.
    trash_retention_days: int = 30
    # How long audio that goes stays in the trash first (#1591).
    audio_bin_days: int = 7
    # The campaign's "today" in the story (#126, C9): the end of its latest
    # dated played session, as ``{label, date, moons, session_number}``. Filled
    # only by ``GET /campaigns/{id}`` (the campaign home's read); null with no
    # calendar or no dated session.
    world_today: dict | None = None

    model_config = {"from_attributes": True}


class CampaignArchiveResponse(CampaignResponse):
    """The archived campaign, plus what archiving just silenced (#479).

    Archiving keeps already-materialised future sessions rather than deleting
    them or refusing to archive — see `campaign_service.archive_campaign` for
    why — so the one thing the GM is owed is the number that just went quiet.
    Returned as a superset of `CampaignResponse`, so a client that only knows
    about the campaign fields is unaffected.
    """

    silenced_future_sessions: int = 0


def _validate_heard_as(v):
    """Shape rules for a character's "heard as" list (#579).

    Delegated to ``campaign_character_service`` so the request boundary, the
    write path and the alias map the transcription pipeline builds all apply the
    same rules to the same strings — the point being that a stored alias
    normalised differently from the one that is matched would silently correct
    nothing, and look like a feature that does not work.

    Only what can be judged from the request body lives here. Whether an alias
    collides with a real character's name needs the campaign, so it is enforced
    where the row is written and comes back as a 400.

    ``None`` passes straight through: on a PATCH it means "not changing this",
    and turning it into an empty list would let a client that sends null for
    every untouched field wipe the GM's list.
    """
    if v is None:
        return None
    return normalise_heard_as(v)


class FoundryCharacterLink(BaseModel):
    """The Foundry actor a character is linked to (#8). ``summary`` is None when
    the actor is not in the latest snapshot (``in_world`` false)."""

    document_id: str
    summary: dict | None = None
    synced_at: datetime | None = None
    in_world: bool


class CharacterResponse(BaseModel):
    """One character a member runs in a campaign (#330)."""

    id: uuid.UUID
    name: str
    pronouns: str | None
    lore_entry_id: uuid.UUID | None = None
    sheet_url: str | None
    sheet_notes: str | None
    heard_as: list[str] = []
    """What the transcriber writes instead of this character's name (#579).

    Always a list: a character with nothing listed reads as ``[]`` rather than
    null, because "no known misspellings" is a fact about the character and not
    a missing value.
    """

    is_active: bool
    position: int
    sheet_id: uuid.UUID | None = None
    """The character's sheet, when its page has a finished one (lane 11
    PR 14, CAMP-8's "Open the sheet"). Filled by the members list only."""
    foundry: FoundryCharacterLink | None = None
    """The linked Foundry actor (#8, [FM1]): filled by the members list only, and
    only for the campaign's GMs and the character's own player."""

    model_config = {"from_attributes": True}


class MemberResponse(BaseModel):
    user_id: uuid.UUID
    display_name: str
    # The *person's* pronouns, which are not their character's (`IS-230`,
    # #653). Members & characters (CAMP-8) prints both, on separate lines, and
    # the whole point of that page is that the two can never be mistaken for
    # each other — so the person's have to come from the person's account and
    # never be inferred from a name or borrowed from the character below.
    # Null for somebody who has not said; nothing is guessed in its place.
    # `ThisWeekRsvp` carries the same field for the same reason.
    pronouns: str | None = None
    email: str | None
    avatar_url: str | None
    role: MemberRole
    character_name: str | None
    character_pronouns: str | None
    character_lore_entry_id: uuid.UUID | None = None
    character_sheet_url: str | None
    character_sheet_notes: str | None
    characters: list[CharacterResponse] = []
    joined_at: datetime

    model_config = {"from_attributes": True}


class MemberUpdate(BaseModel):
    """PATCH /{campaign_id}/members/{user_id} — members can update their character info."""

    character_name: str | None = Field(default=None, max_length=100)
    character_pronouns: str | None = Field(default=None, max_length=50)
    character_lore_entry_id: uuid.UUID | None = None
    character_sheet_url: str | None = Field(default=None, max_length=2048)
    character_sheet_notes: str | None = Field(default=None, max_length=5000)


# ── Characters (#330) ──────────────────────────────────────────────────────────


class CharacterCreate(BaseModel):
    """POST /{campaign_id}/members/{user_id}/characters."""

    name: str = Field(max_length=100)
    pronouns: str | None = Field(default=None, max_length=50)
    sheet_url: str | None = Field(default=None, max_length=2048)
    sheet_notes: str | None = Field(default=None, max_length=5000)
    heard_as: list[str] = []
    make_active: bool | None = None

    _check_heard_as = field_validator("heard_as")(_validate_heard_as)


class CharacterUpdate(BaseModel):
    """PATCH /{campaign_id}/members/{user_id}/characters/{character_id}."""

    name: str | None = Field(default=None, max_length=100)
    pronouns: str | None = Field(default=None, max_length=50)
    sheet_url: str | None = Field(default=None, max_length=2048)
    sheet_notes: str | None = Field(default=None, max_length=5000)
    heard_as: list[str] | None = None
    """Absent or null leaves the list alone; ``[]`` clears it (#579).

    Deliberately not the null-means-clear of the nullable text fields either
    side of it. The column is NOT NULL, so there is no state a null could store,
    and the empty list already says "nothing is misheard" unambiguously.
    """

    lore_entry_id: uuid.UUID | None = None

    _check_heard_as = field_validator("heard_as")(_validate_heard_as)


class SessionCharacterOverrideUpdate(BaseModel):
    """PUT /sessions/{session_id}/character-overrides/{user_id}.

    A null ``character_id`` clears the override, returning the session to
    whichever character is the member's active one.
    """

    character_id: uuid.UUID | None = None


class SessionCharacterChoice(BaseModel):
    """One character a member could have been playing (#730, IS-236)."""

    id: uuid.UUID
    name: str
    pronouns: str | None = None
    is_active: bool


class SessionCharacterPin(BaseModel):
    """GET /sessions/{session_id}/character-overrides — one member (#730, lane 4).

    Who played whom at this session, for the GM's Review (IS-236 to IS-238):
    the character the session attributes to this member, whether that is a pin
    made for this session or only their active character now, and every
    character they could be pinned to. The write is the ``PUT`` beside it.
    """

    user_id: uuid.UUID
    character_id: uuid.UUID | None
    """The character this session attributes to them: the pin when there is
    one, otherwise their active character. Null only for a member whose
    characters have no active one."""

    pinned: bool
    """True when ``character_id`` is a pin made for this session, which a
    later change of active character does not move."""

    characters: list[SessionCharacterChoice]
    """Every character they run in this campaign, active first."""


# ── What is live in a campaign (SH-6) ──────────────────────────────────────────


class CampaignLiveSession(BaseModel):
    """The session being played right now, if one is."""

    id: uuid.UUID
    # "Session 14" — the session's own number (#760, D86), which the live bar
    # leads with. Given at creation and never changed, so it is not an ordinal
    # computed here: the nth by date would shift whenever one was cancelled.
    number: int | None = None
    title: str | None = None
    status: str
    started_at: datetime | None = None


class CampaignLiveRecording(BaseModel):
    """Whether the live session is being recorded, as far as the backend has heard."""

    # `mic` is a microphone in the room (#1757); the others are about the bot.
    state: Literal["recording", "stale", "mic", "none"] = "none"
    # When the recording started, and when the bot (or the microphone) was last
    # heard from.
    since: datetime | None = None
    last_heard_at: datetime | None = None


class CampaignLiveResponse(BaseModel):
    """``GET /api/campaigns/{id}/live``. Always both keys; both may be empty."""

    session: CampaignLiveSession | None = None
    recording: CampaignLiveRecording = Field(default_factory=CampaignLiveRecording)
