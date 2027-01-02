# Import all models here so that:
#   1. Alembic env.py picks up every table via `import app.models`
#   2. SQLAlchemy registers all relationships before any mapper is used
#
# Add new model modules below as they are created.

from app.models.user import User as User  # noqa: F401
from app.models.campaign import Campaign as Campaign, CampaignMember as CampaignMember  # noqa: F401
from app.models.campaign_invite import (
    CampaignInvite as CampaignInvite,
    CampaignJoinRequest as CampaignJoinRequest,
    InviteRedemption as InviteRedemption,
)  # noqa: F401
from app.models.session import Session as Session  # noqa: F401
from app.models.room_recording import (  # noqa: F401
    RoomRecordingPart as RoomRecordingPart,
    SessionVoice as SessionVoice,
)
from app.models.table_screen import TableScreen as TableScreen  # noqa: F401
from app.models.session_fight import SessionFight as SessionFight  # noqa: F401
from app.models.timeslot import TimeSlot as TimeSlot  # noqa: F401
from app.models.vote import Vote as Vote  # noqa: F401
from app.models.session_note import (
    SessionNote as SessionNote,
    SessionNoteVersion as SessionNoteVersion,
)  # noqa: F401
from app.models.session_attendance import SessionAttendance as SessionAttendance  # noqa: F401
from app.models.platform_link import PlatformLink as PlatformLink  # noqa: F401
from app.models.app_setting import AppSetting as AppSetting  # noqa: F401
from app.models.milestone import Milestone as Milestone  # noqa: F401
from app.models.transcript_feedback import TranscriptFeedback as TranscriptFeedback  # noqa: F401
from app.models.lore_entry import (
    LoreEntry as LoreEntry,
    LoreEntryAlias as LoreEntryAlias,
    LoreEntryAudiencePerson as LoreEntryAudiencePerson,
    LoreEntryOwner as LoreEntryOwner,
    LoreSessionAppearance as LoreSessionAppearance,
    LoreRelationship as LoreRelationship,
    LoreRelationshipAudiencePerson as LoreRelationshipAudiencePerson,
    LoreLink as LoreLink,
    LoreReference as LoreReference,
    LoreNameTarget as LoreNameTarget,
)  # noqa: F401
from app.models.wiki_settings import (
    ReputationLevel as ReputationLevel,
    WikiTemplate as WikiTemplate,
)  # noqa: F401
from app.models.world_calendar import WorldCalendar as WorldCalendar  # noqa: F401
from app.models.lore_entry_version import LoreEntryVersion as LoreEntryVersion  # noqa: F401
from app.models.lore_entry_draft import (
    LoreEntryDraft as LoreEntryDraft,
    LoreDraftStatus as LoreDraftStatus,
)  # noqa: F401
from app.models.backup_log import BackupLog as BackupLog  # noqa: F401
from app.models.audit_log import AuditLog as AuditLog  # noqa: F401
from app.models.session_reminder_sent import SessionReminderSent as SessionReminderSent  # noqa: F401
from app.models.lore_extract_cache import LoreExtractCache as LoreExtractCache  # noqa: F401
from app.models.campaign_storyline import CampaignStoryline as CampaignStoryline  # noqa: F401
from app.models.unlinked_member import UnlinkedMember as UnlinkedMember  # noqa: F401
from app.models.unlinked_lore_entry_owner import (
    UnlinkedLoreEntryOwner as UnlinkedLoreEntryOwner,
)  # noqa: F401
from app.models.npc import NPC as NPC, NPCAppearance as NPCAppearance  # noqa: F401
from app.models.campaign_arc import CampaignArc as CampaignArc  # noqa: F401
from app.models.plot_thread import PlotThread as PlotThread  # noqa: F401
from app.models.session_series import (
    SessionSeries as SessionSeries,
    SeriesCadence as SeriesCadence,
    SessionSeriesSkip as SessionSeriesSkip,
)  # noqa: F401
from app.models.user_availability import (
    UserWeeklyAvailability as UserWeeklyAvailability,
    UserAbsence as UserAbsence,
)  # noqa: F401
from app.models.user_passkey import UserPasskey as UserPasskey  # noqa: F401
from app.models.session_at_risk_notified import (
    SessionAtRiskNotified as SessionAtRiskNotified,
)  # noqa: F401
from app.models.loot import (
    LootEntry as LootEntry,
    XpAward as XpAward,
    XpAwardScope as XpAwardScope,
    GoldLedgerEntry as GoldLedgerEntry,
)  # noqa: F401
from app.models.party import (
    DowntimeEntry as DowntimeEntry,
    LootCustody as LootCustody,
    Party as Party,
    PartyMember as PartyMember,
    ReputationChange as ReputationChange,
)  # noqa: F401
from app.models.map import (
    Atlas as Atlas,
    AtlasAudiencePerson as AtlasAudiencePerson,
    Map as Map,
    MapAudiencePerson as MapAudiencePerson,
    MapLink as MapLink,
    MapMarker as MapMarker,
    MapMarkerAudiencePerson as MapMarkerAudiencePerson,
    TrailStop as TrailStop,
)  # noqa: F401
from app.models.session_highlight import (
    LineOfTheNightVote as LineOfTheNightVote,
    SessionHighlight as SessionHighlight,
    HighlightKind as HighlightKind,
)  # noqa: F401
from app.models.attendance_proposal import (
    AttendanceProposal as AttendanceProposal,
    AttendanceProposalSource as AttendanceProposalSource,
)  # noqa: F401
from app.models.game_system import GameSystem as GameSystem  # noqa: F401
from app.models.game_system_schema import (
    GameSystemSchema as GameSystemSchema,
)  # noqa: F401
from app.models.generation_result import (
    GenerationResult as GenerationResult,
)  # noqa: F401
from app.models.import_job import ImportJob as ImportJob  # noqa: F401
from app.models.scene import Scene as Scene  # noqa: F401
from app.models.recording_test import RecordingTest as RecordingTest  # noqa: F401
from app.models.safety import (
    SafetyEntry as SafetyEntry,
    SafetySubmission as SafetySubmission,
)  # noqa: F401
from app.models.shelf_card import ShelfCard as ShelfCard  # noqa: F401
from app.models.shelf_pin import ShelfPin as ShelfPin  # noqa: F401
from app.models.shelf_reveal import ShelfReveal as ShelfReveal  # noqa: F401
from app.models.prep_sheet import PrepSheet as PrepSheet  # noqa: F401
from app.models.prep_item import PrepItem as PrepItem  # noqa: F401
from app.models.transcript_segment import (
    TranscriptSegment as TranscriptSegment,
)  # noqa: F401
from app.models.campaign_character import (
    CampaignCharacter as CampaignCharacter,
    SessionCharacterOverride as SessionCharacterOverride,
)  # noqa: F401
from app.models.session_beat import (
    SessionBeat as SessionBeat,
    SummarisationRun as SummarisationRun,
)  # noqa: F401
from app.models.session_summary_version import (
    SessionSummaryVersion as SessionSummaryVersion,
)  # noqa: F401
from app.models.session_transcript_version import (
    SessionTranscriptVersion as SessionTranscriptVersion,
)  # noqa: F401
from app.models.session_pending_correction import (
    SessionPendingCorrection as SessionPendingCorrection,
)  # noqa: F401
from app.models.session_usage import SessionUsage as SessionUsage  # noqa: F401
from app.models.addon_event import AddonEvent as AddonEvent  # noqa: F401
from app.models.campaign_ai_settings import (
    CampaignAiSettings as CampaignAiSettings,
)  # noqa: F401
from app.models.content_pack import ContentPack as ContentPack  # noqa: F401
from app.models.content_notice import ContentNotice as ContentNotice  # noqa: F401
from app.models.reference_entry import (
    ReferenceEntry as ReferenceEntry,
)  # noqa: F401
from app.models.campaign_ownership_offer import (
    CampaignOwnershipOffer as CampaignOwnershipOffer,
)  # noqa: F401
from app.models.session_feedback import (
    SessionFeedback as SessionFeedback,
)  # noqa: F401
from app.models.notification import (
    CampaignMute as CampaignMute,
    Notification as Notification,
    NotificationCategory as NotificationCategory,
    NotificationChannel as NotificationChannel,
    NotificationDelivery as NotificationDelivery,
    NotificationKind as NotificationKind,
    NotificationSetting as NotificationSetting,
)  # noqa: F401
from app.models.discussion import (
    DiscussionAudiencePerson as DiscussionAudiencePerson,
    DiscussionFollow as DiscussionFollow,
    DiscussionPost as DiscussionPost,
    DiscussionRead as DiscussionRead,
    DiscussionThread as DiscussionThread,
)  # noqa: F401
from app.models.wiki_event import WikiEvent as WikiEvent  # noqa: F401
from app.models.lore_personal_note import (
    LorePersonalNote as LorePersonalNote,
)  # noqa: F401
from app.models.quest import (
    QuestDetails as QuestDetails,
    QuestObjective as QuestObjective,
    QuestObjectiveAudiencePerson as QuestObjectiveAudiencePerson,
)  # noqa: F401

from app.models.sheet import (
    CharacterSheet as CharacterSheet,
    CharacterSheetVersion as CharacterSheetVersion,
    SheetDefinition as SheetDefinition,
)  # noqa: F401

from app.models.fact_suggestion import (
    FactSuggestion as FactSuggestion,
)  # noqa: F401

from app.models.campaign_table import CampaignTable as CampaignTable  # noqa: F401
from app.models.name_offer import NameOffer as NameOffer  # noqa: F401

from app.models.foundry import (
    FoundryActor as FoundryActor,
    FoundryCommand as FoundryCommand,
    FoundryEvent as FoundryEvent,
    FoundryLink as FoundryLink,
    FoundrySessionClock as FoundrySessionClock,
    FoundrySuggestion as FoundrySuggestion,
    FoundryToken as FoundryToken,
    FoundryUser as FoundryUser,
    FoundryWorld as FoundryWorld,
)  # noqa: F401

# Last, once every model is mapped: registers the before-flush hook that gives
# a new session its number (#760, D86), wherever in the app it was made.
import app.services.session_numbering  # noqa: E402,F401

# And the one that drops a wiki page's summary when an edit takes away what it
# was written from (#1646).
import app.services.wiki_summary  # noqa: E402,F401
from app.models.server_ownership_offer import (  # noqa: F401
    ServerOwnershipOffer as ServerOwnershipOffer,
)
