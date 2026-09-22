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
KEY_DISCORD_WEBHOOK = "default_discord_webhook"
KEY_BOT_TOKEN = "discord_bot_token"
KEY_WHISPER = "whisper_config"
KEY_LLM = "llm_config"
KEY_BOT_API_KEY = "bot_api_key"
KEY_BOT_URL = "bot_url"
KEY_AUDIO_TRASH_RETENTION_DAYS = "audio_trash_retention_days"
# Grace before soft-deleted records (wiki entries, and campaigns in #405) are
# purged. Separate from the audio trash: they answer different questions and a
# self-hoster short of disk should be able to shorten one without the other.
KEY_TRASH_RETENTION_DAYS = "trash_retention_days"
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

# ── Retention policy modes (issue #119) ────────────────────────────────────────
# Audio (raw per-speaker WAV dir on the audio_temp volume) retention modes.
#
# ``trash_after_processing`` was called ``delete_after_processing`` until #427,
# when it stopped deleting anything. The old name is still accepted on read —
# it is written into app_settings rows and campaigns.audio_retention_mode on
# every install that predates the rename — and is normalised through
# :func:`normalise_audio_retention_mode`. A mode literally named "delete" that
# does not delete is the kind of drift that costs a session, so the stored
# value is migrated on read rather than left to mean two things at once.
AUDIO_RETENTION_TRASH_AFTER_PROCESSING = "trash_after_processing"
AUDIO_RETENTION_RETAIN_DAYS = "retain_days"
AUDIO_RETENTION_RETAIN_INDEFINITELY = "retain_indefinitely"

# Legacy value → canonical value. Read-side only; nothing writes the old name.
_LEGACY_AUDIO_RETENTION_MODES = {
    "delete_after_processing": AUDIO_RETENTION_TRASH_AFTER_PROCESSING,
}

AUDIO_RETENTION_MODES = frozenset(
    {
        AUDIO_RETENTION_TRASH_AFTER_PROCESSING,
        AUDIO_RETENTION_RETAIN_DAYS,
        AUDIO_RETENTION_RETAIN_INDEFINITELY,
    }
)


def normalise_audio_retention_mode(mode):
    """Map a stored audio-retention mode to its canonical name, or ``None``.

    Accepts the legacy ``delete_after_processing`` spelling so an install that
    predates #427 keeps working without a data migration. Returns ``None`` for
    anything unrecognised, which callers treat as "fall back to the default".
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
    KEY_BOT_TOKEN,  # discord bot token
}

_DEFAULT_AUDIO_TRASH_RETENTION_DAYS = 7

# Hard floor on the trash grace, enforced rather than defaulted (#427). See
# get_audio_trash_retention_days.
_MIN_AUDIO_TRASH_RETENTION_DAYS = 7

# Same treatment for soft-deleted records (#408). 30 days by default because
# realising you deleted the wrong wiki entry usually happens the next time
# someone looks for it, which can be a session or two later — a week is the
# right floor for audio you know you just recorded, and too short here.
_MIN_TRASH_RETENTION_DAYS = 7
_DEFAULT_TRASH_RETENTION_DAYS = 30
_DEFAULT_BACKUP_DESTINATION = "/app/backups"
_DEFAULT_BACKUP_RETENTION_COUNT = 5

# Scheduled backups are ON unless an operator turns them off (#414). See
# get_backup_config for why the previous default was wrong.
_DEFAULT_BACKUP_ENABLED = True
_DEFAULT_AUDIT_LOG_RETENTION_YEARS = 2

# Recommended posture: keep transcripts, and move raw audio to the trash once
# it has been processed — where it stays recoverable for the grace period
# rather than being destroyed the instant a transcript exists (#427).
_DEFAULT_AUDIO_RETENTION_MODE = AUDIO_RETENTION_TRASH_AFTER_PROCESSING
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


async def set_setting(db: AsyncSession, key: str, value: dict | None) -> AppSetting:
    """Upsert a key/value setting, encrypting sensitive keys at rest."""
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
    await db.commit()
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

    @property
    def needs_attention(self) -> bool:
        return bool(self.undecryptable)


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
    report (a health endpoint, a test).
    """
    result = await db.execute(
        select(AppSetting).where(AppSetting.key.in_(sorted(_ENCRYPTED_KEYS)))
    )
    rows = list(result.scalars().all())

    audit = EncryptedSettingsAudit(encrypted=[], reencrypted=[], undecryptable=[])
    changed = False

    for row in rows:
        if row.value is None:
            continue

        if not is_encrypted(row.value):
            # Plaintext. The value is readable as-is, so it can be re-encrypted
            # without needing the old key.
            if reencrypt:
                row.value = encrypt_setting(row.value)
                changed = True
                audit.reencrypted.append(row.key)
                log.warning(
                    "Setting %r was stored in PLAINTEXT and has been re-encrypted. "
                    "It was readable in the database and in every backup taken "
                    "until now — rotate this credential.",
                    row.key,
                )
            else:
                audit.reencrypted.append(row.key)
            continue

        try:
            decrypt_setting(row.value)
        except UndecryptableSettingError:
            audit.undecryptable.append(row.key)
            continue
        audit.encrypted.append(row.key)

    if changed:
        await db.commit()

    if audit.undecryptable:
        log.error(
            "%d encrypted setting(s) cannot be decrypted with this SECRET_KEY "
            "and will behave as NOT CONFIGURED: %s. This host's SECRET_KEY "
            "differs from the one that wrote them — most likely a database "
            "restored without its .env. Re-enter these in Admin.",
            len(audit.undecryptable),
            ", ".join(audit.undecryptable),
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


# ``LLMConfig`` itself lives in ``app.providers.llm`` (#484): it is the single
# parameter every generation path takes, and the transport layer cannot import
# from here without a cycle — this module already imports the default window
# from ``llm_service``. Imported at the top and re-exported so the long-standing
# ``settings_service.LLMConfig`` spelling keeps working.


async def get_bot_token(db: AsyncSession) -> str | None:
    """Return the Discord bot token, or None if not set."""
    value = await get_setting(db, KEY_BOT_TOKEN)
    if not value or not value.get("token"):
        return None
    return value["token"]


async def get_allow_campaign_ai_overrides(db: AsyncSession) -> bool:
    """Is a campaign allowed to bring its own AI providers? (#128)

    Off unless an admin has said otherwise. Read on every resolution that has a
    campaign override to consider — and only then, so an instance that has never
    used the feature pays nothing for it.
    """
    value = await get_setting(db, KEY_ALLOW_CAMPAIGN_AI_OVERRIDES)
    return bool((value or {}).get("enabled", False))


@dataclass
class ContentNoticeContact:
    """Where a rightsholder should write about imported content (#555).

    Every field is a string and every field defaults to empty, so "not
    configured" and "configured with nothing in it" are the same value and no
    caller has to handle ``None``. The read endpoint is open to any signed-in
    user, which is the point — a licences page that cannot name a contact is
    not much of a licences page.

    Quest Board neither validates nor uses any of this. It does not send mail
    here, it does not check that the address resolves, and it certainly does
    not decide what a notice arriving at it means. The operator publishes an
    address and answers what arrives.
    """

    name: str = ""
    email: str = ""
    url: str = ""
    postal_address: str = ""
    instructions: str = ""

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
            "LLM endpoint not configured. Set it in Admin → Bot Settings."
        )
    return cfg


async def get_bot_api_key(db: AsyncSession) -> str | None:
    """Return the bot API key.

    Checks the database first (set via Admin → Bot Settings).
    Falls back to the BOT_API_KEY environment variable so a co-hosted
    deployment only needs the key set once in .env.
    """
    value = await get_setting(db, KEY_BOT_API_KEY)
    if value and value.get("key"):
        return value["key"]
    return os.environ.get("BOT_API_KEY") or None


async def get_bot_url(db: AsyncSession) -> str:
    """Return the Questboard-bot HTTP URL.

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
        return max(_MIN_AUDIO_TRASH_RETENTION_DAYS, value["days"])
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
        return max(_MIN_TRASH_RETENTION_DAYS, value["days"])
    return max(_MIN_TRASH_RETENTION_DAYS, _DEFAULT_TRASH_RETENTION_DAYS)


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


# ── Data retention policy (issue #119) ─────────────────────────────────────────


@dataclass
class RetentionPolicy:
    """Resolved instance-default retention posture for audio and transcripts."""

    audio_mode: str
    audio_days: int
    transcript_mode: str
    transcript_months: int


async def get_retention_defaults(db: AsyncSession) -> RetentionPolicy:
    """Return the instance-level default retention policy.

    Any stored value with an unrecognised mode or non-int quantity falls back to
    the built-in default, so a malformed row can never widen/disable retention
    unexpectedly. ``audio_days`` / ``transcript_months`` are clamped to >= 1.
    """
    audio = await get_setting(db, KEY_AUDIO_RETENTION_POLICY) or {}
    transcript = await get_setting(db, KEY_TRANSCRIPT_RETENTION_POLICY) or {}

    audio_mode = normalise_audio_retention_mode(audio.get("mode"))
    if audio_mode is None:
        audio_mode = _DEFAULT_AUDIO_RETENTION_MODE
    raw_days = audio.get("days")
    audio_days = (
        max(1, raw_days) if isinstance(raw_days, int) else _DEFAULT_AUDIO_RETENTION_DAYS
    )

    transcript_mode = transcript.get("mode")
    if transcript_mode not in TRANSCRIPT_RETENTION_MODES:
        transcript_mode = _DEFAULT_TRANSCRIPT_RETENTION_MODE
    raw_months = transcript.get("months")
    transcript_months = (
        max(1, raw_months)
        if isinstance(raw_months, int)
        else _DEFAULT_TRANSCRIPT_RETENTION_MONTHS
    )

    return RetentionPolicy(
        audio_mode=audio_mode,
        audio_days=audio_days,
        transcript_mode=transcript_mode,
        transcript_months=transcript_months,
    )


async def set_audio_retention_policy(db: AsyncSession, mode: str, days: int) -> None:
    """Persist the instance-default audio retention policy.

    The legacy ``delete_after_processing`` spelling is accepted and stored under
    its canonical name, so an older client (or a saved Admin form) cannot write
    the old value back after #427 renamed it.
    """
    canonical = normalise_audio_retention_mode(mode)
    if canonical is None:
        raise ValueError(f"Invalid audio_retention_mode: {mode!r}")
    await set_setting(
        db, KEY_AUDIO_RETENTION_POLICY, {"mode": canonical, "days": max(1, int(days))}
    )


async def set_transcript_retention_policy(
    db: AsyncSession, mode: str, months: int
) -> None:
    """Persist the instance-default transcript retention policy."""
    if mode not in TRANSCRIPT_RETENTION_MODES:
        raise ValueError(f"Invalid transcript_retention_mode: {mode!r}")
    await set_setting(
        db,
        KEY_TRANSCRIPT_RETENTION_POLICY,
        {"mode": mode, "months": max(1, int(months))},
    )


async def get_effective_retention(db: AsyncSession, campaign) -> dict:
    """Resolve the effective retention policy for a campaign.

    A non-null per-campaign override wins on a per-field basis; a null field
    inherits the instance default. ``campaign`` may be ``None`` (e.g. an
    orphaned session), in which case the instance defaults apply verbatim.

    Returns a dict with keys ``audio_mode``, ``audio_days``,
    ``transcript_mode``, ``transcript_months``.
    """
    defaults = await get_retention_defaults(db)
    if campaign is None:
        return {
            "audio_mode": defaults.audio_mode,
            "audio_days": defaults.audio_days,
            "transcript_mode": defaults.transcript_mode,
            "transcript_months": defaults.transcript_months,
        }

    audio_mode = normalise_audio_retention_mode(campaign.audio_retention_mode)
    if audio_mode is None:
        audio_mode = defaults.audio_mode
    audio_days_override = campaign.audio_retention_days
    audio_days = (
        max(1, audio_days_override)
        if isinstance(audio_days_override, int)
        else defaults.audio_days
    )

    transcript_mode = campaign.transcript_retention_mode
    if transcript_mode not in TRANSCRIPT_RETENTION_MODES:
        transcript_mode = defaults.transcript_mode
    transcript_months_override = campaign.transcript_retention_months
    transcript_months = (
        max(1, transcript_months_override)
        if isinstance(transcript_months_override, int)
        else defaults.transcript_months
    )

    return {
        "audio_mode": audio_mode,
        "audio_days": audio_days,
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
    """
    value = await get_setting(db, KEY_BACKUP_CONFIG)
    if not value:
        return BackupConfig(
            enabled=_DEFAULT_BACKUP_ENABLED,
            destination_path=".",
            retention_count=_DEFAULT_BACKUP_RETENTION_COUNT,
            remote="",
            include_audio=False,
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


@dataclass
class VADConfig:
    enabled: bool
    min_silence_ms: int
    noise_floor_db: int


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
    """
    value = await get_setting(db, KEY_VAD) or {}
    enabled = bool(value.get("enabled", VAD_DEFAULT_ENABLED))

    raw_silence = value.get("min_silence_ms", VAD_DEFAULT_MIN_SILENCE_MS)
    try:
        min_silence_ms = max(1, int(raw_silence))
    except (TypeError, ValueError):
        min_silence_ms = VAD_DEFAULT_MIN_SILENCE_MS

    raw_floor = value.get("noise_floor_db", VAD_DEFAULT_NOISE_FLOOR_DB)
    try:
        noise_floor_db = int(raw_floor)
    except (TypeError, ValueError):
        noise_floor_db = VAD_DEFAULT_NOISE_FLOOR_DB

    return VADConfig(
        enabled=enabled,
        min_silence_ms=min_silence_ms,
        noise_floor_db=noise_floor_db,
    )


async def get_discord_webhook_fallback(db: AsyncSession) -> str | None:
    """Return the global Discord webhook URL.

    Checks the database first; falls back to the DEFAULT_DISCORD_WEBHOOK_URL
    environment variable so existing deployments keep working.
    """
    value = await get_setting(db, KEY_DISCORD_WEBHOOK)
    if value and value.get("url"):
        return value["url"]
    return os.environ.get("DEFAULT_DISCORD_WEBHOOK_URL")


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
        raise ValueError(f"Unknown setup step: {step!r}")
    if outcome not in _SETUP_OUTCOMES:
        raise ValueError(f"outcome must be 'done' or 'skipped', got {outcome!r}")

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
