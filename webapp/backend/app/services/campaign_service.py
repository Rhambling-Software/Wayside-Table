"""Campaign business logic.

All functions take an AsyncSession and return plain Python / SQLAlchemy objects.
HTTP concerns (status codes, HTTPException) are handled in the router layer.
"""

import uuid
from copy import deepcopy
from dataclasses import dataclass
from dataclasses import field as dc_field
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import func, null, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.addons import policy
from app.models.campaign import Campaign, CampaignMember, MemberRole
from app.models.user import User
from app.schemas.campaign import (
    CampaignCreate,
    CampaignOwnerRef,
    CampaignResponse,
    CampaignSummary,
    CampaignUpdate,
    CharacterResponse,
    FoundryCharacterLink,
    MemberResponse,
    MemberUpdate,
    OneShotSpec,
    PrepSessionRef,
    RetentionCaps,
)
from app.names.pronouns import PronounMix, parse_mix
from app.services import (
    audit_service,
    member_lock,
    campaign_character_service,
    game_system_service,
    settings_service,
)


def pronoun_mix_of(campaign: Campaign) -> PronounMix:
    """The mix a campaign's generated people's pronouns are rolled from
    (#1376): the default when the column is NULL or unreadable."""
    return parse_mix(campaign.pronoun_mix)


# ── Starting a campaign from something (#727, lane 1) ─────────────────────────
#
# "How do you want to start?" on New campaign (IS-356) offers four answers, and
# three of them land here: blank, from a template (IS-222), or the one-shot
# preset (IS-223). Import is its own endpoint and always was.
#
# A template sets **settings only**. It never creates content, and — this is
# the part worth being strict about — it never creates the *series* either. A
# weekly campaign needs a day and a time to recur on, the New campaign form
# asks for neither, and inventing "Thursdays at 8" would be a guess a GM then
# has to find and undo. The template says how reminders and scheduling should
# work; turning that into an actual recurrence is a step in Settings, against
# the series form that already exists (#98).


#: "A couple of days" for a vote to sit open before it closes itself. The
#: column's own default is NULL (never auto-close), which is right for a
#: campaign nobody configured and wrong for a template whose whole pitch is
#: "each session starts as a vote" — a vote that never closes is a vote that
#: never becomes a session.
VOTE_AUTO_CLOSE_DEFAULT_HOURS = 48

#: The two named templates, and exactly what each one sets. Nothing else on the
#: campaign is touched, so a field absent from a preset keeps its column
#: default — which is what makes "no template" and "a template that does not
#: mention this" the same thing.
TEMPLATE_PRESETS: dict[str, dict[str, Any]] = {
    # "The same night every week as a series; a reminder the day before and
    # two hours before." The series is not created — see the note above.
    "weekly": {
        "reminder_offsets_minutes": [1440, 120],
        "default_scheduling_mode": "direct",
    },
    # "Each session starts as a vote on two to five times; reminders the day
    # before."
    "biweekly_vote": {
        "reminder_offsets_minutes": [1440],
        "default_scheduling_mode": "vote",
        "vote_auto_close_hours": VOTE_AUTO_CLOSE_DEFAULT_HOURS,
    },
}

#: What ``one_shot`` sets on the campaign itself. The session it also creates
#: is :func:`_create_one_shot_session`'s job.
#:
#: ``journal_entry_enabled`` is the "no arcs" of the drawing's copy: the
#: journal is the running story a campaign accumulates between sessions, and a
#: campaign with one session has no between. ``default_scheduling_mode`` is
#: ``tentative`` to match the session the preset pencils in, so a second
#: session — if the one-shot turns out not to be one — starts the same way.
ONE_SHOT_PRESET: dict[str, Any] = {
    "is_one_shot": True,
    # One reminder, the day before (Q191 a, #125). It was two hours.
    "reminder_offsets_minutes": [1440],
    # No "who hasn't answered" nudge (NULL is off): one evening, and the GM
    # has pencilled it in with the table already.
    "rsvp_nudge_minutes": None,
    "journal_entry_enabled": False,
    "default_scheduling_mode": "tentative",
}

#: Every column copied by ``template: {"from_campaign_id": ...}`` — "Settings
#: only, from one of yours. Nothing from its story comes with it."
#:
#: The list is exhaustive and is the specification, not a summary of one. What
#: is **not** here matters as much as what is, so the categories are worth
#: naming:
#:
#: * *Identity* — ``name``, ``description``, ``game_system``,
#:   ``game_system_id``. The form asks for the name, and ``CampaignCreate``
#:   already carries the game; copying either would overwrite what the person
#:   just typed with what some other campaign is called.
#: * *Story* — every child table (sessions, wiki, arcs, threads, NPCs, loot,
#:   notes), plus ``next_session_title_suggestions``, which is generated from
#:   one campaign's transcripts and means nothing in another.
#: * *People* — members, invites, join requests, ``owner_id``,
#:   ``join_requires_approval`` (an invite-flow setting, and invites do not
#:   come along).
#: * *Credentials and wiring* — ``discord_webhook_url``, ``guild_id``,
#:   ``notification_channel_id``, ``voice_channel_id``, ``discord_delivery_status``,
#:   ``analytics_share_token``, and the campaign's ``CampaignAiSettings`` row.
#:   The webhook and the share token are credentials (#671) and the AI row
#:   holds encrypted third-party API keys; a "template" that silently pointed a
#:   new campaign at another group's Discord channel, or spent their OpenAI
#:   budget, would be a security bug wearing a convenience feature's clothes.
#: * *Lifecycle* — ``is_archived``, ``archived_at``, ``deleted_at``,
#:   ``read_only_since``, ``read_only_reason``,
#:   ``created_at``, and ``is_one_shot``: a new campaign is new, and whether
#:   the source was a one-shot is a fact about the source.
#:
#: The wiki's one column, ``wiki_edit_mode`` (Who may edit, lane 8), is copied;
#: its templates and reputation levels are rows of their own and are not.
SETTINGS_COPIED_FROM_TEMPLATE: tuple[str, ...] = (
    "timezone",
    "reminder_offsets_minutes",
    "rsvp_nudge_minutes",
    "recap_in_reminder",
    "default_scheduling_mode",
    "vote_notification_mode",
    "vote_auto_close_hours",
    "quorum_min_players",
    "recap_email_enabled",
    "journal_entry_enabled",
    "summary_length",
    "summary_instructions",
    "transcription_language",
    "recording_chime",
    "players_can_add_loot",
    "highlights_max_quotes",
    "highlights_in_discord",
    "line_of_the_night_mode",
    "attendance_autofill",
    "audio_retention_mode",
    "audio_retention_days",
    "transcript_retention_mode",
    "transcript_retention_months",
    "recording_start_window_minutes",
    "wiki_edit_mode",
    # Levels by XP or by milestone (D204, lane 11 PR 16).
    "advancement",
    # Which D&D 5e rules the game uses (D371).
    "dnd5e_rules",
    # The optional sheet rules the GM turned on (#1513).
    "sheet_options",
    # The pronoun mix for generated people (#1376).
    "pronoun_mix",
)

#: The settings ``CampaignCreate`` declares. All nine are applied when the
#: request names them; seven of them were declared, validated and then silently
#: dropped on the floor until #743 — see :func:`create_campaign`.
CREATE_SETTING_FIELDS: tuple[str, ...] = (
    "timezone",
    "reminder_offsets_minutes",
    "guild_id",
    "notification_channel_id",
    "vote_notification_mode",
    "vote_auto_close_hours",
    "recap_email_enabled",
    "journal_entry_enabled",
    "transcription_language",
)

#: Of those, the ones whose columns are NOT NULL. An explicit ``null`` for one
#: of these cannot mean "store null" — there is no such value — so it is read
#: as "I did not choose" and falls through to the preset or the column default.
_NOT_NULL_CREATE_SETTINGS = frozenset({"recap_email_enabled", "journal_entry_enabled"})


async def viewer_holds_gm_role(
    db: AsyncSession, campaign_id: uuid.UUID, viewer: User | None
) -> bool:
    """Whether *viewer* holds the GM role in this campaign (#671).

    Deliberately GM, and deliberately **not** "GM or owner". An owner who is
    only a player reads nothing GM-only — `invite_service.can_manage_membership`
    says so in as many words, and grants them membership management and nothing
    that reads campaign content — and an owner who wants the webhook back can
    simply give themselves the role. A viewer of None reads as *not* a GM,
    which is the safe direction for the callers that pass none.
    """
    if viewer is None:
        return False
    return (
        await db.scalar(
            select(CampaignMember.user_id)
            .where(
                CampaignMember.campaign_id == campaign_id,
                CampaignMember.user_id == viewer.id,
                CampaignMember.role == MemberRole.gm,
            )
            .limit(1)
        )
    ) is not None


async def to_campaign_response(
    db: AsyncSession, campaign: Campaign, viewer: User | None = None
) -> CampaignResponse:
    """Build a CampaignResponse, resolving the effective game-system display name.

    Requires `campaign.game_system_ref` to already be loaded (see
    `get_campaign` / `_reload_with_game_system`) — a lazy load here would
    fail in async context.

    Async because of ownership (#644): the owner's display name and whether the
    campaign has any GM are each a query, and `has_gm` is what lets the owner's
    page say "This campaign has no GM" instead of every GM control silently
    failing. `is_owner` is relative to *viewer*, and False without one.

    **These fields are GM-only and come back None for everyone else (#671):**
    `discord_webhook_url`, `analytics_share_token`, `guild_id` and
    `notification_channel_id`. A Discord webhook URL is a credential rather
    than a setting — anyone holding it can post to the group's channel as Wayside
    Table, unauthenticated and with nothing tying the message back to them —
    and the share token hands out a link carrying every member's name and
    attendance rate. Both are *written* behind `require_gm`, but until #671
    both were *readable* by every member, because `GET /campaigns/{id}` is
    gated on membership and one response model serves both "show me the
    campaign" and "fill in the settings form". The two Discord ids go with
    them on the plain principle that nothing member-facing reads them.

    Redacting here rather than at the route is the whole point: this is the
    only place a `CampaignResponse` is constructed, so every existing route and
    every route added tomorrow is covered by construction rather than by
    someone remembering.

    `discord_delivery_status` is **not** redacted and must stay that way — it
    carries no secret and a player wondering why the reminders stopped deserves
    the same answer their GM gets; the schema field carries the reasoning.
    `analytics_share_link_exists` keeps the one thing the token honestly told a
    player: that a public link to their own attendance exists at all.
    """
    from app.services import ownership_service

    owner = await db.get(User, campaign.owner_id)
    viewer_is_gm = await viewer_holds_gm_role(db, campaign.id, viewer)
    # The instance's absolute retention cap (D24), so the settings form can
    # name the room a GM has before they use it. One extra settings read per
    # response, alongside the owner and has_gm queries already here.
    retention = await settings_service.get_retention_defaults(db)
    # D56 (#729): the add-member box's "line under the box" has to be
    # readable before a search happens, so it rides on the campaign payload
    # the page already has rather than the (empty, until typed into) search
    # response.
    member_search_scope = await settings_service.get_member_search_scope(db)
    # The bin's grace period: Archive & delete said "30 days" as a page-local
    # constant nothing kept in sync with the server's actual setting. One
    # more settings read alongside the two above.
    trash_retention_days = await settings_service.get_trash_retention_days(db)
    return CampaignResponse(
        id=campaign.id,
        name=campaign.name,
        owner=CampaignOwnerRef(
            id=campaign.owner_id,
            display_name=owner.effective_display_name if owner else "Unknown",
        ),
        is_owner=viewer is not None and viewer.id == campaign.owner_id,
        has_gm=await ownership_service.campaign_has_gm(db, campaign.id),
        game_system=game_system_service.resolve_effective_system_name(campaign),
        game_system_ref=game_system_service.build_game_system_ref(campaign),
        description=campaign.description,
        # GM-only — see the note above on what each of these is and why.
        discord_webhook_url=campaign.discord_webhook_url if viewer_is_gm else None,
        guild_id=campaign.guild_id if viewer_is_gm else None,
        notification_channel_id=(
            campaign.notification_channel_id if viewer_is_gm else None
        ),
        voice_channel_id=campaign.voice_channel_id if viewer_is_gm else None,
        # Deliberately not redacted. Do not "tidy" this into the block above.
        discord_delivery_status=campaign.discord_delivery_status,
        join_requires_approval=campaign.join_requires_approval,
        timezone=campaign.timezone,
        reminder_offsets_minutes=campaign.reminder_offsets_minutes,
        rsvp_nudge_minutes=campaign.rsvp_nudge_minutes,
        # Set by the campaign templates (#727) and read by nothing in the
        # backend; here so the New session form can offer the right default.
        default_scheduling_mode=campaign.default_scheduling_mode,
        is_one_shot=campaign.is_one_shot,
        vote_notification_mode=campaign.vote_notification_mode,
        vote_auto_close_hours=campaign.vote_auto_close_hours,
        quorum_min_players=campaign.quorum_min_players,
        recap_email_enabled=campaign.recap_email_enabled,
        journal_entry_enabled=campaign.journal_entry_enabled,
        players_can_add_loot=campaign.players_can_add_loot,
        highlights_max_quotes=campaign.highlights_max_quotes,
        highlights_in_discord=campaign.highlights_in_discord,
        line_of_the_night_mode=campaign.line_of_the_night_mode,
        attendance_autofill=campaign.attendance_autofill,
        summary_length=campaign.summary_length,
        # GM-only: it can name what the players don't know (#1869).
        summary_instructions=campaign.summary_instructions if viewer_is_gm else None,
        advancement=campaign.advancement,
        dnd5e_rules=campaign.dnd5e_rules,
        sheet_options=dict(campaign.sheet_options or {}),
        pronoun_mix=pronoun_mix_of(campaign).to_json(),
        # Was never copied, so every response said "detect automatically" and
        # the edit form lost a GM's choice on the next save (#419; caught while
        # moving the test of it onto this builder for #644).
        transcription_language=campaign.transcription_language,
        recording_chime=campaign.recording_chime,
        ai_enabled=campaign.ai_enabled,
        recap_in_reminder=campaign.recap_in_reminder,
        recording_start_window_minutes=campaign.recording_start_window_minutes,
        audio_retention_mode=campaign.audio_retention_mode,
        audio_retention_days=campaign.audio_retention_days,
        transcript_retention_mode=campaign.transcript_retention_mode,
        transcript_retention_months=campaign.transcript_retention_months,
        retention_caps=RetentionCaps(
            audio_mode=retention.max_audio_mode,
            audio_days=retention.max_audio_days,
            transcript_mode=retention.max_transcript_mode,
            transcript_months=retention.max_transcript_months,
        ),
        member_search_scope=member_search_scope,
        # GM-only, with the bare fact of a link kept for everyone (#671).
        analytics_share_token=campaign.analytics_share_token if viewer_is_gm else None,
        analytics_share_link_exists=campaign.analytics_share_token is not None,
        is_archived=campaign.is_archived,
        archived_at=campaign.archived_at,
        read_only_reason=campaign.read_only_reason,
        created_at=campaign.created_at,
        trash_retention_days=trash_retention_days,
        audio_bin_days=await settings_service.get_audio_trash_retention_days(db),
    )


async def _reload_with_game_system(db: AsyncSession, campaign: Campaign) -> Campaign:
    """Re-fetch *campaign* with `game_system_ref` eagerly loaded.

    `db.commit()` + `db.refresh()` expires relationship attributes, and a
    subsequent lazy load would fail in async context — call this at the end
    of any mutating service function right before returning.
    """
    result = await db.execute(
        select(Campaign)
        .options(selectinload(Campaign.game_system_ref))
        .where(Campaign.id == campaign.id)
    )
    return result.scalar_one()


async def _clamp_copied_retention(db: AsyncSession, copied: dict) -> None:
    """Narrow a template's retention fields to the instance's cap, in place."""
    policy = await settings_service.get_retention_defaults(db)
    audio_mode, audio_days = settings_service.clamp_audio_retention(
        copied.get("audio_retention_mode") or policy.audio_mode,
        copied.get("audio_retention_days") or policy.audio_days,
        policy.max_audio_mode,
        policy.max_audio_days,
    )
    transcript_mode, transcript_months = settings_service.clamp_transcript_retention(
        copied.get("transcript_retention_mode") or policy.transcript_mode,
        copied.get("transcript_retention_months") or policy.transcript_months,
        policy.max_transcript_mode,
        policy.max_transcript_months,
    )
    # Only where the source actually set one: a null still means "inherit", and
    # writing the cap into a field that was inheriting would turn an inheriting
    # campaign into an overriding one the day the cap moves.
    # A mode the cap narrowed brings the cap's number with it: "keep forever"
    # has none of its own, and without one the campaign would keep things only
    # as long as the default (#1591).
    if copied.get("audio_retention_mode") is not None:
        if copied["audio_retention_mode"] != audio_mode:
            copied["audio_retention_days"] = audio_days
        copied["audio_retention_mode"] = audio_mode
    if copied.get("audio_retention_days") is not None:
        copied["audio_retention_days"] = audio_days
    if copied.get("transcript_retention_mode") is not None:
        if copied["transcript_retention_mode"] != transcript_mode:
            copied["transcript_retention_months"] = transcript_months
        copied["transcript_retention_mode"] = transcript_mode
    if copied.get("transcript_retention_months") is not None:
        copied["transcript_retention_months"] = transcript_months


async def _create_one_shot_session(
    db: AsyncSession, campaign: Campaign, creator: User, spec: OneShotSpec
) -> None:
    """Pencil in the one-shot's single session, there and then.

    A one-shot with no session is a campaign, not a one-shot — the point of the
    preset is that the person leaves New campaign with the evening already on
    the board. ``tentative`` in both branches, because "pencilled in, not
    fixed: the table can still move it" is what the form promises: the session
    is ``proposed`` and stays that way until a GM confirms it.

    The branches differ only in whether there is a time to hold:

    * ``when`` — one time slot at that moment, and nothing else said.
    * only ``day`` (R1-7, D107) — a calendar day with no time chosen yet. No
      slot, for the reason below, and the day kept on the description
      ("Pencilled in for Saturday 3 October 2026. The time is still to be
      set.").
    * only ``when_text`` — no slot at all, and what the person typed is kept
      verbatim on the description ("When, roughly: Sat 4 Oct, afternoon"). A
      free-text date is not a date, and storing a guessed timestamp would put a
      reminder on the calendar for a moment nobody chose. The GM fills the real
      time in later with the ordinary ``proposed_times`` PATCH.

    Routed through ``session_service.create_session`` rather than adding a
    ``Session`` here, so this session is a session like any other: it notifies
    the campaign, it is subject to the same reminder polling, and a future
    change to what creating a session does applies to it for free.
    """
    from app.schemas.session import SessionCreate
    from app.models.session import SchedulingMode
    from app.services import session_service

    if spec.when is not None:
        description = None
    elif spec.day is not None:
        # A day with no time yet (R1-7, D107). "%d" would say "03", and "%-d"
        # is not portable, so the day of the month is put in by hand.
        description = (
            f"Pencilled in for {spec.day:%A} {spec.day.day} {spec.day:%B %Y}. "
            "The time is still to be set."
        )
    elif (spec.when_text or "").strip():
        description = f"When, roughly: {spec.when_text.strip()}"
    else:
        description = None
    await session_service.create_session(
        db,
        campaign.id,
        creator,
        SessionCreate(
            title=campaign.name,
            description=description,
            scheduling_mode=SchedulingMode.tentative,
            proposed_times=[spec.when] if spec.when is not None else [],
        ),
    )


async def create_campaign(
    db: AsyncSession,
    creator: User,
    data: CampaignCreate,
) -> Campaign:
    """Create a campaign with the creator as its owner and first GM (#644).

    With neither ``template`` nor ``one_shot`` in the body this is exactly what
    it always was, with one fix: **every setting the request names is now
    applied** (#743). ``CampaignCreate`` has declared ``guild_id``,
    ``notification_channel_id``, ``vote_notification_mode``,
    ``vote_auto_close_hours``, ``recap_email_enabled``,
    ``journal_entry_enabled`` and
    ``transcription_language`` for a long time, and ran each one's validator on
    the way in — and then built the ``Campaign`` from six fields and dropped the
    other eight without a word. A GM who set the notification channel on the
    create form watched it vanish and had to set it again in Settings. They are
    honoured rather than removed because the validation was already there and
    is already shared with ``PATCH``: the module-level ``_validate_*``
    functions in ``app.schemas.campaign`` are the same objects on both models,
    so there is nothing to duplicate and nothing that can drift.

    With ``template`` or ``one_shot``, a preset is applied first and anything
    the request names explicitly then overrides it. That order is the point: a
    field you send is a field you get, which is the same principle as the #743
    fix above. The two are mutually exclusive and the schema refuses both.

    Raises ValueError if ``game_system_id`` does not resolve.
    """
    await game_system_service.validate_game_system_id(db, data.game_system_id)

    await policy.require(
        policy.Question("campaign.activate", owner_id=creator.id, actor_id=creator.id),
        db,
    )

    settings: dict[str, Any] = {}
    if data.template is not None:
        # Deep-copied, not referenced: the presets hold lists, and handing the
        # module constant's own list to a JSONB column would make every
        # campaign created from that template share one object — where an
        # in-place edit to any of them silently rewrites the template.
        settings.update(deepcopy(TEMPLATE_PRESETS[data.template]))
    if data.one_shot is not None:
        settings.update(deepcopy(ONE_SHOT_PRESET))

    # NULL is "off" for the nudge, and a plain ``None`` would be read as unset
    # and given the column's default (the import has the same note).
    if "rsvp_nudge_minutes" in settings and settings["rsvp_nudge_minutes"] is None:
        settings["rsvp_nudge_minutes"] = null()

    for field in CREATE_SETTING_FIELDS:
        if field not in data.model_fields_set:
            continue
        value = getattr(data, field)
        if value is None and field in _NOT_NULL_CREATE_SETTINGS:
            continue
        settings[field] = value

    campaign = Campaign(
        name=data.name,
        owner_id=creator.id,
        game_system=data.game_system,
        game_system_id=data.game_system_id,
        description=data.description,
        discord_webhook_url=data.discord_webhook_url,
        ai_enabled=data.ai_enabled,
        **settings,
    )
    db.add(campaign)
    await db.flush()  # populate campaign.id before creating the member row

    db.add(
        CampaignMember(
            campaign_id=campaign.id,
            user_id=creator.id,
            role=MemberRole.gm,
        )
    )
    # Every campaign has a party from the start (lane 8 PR 3, D168).
    from app.models.party import Party
    from app.services.party_service import MAIN_PARTY_NAME

    db.add(Party(campaign_id=campaign.id, name=MAIN_PARTY_NAME, is_main=True))
    await db.flush()

    # After the member row, not before: creating a session notifies the
    # campaign's members, and the creator has to already be one of them. In
    # this transaction, so a one-shot is never left without its session.
    if data.one_shot is not None:
        await _create_one_shot_session(db, campaign, creator, data.one_shot)
    await db.commit()
    await db.refresh(campaign)

    return await _reload_with_game_system(db, campaign)


async def get_campaign(
    db: AsyncSession,
    campaign_id: uuid.UUID,
    *,
    include_deleted: bool = False,
) -> Campaign | None:
    """Return a Campaign by its primary key, or None if not found.

    Eager-loads `game_system_ref` so callers can safely resolve the effective
    game-system display name without triggering a lazy load in async context.

    A trashed campaign (#405) reads as not found. `include_deleted=True` is the
    deliberate opt-in for the two callers that must see the trash — the restore
    endpoint and the purge — and should not be used to "fix" a 404 anywhere
    else: that 404 is the feature.
    """
    stmt = (
        select(Campaign)
        .options(selectinload(Campaign.game_system_ref))
        .where(Campaign.id == campaign_id)
    )
    if not include_deleted:
        stmt = stmt.where(Campaign.deleted_at.is_(None))
    result = await db.execute(stmt)
    return result.scalar_one_or_none()


async def list_user_campaigns(
    db: AsyncSession,
    user_id: uuid.UUID,
) -> list[CampaignSummary]:
    """Return all campaigns the user belongs to, with their role in each."""
    result = await db.execute(
        select(Campaign, CampaignMember.role)
        .options(selectinload(Campaign.game_system_ref))
        .join(CampaignMember, Campaign.id == CampaignMember.campaign_id)
        .where(
            CampaignMember.user_id == user_id,
            # Trashed campaigns leave the dashboard immediately (#405). A GM
            # who deleted one gets it back from the trash view, not from here.
            Campaign.deleted_at.is_(None),
        )
        .order_by(Campaign.created_at.desc())
    )
    rows = result.all()
    from app.services import planning_service

    prep = await planning_service.prep_sessions(
        db,
        [
            campaign.id
            for campaign, role in rows
            if role == MemberRole.gm and not campaign.is_archived
        ],
    )
    return [
        CampaignSummary(
            id=campaign.id,
            name=campaign.name,
            game_system=game_system_service.resolve_effective_system_name(campaign),
            game_system_ref=game_system_service.build_game_system_ref(campaign),
            description=campaign.description,
            is_archived=campaign.is_archived,
            read_only_reason=campaign.read_only_reason,
            archived_at=campaign.archived_at,
            is_one_shot=campaign.is_one_shot,
            dnd5e_rules=campaign.dnd5e_rules or "2024",
            ai_enabled=campaign.ai_enabled,
            created_at=campaign.created_at,
            my_role=role,
            is_owner=campaign.owner_id == user_id,
            prep_session=(
                PrepSessionRef(
                    id=prep[campaign.id].id,
                    number=prep[campaign.id].number,
                    title=prep[campaign.id].title,
                )
                if campaign.id in prep
                else None
            ),
        )
        for campaign, role in rows
    ]


async def _check_retention_within_cap(
    db: AsyncSession, campaign: Campaign, fields: dict
) -> None:
    """Refuse a retention override that would outlive the instance cap (D24).

    The check is on the pair the campaign would *end up with*, not on the
    fields in the body: a PATCH is partial, so "keep for 90 days" can arrive as
    a lone ``audio_retention_days`` over a mode that is already stored, or as a
    lone mode over a stored number. Resolution goes through
    ``settings_service.resolve_retention_overrides`` — the same function
    ``get_effective_retention`` uses — so the form can never accept a value the
    sweep would then narrow behind the GM's back.

    Only a side the body actually **changes** is checked — a field that is
    present but equal to what the campaign already stores is not a change
    (#778). A campaign whose stored override outlives a cap set after it was
    written is an ordinary state since D24 (the preference is kept on purpose),
    and a client that sends every retention field on every save must still be
    able to save an unrelated toggle. Nothing is lost by it: an over-cap value
    can still never be newly *set*, and the stored one is clamped on read by
    ``get_effective_retention``, which is what the sweep obeys. Likewise an
    instance whose default somehow sits above its own cap is not something to
    refuse an unrelated edit over.

    Refusing rather than clamping is the decision in D24: a form that silently
    reinterprets what a GM typed is worse than one that says no, and this is a
    form about how long people's voices are kept.
    """

    def changes(*names: str) -> bool:
        return any(
            name in fields and fields[name] != getattr(campaign, name) for name in names
        )

    audio_touched = changes("audio_retention_mode", "audio_retention_days")
    transcript_touched = changes(
        "transcript_retention_mode", "transcript_retention_months"
    )
    if not (audio_touched or transcript_touched):
        return

    defaults = await settings_service.get_retention_defaults(db)
    proposed = settings_service.resolve_retention_overrides(
        defaults,
        fields.get("audio_retention_mode", campaign.audio_retention_mode),
        fields.get("audio_retention_days", campaign.audio_retention_days),
        fields.get("transcript_retention_mode", campaign.transcript_retention_mode),
        fields.get("transcript_retention_months", campaign.transcript_retention_months),
    )

    if audio_touched and (
        settings_service.compare_audio_retention(
            proposed["audio_mode"],
            proposed["audio_days"],
            defaults.max_audio_mode,
            defaults.max_audio_days,
        )
        > 0
    ):
        raise ValueError(
            settings_service.audio_cap_refusal(
                defaults.max_audio_mode, defaults.max_audio_days
            )
        )

    if transcript_touched and (
        settings_service.compare_transcript_retention(
            proposed["transcript_mode"],
            proposed["transcript_months"],
            defaults.max_transcript_mode,
            defaults.max_transcript_months,
        )
        > 0
    ):
        raise ValueError(
            settings_service.transcript_cap_refusal(
                defaults.max_transcript_mode, defaults.max_transcript_months
            )
        )


async def preview_retention(
    db: AsyncSession,
    campaign: Campaign,
    *,
    audio_mode: str | None,
    audio_days: int | None,
    transcript_mode: str | None,
    transcript_months: int | None,
):
    """What saving this retention pair would take, before it is saved (#778).

    The four values are the ones the settings page would PATCH — ``None`` is
    "the instance's", exactly as it is on the campaign row — and nothing is
    written. Three steps, each the one the real thing uses:

    1. **The refusal.** :func:`_check_retention_within_cap` with all four
       fields present. It checks only what differs from the stored row, so
       this refuses exactly what a PATCH carrying the changed fields would —
       the same :class:`ValueError` with the same sentence — and, like the
       PATCH, does not refuse a stored over-cap value left as it is.
    2. **The policy.** ``settings_service.effective_retention_from`` — the
       resolve-then-clamp ``get_effective_retention`` does for the sweep.
    3. **The selection.** ``retention.select_retention_catch``, the sweep's
       own, for this campaign only and at the sweep's clock.

    An absent cap is no cap throughout: step 1 passes and step 2's clamp is a
    no-op, so an instance that has never set one previews exactly what its
    sweep does today.

    Returns a ``retention.RetentionCatch``.
    """
    from app import retention

    fields = {
        "audio_retention_mode": audio_mode,
        "audio_retention_days": audio_days,
        "transcript_retention_mode": transcript_mode,
        "transcript_retention_months": transcript_months,
    }
    await _check_retention_within_cap(db, campaign, fields)

    defaults = await settings_service.get_retention_defaults(db)
    policy = settings_service.effective_retention_from(
        defaults, audio_mode, audio_days, transcript_mode, transcript_months
    )

    async def policy_for(_campaign_id):
        return policy

    return await retention.select_retention_catch(
        db,
        now=retention.retention_now(),
        policy_for=policy_for,
        campaign_id=campaign.id,
    )


async def update_campaign(
    db: AsyncSession,
    campaign: Campaign,
    data: CampaignUpdate,
) -> Campaign:
    """Apply only the fields present in the PATCH body (partial update).

    Raises ValueError if `game_system_id` is present in the patch body but
    does not resolve to a known, active system. Setting it to null unlinks
    the campaign (the free-text `game_system` column is left untouched).

    Also raises ValueError for a retention override above the instance cap
    (D24) — checked before anything is assigned, so a refusal leaves the row
    exactly as it was.
    """
    fields = data.model_dump(exclude_unset=True)

    await _check_retention_within_cap(db, campaign, fields)

    if "game_system_id" in fields:
        new_game_system_id = fields.pop("game_system_id")
        await game_system_service.validate_game_system_id(db, new_game_system_id)
        campaign.game_system_id = new_game_system_id

    if (
        fields.get("line_of_the_night_mode") == "vote"
        and campaign.line_of_the_night_mode != "vote"
    ):
        from app.services import line_of_the_night

        await line_of_the_night.close_unopened_votes(db, campaign.id)

    if any(
        key in fields and fields[key] != getattr(campaign, key)
        for key in ("guild_id", "notification_channel_id")
    ):
        # What it says is about the channel the campaign had.
        campaign.discord_delivery_status = None

    for field, value in fields.items():
        setattr(campaign, field, value)
    await db.commit()
    await db.refresh(campaign)
    return await _reload_with_game_system(db, campaign)


async def delete_campaign(
    db: AsyncSession,
    campaign: Campaign,
    *,
    deleted_by: uuid.UUID | None = None,
) -> None:
    """Move a campaign to the trash (#405).

    This used to be `db.delete(campaign)` and a commit — an unconditional
    cascade across 17 child tables, taking every session, transcript, wiki
    entry and ledger row with it, with no way back. It is now reversible for
    the grace period; `purge_campaign` does the cascade that used to happen
    here, once `purge_trashed_campaigns` decides the window has closed.

    Idempotent: trashing an already-trashed campaign leaves the original
    `deleted_at` alone, so a double-submitted delete cannot silently restart
    the countdown and buy the row another full grace period.
    """
    if campaign.deleted_at is None:
        campaign.deleted_at = datetime.now(timezone.utc)
        campaign.deleted_by_id = deleted_by
        await db.commit()


async def restore_deleted_campaign(
    db: AsyncSession,
    campaign: Campaign,
    *,
    actor_id: uuid.UUID | None = None,
) -> Campaign:
    """Take a campaign back out of the trash (#405).

    Deliberately *not* named `restore_campaign` — that exists below and
    means un-archive. Two different states, two different verbs; a shared name
    is how someone ends up calling one meaning the other.

    Archive state is untouched: a campaign that was archived before it was
    deleted comes back archived, which is the state its GM last chose.
    """
    if campaign.deleted_at is None:
        raise ValueError("Campaign is not in the trash")
    if not campaign.is_archived:
        await policy.require(
            policy.Question(
                "campaign.activate",
                campaign_id=campaign.id,
                owner_id=campaign.owner_id,
                actor_id=actor_id,
            ),
            db,
        )
    campaign.deleted_at = None
    campaign.deleted_by_id = None
    await db.commit()
    await db.refresh(campaign)
    return await _reload_with_game_system(db, campaign)


async def purge_campaign(db: AsyncSession, campaign: Campaign) -> None:
    """Permanently delete a campaign and everything cascading from it.

    The old `delete_campaign`, kept intact but moved behind the grace period.
    The caller commits. The purge task gives each campaign a transaction of its
    own, with the audit record of what went, so one that cannot be deleted does
    not hold back the others (#1588).
    """
    await db.delete(campaign)


async def get_live_campaign(
    db: AsyncSession,
    campaign_id: uuid.UUID,
) -> Campaign | None:
    """`db.get(Campaign, ...)` that treats a trashed campaign as absent (#405).

    The scheduled tasks fan out over *sessions* and resolve each session's
    campaign to decide where to post and under what settings. They already
    skip a session whose campaign has gone (`if not campaign: continue`), so
    routing that resolution through here makes a trashed campaign fall into
    the path that already exists rather than needing a new branch at every
    call site — and a missed one is a Discord ping for a campaign its GM
    deleted, which is exactly the noise the trash is supposed to prevent.
    """
    campaign = await db.get(Campaign, campaign_id)
    if campaign is None or campaign.deleted_at is not None:
        return None
    return campaign


async def get_campaign_even_in_trash(
    db: AsyncSession,
    campaign_id: uuid.UUID,
) -> Campaign | None:
    """The campaign, whether or not it is in the trash (#1592).

    For a recording being transcribed and summarised: the campaign only says
    what language, system and names to write it with, and a campaign that is
    restored keeps the result.
    """
    return await db.get(Campaign, campaign_id)


def campaign_accepts_outbound(campaign: Campaign) -> bool:
    """Whether *campaign* may still send notifications nobody asked for (#479).

    Archiving is a GM saying "this campaign is finished". Until #479 it only
    decided which list the campaign appeared in, so an archived campaign with
    an active recurring series went on inventing confirmed sessions every hour
    and reminding a group that had stopped playing about every one of them.

    Deliberately *not* folded into `get_live_campaign`. That helper resolves a
    campaign for every scheduled task, and most of those resolutions are not
    notifications: `process_audio` needs it for speaker attribution and the
    system-prompt context, the journal entry (before D98) for the flag that said
    whether to write the entry at all, and `warn_before_audio_deletion` for the
    channel to warn in — retention still deletes an archived campaign's audio,
    so that warning matters *more* when nobody is watching, not less. Making
    the resolver return None for an archived campaign would turn each of those
    into a silent no-op and trade a stream of unwanted pings for data loss
    nobody is told about. Hence a separate predicate, applied only where the
    outcome is an unprompted message.

    The line is *unprompted*, not *Discord-facing*. A GM who clicks "reveal to
    Discord", a player who casts a vote, a session someone confirms or cancels
    by hand — those still say what they were asked to say, because swallowing
    a button press is a worse bug than the one this fixes. What goes quiet is
    everything that fires with nobody in the loop: the reminder poller, the
    at-risk warning, the three-day vote nudge, the vote that closes itself, the
    recap email and the end-of-session attendance post.
    """
    return not campaign.is_quiet


async def count_future_sessions(db: AsyncSession, campaign_id: uuid.UUID) -> int:
    """Sessions that will stop being reminded about if this campaign archives.

    Exactly the set `poll_session_reminders` fans out over — confirmed or
    in-progress, with a start time still ahead — so the number a GM is shown
    when archiving is the number of sessions that actually go quiet, not a
    count of every row with a date on it.
    """
    from app.models.session import Session, SessionStatus

    return (
        await db.scalar(
            select(func.count())
            .select_from(Session)
            .where(
                Session.campaign_id == campaign_id,
                Session.status.in_(
                    (SessionStatus.confirmed, SessionStatus.in_progress)
                ),
                Session.confirmed_time > datetime.now(timezone.utc),
            )
        )
    ) or 0


async def list_trashed_campaigns(
    db: AsyncSession,
    user_id: uuid.UUID,
) -> list[Campaign]:
    """Trashed campaigns this user owns, newest deletion first.

    Scoped to the owner rather than listing the whole trash: the rows are
    still there, so an unscoped query would hand any authenticated user the
    name of every campaign anyone had ever deleted. Owner rather than GM since
    #644, because only the owner can take a campaign back out of the trash —
    listing it to a GM would offer a Restore button that can only 403.
    """
    result = await db.execute(
        select(Campaign)
        .options(selectinload(Campaign.game_system_ref))
        .where(
            Campaign.owner_id == user_id,
            Campaign.deleted_at.is_not(None),
        )
        .order_by(Campaign.deleted_at.desc())
    )
    return list(result.scalars().all())


async def archive_campaign(
    db: AsyncSession,
    campaign: Campaign,
) -> Campaign:
    """Soft-archive a campaign so it drops out of default active views.

    Already-materialised future sessions are **kept, not deleted, and archiving
    is never refused because of them** (#479). Deleting them would destroy rows
    a GM may have notes and attendance on, to save them a tidy-up they can do
    themselves; refusing would make archiving fail on precisely the campaigns
    it exists for — a group that stopped playing mid-series is the common case,
    not the exception. So the sessions stay, they simply stop speaking: nothing
    materialises after this point and nothing already materialised is announced.

    What the GM gets instead is the count — see `count_future_sessions`, which
    the archive endpoint returns as `silenced_future_sessions` so the archived
    banner can say how many sessions just went quiet.
    """
    if campaign.is_archived:
        raise ValueError("Campaign is already archived")
    campaign.is_archived = True
    campaign.archived_at = datetime.now(timezone.utc)
    await db.commit()
    await db.refresh(campaign)
    return await _reload_with_game_system(db, campaign)


async def restore_campaign(
    db: AsyncSession,
    campaign: Campaign,
    *,
    actor_id: uuid.UUID | None = None,
) -> Campaign:
    """Restore an archived campaign back to the active lifecycle."""
    if not campaign.is_archived:
        raise ValueError("Campaign is not archived")
    await policy.require(
        policy.Question(
            "campaign.activate",
            campaign_id=campaign.id,
            owner_id=campaign.owner_id,
            actor_id=actor_id,
        ),
        db,
    )
    campaign.is_archived = False
    campaign.archived_at = None
    await db.commit()
    await db.refresh(campaign)
    return await _reload_with_game_system(db, campaign)


async def add_member(
    db: AsyncSession,
    campaign_id: uuid.UUID,
    user_id: uuid.UUID,
    *,
    actor_id: uuid.UUID | None = None,
) -> None:
    """Add a user to a campaign as a player (GM-initiated).  Raises ValueError for invalid states.

    ``actor_id`` is whoever did the adding; it only keeps them out of the
    "someone joined" notification their own click produced (#655).
    """
    await member_lock.lock(db, campaign_id, user_id)
    existing = await db.execute(
        select(CampaignMember).where(
            CampaignMember.campaign_id == campaign_id,
            CampaignMember.user_id == user_id,
        )
    )
    if existing.scalar_one_or_none() is not None:
        raise ValueError("User is already a member of this campaign")
    await policy.require_for(
        db, "campaign.join", campaign_id, actor_id=actor_id, person_id=user_id
    )

    db.add(
        CampaignMember(
            campaign_id=campaign_id,
            user_id=user_id,
            role=MemberRole.player,
        )
    )
    # Someone added by hand while their join request was pending (#643) is in;
    # leaving the request would show the GM an Approve button for a member.
    from app.services import invite_service

    await invite_service.clear_join_request(db, campaign_id, user_id)
    await db.flush()
    from app.services import notification_service

    await notification_service.notify_added(db, campaign_id, user_id, actor_id=actor_id)
    await audit_service.log_event(
        db,
        event="campaign.member.added",
        description=f"Member {user_id} added to campaign {campaign_id}",
        actor_id=actor_id,
        campaign_id=campaign_id,
        target_type="member",
        target_id=str(user_id),
    )
    await db.commit()


@dataclass
class SharedCampaignRef:
    """The one campaign a search result's relationship to the searcher is
    drawn from (D56, #729) — the fact, not the sentence the page prints under
    a name ("Played with you in …" / "Plays in …, with you").
    """

    id: uuid.UUID
    name: str
    is_one_shot: bool
    is_archived: bool


@dataclass
class MemberSearchResult:
    """One `search_non_members` hit: a candidate, plus how they relate to the
    searcher — `None` when they share no campaign with the searcher at all,
    which is only reachable under the `anyone` scope."""

    user: User
    shared_campaign: SharedCampaignRef | None
    #: Every campaign the searcher shares with this person (running ones
    #: first, then finished; newest first within each). ``shared_campaign``
    #: is the first of them, kept for older clients.
    shared_campaigns: list[SharedCampaignRef] = dc_field(default_factory=list)


#: How many shared campaigns one search result names at most.
SHARED_CAMPAIGNS_MAX = 6


async def _find_shared_campaigns(
    db: AsyncSession, searcher_id: uuid.UUID, candidate_id: uuid.UUID
) -> list[SharedCampaignRef]:
    """Every campaign the searcher and *candidate_id* are both in now (D56),
    so "Add someone" can say all of them, not just one (owner, 2026-12-11: a
    newer shared Demo Campaign hid the real ones). Running campaigns come
    first, then archived (finished) ones; newest first within each. Trashed
    campaigns never count (#405)."""
    searcher_campaign_ids = select(CampaignMember.campaign_id).where(
        CampaignMember.user_id == searcher_id
    )
    candidate_campaign_ids = select(CampaignMember.campaign_id).where(
        CampaignMember.user_id == candidate_id
    )
    rows = await db.scalars(
        select(Campaign)
        .where(
            Campaign.id.in_(searcher_campaign_ids),
            Campaign.id.in_(candidate_campaign_ids),
            Campaign.deleted_at.is_(None),
        )
        .order_by(Campaign.is_archived.asc(), Campaign.created_at.desc())
        .limit(SHARED_CAMPAIGNS_MAX)
    )
    return [
        SharedCampaignRef(
            id=c.id, name=c.name, is_one_shot=c.is_one_shot, is_archived=c.is_archived
        )
        for c in rows
    ]


def _played_with(searcher_id: uuid.UUID):
    """Accounts sharing a current campaign with *searcher_id*."""
    searchers_campaign_ids = (
        select(CampaignMember.campaign_id)
        .join(Campaign, Campaign.id == CampaignMember.campaign_id)
        .where(
            CampaignMember.user_id == searcher_id,
            # Archived counts; trashed does not (#405) — see
            # _find_shared_campaigns for the same rule on the same table.
            Campaign.deleted_at.is_(None),
        )
    )
    return User.id.in_(
        select(CampaignMember.user_id).where(
            CampaignMember.campaign_id.in_(searchers_campaign_ids)
        )
    )


async def in_search_scope(
    db: AsyncSession, searcher_id: uuid.UUID, user_id: uuid.UUID
) -> bool:
    """Whether the member search could have offered *user_id* to *searcher_id*,
    so that adding by id reaches no further than searching does. Never the
    system user."""
    query = select(User.id).where(User.id == user_id, User.is_system.is_(False))
    scope = await settings_service.get_member_search_scope(db)
    if scope == settings_service.MEMBER_SEARCH_SCOPE_PLAYED_WITH:
        query = query.where(_played_with(searcher_id))
    return await db.scalar(query) is not None


async def search_non_members(
    db: AsyncSession,
    campaign_id: uuid.UUID,
    query: str,
    searcher_id: uuid.UUID,
    limit: int = 10,
) -> list[MemberSearchResult]:
    """Users whose display name matches *query*, not already in the campaign.

    *searcher_id* is whoever is searching — the GM or owner doing "Add
    someone" or "Attach to an account" — and drives two things (D56, #729):

    * the **scope**, `settings_service.get_member_search_scope`: `anyone` (the
      default, and today's unscoped behaviour) searches every non-system
      account on the instance; `played_with` narrows to accounts sharing at
      least one **current** campaign with the searcher, in any role, so a GM
      cannot use this to enumerate strangers on a hosted instance.
    * the **relationship** on each result — see `_find_shared_campaigns`.
    """
    from sqlalchemy import not_, or_

    scope = await settings_service.get_member_search_scope(db)
    # The query is a name fragment, not a pattern: "%%" or "__" must not match
    # every account (#702).
    escaped = query.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    pattern = f"%{escaped}%"
    conditions = [
        or_(
            User.display_name_override.ilike(pattern, escape="\\"),
            User.display_name.ilike(pattern, escape="\\"),
        ),
        # Never surface the reserved "Deleted user" tombstone (#117).
        User.is_system.is_(False),
        not_(
            User.id.in_(
                select(CampaignMember.user_id).where(
                    CampaignMember.campaign_id == campaign_id
                )
            )
        ),
    ]
    if scope == settings_service.MEMBER_SEARCH_SCOPE_PLAYED_WITH:
        conditions.append(_played_with(searcher_id))
    result = await db.execute(
        select(User).where(*conditions).order_by(User.display_name).limit(limit)
    )
    users = list(result.scalars().all())
    out: list[MemberSearchResult] = []
    for user in users:
        shared = await _find_shared_campaigns(db, searcher_id, user.id)
        out.append(
            MemberSearchResult(
                user=user,
                shared_campaign=shared[0] if shared else None,
                shared_campaigns=shared,
            )
        )
    return out


async def list_members(
    db: AsyncSession,
    campaign_id: uuid.UUID,
    *,
    viewer_id: uuid.UUID | None,
    limit: int | None = None,
    offset: int = 0,
) -> list[MemberResponse]:
    """Return members of a campaign ordered by join date (oldest first).

    *viewer_id* is who is reading, and it is required so no caller can forget
    it (#677). A member's email is readable by the campaign's GMs, by its owner
    (D285: the owner manages who is in the campaign, whatever their role) and
    by that member; for everyone else it is ``None``. ``None`` as the viewer
    means nobody: no address at all. Ownership is ``campaigns.owner_id``, a
    campaign property and not a role (#644); an instance admin who is neither
    GM nor owner gets nothing from being an admin.

    When *limit* is given the query is paginated; ``user_id`` is a stable
    tiebreaker so pages never overlap or shuffle.
    """
    query = (
        select(CampaignMember, User)
        .join(User, CampaignMember.user_id == User.id)
        .where(CampaignMember.campaign_id == campaign_id)
        .order_by(CampaignMember.joined_at, CampaignMember.user_id)
    )
    if limit is not None:
        query = query.limit(limit).offset(offset)
    from app.services.sheet_service import sheet_ids_for_pages

    rows = (await db.execute(query)).all()
    viewer_is_gm = viewer_id is not None and bool(
        await db.scalar(
            select(CampaignMember.user_id).where(
                CampaignMember.campaign_id == campaign_id,
                CampaignMember.user_id == viewer_id,
                CampaignMember.role == MemberRole.gm,
            )
        )
    )
    viewer_is_owner = viewer_id is not None and (
        await db.scalar(select(Campaign.owner_id).where(Campaign.id == campaign_id))
        == viewer_id
    )
    # CAMP-8 (lane 11 PR 14): each character whose page has a finished sheet
    # names it, in one query for the whole page of members.
    sheets = await sheet_ids_for_pages(
        db,
        [c.lore_entry_id for row in rows for c in row.CampaignMember.characters],
    )

    # #8 [FM1]: the Foundry line is for the GMs and the character's own player,
    # decided here and not in the frontend.
    from app.services import foundry_members

    foundry_links = None
    if any(
        c.foundry_document_id for row in rows for c in row.CampaignMember.characters
    ):
        foundry_links = await foundry_members.load_member_links(db, campaign_id)

    def characters_of(member: CampaignMember) -> list[CharacterResponse]:
        out = []
        for c in member.characters:
            character = CharacterResponse.model_validate(c)
            if c.lore_entry_id is not None:
                character.sheet_id = sheets.get(c.lore_entry_id)
            if foundry_links is not None and (
                viewer_is_gm or (viewer_id is not None and member.user_id == viewer_id)
            ):
                link = foundry_links.for_character(c)
                if link is not None:
                    character.foundry = FoundryCharacterLink(**link)
            out.append(character)
        return out

    return [
        MemberResponse(
            user_id=row.CampaignMember.user_id,
            display_name=row.User.effective_display_name,
            pronouns=row.User.pronouns,
            email=(
                row.User.email
                if viewer_is_gm
                or viewer_is_owner
                or row.CampaignMember.user_id == viewer_id
                else None
            ),
            avatar_url=row.User.avatar_url,
            role=row.CampaignMember.role,
            character_name=row.CampaignMember.character_name,
            character_pronouns=row.CampaignMember.character_pronouns,
            character_lore_entry_id=row.CampaignMember.character_lore_entry_id,
            character_sheet_url=row.CampaignMember.character_sheet_url,
            character_sheet_notes=row.CampaignMember.character_sheet_notes,
            characters=characters_of(row.CampaignMember),
            joined_at=row.CampaignMember.joined_at,
        )
        for row in rows
    ]


async def count_members(db: AsyncSession, campaign_id: uuid.UUID) -> int:
    """Return the total number of members in a campaign."""
    return int(
        await db.scalar(
            select(func.count())
            .select_from(CampaignMember)
            .where(CampaignMember.campaign_id == campaign_id)
        )
        or 0
    )


async def list_unlinked_members(
    db: AsyncSession,
    campaign_id: uuid.UUID,
):
    """Return imported member stubs for a campaign, with preserved lore ownership links."""
    from sqlalchemy.orm import selectinload
    from app.models.unlinked_member import UnlinkedMember
    from app.models.unlinked_lore_entry_owner import UnlinkedLoreEntryOwner

    result = await db.execute(
        select(UnlinkedMember)
        .options(
            selectinload(UnlinkedMember.lore_entry_owners).selectinload(
                UnlinkedLoreEntryOwner.lore_entry
            )
        )
        .where(UnlinkedMember.campaign_id == campaign_id)
        .order_by(UnlinkedMember.created_at, UnlinkedMember.display_name)
    )
    return list(result.scalars().all())


async def assign_unlinked_member(
    db: AsyncSession,
    campaign_id: uuid.UUID,
    unlinked_member_id: uuid.UUID,
    user_id: uuid.UUID,
    *,
    actor_id: uuid.UUID,
) -> CampaignMember:
    """Assign an imported member stub to a real user account.

    The stub's GM role is kept only when *actor_id* owns the campaign: roles
    are the owner's to give (#644), so for any other GM the person joins as a
    player, as they would through :func:`add_member`.
    """
    from sqlalchemy.orm import selectinload
    from app.models.lore_entry import LoreEntryOwner, LoreType
    from app.models.unlinked_member import UnlinkedMember
    from app.models.unlinked_lore_entry_owner import UnlinkedLoreEntryOwner

    await member_lock.lock(db, campaign_id, user_id)
    existing = await db.scalar(
        select(CampaignMember).where(
            CampaignMember.campaign_id == campaign_id,
            CampaignMember.user_id == user_id,
        )
    )
    if existing is not None:
        raise ValueError("That user is already a member of this campaign")

    stub = await db.scalar(
        select(UnlinkedMember)
        .options(
            selectinload(UnlinkedMember.lore_entry_owners).selectinload(
                UnlinkedLoreEntryOwner.lore_entry
            )
        )
        .where(
            UnlinkedMember.id == unlinked_member_id,
            UnlinkedMember.campaign_id == campaign_id,
        )
    )
    if stub is None:
        raise ValueError("Imported member stub not found")

    character_lore_entry_id = stub.character_lore_entry_id
    if character_lore_entry_id is None and stub.character_name:
        normalized_character_name = stub.character_name.strip().casefold()
        for assignment in stub.lore_entry_owners:
            entry = assignment.lore_entry
            if (
                entry is not None
                and entry.entry_type == LoreType.player_character
                and entry.title.strip().casefold() == normalized_character_name
            ):
                character_lore_entry_id = entry.id
                break

    owner_id = await db.scalar(
        select(Campaign.owner_id).where(Campaign.id == campaign_id)
    )
    await policy.require_for(
        db, "campaign.join", campaign_id, actor_id=actor_id, person_id=user_id
    )
    member = CampaignMember(
        campaign_id=campaign_id,
        user_id=user_id,
        role=stub.role if actor_id == owner_id else MemberRole.player,
        joined_at=stub.original_joined_at or datetime.now(timezone.utc),
    )
    db.add(member)
    await db.flush()

    for assignment in stub.lore_entry_owners:
        existing_owner = await db.scalar(
            select(LoreEntryOwner).where(
                LoreEntryOwner.lore_entry_id == assignment.lore_entry_id,
                LoreEntryOwner.user_id == user_id,
            )
        )
        if existing_owner is None:
            db.add(
                LoreEntryOwner(
                    lore_entry_id=assignment.lore_entry_id,
                    user_id=user_id,
                    owner_role=assignment.owner_role,
                )
            )
        elif existing_owner.owner_role != assignment.owner_role:
            if assignment.owner_role.value == "primary":
                existing_owner.owner_role = assignment.owner_role

    # The stub's single character becomes the new member's active one (#330).
    # Import stubs carry one inline character each — an export cannot describe
    # more — so this is the degenerate case, not a lossy one.
    #
    # `link_lore=False` because this restores recorded state rather than
    # creating something new: the stub already carries the wiki entry id, and
    # the loop above has just restored the exact ownership role the export
    # recorded. Deriving the link again would make this member primary owner of
    # their character's page, silently discarding a recorded `secondary`.
    if stub.character_name and stub.character_name.strip():
        character = await campaign_character_service.create_character(
            db,
            campaign_id,
            user_id,
            name=stub.character_name,
            pronouns=stub.character_pronouns,
            sheet_url=stub.character_sheet_url,
            sheet_notes=stub.character_sheet_notes,
            # Carried from the export through the stub to the real row (#580).
            # This is the point of holding them on the stub at all.
            heard_as=list(stub.character_heard_as or []),
            lore_entry_id=character_lore_entry_id,
            # Made active below, once the character has what an import kept
            # for it (#991): the party it was in, written against its page
            # because an import makes no characters, and the XP awards that
            # were its own. Activating first would put a character that had
            # left, or was in another party, into the main one.
            make_active=False,
            actor_id=user_id,
            link_lore=False,
        )
        if character_lore_entry_id is not None:
            from app.services import party_archive, sheet_archive

            await party_archive.claim(
                db, campaign_id, character_lore_entry_id, character
            )
            await sheet_archive.claim_awards(
                db, campaign_id, character_lore_entry_id, character.id, user_id
            )
        await campaign_character_service.set_active(
            db, campaign_id, user_id, character.id
        )

    from app.services import invite_service, notification_service

    await invite_service.clear_join_request(db, campaign_id, user_id)
    await db.delete(stub)
    await db.flush()
    await notification_service.notify_added(db, campaign_id, user_id, actor_id=actor_id)
    await db.commit()
    await db.refresh(member)
    return member


async def update_member(
    db: AsyncSession,
    campaign_id: uuid.UUID,
    user_id: uuid.UUID,
    data: MemberUpdate,
    actor_id: uuid.UUID | None = None,
) -> CampaignMember | None:
    """Update a member's character name.  Returns None if the member doesn't exist."""
    result = await db.execute(
        select(CampaignMember).where(
            CampaignMember.campaign_id == campaign_id,
            CampaignMember.user_id == user_id,
        )
    )
    member = result.scalar_one_or_none()
    if member is None:
        return None

    fields = data.model_dump(exclude_unset=True)
    character_fields = {k: v for k, v in fields.items() if k.startswith("character_")}
    for field, value in fields.items():
        if field not in character_fields:
            setattr(member, field, value)

    # The character_* names are read-only views over the active character since
    # #330, so they route to the character table rather than onto the row.
    await campaign_character_service.apply_member_character_update(
        db, member, character_fields, actor_id=actor_id
    )
    await db.commit()
    await db.refresh(member)
    return member


async def leave_campaign(
    db: AsyncSession,
    campaign_id: uuid.UUID,
    user_id: uuid.UUID,
) -> None:
    """Allow a user to leave a campaign voluntarily.

    Raises ValueError if the user is not a member, or if they own the campaign.

    **The last GM can leave (#644).** This used to refuse, with advice to
    "transfer the GM role" that no endpoint could follow, so a GM who quit the
    group was stuck in it. What must never be left empty is the owner, and the
    owner cannot leave while owning: they transfer ownership first. A campaign
    with no GM is a legitimate state — GM-only actions are simply refused until
    the owner assigns one.
    """
    from app.services import ownership_service

    campaign = await db.get(Campaign, campaign_id)
    result = await db.execute(
        select(CampaignMember).where(
            CampaignMember.campaign_id == campaign_id,
            CampaignMember.user_id == user_id,
        )
    )
    member = result.scalar_one_or_none()
    if member is None:
        raise ValueError("You aren't a member of this campaign.")

    if campaign is not None and campaign.owner_id == user_id:
        raise ValueError(
            "You own this campaign and cannot leave it. "
            "Transfer ownership to another member first."
        )

    await ownership_service.cancel_offers_involving(db, campaign_id, user_id)
    from app.services import foundry_members, foundry_sheets

    await foundry_members.forget_member(db, campaign_id, user_id)
    await foundry_sheets.erase_member_character_links(db, user_id, campaign_id)
    await db.delete(member)
    await audit_service.log_event(
        db,
        event="campaign.member.left",
        description=f"Member {user_id} left campaign {campaign_id}",
        actor_id=user_id,
        campaign_id=campaign_id,
        target_type="member",
        target_id=str(user_id),
    )
    await db.commit()


class MemberRemovalForbidden(PermissionError):
    """The requester may not remove this particular member (a 403, not a 400)."""


async def remove_member(
    db: AsyncSession,
    campaign_id: uuid.UUID,
    user_id_to_remove: uuid.UUID,
    requesting_user_id: uuid.UUID,
) -> None:
    """Remove a member from a campaign.

    Who may remove whom (#644):

    * **Nobody removes the owner** (ValueError). Ownership is never left empty;
      the owner transfers it and can then be removed like anyone else.
    * **The owner** may remove any other member, GMs included.
    * **A GM** may remove players only. Removing another GM takes away that
      GM's role as well as their seat, and changing roles is the owner's call,
      so a GM gets `MemberRemovalForbidden` for it.
    * Anyone else gets `MemberRemovalForbidden`.

    There is no last-GM rule any more: the owner removing the only GM leaves a
    campaign with no GM, which is allowed.
    """
    from app.services import ownership_service

    if user_id_to_remove == requesting_user_id:
        raise ValueError("You cannot remove yourself from a campaign")

    campaign = await db.get(Campaign, campaign_id)
    if campaign is None:
        raise ValueError("Campaign not found")
    requester = await db.get(CampaignMember, (campaign_id, requesting_user_id))
    member = await db.get(CampaignMember, (campaign_id, user_id_to_remove))

    requester_is_owner = campaign.owner_id == requesting_user_id
    requester_is_gm = requester is not None and requester.role == MemberRole.gm
    if not (requester_is_owner or requester_is_gm):
        raise MemberRemovalForbidden(
            "Only this campaign's GM or owner can remove members"
        )
    if member is None:
        raise ValueError("User is not a member of this campaign")
    if campaign.owner_id == user_id_to_remove:
        raise ValueError(
            "The campaign's owner cannot be removed. "
            "Ownership has to be transferred first."
        )
    if member.role == MemberRole.gm and not requester_is_owner:
        raise MemberRemovalForbidden("Only the campaign's owner can remove a GM")

    await ownership_service.cancel_offers_involving(db, campaign_id, user_id_to_remove)
    from app.services import foundry_members, foundry_sheets

    await foundry_members.forget_member(db, campaign_id, user_id_to_remove)
    await foundry_sheets.erase_member_character_links(
        db, user_id_to_remove, campaign_id
    )
    await db.delete(member)
    await audit_service.log_event(
        db,
        event="campaign.member.removed",
        description=f"Member {user_id_to_remove} removed from campaign {campaign_id}",
        actor_id=requesting_user_id,
        campaign_id=campaign_id,
        target_type="member",
        target_id=str(user_id_to_remove),
        context={
            "campaign_id": str(campaign_id),
            "removed_user_id": str(user_id_to_remove),
        },
    )
    await db.commit()
