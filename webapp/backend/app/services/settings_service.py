"""Application settings business logic.

Provides a generic key/value store (backed by the app_settings table) and
typed helpers for specific settings like SMTP config and the global Discord
webhook fallback URL.

Sensitive keys (those containing passwords or API keys) are stored encrypted
via app.crypto.  The encryption is transparent to callers — get_setting /
set_setting handle it automatically for keys in _ENCRYPTED_KEYS.

Resolving the LLM config — pick a policy on purpose (#287)
----------------------------------------------------------
"No LLM is configured" was handled independently at two dozen call sites, which
produced eight different behaviours for one condition: some raised, some logged
and returned, some recorded a failure, one silently degraded to a worse result.
A GM could not predict what any given feature would do.  There are only four
defensible policies, and a call site should choose one visibly:

1. **Require it** — ``require_llm_config``.  The feature cannot work without an
   LLM, so raise ``LlmNotConfiguredError``.  In a router, wrap it in a 503; in
   a Celery task, it is excluded from retry (see the exception's docstring) and
   reaches ``on_failure``, which records a terminal status.  The default for
   anything a user explicitly asked for.
2. **Record the failure on the domain row** — resolve with ``get_llm_config``
   and, on ``None``, write the reason where the user will see it (a draft's
   ``last_error``, a generation result's failure).  Right when a row already
   exists to carry the state.
3. **Skip, with a warning** — for optional enrichment nobody requested
   directly (a generated summary, a journal entry, title suggestions).  The
   feature simply does not happen.  The log line is what makes this legitimate
   rather than silent; without it this collapses into the anti-pattern below.
4. **Report configuration status** — ``get_llm_config`` and treat ``None`` as
   data, not an error.  Only for endpoints whose job is to *describe*
   configuration (``/api/bot/meta``, the admin connectivity test).

What is *not* acceptable is producing a worse result and saying nothing —
falling back to a cruder algorithm, or skipping silently, so the outcome is
indistinguishable from success.  That is the failure mode behind #279 and #285.
If a degraded fallback genuinely beats failing, take it *and log it*.

Whose provider is it — the campaign's or the instance's? (#128)
---------------------------------------------------------------
One instance can host several groups who share nothing but a host, and each of
them may bring their own API key and pay their own transcription and
summarisation bill. So the three resolvers above all take an optional
``campaign_id``, and there is **exactly one resolver per side** —
``get_llm_config`` and ``get_whisper_config`` — because a second place that
could answer "which endpoint" is how the previous section's problem happens
again one layer down. ``require_llm_config`` is a thin wrapper over the first.

The precedence, in order, per side and independently for each:

1. ``campaign_id`` is ``None`` → the instance default. Every caller that is
   genuinely instance-scoped (the admin test buttons, the provider canary)
   passes nothing and gets today's behaviour exactly.
2. The campaign has no ``campaign_ai_settings`` row, or its row leaves *this
   side's* endpoint blank → the instance default. This is the state every
   existing campaign is in. The two sides are resolved separately, so "my own
   LLM key, the instance's Whisper" is a legal and ordinary configuration.
3. The instance-level ``allow_campaign_ai_overrides`` setting is off → the
   instance default, without deleting anything. One admin switch makes every
   override on the instance inert, and turning it back on restores what each
   GM had configured.
4. Otherwise → the campaign's own config, with the context window resolved by
   the same ``_KNOWN_CONTEXT_TOKENS`` rule and a blank provider sniffed from
   the URL exactly as the instance's is.

And one rule that matters more than it looks: **an override that is in effect
never falls back.** If a campaign's endpoint fails URL policy, or its key
cannot be decrypted, the answer is "not configured" (or a request with no
credential) — not the instance's endpoint. Falling back there would take a
group that deliberately chose their own provider and quietly send their
session audio to the admin's, which is a privacy decision made silently on
someone else's behalf. A visible failure is the better half of that trade.
"""

import logging
import os
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.providers.llm import LLMConfig  # noqa: F401 — re-exported (#484)
from app.services.backup_path_service import normalize_backup_destination
from app.services.llm_service import DEFAULT_CONTEXT_TOKENS
from app.services.url_policy_service import normalize_service_url
from app.crypto import (
    UndecryptableSettingError,
    decrypt_setting,
    encrypt_setting,
    is_encrypted,
)
from app.models.app_setting import AppSetting

log = logging.getLogger(__name__)


class LlmNotConfiguredError(RuntimeError):
    """Raised when an LLM is required but none is configured.

    Distinct from a transport failure on purpose (#287). A missing endpoint is a
    *permanent* condition — it will still be missing after 30s, 60s and 120s of
    exponential backoff — so callers that retry on transient errors must not
    retry on this one. Burning the retry budget on it turns a clear
    "configure an LLM" state into a task that dies silently several minutes
    later, having left its session mid-flight.
    """


# ── Setting keys ───────────────────────────────────────────────────────────────

KEY_SMTP = "smtp_config"
KEY_WHISPER = "whisper_config"
KEY_LLM = "llm_config"
KEY_BOT_API_KEY = "bot_api_key"
KEY_BOT_URL = "bot_url"
KEY_AUDIO_TRASH_RETENTION_DAYS = "audio_trash_retention_days"
# Grace before soft-deleted records (wiki entries, and campaigns in #405) are
# purged. Separate from the audio trash: they answer different questions and a
# self-hoster short of disk should be able to shorten one without the other.
KEY_TRASH_RETENTION_DAYS = "trash_retention_days"
# The largest campaign export an import takes (#991 part 2, D273), as
# ``{"mb": 1024}``. The backend is the only place it is enforced.
KEY_CAMPAIGN_IMPORT_LIMIT = "campaign_import_limit"
#: How many ``/ask`` questions one person may ask in a day (#1820, D418).
KEY_ASK_DAILY_LIMIT = "ask_daily_limit"
#: How many sign-in codes the whole server may email in an hour (#1148).
KEY_SIGN_IN_CODES_AN_HOUR = "sign_in_codes_an_hour"
KEY_BACKUP_CONFIG = "backup_config"
KEY_LORE_PIPELINE_MODE = "lore_pipeline_mode"
KEY_SUMMARISATION_MODE = "summarisation_mode"
KEY_VAD = "vad_config"
KEY_AUDIT_LOG_RETENTION_YEARS = "audit_log_retention_years"
KEY_AUDIO_RETENTION_POLICY = "audio_retention_policy"
KEY_TRANSCRIPT_RETENTION_POLICY = "transcript_retention_policy"
# Whether a GM may point their campaign at their own AI providers (#128). Off
# unless an admin turns it on: it lets a non-admin cause the instance to make
# outbound requests to a host of their choosing, which is a decision that
# belongs to whoever runs the box, not to whoever runs a game on it.
KEY_ALLOW_CAMPAIGN_AI_OVERRIDES = "allow_campaign_ai_overrides"
# Where a rightsholder sends a notice about imported content (#555). Read by
# any signed-in user so a licences page can print it, so it holds only what the
# operator has chosen to publish — never encrypted, because encrypting a
# published address would be theatre.
KEY_CONTENT_NOTICE_CONTACT = "content_notice_contact"
# What a hosted instance charges (#642, D71). One key, because every price is
# read from here and typed nowhere else: Admin → Plans & entitlements (IS-398,
# lane 7) writes it, the plan page (HOME-7) and the entitlements provider read
# it. A self-hosted instance never reads it at all — there is nothing to pay.
KEY_PLAN_PRICING = "plan_pricing"
# "About this server" (ADMIN-15, D62/D63): the front door's identity, who runs
# it, and the administrator's own words above the standard privacy text. Read
# by the public pages (`app/routers/public.py`) so lane 9 can build the Admin
# form that writes it without those pages changing at all. Never encrypted —
# it is public the moment it is set, so encrypting it would be theatre.
KEY_SITE_ABOUT = "site_about"
# First-run setup progress (#728, PUB-8, D70): which wizard steps are done,
# which were skipped, and when "Ready" was reached. Never encrypted — it holds
# step ids and a timestamp, nothing a step itself writes. See the section
# below for why this is the *only* new setting the wizard needed.
KEY_SETUP_STATE = "setup_state"
# Who "Add someone" and "Attach to an account" can find (D56, #729, `IS-382`):
# "anyone" with an account on this server, or only "played_with" — people the
# searching GM has shared a campaign with. Never encrypted — it names a policy,
# not a secret.
#
# **Default is "anyone"**, which is today's behaviour, deliberately — the same
# rule D24's retention cap followed one PR ago: a setting that appears must not
# change behaviour until somebody sets it. Defaulting to "played_with" would
# silently narrow what every existing self-hosted GM can find, on upgrade day,
# with nothing said. The admin control that writes this is lane 9 (ADMIN); this
# module only needs the getter.
KEY_MEMBER_SEARCH_SCOPE = "member_search_scope"

# ── Retention policy modes (issue #119) ────────────────────────────────────────
# Audio (raw per-speaker WAV dir on the audio_temp volume) retention modes.
#
# This mode has been renamed twice, and both renames changed what it *does*,
# not just what it is called — so both old names are still accepted on read
# and normalised through :func:`normalise_audio_retention_mode`.
#
# ``delete_after_processing`` (until #427) actually deleted the audio the
# moment a transcript was written. #427 renamed it ``trash_after_processing``
# and changed it to move the audio to the trash instead, where it survives a
# grace period.
#
# ``trash_after_processing`` (until #834) still binned on a schedule nobody
# asked for: the moment `process_audio` succeeded, before any GM had read the
# summary. #834 renamed it ``trash_after_approval`` and moved the trigger to
# the GM's approval of the summary (``POST /sessions/{id}/approve``) — the
# thing the setup wizard's "Move it to the trash once approved" and the Privacy page always
# claimed it did. A mode whose name promises one thing and does another is the
# kind of drift that costs a session, so the stored value is migrated on read
# rather than left to mean two things at once.
AUDIO_RETENTION_TRASH_AFTER_APPROVAL = "trash_after_approval"
AUDIO_RETENTION_RETAIN_DAYS = "retain_days"
AUDIO_RETENTION_RETAIN_INDEFINITELY = "retain_indefinitely"

# Legacy value → canonical value. Read-side only; nothing writes the old names.
_LEGACY_AUDIO_RETENTION_MODES = {
    "delete_after_processing": AUDIO_RETENTION_TRASH_AFTER_APPROVAL,
    "trash_after_processing": AUDIO_RETENTION_TRASH_AFTER_APPROVAL,
}

AUDIO_RETENTION_MODES = frozenset(
    {
        AUDIO_RETENTION_TRASH_AFTER_APPROVAL,
        AUDIO_RETENTION_RETAIN_DAYS,
        AUDIO_RETENTION_RETAIN_INDEFINITELY,
    }
)


def normalise_audio_retention_mode(mode):
    """Map a stored audio-retention mode to its canonical name, or ``None``.

    Accepts the legacy ``delete_after_processing`` and ``trash_after_processing``
    spellings so an install that predates #427 or #834 keeps working without a
    data migration. Returns ``None`` for anything unrecognised, which callers
    treat as "fall back to the default".
    """
    if mode in AUDIO_RETENTION_MODES:
        return mode
    return _LEGACY_AUDIO_RETENTION_MODES.get(mode)


# Transcript (Session.transcript text) retention modes.
TRANSCRIPT_RETENTION_RETAIN_INDEFINITELY = "retain_indefinitely"
TRANSCRIPT_RETENTION_RETAIN_MONTHS = "retain_months"
TRANSCRIPT_RETENTION_MODES = frozenset(
    {
        TRANSCRIPT_RETENTION_RETAIN_INDEFINITELY,
        TRANSCRIPT_RETENTION_RETAIN_MONTHS,
    }
)


# ── Which of two retention settings keeps it longer? (D24, IS-311/IS-312) ─────
#
# Instance retention is **two** things since D24: a *default* every campaign
# starts from, and an *absolute cap* no campaign may pass. Before it, a
# campaign override was bounded below by ``max(1, …)`` and above by nothing, so
# the instance setting was a default in name and nothing in practice.
#
# A cap cannot be a number, because a campaign can keep audio longer by
# changing the **mode** rather than the quantity — ``retain_indefinitely``
# outlives any number of days. So a cap is a ``(mode, quantity)`` pair, and
# "within the cap" means "does not sort above it" on how long the thing is
# actually kept:
#
#     audio:      trash_after_approval < retain_days(N) < retain_indefinitely
#     transcript:                          retain_months(N) < retain_indefinitely
#
# There is exactly **one comparator per side** and every caller goes through
# it: the read clamp in :func:`get_effective_retention`, the campaign write
# check in ``campaign_service.update_campaign``, and the admin write check in
# :func:`set_retention_defaults`.
# Three open-coded copies of an ordering is how two of them end up disagreeing,
# and the one that matters is the copy the nightly sweep reads — a clamp that
# holds in the form and not in the sweep is worse than none, because it looks
# right while it deletes.
#
# **An absent cap means retain_indefinitely** — no cap at all. Every instance
# that predates D24 therefore behaves exactly as it does today until an
# administrator sets one. The alternative, a cap that appeared retroactively,
# would start binning people's recordings on the next Beat tick, which is the
# one outcome this must not have.

_AUDIO_RETENTION_ORDER = {
    AUDIO_RETENTION_TRASH_AFTER_APPROVAL: 0,
    AUDIO_RETENTION_RETAIN_DAYS: 1,
    AUDIO_RETENTION_RETAIN_INDEFINITELY: 2,
}

_TRANSCRIPT_RETENTION_ORDER = {
    TRANSCRIPT_RETENTION_RETAIN_MONTHS: 0,
    TRANSCRIPT_RETENTION_RETAIN_INDEFINITELY: 1,
}


def _sign(a: int, b: int) -> int:
    return (a > b) - (a < b)


def compare_audio_retention(a_mode, a_days, b_mode, b_days) -> int:
    """Order two audio-retention pairs by how long the audio is kept.

    Returns ``-1`` if *a* keeps it for less time than *b*, ``0`` if the two
    keep it for the same time, ``+1`` if *a* keeps it longer. The legacy
    ``delete_after_processing`` and ``trash_after_processing`` spellings are
    accepted on either side.

    The day counts are compared only when **both** sides are ``retain_days``;
    in every other pairing the mode decides, because a mode that bins on
    approval is shorter than any window and an indefinite one is longer than
    all of them.

    Raises :class:`ValueError` for a mode neither name resolves. Guessing at an
    unknown mode here would decide whether somebody's recording is deleted, so
    the caller gets a refusal rather than an invented ordering.
    """
    a_canonical = normalise_audio_retention_mode(a_mode)
    b_canonical = normalise_audio_retention_mode(b_mode)
    a_rank = _AUDIO_RETENTION_ORDER.get(a_canonical)
    b_rank = _AUDIO_RETENTION_ORDER.get(b_canonical)
    if a_rank is None or b_rank is None:
        raise ValueError(f"Unknown audio retention mode: {a_mode!r} vs {b_mode!r}")
    if a_rank != b_rank:
        return _sign(a_rank, b_rank)
    if a_canonical != AUDIO_RETENTION_RETAIN_DAYS:
        return 0
    if not isinstance(a_days, int) or not isinstance(b_days, int):
        raise ValueError(
            f"retain_days needs a day count on both sides: {a_days!r} vs {b_days!r}"
        )
    return _sign(a_days, b_days)


def compare_transcript_retention(a_mode, a_months, b_mode, b_months) -> int:
    """Order two transcript-retention pairs by how long the words are kept.

    Same contract as :func:`compare_audio_retention`, one mode shorter: a
    transcript is either kept for a number of months or kept for good.
    """
    a_rank = _TRANSCRIPT_RETENTION_ORDER.get(a_mode)
    b_rank = _TRANSCRIPT_RETENTION_ORDER.get(b_mode)
    if a_rank is None or b_rank is None:
        raise ValueError(f"Unknown transcript retention mode: {a_mode!r} vs {b_mode!r}")
    if a_rank != b_rank:
        return _sign(a_rank, b_rank)
    if a_mode != TRANSCRIPT_RETENTION_RETAIN_MONTHS:
        return 0
    if not isinstance(a_months, int) or not isinstance(b_months, int):
        raise ValueError(
            "retain_months needs a month count on both sides: "
            f"{a_months!r} vs {b_months!r}."
        )
    return _sign(a_months, b_months)


def clamp_audio_retention(mode, days, max_mode, max_days):
    """Narrow an audio-retention pair to the instance cap, on read.

    Returns the pair unchanged when it is within the cap, and **the cap's own
    pair** when it is not — a campaign that asked to keep audio for good under
    a 30-day cap reads as 30 days, not as "for good with a different number".

    The second branch is the one that is easy to miss.
    ``trash_after_approval`` sorts below every ``retain_days`` window, but it
    still carries a day count: the nightly sweep uses ``audio_days`` as the
    debug-grace window for a run whose *processing failed* (a failed run is
    never approved, so it never reaches the trash any other way — see
    ``cleanup_tasks._enforce_retention_async``). A campaign binning on
    approval with a 90-day debug grace would therefore outlive a 30-day cap in
    exactly the case where the audio is the only record of the session.

    A cap whose mode carries no number (``trash_after_approval``,
    ``retain_indefinitely``) leaves the day count where it was: there is no
    number in the cap to replace it with, and dropping it to ``None`` would
    hand the sweep nothing to compute a window from.

    What this cannot say is that a recording *waiting* for approval outlives
    the cap: the pair is within it, and approval may never come. That is
    :func:`audio_cap_days`, carried beside the pair.
    """
    if compare_audio_retention(mode, days, max_mode, max_days) > 0:
        return (
            normalise_audio_retention_mode(max_mode),
            max_days if max_days is not None else days,
        )
    canonical = normalise_audio_retention_mode(mode)
    if (
        normalise_audio_retention_mode(max_mode) == AUDIO_RETENTION_RETAIN_DAYS
        and isinstance(days, int)
        and days > max_days
    ):
        return canonical, max_days
    return canonical, days


def audio_cap_days(max_mode, max_days) -> int | None:
    """The most days any audio is kept here, or ``None`` when no number says.

    ``trash_after_approval`` bins a recording once a GM approves the session,
    and a session nobody approves is as old as it likes. The instance's limit
    reaches it all the same (D414): ``retention.audio_expires_at`` reads this.
    """
    if normalise_audio_retention_mode(max_mode) != AUDIO_RETENTION_RETAIN_DAYS:
        return None
    return max_days


def clamp_transcript_retention(mode, months, max_mode, max_months):
    """Narrow a transcript-retention pair to the instance cap, on read.

    No counterpart to :func:`clamp_audio_retention`'s second branch is needed:
    the sweep reads ``transcript_months`` only in ``retain_months`` mode, and
    ``retain_indefinitely`` always sorts above ``retain_months``, so every pair
    whose month count could matter is already replaced wholesale by the first
    branch.
    """
    if compare_transcript_retention(mode, months, max_mode, max_months) > 0:
        return max_mode, max_months if max_months is not None else months
    return mode, months


# ── Saying what a cap is, in one voice ────────────────────────────────────────
#
# The refusals are what a GM and an administrator actually read, so they are
# built here rather than at each route: the campaign form and the admin form
# describe the same setting and should not describe it in two vocabularies.


def _plural(n: int, word: str) -> str:
    return f"{n} {word}{'' if n == 1 else 's'}"


def describe_audio_retention(mode, days) -> str:
    """How long this pair keeps audio, as a phrase following "keeps them"."""
    canonical = normalise_audio_retention_mode(mode)
    if canonical == AUDIO_RETENTION_TRASH_AFTER_APPROVAL:
        return "only until the GM approves the summary"
    if canonical == AUDIO_RETENTION_RETAIN_DAYS:
        return f"for {_plural(int(days), 'day')}"
    return "for good"


def describe_transcript_retention(mode, months) -> str:
    """The same for transcripts."""
    if mode == TRANSCRIPT_RETENTION_RETAIN_MONTHS:
        return f"for {_plural(int(months), 'month')}"
    return "for good"


def audio_cap_refusal(max_mode, max_days) -> str:
    """What a GM reads when their campaign asks to keep audio past the cap."""
    return (
        "A campaign cannot keep recordings longer than this instance allows: "
        f"it keeps them {describe_audio_retention(max_mode, max_days)}. "
        "An administrator can raise that."
    )


def transcript_cap_refusal(max_mode, max_months) -> str:
    """And when it asks to keep the words past the cap."""
    return (
        "A campaign cannot keep transcripts longer than this instance allows: "
        f"it keeps them {describe_transcript_retention(max_mode, max_months)}. "
        "An administrator can raise that."
    )


LORE_PIPELINE_MULTI_PASS = "multi_pass"
LORE_PIPELINE_SINGLE_PASS = "single_pass"

# ── Summarisation mode (#334) ─────────────────────────────────────────────────
#
# "The old single-shot path stays available behind a setting for one release."
#
# `beats` is the v4.0.0 path: extract structured beats, validate them in code,
# compose only from what survived. `prose` is what shipped before it — the whole
# transcript (or windowed excerpts) straight to prose, with chronology and
# attribution trusted rather than checked.
#
# This is a rollback lever, not a preference, and it is deliberately not the same
# thing as the automatic fallback. That fallback already covers "this provider
# cannot hold a JSON shape"; this covers "the new path is doing something wrong
# on my data and I need last release's behaviour while it is investigated"
# — a question an operator cannot answer by editing code on a self-hosted box
# mid-campaign. Expected to be removed once v4.0.0 has a release behind it.
SUMMARISATION_MODE_BEATS = "beats"
SUMMARISATION_MODE_PROSE = "prose"

# Keys whose values contain secrets and must be stored encrypted at rest.
_ENCRYPTED_KEYS = {
    KEY_SMTP,  # contains smtp password
    KEY_WHISPER,  # contains api_key
    KEY_LLM,  # contains api_key
    KEY_BOT_API_KEY,  # the bot authentication key
    KEY_BACKUP_CONFIG,  # the off-host destination can carry storage keys (#1604)
}

_DEFAULT_AUDIO_TRASH_RETENTION_DAYS = 7

# Hard floor on the trash grace, enforced rather than defaulted (#427). See
# get_audio_trash_retention_days.
# The longest any retention window can be set to: a hundred years (#1587). For
# longer there is "keep for good", which is a mode and not a number.
MAX_RETENTION_DAYS = 36_500
MAX_RETENTION_MONTHS = 1_200

_MIN_AUDIO_TRASH_RETENTION_DAYS = 7

# Same treatment for soft-deleted records (#408). 30 days by default because
# realising you deleted the wrong wiki entry usually happens the next time
# someone looks for it, which can be a session or two later — a week is the
# right floor for audio you know you just recorded, and too short here.
_MIN_TRASH_RETENTION_DAYS = 7
_DEFAULT_TRASH_RETENTION_DAYS = 30
DEFAULT_CAMPAIGN_IMPORT_LIMIT_MB = 1024
MIN_CAMPAIGN_IMPORT_LIMIT_MB = 100
MAX_CAMPAIGN_IMPORT_LIMIT_MB = 4096
DEFAULT_ASK_DAILY_LIMIT = 20
ASK_DAILY_LIMIT_RANGE = (0, 1000)
DEFAULT_SIGN_IN_CODES_AN_HOUR = 200
SIGN_IN_CODES_AN_HOUR_RANGE = (10, 10_000)
_DEFAULT_BACKUP_DESTINATION = "/app/backups"
_DEFAULT_BACKUP_RETENTION_COUNT = 5

# Scheduled backups are ON unless an operator turns them off (#414). See
# get_backup_config for why the previous default was wrong.
_DEFAULT_BACKUP_ENABLED = True
_DEFAULT_AUDIT_LOG_RETENTION_YEARS = 2

# Recommended posture: keep transcripts, and move raw audio to the trash once
# the GM approves the summary (#834) — where it stays recoverable for the
# grace period rather than being destroyed outright. Audio stays `ready`
# until then, so a GM can still catch a bad transcript before approving it.
_DEFAULT_AUDIO_RETENTION_MODE = AUDIO_RETENTION_TRASH_AFTER_APPROVAL
_DEFAULT_AUDIO_RETENTION_DAYS = 7
_DEFAULT_TRANSCRIPT_RETENTION_MODE = TRANSCRIPT_RETENTION_RETAIN_INDEFINITELY
_DEFAULT_TRANSCRIPT_RETENTION_MONTHS = 12

# VAD (voice-activity-detection) silence trimming defaults.
#
# Enabled by default since #323.  It was previously off, which was survivable
# only because a capture bug (#320) deleted every silence before the audio ever
# reached Whisper.  With per-speaker tracks correctly spanning the full session,
# each one is mostly silence — Whisper's documented worst case, where it
# hallucinates repeated phantom text and attributes it to that track's speaker.
# The VAD pre-pass also cuts what is sent for transcription by roughly 70%.
#
# The noise floor is -45 rather than -30 because Discord per-user tracks are
# *digitally* silent (-inf dB) whenever that user is not transmitting, so there
# is no real quiet-room floor to clear.  At -30, a soft-spoken player or a
# whispered in-character aside can fall below the threshold and be cut entirely
# — silently.  Cutting real speech would be a new way to lose data, so this
# value should be validated against a real recording before it is trusted.
VAD_DEFAULT_ENABLED = True
VAD_DEFAULT_MIN_SILENCE_MS = 2000
VAD_DEFAULT_NOISE_FLOOR_DB = -45

# What the two numbers may be, inclusive (#1679). Above the top of the noise
# floor ordinary speech counts as silence, and at 0 dB everything does, so the
# whole recording would be dropped without being transcribed. The same limits
# hold on save and on read: an emptied box used to be stored as 0.
VAD_NOISE_FLOOR_DB_RANGE = (-60, -10)
VAD_MIN_SILENCE_MS_RANGE = (100, 60_000)

# ── LLM context window (#331, #336) ───────────────────────────────────────────
#
# Conservative by design. Under-estimating the window costs a few extra chunks;
# over-estimating causes silent truncation, and a confidently wrong summary
# built from part of a session is exactly the failure this pipeline has a
# history of. Anything not explicitly known falls back to the small default
# rather than an optimistic guess.
#
# Self-hosted llama.cpp is the case that most needs an explicit setting: its
# usable window is the launch `--ctx-size` divided by `--parallel`, so a server
# started with `--ctx-size 131072 --parallel 2` gives 65,536 per slot — and
# generation shares that same slot with the prompt. Nothing outside the server
# can infer that.
#
# Defined in ``app.providers.llm`` and aliased here through the transport
# layer, so the value this resolves to and the value the transport falls back to
# when nobody declares one cannot drift apart (#337).
LLM_DEFAULT_CONTEXT_TOKENS = DEFAULT_CONTEXT_TOKENS

# Known windows by model-id prefix. Deliberately short and explicit.
_KNOWN_CONTEXT_TOKENS: tuple[tuple[str, int], ...] = (
    ("claude-fable-5", 1_000_000),
    ("claude-mythos-5", 1_000_000),
    ("claude-opus-5", 1_000_000),
    ("claude-opus-4-8", 1_000_000),
    ("claude-opus-4-7", 1_000_000),
    ("claude-opus-4-6", 1_000_000),
    ("claude-sonnet-5", 1_000_000),
    ("claude-sonnet-4-6", 1_000_000),
    ("claude-haiku-5-5", 1_000_000),
    ("claude-haiku-4-5", 200_000),
)


def resolve_context_tokens(configured, model: str) -> int:
    """Return the usable context window, preferring an explicit setting.

    Resolution order: the admin-configured value, then a known window for the
    model id, then the conservative default.
    """
    try:
        explicit = int(configured)
    except (TypeError, ValueError):
        explicit = 0
    if explicit > 0:
        return explicit

    model_id = (model or "").strip().lower()
    for prefix, tokens in _KNOWN_CONTEXT_TOKENS:
        if model_id.startswith(prefix):
            return tokens
    return LLM_DEFAULT_CONTEXT_TOKENS


_ALLOWED_BOT_INTERNAL_HOSTS = {"bot"}
_ALLOWED_AI_INTERNAL_HOSTS = {"whisper", "ollama", "llamacpp"}


def _configured_trusted_internal_hosts() -> set[str]:
    return {
        host.strip().lower()
        for host in settings.trusted_internal_service_hosts.split(",")
        if host.strip()
    }


def allowed_bot_internal_hosts() -> set[str]:
    return _ALLOWED_BOT_INTERNAL_HOSTS | _configured_trusted_internal_hosts()


def allowed_ai_internal_hosts() -> set[str]:
    return _ALLOWED_AI_INTERNAL_HOSTS | _configured_trusted_internal_hosts()


# ── Generic get/set ────────────────────────────────────────────────────────────


async def get_setting(db: AsyncSession, key: str) -> dict | None:
    """Return the decrypted JSON value for a key, or None if not set.

    Sensitive keys (in _ENCRYPTED_KEYS) are decrypted transparently.
    Plaintext rows written before encryption was introduced are returned as-is.

    A row that exists but **cannot be decrypted** returns ``None`` (#430), so it
    takes the well-defined "not configured" path that every caller already
    handles — the four policies at the top of this module. It used to raise
    ``InvalidTag`` straight out of here, which bypassed all of them: a database
    restored onto a host with a different ``SECRET_KEY`` left every LLM-touching
    endpoint and task failing with an opaque cryptography error rather than the
    graceful degradation those policies exist to provide.

    Worth being explicit that this is a *demotion*, not a repair. An
    undecryptable row is worse than an absent one, because the operator believes
    the setting is configured. That is what the one-time log line and the
    startup audit are for; returning ``None`` only stops it taking the process
    down somewhere unrelated to the restore.
    """
    result = await db.execute(select(AppSetting).where(AppSetting.key == key))
    row = result.scalar_one_or_none()
    if row is None:
        return None
    value = row.value
    if key in _ENCRYPTED_KEYS:
        try:
            value = decrypt_setting(value)
        except UndecryptableSettingError:
            _warn_undecryptable_once(key)
            return None
    return value


# Keys already reported as undecryptable. Settings are read on nearly every
# request, so without this the log fills with the same line and the startup
# report is impossible to find.
_undecryptable_warned: set[str] = set()


def _warn_undecryptable_once(key: str) -> None:
    if key in _undecryptable_warned:
        return
    _undecryptable_warned.add(key)
    log.error(
        "Setting %r could not be decrypted — it was encrypted with a different "
        "SECRET_KEY, so it is being treated as not configured. Re-enter it in "
        "Admin. This usually means the database was restored onto a host whose "
        "SECRET_KEY differs from the one that wrote the row; SECRET_KEY lives "
        "in .env and is not part of a database backup.",
        key,
    )


async def set_setting(
    db: AsyncSession, key: str, value: dict | None, *, commit: bool = True
) -> AppSetting:
    """Upsert a key/value setting, encrypting sensitive keys at rest.

    ``commit=False`` leaves the commit to the caller, for a save that writes
    several settings and must write all of them or none.
    """
    from datetime import datetime, timezone

    stored_value = (
        encrypt_setting(value)
        if (key in _ENCRYPTED_KEYS and value is not None)
        else value
    )

    result = await db.execute(select(AppSetting).where(AppSetting.key == key))
    setting = result.scalar_one_or_none()
    if setting is None:
        setting = AppSetting(key=key, value=stored_value)
        db.add(setting)
    else:
        setting.value = stored_value
        setting.updated_at = datetime.now(timezone.utc)
    if commit:
        await db.commit()
    else:
        await db.flush()
    await db.refresh(setting)
    return setting


# ── Secrets-at-rest audit (#428, #430) ────────────────────────────────────────


@dataclass
class EncryptedSettingsAudit:
    """What one pass over the encrypted settings rows found."""

    encrypted: list[str]
    """Rows already stored correctly."""

    reencrypted: list[str]
    """Plaintext rows that were rewritten through encrypt_setting (#428)."""

    undecryptable: list[str]
    """Rows that exist but cannot be read with this SECRET_KEY (#430)."""

    campaign_keys_total: int = 0
    """How many `campaign_ai_settings` key columns are set (#879 item 2) —
    `llm_api_key` and `asr_api_key`, counted across every campaign with an
    override row. This is Instance health's "Campaigns' own keys (N)" line."""

    campaign_keys_undecryptable: int = 0
    """How many of those `campaign_keys_total` cannot be read with this
    SECRET_KEY. Never the campaign or the key itself — a campaign's own
    credential is nobody's business but that GM's, so this is a count only."""

    @property
    def needs_attention(self) -> bool:
        return bool(self.undecryptable) or self.campaign_keys_undecryptable > 0


def _holds_a_secret(key: str, value: dict) -> bool:
    """Whether a plaintext row had a credential in it, so "rotate it" is true.

    Backup settings are the exception: most have no off-host destination, or
    one whose keys live in rclone's own configuration.
    """
    if key != KEY_BACKUP_CONFIG:
        return True
    from app.services.backup_offsite_service import redact_remote

    remote = value.get("remote") or ""
    return redact_remote(remote) != remote


async def upgrade_plaintext_settings(db: AsyncSession) -> list[str]:
    """Rewrite every plaintext _ENCRYPTED_KEYS row through ``encrypt_setting``
    and commit (#428). Idempotent: an already-encrypted row is left alone.

    This is the only write in the secrets audit. It runs at startup and never
    from a GET (#1178); ``read_encrypted_settings_audit`` only reports.
    Returns the keys it upgraded. Each one is logged, because a credential that
    was readable in every backup taken until now should be rotated.
    """
    result = await db.execute(
        select(AppSetting).where(AppSetting.key.in_(sorted(_ENCRYPTED_KEYS)))
    )
    upgraded: list[str] = []
    for row in result.scalars().all():
        if row.value is None or is_encrypted(row.value):
            continue
        held_secret = _holds_a_secret(row.key, row.value)
        row.value = encrypt_setting(row.value)
        upgraded.append(row.key)
        if not held_secret:
            log.info("Setting %r is now encrypted. It held no credential.", row.key)
            continue
        log.warning(
            "Setting %r was stored in PLAINTEXT and has been re-encrypted. "
            "It was readable in the database and in every backup taken "
            "until now — rotate this credential.",
            row.key,
        )
    if upgraded:
        await db.commit()
    return upgraded


async def audit_encrypted_settings(
    db: AsyncSession, *, reencrypt: bool = True
) -> EncryptedSettingsAudit:
    """Check every _ENCRYPTED_KEYS row, and upgrade the plaintext ones.

    Two defects share this one pass, because they are two halves of the same
    question — *is what we stored actually protected, and can we still read it?*

    **#428, plaintext at rest.** Encryption happens on write, and
    ``decrypt_setting`` deliberately passes legacy plaintext rows through
    unchanged. That backwards compatibility is correct as a *migration path* and
    wrong as a permanent resting state: the bot API key had never been rotated
    since encryption was introduced, so it was still sitting in clear text in
    the database, in every ``pg_dump``, and in every off-host archive — and
    nothing ever said so. Rows found in plaintext are rewritten through
    ``encrypt_setting`` here, which is the same path a rotation would take.

    **#430, undecryptable at rest.** A row encrypted under a different
    ``SECRET_KEY`` is reported, loudly, at startup — so an operator learns during
    the restore that produced it rather than when a session fails to summarise
    days later.

    Re-encrypting is deliberately *not* silent: it is logged per key, because a
    credential that was readable in every backup taken until now should be
    rotated, and the operator needs to know which ones to rotate.

    *reencrypt=False* makes this a pure read, for callers that only want to
    report (a test). A route should call ``read_encrypted_settings_audit``
    instead, so the scan in test_get_routes_do_not_write sees no write (#1178).

    **#879 item 2, campaigns' own keys.** `campaign_ai_settings.llm_api_key`/
    `asr_api_key` are always written already-encrypted (`encrypt_secret`, on
    save — see `campaign_ai_service.upsert_row`), never plaintext, so there is
    nothing here to *re*-encrypt for them. What this pass adds is the other
    half of #430 for that table: counting how many are set, and how many of
    those this host's SECRET_KEY can no longer read, so Instance health's
    "Campaigns' own keys (N)" line means something instead of always reading
    zero.
    """
    upgraded = await upgrade_plaintext_settings(db) if reencrypt else []
    audit = await read_encrypted_settings_audit(db)
    if upgraded:
        audit.encrypted = [k for k in audit.encrypted if k not in upgraded]
        audit.reencrypted = upgraded
    return audit


async def read_encrypted_settings_audit(db: AsyncSession) -> EncryptedSettingsAudit:
    """The report half of ``audit_encrypted_settings``: writes nothing.

    A plaintext row is listed in ``reencrypted`` (it is what a startup would
    upgrade); an undecryptable one in ``undecryptable``.
    """
    result = await db.execute(
        select(AppSetting).where(AppSetting.key.in_(sorted(_ENCRYPTED_KEYS)))
    )
    rows = list(result.scalars().all())

    audit = EncryptedSettingsAudit(encrypted=[], reencrypted=[], undecryptable=[])

    for row in rows:
        if row.value is None:
            continue

        if not is_encrypted(row.value):
            audit.reencrypted.append(row.key)
            continue

        try:
            decrypt_setting(row.value)
        except UndecryptableSettingError:
            audit.undecryptable.append(row.key)
            continue
        audit.encrypted.append(row.key)

    from app.crypto import decrypt_secret
    from app.models.campaign_ai_settings import CampaignAiSettings

    campaign_rows = list((await db.execute(select(CampaignAiSettings))).scalars().all())
    for row in campaign_rows:
        for field in ("llm_api_key", "asr_api_key"):
            blob = getattr(row, field)
            if not blob:
                continue
            audit.campaign_keys_total += 1
            try:
                decrypt_secret(blob)
            except UndecryptableSettingError:
                audit.campaign_keys_undecryptable += 1

    if audit.undecryptable:
        log.error(
            "%d encrypted setting(s) cannot be decrypted with this SECRET_KEY "
            "and will behave as NOT CONFIGURED: %s. This host's SECRET_KEY "
            "differs from the one that wrote them — most likely a database "
            "restored without its .env. Re-enter these in Admin.",
            len(audit.undecryptable),
            ", ".join(audit.undecryptable),
        )
    if audit.campaign_keys_undecryptable:
        log.error(
            "%d of %d campaign-owned AI key(s) cannot be decrypted with this "
            "SECRET_KEY and will be sent as no credential at all. This host's "
            "SECRET_KEY differs from the one that wrote them — most likely a "
            "database restored without its .env. Each affected GM must "
            "re-enter their key in the campaign's AI settings.",
            audit.campaign_keys_undecryptable,
            audit.campaign_keys_total,
        )
    return audit


# ── Typed helpers ──────────────────────────────────────────────────────────────


@dataclass
class SmtpConfig:
    host: str
    port: int
    username: str
    password: str
    from_address: str
    use_tls: bool = True


async def get_smtp_config(db: AsyncSession) -> SmtpConfig | None:
    """Return SMTP config from the database, or None if not configured."""
    value = await get_setting(db, KEY_SMTP)
    if not value or not value.get("host"):
        return None
    return SmtpConfig(
        host=value["host"],
        port=int(value.get("port", 587)),
        username=value.get("username", ""),
        password=value.get("password", ""),
        from_address=value.get("from_address", ""),
        use_tls=bool(value.get("use_tls", True)),
    )


@dataclass
class WhisperConfig:
    endpoint_url: str
    api_key: str
    provider: str = ""
    """Which ASR adapter to use, or "" to guess it from the URL (#350).

    ``local_whisper`` is the bundled server; ``openai`` is anything speaking
    ``POST /v1/audio/transcriptions`` — OpenAI, Groq, or a compatible server of
    your own. An unset value is sniffed from the endpoint's host, which
    recognises the two managed hosts and takes the bundled server for
    everything else, so an existing deployment is unaffected.
    """

    model: str = ""
    """The transcription model, for providers that take one (#128).

    Blank on every existing row and on the bundled server, which chooses its
    own model at startup and has no field to override it. On the
    OpenAI-compatible adapter a blank falls back to a per-host default —
    ``whisper-1`` on OpenAI, ``whisper-large-v3-turbo`` on Groq — and is a
    configuration error on any other host, because guessing which model a
    stranger's gateway serves is not something that can be got right.

    Stored inside the existing ``whisper_config`` JSON rather than in a column:
    it is one string on one settings row, and a migration to add it would be a
    rehearsal, a backup and a rollback plan bought for nothing.
    """

    campaign_address: bool = False
    """As on :class:`LLMConfig`: a GM typed the address, so it is checked."""


# ``LLMConfig`` itself lives in ``app.providers.llm`` (#484): it is the single
# parameter every generation path takes, and the transport layer cannot import
# from here without a cycle — this module already imports the default window
# from ``llm_service``. Imported at the top and re-exported so the long-standing
# ``settings_service.LLMConfig`` spelling keeps working.


async def get_allow_campaign_ai_overrides(db: AsyncSession) -> bool:
    """Is a campaign allowed to bring its own AI providers? (#128)

    Off unless an admin has said otherwise. Read on every resolution that has a
    campaign override to consider — and only then, so an instance that has never
    used the feature pays nothing for it.
    """
    value = await get_setting(db, KEY_ALLOW_CAMPAIGN_AI_OVERRIDES)
    return bool((value or {}).get("enabled", False))


async def get_ask_daily_limit(db: AsyncSession) -> int:
    """How many ``/ask`` questions one person may ask in a day; 0 is no limit."""
    value = await get_setting(db, KEY_ASK_DAILY_LIMIT)
    questions = value.get("questions") if value else None
    if isinstance(questions, int) and not isinstance(questions, bool):
        low, high = ASK_DAILY_LIMIT_RANGE
        return min(max(low, questions), high)
    return DEFAULT_ASK_DAILY_LIMIT


async def get_sign_in_codes_an_hour(db: AsyncSession) -> int:
    value = await get_setting(db, KEY_SIGN_IN_CODES_AN_HOUR)
    codes = value.get("codes") if value else None
    if isinstance(codes, int) and not isinstance(codes, bool):
        low, high = SIGN_IN_CODES_AN_HOUR_RANGE
        return min(max(low, codes), high)
    return DEFAULT_SIGN_IN_CODES_AN_HOUR


@dataclass
class ContentNoticeContact:
    """Where a rightsholder should write about imported content (#555).

    Every field is a string and every field defaults to empty, so "not
    configured" and "configured with nothing in it" are the same value and no
    caller has to handle ``None``. The read endpoint is open to any signed-in
    user, which is the point — a licences page that cannot name a contact is
    not much of a licences page.

    Wayside Table neither validates nor uses any of this. It does not send mail
    here, it does not check that the address resolves, and it certainly does
    not decide what a notice arriving at it means. The operator publishes an
    address and answers what arrives.
    """

    name: str = ""
    email: str = ""
    url: str = ""
    postal_address: str = ""
    instructions: str = ""
    #: Keeps the address stored while hiding it from the public read (§3.2,
    #: "the notice-contact published flag"). Defaults true so a contact set
    #: before this field existed keeps behaving exactly as it did: any set
    #: contact was published, unconditionally.
    published: bool = True

    @property
    def is_set(self) -> bool:
        return any(
            (self.name, self.email, self.url, self.postal_address, self.instructions)
        )

    def as_dict(self) -> dict:
        return {
            "name": self.name,
            "email": self.email,
            "url": self.url,
            "postal_address": self.postal_address,
            "instructions": self.instructions,
            "published": self.published,
        }


async def get_content_notice_contact(db: AsyncSession) -> ContentNoticeContact:
    """The published rightsholder-notice contact; all fields empty if unset."""
    value = await get_setting(db, KEY_CONTENT_NOTICE_CONTACT) or {}
    return ContentNoticeContact(
        name=str(value.get("name") or "").strip(),
        email=str(value.get("email") or "").strip(),
        url=str(value.get("url") or "").strip(),
        postal_address=str(value.get("postal_address") or "").strip(),
        instructions=str(value.get("instructions") or "").strip(),
        # Absent (a row written before this field existed) means published —
        # see the field's own docstring.
        published=bool(value.get("published", True)),
    )


async def set_content_notice_contact(
    db: AsyncSession, contact: ContentNoticeContact
) -> ContentNoticeContact:
    """Publish (or, with an all-empty contact, withdraw) the notice contact."""
    await set_setting(db, KEY_CONTENT_NOTICE_CONTACT, contact.as_dict())
    return contact


@dataclass
class SiteAbout:
    """About this server (ADMIN-15) — the front door's identity (D62) and the
    administrator's own words above the standard privacy text (D63).

    Every field defaults to empty (or, for ``show_numbers``, to on) so "never
    configured" and "configured with nothing in it" are the same value. The
    public pages draw each field's own "not set" state off that — a server
    name of ``""`` becomes "unnamed", a contact of ``""`` becomes "not said
    how to reach them yet" — rather than the caller special-casing ``None``.
    """

    server_name: str = ""
    operator_name: str = ""
    contact_email: str = ""
    contact_url: str = ""
    # The administrator's one-line description of their server — "for a few
    # groups of friends" — shown on the front door (PUB-11). One line of the
    # administrator's own words, like privacy_words: nothing derived, nothing
    # about a campaign, and never a default the product speaks on an
    # administrator's behalf (#728).
    blurb: str = ""
    privacy_words: str = ""
    show_numbers: bool = True

    def as_dict(self) -> dict:
        return {
            "server_name": self.server_name,
            "operator_name": self.operator_name,
            "contact_email": self.contact_email,
            "contact_url": self.contact_url,
            "blurb": self.blurb,
            "privacy_words": self.privacy_words,
            "show_numbers": self.show_numbers,
        }


async def get_site_about(db: AsyncSession) -> SiteAbout:
    """The published "About this server" record; every string empty if unset."""
    value = await get_setting(db, KEY_SITE_ABOUT) or {}
    return SiteAbout(
        server_name=str(value.get("server_name") or "").strip(),
        operator_name=str(value.get("operator_name") or "").strip(),
        contact_email=str(value.get("contact_email") or "").strip(),
        contact_url=str(value.get("contact_url") or "").strip(),
        blurb=str(value.get("blurb") or "").strip(),
        privacy_words=str(value.get("privacy_words") or "").strip(),
        show_numbers=bool(value.get("show_numbers", True)),
    )


async def set_site_about(db: AsyncSession, about: SiteAbout) -> None:
    """Publish (or reset toward defaults with a fresh ``SiteAbout()``) the
    "About this server" record."""
    await set_setting(db, KEY_SITE_ABOUT, about.as_dict())


# D56 (#729, `IS-382`): who a GM's "Add someone" / "Attach to an account"
# search can find.
MEMBER_SEARCH_SCOPE_ANYONE = "anyone"
MEMBER_SEARCH_SCOPE_PLAYED_WITH = "played_with"


async def get_member_search_scope(db: AsyncSession) -> str:
    """ "anyone" or "played_with" (D56); "anyone" — today's behaviour — if
    never configured.
    """
    value = await get_setting(db, KEY_MEMBER_SEARCH_SCOPE) or {}
    scope = value.get("scope")
    if scope == MEMBER_SEARCH_SCOPE_PLAYED_WITH:
        return MEMBER_SEARCH_SCOPE_PLAYED_WITH
    return MEMBER_SEARCH_SCOPE_ANYONE


async def set_member_search_scope(db: AsyncSession, scope: str) -> str:
    """Write D56's setting (lane 9, ADMIN-1). Refused for anything but the
    two known values, so a bad request can never leave the setting holding
    something ``get_member_search_scope`` would silently normalise away."""
    if scope not in (MEMBER_SEARCH_SCOPE_ANYONE, MEMBER_SEARCH_SCOPE_PLAYED_WITH):
        raise ValueError(f"Unknown member search scope: {scope!r}")
    await set_setting(db, KEY_MEMBER_SEARCH_SCOPE, {"scope": scope})
    return scope


async def _campaign_override(db: AsyncSession, campaign_id, side: str):
    """Return the campaign's row when it overrides *side*, else ``None``.

    *side* is ``"llm"`` or ``"asr"``. Encodes steps 1–3 of the precedence in
    the module docstring, in that order: no campaign in scope, no row (or a
    blank endpoint on this side), or the instance switch off — each of which
    means "use the instance default", and none of which is an error.

    The row is looked up before the switch on purpose. The lookup is one
    primary-key hit and almost always misses, so an instance where nobody uses
    the feature never reads the settings row at all.
    """
    if campaign_id is None:
        return None
    from app.services import campaign_ai_service

    row = await campaign_ai_service.get_row(db, campaign_id)
    if row is None:
        return None
    endpoint = getattr(row, f"{side}_endpoint_url", None)
    if not (endpoint or "").strip():
        return None
    if not await get_allow_campaign_ai_overrides(db):
        return None
    return row


def _normalised_ai_url(raw: str, *, what: str, owner: str) -> str:
    """Normalise an AI endpoint, or return ``""`` with the reason logged.

    Shared by both sides and both scopes so a campaign's URL is held to exactly
    the same policy as the instance's — the SSRF guard is the reason this
    feature can be handed to a non-admin at all. The URL itself is never
    logged: it is user-supplied and may embed credentials. The reason is enough
    to act on.
    """
    try:
        url = normalize_service_url(
            raw,
            allowed_internal_hosts=allowed_ai_internal_hosts(),
            allow_private_ip_targets=settings.allow_private_service_urls,
        )
    except ValueError as exc:
        log.warning(
            "%s %s endpoint is configured but rejected by URL policy (%s); "
            "treating as not configured",
            owner,
            what,
            exc,
        )
        return ""
    if not url:
        log.warning(
            "%s %s endpoint is configured but normalised to an empty URL; "
            "treating as not configured",
            owner,
            what,
        )
    return url


async def get_whisper_config(
    db: AsyncSession, campaign_id=None
) -> WhisperConfig | None:
    """Resolve the transcription config, or None if it is unset or unusable.

    The ASR half of the one-resolver-per-side rule (#128). Pass the campaign
    whose audio is being transcribed and it gets that campaign's provider when
    one is in effect; pass nothing and it is the instance default, unchanged.
    See the module docstring for the full precedence and for why an override
    that *is* in effect never falls back to the instance.
    """
    row = await _campaign_override(db, campaign_id, "asr")
    if row is not None:
        from app.services import campaign_ai_service

        campaign_url = _normalised_ai_url(
            row.asr_endpoint_url or "",
            what="transcription",
            owner=f"Campaign {campaign_id}'s",
        )
        if not campaign_url:
            return None
        return WhisperConfig(
            endpoint_url=campaign_url,
            api_key=campaign_ai_service.decode_api_key(row, "asr_api_key"),
            provider=str(row.asr_provider or ""),
            model=str(row.asr_model or ""),
            campaign_address=True,
        )

    value = await get_setting(db, KEY_WHISPER)
    if not value or not value.get("endpoint_url"):
        return None
    endpoint_url = _normalised_ai_url(
        value["endpoint_url"], what="transcription", owner="The instance's"
    )
    if not endpoint_url:
        return None
    return WhisperConfig(
        endpoint_url=endpoint_url,
        api_key=value.get("api_key", ""),
        provider=str(value.get("provider", "") or ""),
        model=str(value.get("model", "") or ""),
    )


async def get_llm_config(db: AsyncSession, campaign_id=None) -> LLMConfig | None:
    """Resolve the LLM config, or None if it is unset or unusable.

    The LLM half of the one-resolver-per-side rule (#128): pass the campaign the
    work belongs to and it gets that campaign's provider when one is in effect,
    pass nothing and it is the instance default. The precedence — and the rule
    that an override in effect never falls back — is in the module docstring.

    ``None`` means two different things and the caller cannot tell them apart:
    nothing has been configured, or an endpoint *was* configured but fails URL
    policy (malformed, or pointing somewhere this deployment refuses to call).
    The second is a misconfiguration a GM would want to know about, so it is
    logged here — previously the ``ValueError`` was swallowed without trace and
    a typo'd endpoint was indistinguishable from an empty one (#287).

    Prefer ``require_llm_config`` unless you are deliberately treating "not
    configured" as data — see the policy list in the module docstring.
    """
    row = await _campaign_override(db, campaign_id, "llm")
    if row is not None:
        from app.services import campaign_ai_service

        campaign_url = _normalised_ai_url(
            row.llm_endpoint_url or "",
            what="LLM",
            owner=f"Campaign {campaign_id}'s",
        )
        if not campaign_url:
            return None
        campaign_model = str(row.llm_model or "")
        return LLMConfig(
            endpoint_url=campaign_url,
            api_key=campaign_ai_service.decode_api_key(row, "llm_api_key"),
            model=campaign_model,
            context_tokens=resolve_context_tokens(
                row.llm_context_tokens, campaign_model
            ),
            provider=str(row.llm_provider or ""),
            campaign_address=True,
        )

    value = await get_setting(db, KEY_LLM)
    if not value or not value.get("endpoint_url"):
        return None
    endpoint_url = _normalised_ai_url(
        value["endpoint_url"], what="LLM", owner="The instance's"
    )
    if not endpoint_url:
        return None
    model = value.get("model", "")
    return LLMConfig(
        endpoint_url=endpoint_url,
        api_key=value.get("api_key", ""),
        model=model,
        context_tokens=resolve_context_tokens(value.get("context_tokens"), model),
        provider=str(value.get("provider", "") or ""),
    )


async def require_llm_config(db: AsyncSession, campaign_id=None) -> LLMConfig:
    """Return the LLM config, or raise ``LlmNotConfiguredError``.

    The default way to resolve an LLM for a feature that cannot work without
    one. Using this instead of a hand-written ``if cfg is None`` branch means
    the not-configured path is the same everywhere: a typed, non-retryable
    error carrying a message that tells the GM what to do about it.

    Routers may let it surface (FastAPI turns it into a 500, so wrap it in a
    503 where the distinction matters to the client); Celery tasks get
    fail-fast-without-retry for free, because the retry handler special-cases
    this type.

    *campaign_id* is forwarded to ``get_llm_config``. When the campaign's own
    endpoint is the thing that was rejected, the message says so: "set it in
    Admin" is advice a GM cannot act on, and it would send them to an admin who
    has nothing to fix.
    """
    cfg = await get_llm_config(db, campaign_id=campaign_id)
    if cfg is None:
        if campaign_id is not None and await _campaign_override(db, campaign_id, "llm"):
            raise LlmNotConfiguredError(
                "This campaign's own LLM endpoint was rejected. Check it in the "
                "campaign's AI settings."
            )
        raise LlmNotConfiguredError(
            "LLM endpoint not configured. Set it in Admin → AI models."
        )
    return cfg


async def get_bot_api_key(db: AsyncSession) -> str | None:
    """Return the bot API key.

    Checks the database first (set via Admin → AI models).
    Falls back to the BOT_API_KEY environment variable so a co-hosted
    deployment only needs the key set once in .env.
    """
    value = await get_setting(db, KEY_BOT_API_KEY)
    if value and value.get("key"):
        return value["key"]
    return os.environ.get("BOT_API_KEY") or None


async def get_bot_url(db: AsyncSession) -> str:
    """Return the Wayside Table-bot HTTP URL.

    Checks the database first; falls back to the QUESTBOARD_BOT_URL
    environment variable so existing deployments keep working.
    """
    value = await get_setting(db, KEY_BOT_URL)
    if value and value.get("url"):
        try:
            return normalize_service_url(
                value["url"],
                allowed_internal_hosts=allowed_bot_internal_hosts(),
                allow_private_ip_targets=settings.allow_private_service_urls,
            )
        except ValueError:
            return ""
    try:
        return normalize_service_url(
            os.environ.get("QUESTBOARD_BOT_URL", ""),
            allowed_internal_hosts=allowed_bot_internal_hosts(),
            allow_private_ip_targets=settings.allow_private_service_urls,
        )
    except ValueError:
        return ""


def clamp_retention_days(days: int) -> int:
    """*days* held to 1–:data:`MAX_RETENTION_DAYS` (#1587).

    The API refuses more. This is for a number stored before it did: far enough
    past the maximum, the date it works out to doesn't exist.
    """
    return max(1, min(MAX_RETENTION_DAYS, days))


def clamp_retention_months(months: int) -> int:
    """The same for months. See :func:`clamp_retention_days`."""
    return max(1, min(MAX_RETENTION_MONTHS, months))


async def get_audio_trash_retention_days(db: AsyncSession) -> int:
    """Return the grace period (days) before trashed audio is permanently deleted.

    Floored at _MIN_AUDIO_TRASH_RETENTION_DAYS (7) rather than merely defaulted
    to it (#427). Raw audio is the one artefact in this system that cannot be
    regenerated — a transcript can be rebuilt from audio, and audio can be
    rebuilt from nothing — so the grace is a floor in code, not a preference. A
    stored value below it is clamped up, which means a misconfiguration (or a
    row written by an older version) cannot reintroduce same-day loss.

    Falls back to _DEFAULT_AUDIO_TRASH_RETENTION_DAYS (7) if not configured.
    """
    value = await get_setting(db, KEY_AUDIO_TRASH_RETENTION_DAYS)
    if value and isinstance(value.get("days"), int):
        return max(_MIN_AUDIO_TRASH_RETENTION_DAYS, clamp_retention_days(value["days"]))
    return max(_MIN_AUDIO_TRASH_RETENTION_DAYS, _DEFAULT_AUDIO_TRASH_RETENTION_DAYS)


async def get_trash_retention_days(db: AsyncSession) -> int:
    """Grace period (days) before soft-deleted records are purged (#408).

    Floored the same way as the audio trash, and for a related reason: a wiki
    entry carries its whole edit history, which the old hard delete destroyed
    in the same statement. Regenerating that is not merely expensive, it is
    impossible — nobody can reconstruct months of edits. So the window is a
    floor in code rather than a preference, and a stored value below it is
    clamped up instead of honoured.
    """
    value = await get_setting(db, KEY_TRASH_RETENTION_DAYS)
    if value and isinstance(value.get("days"), int):
        return max(_MIN_TRASH_RETENTION_DAYS, clamp_retention_days(value["days"]))
    return max(_MIN_TRASH_RETENTION_DAYS, _DEFAULT_TRASH_RETENTION_DAYS)


def clamp_campaign_import_limit_mb(mb: int) -> int:
    """*mb* held to the range an import limit may take."""
    return max(MIN_CAMPAIGN_IMPORT_LIMIT_MB, min(MAX_CAMPAIGN_IMPORT_LIMIT_MB, mb))


async def get_campaign_import_limit_mb(db: AsyncSession) -> int:
    """The largest export file an import takes, in megabytes (#991 part 2).

    1 GB unless an administrator has set it, and held to 100 MB–4 GB in code
    whatever the row says. The floor is what the limit was before it could be
    set, so no setting makes an export that used to import too large. The
    ceiling is what one request can reasonably carry: the file is spooled to
    disk while it uploads and read from there, so it is disk and time that
    run out, not memory, and past 4 GB it is both.

    The same number bounds what the archive may unpack to in total.
    """
    value = await get_setting(db, KEY_CAMPAIGN_IMPORT_LIMIT)
    mb = value.get("mb") if value else None
    # ``True`` is an ``int`` to Python and never a size.
    if isinstance(mb, int) and not isinstance(mb, bool):
        return clamp_campaign_import_limit_mb(mb)
    return DEFAULT_CAMPAIGN_IMPORT_LIMIT_MB


async def get_campaign_import_limit_bytes(db: AsyncSession) -> int:
    """:func:`get_campaign_import_limit_mb`, in bytes."""
    return await get_campaign_import_limit_mb(db) * 1024 * 1024


async def get_audit_log_retention_years(db: AsyncSession) -> int:
    """Return how many years of audit_logs rows to keep before pruning.

    Falls back to _DEFAULT_AUDIT_LOG_RETENTION_YEARS (2) if not configured.
    Clamped to [1, 2] regardless of what is stored, so an out-of-range value
    written by an older/newer version can never widen or shrink the window
    unexpectedly.
    """
    value = await get_setting(db, KEY_AUDIT_LOG_RETENTION_YEARS)
    if value and isinstance(value.get("years"), int):
        return min(max(1, value["years"]), 2)
    return _DEFAULT_AUDIT_LOG_RETENTION_YEARS


# ── What a hosted instance charges (#642, D49, D71) ───────────────────────────


@dataclass
class PlanPricing:
    """Every price the plan page shows, in one place.

    D71: the numbers are **never typed twice**. They are set in Admin → Plans
    & entitlements (IS-398, lane 7) and read here; the page renders what it is
    given and the provider charges the same figures. The defaults below are
    D49's provisional ones — $4 a month a slot, $1 for 60 credits, 60 credits
    an hour of recording — and they are only ever seen on an instance whose
    operator has not set anything, which today is every instance, all of them
    self-hosted and therefore never asking.
    """

    slot_price_monthly: float
    credit_block_price: float
    credit_block_size: int
    credits_per_hour: int


_DEFAULT_PLAN_PRICING = PlanPricing(
    slot_price_monthly=4.0,
    credit_block_price=1.0,
    credit_block_size=60,
    credits_per_hour=60,
)


async def get_plan_pricing(db: AsyncSession) -> PlanPricing:
    """The hosted prices, with D49's provisional defaults for anything unset.

    Field by field rather than all-or-nothing: an operator who has set only the
    slot price should not silently lose the rest to a default, and a row
    written by an older version that lacks a field should not fail a page.
    Non-numeric or non-positive values fall back too — a price of zero is much
    more likely to be a broken row than a decision.
    """
    stored = await get_setting(db, KEY_PLAN_PRICING) or {}

    def _num(key: str, cast, fallback):
        value = stored.get(key)
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            return fallback
        value = cast(value)
        return value if value > 0 else fallback

    return PlanPricing(
        slot_price_monthly=_num(
            "slot_price_monthly", float, _DEFAULT_PLAN_PRICING.slot_price_monthly
        ),
        credit_block_price=_num(
            "credit_block_price", float, _DEFAULT_PLAN_PRICING.credit_block_price
        ),
        credit_block_size=_num(
            "credit_block_size", int, _DEFAULT_PLAN_PRICING.credit_block_size
        ),
        credits_per_hour=_num(
            "credits_per_hour", int, _DEFAULT_PLAN_PRICING.credits_per_hour
        ),
    )


async def set_plan_pricing(db: AsyncSession, pricing: PlanPricing) -> PlanPricing:
    """Write every price the plan page shows (A7, D144).

    Hosted only — the router refuses with ``NotHostedError`` before this is
    ever called, the same convention ``entitlement_service`` uses everywhere
    else, so a self-hosted instance never accumulates a price nobody reads.
    All four fields are written together: D71's whole point is that these
    numbers are set in one place, and a partial write here would reintroduce
    the "which of the two is real" question it exists to rule out.
    """
    await set_setting(
        db,
        KEY_PLAN_PRICING,
        {
            "slot_price_monthly": pricing.slot_price_monthly,
            "credit_block_price": pricing.credit_block_price,
            "credit_block_size": pricing.credit_block_size,
            "credits_per_hour": pricing.credits_per_hour,
        },
    )
    return pricing


# ── Data retention policy (issue #119) ─────────────────────────────────────────


@dataclass
class RetentionPolicy:
    """Resolved instance retention posture: the default, and the cap (D24).

    The first four fields are the **default** every campaign starts from. The
    ``max_*`` four are the **absolute cap** no campaign may pass, and they
    default to "no cap" so an instance that has never set one is described
    exactly as it behaves. ``max_audio_days`` / ``max_transcript_months`` are
    ``None`` whenever the capping mode carries no number.
    """

    audio_mode: str
    audio_days: int
    transcript_mode: str
    transcript_months: int
    max_audio_mode: str = AUDIO_RETENTION_RETAIN_INDEFINITELY
    max_audio_days: int | None = None
    max_transcript_mode: str = TRANSCRIPT_RETENTION_RETAIN_INDEFINITELY
    max_transcript_months: int | None = None


def _parse_audio_cap(stored: dict) -> tuple[str, int | None]:
    """Read the audio cap out of the stored blob, erring towards no cap.

    Note this errs in the **opposite** direction to the default beside it. A
    malformed default falls back to the built-in default so a bad row cannot
    widen retention; a malformed *cap* falls back to ``retain_indefinitely``,
    because a cap nobody can read must not be allowed to start deleting audio
    on a guess. Both choices are the non-destructive one for the thing they
    govern.
    """
    raw_mode = stored.get("max_mode")
    if raw_mode is None:
        return AUDIO_RETENTION_RETAIN_INDEFINITELY, None
    mode = normalise_audio_retention_mode(raw_mode)
    if mode is None:
        log.warning(
            "audio_retention_policy has an unreadable cap mode (%r); reading it "
            "as no cap. Set it again in Admin -> Recording & retention.",
            raw_mode,
        )
        return AUDIO_RETENTION_RETAIN_INDEFINITELY, None
    if mode != AUDIO_RETENTION_RETAIN_DAYS:
        return mode, None
    raw_days = stored.get("max_days")
    if not isinstance(raw_days, int) or isinstance(raw_days, bool) or raw_days < 1:
        log.warning(
            "audio_retention_policy caps at retain_days with no usable day "
            "count (%r); reading it as no cap.",
            raw_days,
        )
        return AUDIO_RETENTION_RETAIN_INDEFINITELY, None
    return mode, clamp_retention_days(raw_days)


def _parse_transcript_cap(stored: dict) -> tuple[str, int | None]:
    """The same for transcripts. See :func:`_parse_audio_cap`."""
    raw_mode = stored.get("max_mode")
    if raw_mode is None:
        return TRANSCRIPT_RETENTION_RETAIN_INDEFINITELY, None
    if raw_mode not in TRANSCRIPT_RETENTION_MODES:
        log.warning(
            "transcript_retention_policy has an unreadable cap mode (%r); "
            "reading it as no cap.",
            raw_mode,
        )
        return TRANSCRIPT_RETENTION_RETAIN_INDEFINITELY, None
    if raw_mode != TRANSCRIPT_RETENTION_RETAIN_MONTHS:
        return raw_mode, None
    raw_months = stored.get("max_months")
    if (
        not isinstance(raw_months, int)
        or isinstance(raw_months, bool)
        or raw_months < 1
    ):
        log.warning(
            "transcript_retention_policy caps at retain_months with no usable "
            "month count (%r); reading it as no cap.",
            raw_months,
        )
        return TRANSCRIPT_RETENTION_RETAIN_INDEFINITELY, None
    return raw_mode, clamp_retention_months(raw_months)


async def get_retention_defaults(db: AsyncSession) -> RetentionPolicy:
    """Return the instance-level default retention policy, and its cap (D24).

    Any stored value with an unrecognised mode or non-int quantity falls back to
    the built-in default, so a malformed row can never widen/disable retention
    unexpectedly. ``audio_days`` / ``transcript_months`` are clamped to >= 1.

    The cap is read from ``max_mode`` / ``max_days`` (``max_months``) inside the
    same two JSON blobs — new keys, so there is nothing to migrate — and an
    absent one reads as ``retain_indefinitely``, which is no cap.

    The default is returned **as stored**, not narrowed to the cap: the only
    writer refuses a default above its own cap, and silently reporting a
    different number than an administrator typed is exactly what D24 says not
    to do. What gets narrowed is the *effective* policy, in
    :func:`get_effective_retention`, which is what actually deletes.
    """
    audio = await get_setting(db, KEY_AUDIO_RETENTION_POLICY) or {}
    transcript = await get_setting(db, KEY_TRANSCRIPT_RETENTION_POLICY) or {}

    audio_mode = normalise_audio_retention_mode(audio.get("mode"))
    if audio_mode is None:
        audio_mode = _DEFAULT_AUDIO_RETENTION_MODE
    raw_days = audio.get("days")
    audio_days = (
        clamp_retention_days(raw_days)
        if isinstance(raw_days, int)
        else _DEFAULT_AUDIO_RETENTION_DAYS
    )

    transcript_mode = transcript.get("mode")
    if transcript_mode not in TRANSCRIPT_RETENTION_MODES:
        transcript_mode = _DEFAULT_TRANSCRIPT_RETENTION_MODE
    raw_months = transcript.get("months")
    transcript_months = (
        clamp_retention_months(raw_months)
        if isinstance(raw_months, int)
        else _DEFAULT_TRANSCRIPT_RETENTION_MONTHS
    )

    max_audio_mode, max_audio_days = _parse_audio_cap(audio)
    max_transcript_mode, max_transcript_months = _parse_transcript_cap(transcript)

    return RetentionPolicy(
        audio_mode=audio_mode,
        audio_days=audio_days,
        transcript_mode=transcript_mode,
        transcript_months=transcript_months,
        max_audio_mode=max_audio_mode,
        max_audio_days=max_audio_days,
        max_transcript_mode=max_transcript_mode,
        max_transcript_months=max_transcript_months,
    )


def check_retention_defaults(policy: RetentionPolicy) -> None:
    """Raise :class:`ValueError`, with a sentence, for a mode that doesn't exist
    or one that counts days or months and has no number (#1591)."""
    for what, mode, number, counted, known in (
        (
            "recordings",
            normalise_audio_retention_mode(policy.audio_mode),
            policy.audio_days,
            AUDIO_RETENTION_RETAIN_DAYS,
            AUDIO_RETENTION_MODES,
        ),
        (
            "recordings",
            normalise_audio_retention_mode(policy.max_audio_mode),
            policy.max_audio_days,
            AUDIO_RETENTION_RETAIN_DAYS,
            AUDIO_RETENTION_MODES,
        ),
        (
            "transcripts",
            policy.transcript_mode,
            policy.transcript_months,
            TRANSCRIPT_RETENTION_RETAIN_MONTHS,
            TRANSCRIPT_RETENTION_MODES,
        ),
        (
            "transcripts",
            policy.max_transcript_mode,
            policy.max_transcript_months,
            TRANSCRIPT_RETENTION_RETAIN_MONTHS,
            TRANSCRIPT_RETENTION_MODES,
        ),
    ):
        if mode not in known:
            raise ValueError(f"Choose how long {what} are kept from the list.")
        if mode == counted and not isinstance(number, int):
            unit = "days" if what == "recordings" else "months"
            raise ValueError(f"Say how many {unit} {what} are kept.")


async def _audio_retention_value(
    db: AsyncSession,
    mode: str,
    days: int,
    max_mode: str | None,
    max_days: int | None,
) -> dict:
    """Validate a proposed audio default + cap and return the blob to store.

    ``max_mode`` of ``None`` means **leave the configured cap alone**, not
    "remove it": the Admin form that predates D24 sends four fields, and an
    older client must not silently clear an administrator's cap by omission.
    That is the same rule ``BackupConfigRequest.remote`` follows (#414).

    A ``max_days`` with no ``max_mode`` is refused rather than guessed at — a
    number on its own does not say what it caps, and this is not a setting to
    infer intent on.
    """
    canonical = normalise_audio_retention_mode(mode)
    if canonical is None:
        raise ValueError(
            f"{mode!r} isn't a way to keep recordings. Choose one of {', '.join(sorted(AUDIO_RETENTION_MODES))}."
        )
    days = max(1, int(days))

    stored = await get_setting(db, KEY_AUDIO_RETENTION_POLICY) or {}
    if max_mode is None:
        if max_days is not None:
            raise ValueError(
                "A cap is a mode and a number: send the capping mode alongside "
                "the number of days."
            )
        cap_stored = "max_mode" in stored
        cap_mode, cap_days = _parse_audio_cap(stored)
    else:
        cap_stored = True
        cap_mode = normalise_audio_retention_mode(max_mode)
        if cap_mode is None:
            raise ValueError(f"Invalid max audio retention mode: {max_mode!r}")
        cap_days = None
        if cap_mode == AUDIO_RETENTION_RETAIN_DAYS:
            if not isinstance(max_days, int) or max_days < 1:
                raise ValueError(
                    "A cap of retain_days needs a day count of at least 1."
                )
            cap_days = max_days

    if compare_audio_retention(canonical, days, cap_mode, cap_days) > 0:
        raise ValueError(
            "A default that keeps recordings "
            f"{describe_audio_retention(canonical, days)} is longer than this "
            "instance's cap, which keeps them "
            f"{describe_audio_retention(cap_mode, cap_days)}. Lower the "
            "default, or raise the cap."
        )

    value: dict = {"mode": canonical, "days": days}
    # An instance that has never set a cap keeps a two-key blob, byte for byte
    # what it has today — the cap only appears once somebody sets one.
    if cap_stored:
        value["max_mode"] = cap_mode
        if cap_days is not None:
            value["max_days"] = cap_days
    return value


async def _transcript_retention_value(
    db: AsyncSession,
    mode: str,
    months: int,
    max_mode: str | None,
    max_months: int | None,
) -> dict:
    """The transcript half. See :func:`_audio_retention_value`."""
    if mode not in TRANSCRIPT_RETENTION_MODES:
        raise ValueError(
            f"{mode!r} isn't a way to keep transcripts. Choose one of {', '.join(sorted(TRANSCRIPT_RETENTION_MODES))}."
        )
    months = max(1, int(months))

    stored = await get_setting(db, KEY_TRANSCRIPT_RETENTION_POLICY) or {}
    if max_mode is None:
        if max_months is not None:
            raise ValueError(
                "A cap is a mode and a number: send the capping mode alongside "
                "the number of months."
            )
        cap_stored = "max_mode" in stored
        cap_mode, cap_months = _parse_transcript_cap(stored)
    else:
        cap_stored = True
        if max_mode not in TRANSCRIPT_RETENTION_MODES:
            raise ValueError(f"Invalid max transcript retention mode: {max_mode!r}")
        cap_mode = max_mode
        cap_months = None
        if cap_mode == TRANSCRIPT_RETENTION_RETAIN_MONTHS:
            if not isinstance(max_months, int) or max_months < 1:
                raise ValueError(
                    "A cap of retain_months needs a month count of at least 1."
                )
            cap_months = max_months

    if compare_transcript_retention(mode, months, cap_mode, cap_months) > 0:
        raise ValueError(
            "A default that keeps transcripts "
            f"{describe_transcript_retention(mode, months)} is longer than this "
            "instance's cap, which keeps them "
            f"{describe_transcript_retention(cap_mode, cap_months)}. Lower the "
            "default, or raise the cap."
        )

    value: dict = {"mode": mode, "months": months}
    if cap_stored:
        value["max_mode"] = cap_mode
        if cap_months is not None:
            value["max_months"] = cap_months
    return value


async def set_retention_defaults(
    db: AsyncSession,
    *,
    audio_mode: str,
    audio_days: int,
    transcript_mode: str,
    transcript_months: int,
    max_audio_mode: str | None = None,
    max_audio_days: int | None = None,
    max_transcript_mode: str | None = None,
    max_transcript_months: int | None = None,
) -> None:
    """Write both halves of the instance policy, validating before writing either.

    The two sides live in two ``app_settings`` rows and ``set_setting`` commits
    each one, so validating as it goes would let a refused transcript default
    leave a *saved* audio default behind — half of an administrator's decision
    about how long people's voices are kept, with an error message that reads
    as though nothing was saved. Both sides are resolved first; by the time
    anything is written, neither can fail on policy grounds.
    """
    audio_value = await _audio_retention_value(
        db, audio_mode, audio_days, max_audio_mode, max_audio_days
    )
    transcript_value = await _transcript_retention_value(
        db,
        transcript_mode,
        transcript_months,
        max_transcript_mode,
        max_transcript_months,
    )
    await set_setting(db, KEY_AUDIO_RETENTION_POLICY, audio_value)
    await set_setting(db, KEY_TRANSCRIPT_RETENTION_POLICY, transcript_value)


def resolve_retention_overrides(
    defaults: RetentionPolicy,
    audio_mode,
    audio_days,
    transcript_mode,
    transcript_months,
) -> dict:
    """Lay per-campaign overrides over *defaults*, **without** the cap.

    Pure, and deliberately unclamped. Two callers need the same answer from
    the same four nullable columns and then do different things with it:
    :func:`get_effective_retention` clamps it, because that is what the sweep
    obeys, while ``campaign_service.update_campaign`` compares it to the cap to
    decide whether to refuse the write. Resolving "null inherits, a value wins"
    in two places is how a form comes to accept a setting the sweep then
    narrows without saying so.
    """
    resolved_audio_mode = normalise_audio_retention_mode(audio_mode)
    if resolved_audio_mode is None:
        resolved_audio_mode = defaults.audio_mode
    resolved_audio_days = (
        clamp_retention_days(audio_days)
        if isinstance(audio_days, int)
        else defaults.audio_days
    )

    resolved_transcript_mode = transcript_mode
    if resolved_transcript_mode not in TRANSCRIPT_RETENTION_MODES:
        resolved_transcript_mode = defaults.transcript_mode
    resolved_transcript_months = (
        clamp_retention_months(transcript_months)
        if isinstance(transcript_months, int)
        else defaults.transcript_months
    )

    return {
        "audio_mode": resolved_audio_mode,
        "audio_days": resolved_audio_days,
        "transcript_mode": resolved_transcript_mode,
        "transcript_months": resolved_transcript_months,
    }


async def get_effective_retention(db: AsyncSession, campaign) -> dict:
    """Resolve the effective retention policy for a campaign, capped (D24).

    A non-null per-campaign override wins on a per-field basis; a null field
    inherits the instance default. ``campaign`` may be ``None`` (e.g. an
    orphaned session), in which case the instance defaults apply.

    Then the result is **narrowed to the instance cap**, and this is the clamp
    that matters: every consumer that deletes anything reads its policy from
    here — the approval path in ``app.routers.sessions``, and the nightly
    ``enforce_retention`` sweep — so a campaign whose stored override outlives
    a cap set after it was written is swept at the cap.

    The campaign row is **not** rewritten. Such rows certainly exist, because
    no cap existed before D24, and the GM's stated preference is worth keeping
    for the day an administrator raises the cap again. Migrating them would
    also mean writing a number a GM never chose into their settings form.

    Returns a dict with keys ``audio_mode``, ``audio_days``,
    ``audio_cap_days``, ``transcript_mode``, ``transcript_months``.
    """
    defaults = await get_retention_defaults(db)
    return effective_retention_from(
        defaults,
        campaign.audio_retention_mode if campaign is not None else None,
        campaign.audio_retention_days if campaign is not None else None,
        campaign.transcript_retention_mode if campaign is not None else None,
        campaign.transcript_retention_months if campaign is not None else None,
    )


def effective_retention_from(
    defaults: RetentionPolicy,
    audio_mode,
    audio_days,
    transcript_mode,
    transcript_months,
) -> dict:
    """The policy the sweep would obey if a campaign held these four columns.

    The pure half of :func:`get_effective_retention` — resolve, then clamp —
    split out so the retention preview (#778) can ask about a pair a GM has
    typed and not saved without a second copy of either step. A preview that
    resolved or clamped differently from the sweep would describe a deletion
    that is not the one that happens.
    """
    resolved = resolve_retention_overrides(
        defaults, audio_mode, audio_days, transcript_mode, transcript_months
    )

    audio_mode, audio_days = clamp_audio_retention(
        resolved["audio_mode"],
        resolved["audio_days"],
        defaults.max_audio_mode,
        defaults.max_audio_days,
    )
    transcript_mode, transcript_months = clamp_transcript_retention(
        resolved["transcript_mode"],
        resolved["transcript_months"],
        defaults.max_transcript_mode,
        defaults.max_transcript_months,
    )

    return {
        "audio_mode": audio_mode,
        "audio_days": audio_days,
        "audio_cap_days": audio_cap_days(
            defaults.max_audio_mode, defaults.max_audio_days
        ),
        "transcript_mode": transcript_mode,
        "transcript_months": transcript_months,
    }


@dataclass
class BackupConfig:
    enabled: bool
    destination_path: str
    retention_count: int
    # rclone destination for the off-host copy, or "" for local-only (#414).
    # A dump on the same host it backs up survives none of the failures that
    # actually destroy an instance.
    remote: str = ""
    # Snapshot the audio volume alongside the dump. Off by default, unlike
    # `enabled` — see get_backup_config.
    include_audio: bool = False
    # Snapshot the uploaded-media volume alongside the dump (#795, IS-396,
    # A6). **On** by default, unlike `include_audio` — see get_backup_config
    # for why the two defaults differ.
    include_media: bool = True


async def scheduled_backups_are_on(db: AsyncSession) -> bool:
    """``get_backup_config``'s ``enabled``, without reading the rest.

    The rest can be refused (a destination outside the backup root), and the
    nightly run has to know it was wanted before it can record that it failed.
    """
    value = await get_setting(db, KEY_BACKUP_CONFIG) or {}
    return bool(value.get("enabled", _DEFAULT_BACKUP_ENABLED))


async def get_backup_config(db: AsyncSession) -> BackupConfig:
    """Return the database backup configuration, with defaults if not set.

    **Enabled by default since #414.** It shipped off, and the consequence was
    not theoretical: production ran for months with `backup_logs` empty and not
    one scheduled dump ever taken. Every dump that existed had been made by
    hand, during an incident, by someone who already knew to.

    A backup an operator has to discover and switch on is a backup most
    instances will not have. Off is the wrong default for the one feature whose
    entire purpose is to be there before anyone thinks to want it — so an
    install now takes a nightly dump unless it is deliberately turned off,
    rather than only if someone found the setting.

    An explicitly-stored ``enabled: false`` is still honoured; this changes the
    default, not the operator's choice.

    ``include_audio`` deliberately does **not** get the same treatment, and the
    difference is disk. Enabling dumps by default costs a few megabytes a night
    on any instance; enabling audio snapshots by default could multiply an
    existing install's storage on the next upgrade, and a full volume breaks
    the database backups too — turning a durability feature into the outage it
    was meant to prevent. It also buys nothing on its own: a tar of the audio
    volume written *to the same host* protects against no failure the volume
    itself doesn't already survive. It is worth its cost only alongside
    ``remote``, which is a deliberate act of configuration either way.

    ``include_media`` (A6, #795, IS-396) gets the opposite default, and the
    reasoning is the mirror image of the paragraph above: uploaded media is
    product content a GM or a player put there deliberately (a scene's image,
    a handout), not an incidental recording, and it is small next to a
    campaign's audio. Losing it silently to an unbacked-up volume is a worse
    surprise than the extra disk a snapshot costs, so this one ships on.
    """
    value = await get_setting(db, KEY_BACKUP_CONFIG)
    if not value:
        return BackupConfig(
            enabled=_DEFAULT_BACKUP_ENABLED,
            destination_path=".",
            retention_count=_DEFAULT_BACKUP_RETENTION_COUNT,
            remote="",
            include_audio=False,
            include_media=True,
        )
    return BackupConfig(
        enabled=bool(value.get("enabled", _DEFAULT_BACKUP_ENABLED)),
        destination_path=normalize_backup_destination(
            value.get("destination_path", _DEFAULT_BACKUP_DESTINATION)
        ),
        retention_count=int(
            value.get("retention_count", _DEFAULT_BACKUP_RETENTION_COUNT)
        ),
        # Stored values are read leniently: an install that predates #414's
        # off-host support has neither key, and must keep working unchanged.
        remote=str(value.get("remote", "") or ""),
        include_audio=bool(value.get("include_audio", False)),
        include_media=bool(value.get("include_media", True)),
    )


async def get_lore_pipeline_mode(db: AsyncSession) -> str:
    """Return 'multi_pass' (default) or 'single_pass' based on admin setting."""
    value = await get_setting(db, KEY_LORE_PIPELINE_MODE)
    if value and value.get("mode") == LORE_PIPELINE_SINGLE_PASS:
        return LORE_PIPELINE_SINGLE_PASS
    return LORE_PIPELINE_MULTI_PASS


async def get_summarisation_mode(db: AsyncSession) -> str:
    """Return 'beats' (default) or 'prose' based on admin setting (#334).

    Defaults to the verified path. An operator has to choose the unverified one
    deliberately, and the setting's description says what they are giving up.
    """
    value = await get_setting(db, KEY_SUMMARISATION_MODE)
    if value and value.get("mode") == SUMMARISATION_MODE_PROSE:
        return SUMMARISATION_MODE_PROSE
    return SUMMARISATION_MODE_BEATS


@dataclass(frozen=True)
class _ModeSetting:
    choices: tuple[str, str]
    event: str
    description: str


_MODE_SETTINGS = {
    KEY_LORE_PIPELINE_MODE: _ModeSetting(
        choices=(LORE_PIPELINE_MULTI_PASS, LORE_PIPELINE_SINGLE_PASS),
        event="admin.settings.lore_pipeline.updated",
        description="Wiki suggestion pipeline mode updated",
    ),
    KEY_SUMMARISATION_MODE: _ModeSetting(
        choices=(SUMMARISATION_MODE_BEATS, SUMMARISATION_MODE_PROSE),
        event="admin.settings.summarisation.updated",
        description="Summary mode updated",
    ),
}


def mode_refusal(key: str, mode: str) -> str | None:
    """Why *mode* cannot be stored under *key*, or None when it can."""
    choices = _MODE_SETTINGS[key].choices
    if mode in choices:
        return None
    return f"The mode must be “{choices[0]}” or “{choices[1]}”."


async def save_mode(db: AsyncSession, key: str, mode: str, actor_id) -> None:
    """Store one of the two pipeline modes and log it. The caller commits."""
    from app.services import audit_service

    if mode == SUMMARISATION_MODE_PROSE:
        # Loud on purpose. Someone should be able to find out from the logs why
        # a session has no verified beats behind it.
        log.warning(
            "Summarisation mode set to 'prose' — chronology and attribution "
            "will no longer be checked against the transcript (#334)."
        )
    await set_setting(db, key, {"mode": mode}, commit=False)
    await audit_service.log_event(
        db,
        event=_MODE_SETTINGS[key].event,
        description=_MODE_SETTINGS[key].description,
        actor_id=actor_id,
        context={"mode": mode},
    )


@dataclass
class VADConfig:
    enabled: bool
    min_silence_ms: int
    noise_floor_db: int


def _in_range_or_default(raw, limits: tuple[int, int], default: int) -> int:
    try:
        value = int(raw)
    except (TypeError, ValueError):
        return default
    return value if limits[0] <= value <= limits[1] else default


async def get_vad_config(db: AsyncSession) -> VADConfig:
    """Return the VAD silence-trim configuration, with defaults if not set.

    ``enabled`` follows ``VAD_DEFAULT_ENABLED``, which has been **True** since
    #323 — see the reasoning there: with per-speaker tracks correctly spanning
    the whole session, each one is mostly silence, which is Whisper's documented
    worst case for hallucinating phantom speech.

    This docstring said "defaults to False so the transcribe path stays
    byte-identical to the untrimmed behaviour until an admin opts in" long after
    that stopped being true, which is exactly backwards for anyone sizing the
    blast radius of a change to either transcription path.

    A stored number outside its limits reads as the default, because the only
    thing it can do is drop speech (#1679).
    """
    value = await get_setting(db, KEY_VAD) or {}
    enabled = bool(value.get("enabled", VAD_DEFAULT_ENABLED))

    return VADConfig(
        enabled=enabled,
        min_silence_ms=_in_range_or_default(
            value.get("min_silence_ms"),
            VAD_MIN_SILENCE_MS_RANGE,
            VAD_DEFAULT_MIN_SILENCE_MS,
        ),
        noise_floor_db=_in_range_or_default(
            value.get("noise_floor_db"),
            VAD_NOISE_FLOOR_DB_RANGE,
            VAD_DEFAULT_NOISE_FLOOR_DB,
        ),
    )


# ── First-run setup state (#728, PUB-8, D70) ──────────────────────────────────
#
# The happy surprise, worth restating here rather than only in the design doc:
# almost everything the wizard's seven steps write already exists. "You" is a
# confirmation screen over the OIDC callback's own admin bootstrap. "Backups",
# "What is kept" and "Discord" write through the existing admin settings
# endpoints, which already validate, audit and encrypt. "The key" reads
# secrets-health rather than showing SECRET_KEY back (a recorded departure —
# see the lane-2 contract). "The models" drives Instance health's own test
# buttons. None of that needed a new settings path.
#
# What none of it recorded is whether a server has been through the wizard at
# all — so this is the one new setting: which steps are done, which were
# deliberately skipped, and when "Ready" was reached.

SETUP_STEPS: tuple[str, ...] = ("you", "backups", "key", "retention", "ai", "discord")

_SETUP_OUTCOMES = frozenset({"done", "skipped"})


@dataclass
class SetupState:
    """First-run setup progress. Holds no secrets — step ids and a timestamp."""

    done: list[str]
    """Step ids finished, in the order they were (most recently) finished."""

    skipped: list[str]
    """Step ids skipped. D70: the wizard reminds about these, never blocks —
    and this list must be able to empty, or a skip becomes a nag nobody can
    clear (see record_setup_step)."""

    completed_at: str | None
    """ISO-8601 UTC, set when "Ready" is reached. None while unfinished."""


def _sanitised_setup_steps(raw, *, exclude: frozenset[str] = frozenset()) -> list[str]:
    """Known step ids from *raw*, in order, deduplicated, without *exclude*.

    Defensive against a hand-edited or older/newer row: an id outside
    SETUP_STEPS is dropped rather than surfaced as a step the wizard has no
    page for.
    """
    seen: list[str] = []
    for item in raw or []:
        if item in SETUP_STEPS and item not in exclude and item not in seen:
            seen.append(item)
    return seen


async def get_setup_state(db: AsyncSession) -> SetupState:
    """The wizard's own progress — nothing about what each step configured."""
    value = await get_setting(db, KEY_SETUP_STATE) or {}
    completed_at = value.get("completed_at")
    return SetupState(
        done=_sanitised_setup_steps(value.get("done")),
        skipped=_sanitised_setup_steps(value.get("skipped")),
        completed_at=completed_at if isinstance(completed_at, str) else None,
    )


async def record_setup_step(db: AsyncSession, step: str, outcome: str) -> SetupState:
    """Record *step*'s outcome, replacing any earlier outcome for that step.

    Writes nothing but this state. The step's actual settings go through its
    own existing admin endpoint, which already validates, audits and encrypts
    — a second path that wrote settings here would be a second set of rules to
    keep in step with the first.

    An administrator who returns and completes a step they had previously
    skipped must see it leave ``skipped`` — that list has to be able to empty
    (D70), so re-recording moves the step rather than appending a duplicate.

    Raises ``ValueError`` for an unrecognised step id or outcome; routers turn
    that into a 400 rather than a 500 or a silently-ignored write.
    """
    if step not in SETUP_STEPS:
        raise ValueError(f"Setup has no step called {step!r}.")
    if outcome not in _SETUP_OUTCOMES:
        raise ValueError(
            f"A setup step is either 'done' or 'skipped', not {outcome!r}."
        )

    state = await get_setup_state(db)
    done = [s for s in state.done if s != step]
    skipped = [s for s in state.skipped if s != step]
    if outcome == "done":
        done.append(step)
    else:
        skipped.append(step)

    await set_setting(
        db,
        KEY_SETUP_STATE,
        {"done": done, "skipped": skipped, "completed_at": state.completed_at},
    )
    return SetupState(done=done, skipped=skipped, completed_at=state.completed_at)


async def settle_setup_step(db: AsyncSession, step: str) -> None:
    """A skipped step, done afterwards in Admin (R1-8, D108), leaves the list.

    Once setup is finished the wizard is closed — ``record_setup_step`` refuses
    — so what it left skipped is finished in Admin, and the Admin save that
    does the step's work calls this. Without it Admin's list of what was
    skipped could never empty, which is the nag D70 rules out.

    Only a step that is in ``skipped`` moves: a server nobody has set up stays
    untouched, which is what the first-run offer reads as "never set up", and a
    step already done stays done. Writes the state row and nothing else, and
    is called only once the caller's own save has succeeded.
    """
    state = await get_setup_state(db)
    if step not in state.skipped:
        return
    await set_setting(
        db,
        KEY_SETUP_STATE,
        {
            "done": [s for s in state.done if s != step] + [step],
            "skipped": [s for s in state.skipped if s != step],
            "completed_at": state.completed_at,
        },
    )


async def finish_setup(db: AsyncSession) -> SetupState:
    """Mark setup finished. Never refuses because something was skipped — D70:
    an unfinished setup reminds, and never blocks."""
    from datetime import datetime, timezone

    state = await get_setup_state(db)
    completed_at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    await set_setting(
        db,
        KEY_SETUP_STATE,
        {"done": state.done, "skipped": state.skipped, "completed_at": completed_at},
    )
    return SetupState(done=state.done, skipped=state.skipped, completed_at=completed_at)
