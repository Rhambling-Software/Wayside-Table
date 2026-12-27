"""Application configuration.

Settings are loaded from environment variables (or a .env file in the
working directory).  pydantic-settings performs type coercion and
validation automatically.  The module exposes a single cached singleton
`settings` that should be imported everywhere.
"""

from dataclasses import dataclass
from functools import lru_cache

from pydantic import Field, ValidationInfo, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# Values shipped in .env.example.  A deployment that copies the template and
# misses one of these must fail to boot rather than run on guessable secrets.
_SECRET_KEY_PLACEHOLDER = "replace-with-openssl-rand-hex-32"
_PLACEHOLDER_DB_PASSWORDS = {"changeme", "changeme_migrate"}
_PLACEHOLDER_BOT_API_KEYS = {"replace-with-openssl-rand-hex-32", "changeme"}

_SECRET_KEY_MIN_LENGTH = 32
_BOT_API_KEY_MIN_LENGTH = 16

_GENERATE_HINT = "Generate one with: openssl rand -hex 32"


# ── AI hardware profile and the timeouts that follow from it (#353) ──────────
#
# Every timeout in the AI pipeline was a module constant chosen against a GPU:
# five minutes for a structured call, ten for prose and for one ASR track. On a
# GPU those are generous. On a CPU-only deployment — the configuration this
# product must stay honest about supporting — they are not budgets, they are
# guillotines: the same summarisation call that finishes in forty seconds on an
# RTX 3090 takes the better part of an hour on eight CPU cores, and a self-
# hoster without a GPU therefore saw not "slow" but "failed", with a recording
# already made and nothing naming the cause.
#
# So the profile is the setting, and the timeouts follow from it. An operator
# who has *measured* their endpoint can still set any of the three directly,
# and an explicit value is then taken as written — see :func:`ai_timeouts`.

AI_PROFILE_AUTO = "auto"
AI_PROFILE_GPU = "gpu"
AI_PROFILE_CPU = "cpu"
AI_PROFILES = (AI_PROFILE_AUTO, AI_PROFILE_GPU, AI_PROFILE_CPU)

#: How much longer everything is allowed to take on the CPU profile.
#:
#: Six, from measurement rather than taste. On the reference hardware a 3B
#: instruct model quantised to Q4_K_M generates at roughly a tenth of what a
#: 9B does on an RTX 3090 (docs/OPERATIONS.md → "Hardware profiles"), but the
#: CPU tier also runs a *smaller* model with a *smaller* window, so the work
#: per call is smaller too. Six is the ratio that covered every call measured
#: on the CPU profile with margin, and it is deliberately a single number:
#: three separately tuned multipliers would be three things to get wrong for
#: one thing to get right.
CPU_TIMEOUT_MULTIPLIER = 6.0

#: The GPU-profile defaults. These are the values the pipeline has always used;
#: naming them here is what lets ``cpu`` scale them and what lets the derived
#: Celery limits below reproduce today's numbers exactly on ``gpu``.
BASE_LLM_TIMEOUT_SECONDS = 300.0
BASE_LLM_PROSE_TIMEOUT_SECONDS = 600.0
BASE_ASR_TIMEOUT_SECONDS = 600.0

#: The Celery time limit on the GPU profile: just above ``max_recording_hours``
#: (6), as #398 chose it. A bound on pathology, not a performance budget.
TASK_TIME_LIMIT_FLOOR_SECONDS = 6 * 3600
#: Grace between the soft limit (which a task can catch and record) and the
#: hard one (the backstop for a task that cannot).
TASK_TIME_LIMIT_GRACE_SECONDS = 600


# ── Which field the campaign's names ride in on (#577) ───────────────────────
#
# The bundled WhisperX server takes the same list of proper nouns two ways, and
# they are not the same mechanism. ``initial_prompt`` is a sentence the decoder
# is told it has just transcribed, so the model conditions on the *style* of the
# list as much as its contents; ``hotwords`` is faster-whisper's dedicated bias
# for exactly this job. Both are declared in ``/health`` and both occupy the
# same slot in the prompt, so exactly one is ever sent (measured: when a request
# carries both, the server honours ``initial_prompt`` and the hotwords have no
# effect at all).
#
# Which is *better* is an empirical question about one deployment's audio, its
# model and its campaign's names, and nothing in here can answer it. So this is
# a switch an operator can flip and then read back off the summarisation runs,
# rather than a decision baked into the adapter — and its default is the
# behaviour every release before this one had.

ASR_VOCABULARY_INITIAL_PROMPT = "initial_prompt"
ASR_VOCABULARY_HOTWORDS = "hotwords"
ASR_VOCABULARY_NONE = "none"
ASR_VOCABULARY_STYLES = (
    ASR_VOCABULARY_INITIAL_PROMPT,
    ASR_VOCABULARY_HOTWORDS,
    ASR_VOCABULARY_NONE,
)


def _database_password(url: str) -> str | None:
    """Return the password component of a SQLAlchemy database URL, if any."""
    from sqlalchemy.engine import make_url

    try:
        return make_url(url).password
    except Exception:
        return None


class Settings(BaseSettings):
    """All application settings, sourced from environment variables.

    See .env.example for required and optional variables.
    """

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        # The AI-profile settings below are spelled QB_* on the wire (they are
        # operational knobs, not part of the app's own vocabulary) while keeping
        # ordinary field names in code. populate_by_name lets a test construct
        # Settings(ai_profile="cpu") without going through the environment.
        populate_by_name=True,
    )

    # ── Application ────────────────────────────────────────────────────────────
    app_url: str = "http://localhost:8000"
    secret_key: str
    invite_code: str = ""
    # "development" unlocks the dev-only email preview (GET
    # /api/dev/email-preview/{kind}, O17, lane 10 #736) — every drawn email,
    # rendered from fixture data, with no send. Nothing else reads this today.
    # Left unset (i.e. not "development") on every real deployment, including
    # dev/staging hosts that carry real users' campaigns (docs/OPERATIONS.md).
    environment: str = "production"

    # ── Database ───────────────────────────────────────────────────────────────
    database_url: str  # postgresql+asyncpg://... (used by the app)
    database_migrate_url: str  # postgresql+asyncpg://... (used by Alembic)

    # ── Redis ──────────────────────────────────────────────────────────────────
    redis_url: str = "redis://redis:6379/0"

    # ── OIDC ───────────────────────────────────────────────────────────────────
    # Needed only when people sign in through a provider (``sign_in`` below).
    oidc_discovery_url: str = ""
    oidc_client_id: str = ""
    oidc_client_secret: str = ""
    oidc_redirect_uri: str = ""
    # What the provider is called on its button: "Sign in with <name>".
    oidc_name: str = ""

    # How people sign in (#1148): "provider", "email" (an emailed code) or
    # "both". Unset is "provider" when the OIDC settings are filled in, so an
    # existing server doesn't change, and "email" when they aren't.
    sign_in: str = ""

    # ── Bot integration ────────────────────────────────────────────────────────
    # URL of the questboard-bot HTTP server. When set, campaigns with guild_id
    # configured will route notifications to the bot instead of the webhook.
    questboard_bot_url: str = ""
    # Shared secret sent as X-Bot-Key in outbound calls from Wayside Table to the bot.
    # In a co-hosted deployment both sides read this from the same .env file.
    bot_api_key: str = ""
    # Self-hosted compatibility flag for outbound bot/AI endpoints. When false,
    # private-network IPs remain blocked to reduce SSRF risk. A campaign's own AI
    # address is also checked by where its name leads (services/guarded_http.py).
    allow_private_service_urls: bool = False
    # Additional trusted single-label hostnames for internal services, comma-separated.
    # Example: "qwen35,whisperbox,botlab"
    trusted_internal_service_hosts: str = ""

    # ── Celery ─────────────────────────────────────────────────────────────────
    celery_broker_url: str = "redis://redis:6379/1"
    celery_result_backend: str = "redis://redis:6379/2"

    # ── Audio pipeline ─────────────────────────────────────────────────────────
    # Shared volume path — must match the bot's AUDIO_TEMP_DIR mount.
    audio_temp_dir: str = "/tmp/questboard-audio"

    # ── Off-host backups ───────────────────────────────────────────────────────
    # Path to an rclone config file, if the operator mounts one (#414). The
    # remote itself is an admin setting; the *credentials* stay here, in
    # rclone's own file, so Wayside Table never becomes another place a storage
    # key can leak from. Blank uses rclone's own defaults, which includes its
    # RCLONE_CONFIG_* environment variables — the natural choice for Compose.
    rclone_config_path: str = ""
    # How long pg_dump may take before the backup is called failed (#1602).
    # Five minutes was not enough for a database with a few years in it.
    backup_dump_timeout_seconds: int = 3600

    # ── Media storage ──────────────────────────────────────────────────────────
    # Filesystem root for uploaded images. Served at MEDIA_URL by the backend.
    media_root: str = "/app/media"
    # URL prefix at which /media/ files are publicly reachable.
    # Must end with a slash. In production this is proxied by nginx.
    media_url: str = "/media/"
    # Maximum upload size in bytes (default 8 MB).
    media_max_upload_bytes: int = 8 * 1024 * 1024
    # A map image is often an Inkarnate or Wonderdraft export, far bigger than
    # any other upload the app takes (lane 8 PR 6, §3.9, W9, D195). Its own
    # cap, separate from media_max_upload_bytes, which every other upload
    # (a page picture, a handout attachment) still uses.
    map_max_upload_bytes: int = 75 * 1024 * 1024
    # Where a campaign's export is held on disk while it is built and sent
    # (#991 part 2). Blank is the system temp directory, which in the
    # container is its own writable layer. The file is anonymous and gone the
    # moment it is closed, but it needs room: an export's size for each
    # export. Point this at a volume when the container's layer is short of
    # space. An uploaded import is not held here since #1054: the worker
    # reads it, so it waits under ``media_root`` (``services/import_jobs``).
    transfer_spool_dir: str = ""

    # ── Session ────────────────────────────────────────────────────────────────
    session_ttl_seconds: int = 8 * 3600  # 8 hours
    metrics_token: str = ""

    # ── Bot event stream ──────────────────────────────────────────────────────
    # How many events the durable bot stream retains (#415). A bot that is down
    # long enough for its unread events to be trimmed loses them outright —
    # there is no catch-up once they are gone.
    #
    # 10,000 was chosen for a single self-hosted group and never revisited for
    # multi-tenant volume, where every tenant's events share this one stream.
    # Sizing it is a deployment question, not a code constant, so it is settable
    # here; `bot_events_trimmed_unread_total` reports whether the value in use
    # is actually big enough rather than leaving it to guesswork.
    bot_events_maxlen: int = 10000

    # ── Provider concurrency caps (#356) ──────────────────────────────────────
    # How many requests Wayside Table will have in flight against the configured
    # LLM / ASR endpoint at once. Unset (the default) uses the figure the
    # provider adapter declares — Ollama 1, llama.cpp 2, the bundled WhisperX
    # server 1, and no cap at all for Anthropic/OpenAI, which police themselves
    # with a published rate limit.
    #
    # These are ops config, deliberately env vars rather than admin settings:
    # the right number is a fact about how the operator started their inference
    # server (`--parallel N`, `OLLAMA_NUM_PARALLEL`, how many ASR replicas sit
    # behind the URL), and it must be knowable before the app can talk to
    # anything. Same reasoning as RESTART_POLICY.
    #
    # 0 or a negative value is treated as unset rather than as "no concurrency
    # at all", which would wedge the pipeline outright; see
    # app.services.provider_slots.resolve_limit.
    qb_llm_concurrency_limit: int | None = None
    qb_asr_concurrency_limit: int | None = None

    # ── AI hardware profile (#353) ────────────────────────────────────────────
    # Which class of hardware the AI providers run on, and therefore how long
    # the pipeline is willing to wait for them. See ai_timeouts() below.
    #
    # Spelled with an explicit ``validation_alias`` rather than a ``qb_``-
    # prefixed field name as the concurrency caps above are. Both reach the same
    # QB_* environment variables; the difference is only whether the prefix is
    # visible at the use site, and these are read through ai_timeouts() where
    # ``settings.ai_profile`` is the clearer half of the sentence.
    #
    # "auto" is the default and means "gpu, unless the last admin preflight
    # said otherwise" — a deployment that has never run one behaves exactly as
    # every release before this did.
    ai_profile: str = Field(default=AI_PROFILE_AUTO, validation_alias="QB_AI_PROFILE")

    # The three long AI timeouts, in seconds. Left unset they are the GPU
    # baselines, scaled by the profile. Set explicitly they are taken as
    # written — an operator who has measured their endpoint is not overruled by
    # a multiplier.
    llm_timeout_seconds: float = Field(
        default=BASE_LLM_TIMEOUT_SECONDS, validation_alias="QB_LLM_TIMEOUT_SECONDS"
    )
    llm_prose_timeout_seconds: float = Field(
        default=BASE_LLM_PROSE_TIMEOUT_SECONDS,
        validation_alias="QB_LLM_PROSE_TIMEOUT_SECONDS",
    )
    asr_timeout_seconds: float = Field(
        default=BASE_ASR_TIMEOUT_SECONDS, validation_alias="QB_ASR_TIMEOUT_SECONDS"
    )

    # ── Room recording (#1541, D392) ───────────────────────────────────────────
    # A voice whose speaker embeddings spread this wide may be several people.
    # From the #1541 calibration: single voices 0.14-0.28, mixed 0.32 and 0.47.
    # An env setting until real rooms are measured.
    room_voice_spread_threshold: float = 0.30

    # ── ASR vocabulary bias (#577) ────────────────────────────────────────────
    # Which field the campaign's proper nouns are sent to the **bundled**
    # WhisperX server in. See the constants above for why this is a switch and
    # not a decision.
    #
    #   hotwords        (default since 4.7.0) — faster-whisper's dedicated
    #                     bias, when the server declares it. On an older image
    #                     that does not, the adapter falls back to
    #                     initial_prompt: quietly when this is the default,
    #                     with a warning when an operator set it on purpose.
    #                     The owner's call on #506's measurement (Q203): on a
    #                     realistic 100-name list hotwords got 89-90% of the
    #                     names right against 80-82% for the prompt.
    #   initial_prompt  — what every release before 4.7.0 sent.
    #   none            — send no vocabulary at all. The control arm of a
    #                     comparison, and genuinely free: the wiki is not even
    #                     queried, because nothing would read the answer.
    #
    # An env var rather than an admin setting for the reason the concurrency
    # caps are: this is an experiment an operator runs across sessions and reads
    # back off `summarisation_runs.vocabulary_style`, not a per-campaign
    # preference. It reaches the bundled adapter only — a managed provider's
    # vocabulary is whatever its own wire shape offers.
    #
    # Spelled with an explicit ``validation_alias`` for the same reason
    # ``ai_profile`` is: it is read through a resolver, where
    # ``settings.asr_vocabulary_style`` is the clearer half of the sentence.
    asr_vocabulary_style: str = Field(
        default=ASR_VOCABULARY_HOTWORDS,
        validation_alias="QB_ASR_VOCABULARY_STYLE",
    )

    # ── Entitlements (#642 phase 1) ───────────────────────────────────────────
    # Which provider answers "what is this person entitled to, and is there
    # anything to pay". ``self_hosted`` is the only one that exists, and the
    # only one every real instance runs today: everything is unlimited and
    # there is no billing at all (D49). A hosted deployment sets this to the
    # provider it runs; ``app.services.entitlement_service`` is where the name
    # is resolved, and an unknown name is a startup-time error there rather
    # than a silently free instance.
    entitlements_provider: str = Field(
        default="self_hosted", validation_alias="QB_ENTITLEMENTS_PROVIDER"
    )

    # ── Add-on (docs/design/add-on-seam.md) ───────────────────────────────────
    # The name of the one add-on this server runs, or empty for none. Named and
    # not loadable, the server doesn't start.
    addon: str = Field(default="", validation_alias="QB_ADDON")

    # ── Error reporting (optional) ────────────────────────────────────────────
    # When set, app/main.py initializes sentry-sdk (with its Celery + FastAPI
    # integrations) at startup. Left empty by default — the app boots and runs
    # identically with no Sentry involvement at all when unset.
    sentry_dsn: str = ""

    # ── Secret strength ────────────────────────────────────────────────────────

    @field_validator("secret_key")
    @classmethod
    def validate_secret_key(cls, v: str) -> str:
        # SECRET_KEY derives the AES-GCM key that encrypts every credential in
        # the settings table (app/crypto.py) and keys the HMACs on emailed and
        # file links. Sessions don't use it: they are random keys in Redis.
        if v.strip() == _SECRET_KEY_PLACEHOLDER:
            raise ValueError(
                f"SECRET_KEY is still the .env.example placeholder. {_GENERATE_HINT}"
            )
        if len(v) < _SECRET_KEY_MIN_LENGTH:
            raise ValueError(
                f"SECRET_KEY must be at least {_SECRET_KEY_MIN_LENGTH} characters. "
                f"{_GENERATE_HINT}"
            )
        return v

    @field_validator("database_url", "database_migrate_url")
    @classmethod
    def validate_database_url(cls, v: str, info: ValidationInfo) -> str:
        password = _database_password(v)
        if password in _PLACEHOLDER_DB_PASSWORDS:
            env_var = (info.field_name or "database_url").upper()
            raise ValueError(
                f"{env_var} still uses the .env.example placeholder password "
                f"'{password}'. Set a strong POSTGRES_PASSWORD / "
                f"POSTGRES_MIGRATE_PASSWORD and update {env_var} to match."
            )
        return v

    @field_validator("ai_profile")
    @classmethod
    def validate_ai_profile(cls, v: str) -> str:
        # Fail at boot rather than silently falling back to "gpu": a typo here
        # is exactly the CPU deployment that would then time out mid-session
        # and have no idea why.
        value = (v or "").strip().lower()
        if value not in AI_PROFILES:
            raise ValueError(
                f"QB_AI_PROFILE must be one of {', '.join(AI_PROFILES)} (got {v!r})"
            )
        return value

    @field_validator("asr_vocabulary_style")
    @classmethod
    def validate_asr_vocabulary_style(cls, v: str) -> str:
        # Fail at boot, like the profile above. A typo here is silent in every
        # other way: the pipeline keeps working, the operator believes their
        # comparison is running, and every run in it is on the default arm.
        value = (v or "").strip().lower()
        if value not in ASR_VOCABULARY_STYLES:
            raise ValueError(
                "QB_ASR_VOCABULARY_STYLE must be one of "
                f"{', '.join(ASR_VOCABULARY_STYLES)} (got {v!r})"
            )
        return value

    @field_validator(
        "llm_timeout_seconds", "llm_prose_timeout_seconds", "asr_timeout_seconds"
    )
    @classmethod
    def validate_ai_timeout(cls, v: float, info: ValidationInfo) -> float:
        if v <= 0:
            env_var = f"QB_{(info.field_name or '').upper()}"
            raise ValueError(f"{env_var} must be greater than zero (got {v!r})")
        return v

    @model_validator(mode="after")
    def validate_sign_in(self) -> "Settings":
        # Fail at boot: a server nobody can sign in to is worse than one that
        # doesn't start and says why.
        given = {
            "OIDC_DISCOVERY_URL": self.oidc_discovery_url,
            "OIDC_CLIENT_ID": self.oidc_client_id,
            "OIDC_CLIENT_SECRET": self.oidc_client_secret,
            "OIDC_REDIRECT_URI": self.oidc_redirect_uri,
        }
        missing = [name for name, value in given.items() if not value.strip()]
        value = self.sign_in.strip().lower()
        if not value:
            value = "email" if len(missing) == len(given) else "provider"
        if value not in ("provider", "email", "both"):
            raise ValueError(
                f"SIGN_IN must be provider, email or both (got {self.sign_in!r})"
            )
        if value != "email" and missing:
            raise ValueError(
                f"Signing in through an identity provider needs {', '.join(missing)}. "
                "Set them, or set SIGN_IN=email."
            )
        self.sign_in = value
        return self

    @property
    def signs_in_with_provider(self) -> bool:
        return self.sign_in in ("provider", "both")

    @property
    def signs_in_with_email(self) -> bool:
        return self.sign_in in ("email", "both")

    @field_validator("bot_api_key")
    @classmethod
    def validate_bot_api_key(cls, v: str) -> str:
        # Empty means "bot not configured": require_bot_auth rejects every
        # request when no key is stored, so this stays fail-closed.
        if not v:
            return v
        if v.strip() in _PLACEHOLDER_BOT_API_KEYS:
            raise ValueError(
                f"BOT_API_KEY is a known placeholder value. {_GENERATE_HINT}"
            )
        if len(v) < _BOT_API_KEY_MIN_LENGTH:
            raise ValueError(
                f"BOT_API_KEY must be at least {_BOT_API_KEY_MIN_LENGTH} characters "
                f"when set. {_GENERATE_HINT}"
            )
        return v


@lru_cache
def get_settings() -> Settings:
    """Return the cached Settings singleton.

    The @lru_cache ensures the .env file is only parsed once per process.
    Call get_settings.cache_clear() in tests to force re-reads.
    """
    return Settings()


# Module-level singleton — import this everywhere instead of calling get_settings().
settings = get_settings()


# ── One function, not scattered lookups (#353) ───────────────────────────────


@dataclass(frozen=True)
class AiTimeouts:
    """Every deadline the AI pipeline works to, resolved together.

    Together on purpose. The values were previously five module constants in
    three files, and they had already drifted: the *prose* transports — the
    longest calls in the product — ran on ``_LLM_TIMEOUT`` (5 min) while the
    constant named ``_PROSE_TIMEOUT`` (10 min) was reached from exactly one
    call site. Nothing could notice, because nothing ever read them side by
    side. One object, resolved in one place, is what makes that visible.
    """

    #: The profile actually in force: ``gpu`` or ``cpu``, never ``auto``.
    profile: str
    #: What ``QB_AI_PROFILE`` says, which may be ``auto``.
    configured_profile: str
    #: What the profile multiplies unset defaults by (1.0 on ``gpu``).
    multiplier: float

    #: Structured/JSON generation — beat extraction, lore, the workbench.
    llm_seconds: float
    #: Long-form prose — session summaries and compose.
    prose_seconds: float
    #: One ASR track.
    asr_seconds: float

    #: Celery's soft limit for the AI tasks, derived (see :func:`task_limits`).
    task_soft_time_limit_seconds: int
    #: Celery's hard limit: the soft limit plus the grace.
    task_time_limit_seconds: int

    def scaled(self, base_seconds: float) -> float:
        """*base_seconds* on the GPU profile, scaled for the one in force.

        For the short timeouts that are not worth their own setting — the admin
        "test connection" button, the monthly provider canary. Both were fixed
        at well under a minute, which on a CPU deployment meant they could only
        ever report failure, and a health check that is always red is a health
        check nobody reads.
        """
        return base_seconds * self.multiplier


# The last profile an admin preflight measured, cached per process.
#
# ``auto`` has to resolve to something without a database read, because it is
# read from inside HTTP transports that have no session and from the Celery
# module at import. So the preflight *pushes* its verdict here when it runs
# (and again at application startup, from the stored result), rather than every
# timeout lookup pulling it.
#
# The consequence, stated plainly: a fresh process is on ``gpu`` timings until
# something calls :func:`set_observed_profile`, and the Celery task limits are
# read once at worker start. A deployment that knows it is CPU-class should
# pin ``QB_AI_PROFILE=cpu`` rather than rely on ``auto`` — which is what the
# admin panel tells the operator to do when it classifies one.
_observed_profile: str | None = None


def set_observed_profile(profile: str | None) -> None:
    """Record what the last preflight measured. Anything else clears it."""
    global _observed_profile
    value = (profile or "").strip().lower()
    _observed_profile = value if value in (AI_PROFILE_GPU, AI_PROFILE_CPU) else None


def observed_profile() -> str | None:
    """The last measured profile, or None if nothing has measured one."""
    return _observed_profile


def resolve_ai_profile(profile: str | None = None) -> str:
    """Turn a configured profile (possibly ``auto``) into ``gpu`` or ``cpu``."""
    configured = (profile or settings.ai_profile or AI_PROFILE_AUTO).strip().lower()
    if configured != AI_PROFILE_AUTO:
        return configured
    return _observed_profile or AI_PROFILE_GPU


def task_limits(*, llm: float, prose: float, asr: float) -> tuple[int, int]:
    """Celery's ``(soft, hard)`` limits for the AI tasks, in seconds.

    Derived from the timeouts rather than configured beside them, because the
    invariant is a relationship and not two numbers: **the task limit must
    never be shorter than the provider calls the task is allowed to make**, or
    Celery kills a run while a request it was legitimately waiting on is still
    inside its own deadline — which reads to the GM as a session that failed
    for no reason.

    The floor is what #398 chose (just above ``max_recording_hours``) and is
    scaled by how much slower this deployment's calls are than the GPU
    baseline. ``max(..., 1.0)`` so a *shortened* timeout can never shrink the
    pathology bound; on the GPU profile the scale is exactly 1.0 and these are
    the same 6 h / 6 h 10 m the product has always used.
    """
    scale = max(
        1.0,
        llm / BASE_LLM_TIMEOUT_SECONDS,
        prose / BASE_LLM_PROSE_TIMEOUT_SECONDS,
        asr / BASE_ASR_TIMEOUT_SECONDS,
    )
    soft = int(TASK_TIME_LIMIT_FLOOR_SECONDS * scale)
    return soft, soft + TASK_TIME_LIMIT_GRACE_SECONDS


def ai_timeouts(profile: str | None = None) -> AiTimeouts:
    """The one place any AI deadline is resolved.

    Pass *profile* to ask "what would this deployment do on cpu?" without
    changing the environment — the preflight and its tests do exactly that.

    An **explicitly set** ``QB_*_TIMEOUT_SECONDS`` is never multiplied. The
    profile scales *defaults*; a value the operator wrote down is a decision
    they have already made, and quietly sextupling it would make the setting
    mean something other than what it says.
    """
    resolved = resolve_ai_profile(profile)
    multiplier = CPU_TIMEOUT_MULTIPLIER if resolved == AI_PROFILE_CPU else 1.0
    explicit = settings.model_fields_set

    def _value(field: str, base: float) -> float:
        if field in explicit:
            return float(getattr(settings, field))
        return base * multiplier

    llm = _value("llm_timeout_seconds", BASE_LLM_TIMEOUT_SECONDS)
    prose = _value("llm_prose_timeout_seconds", BASE_LLM_PROSE_TIMEOUT_SECONDS)
    asr = _value("asr_timeout_seconds", BASE_ASR_TIMEOUT_SECONDS)
    soft, hard = task_limits(llm=llm, prose=prose, asr=asr)

    return AiTimeouts(
        profile=resolved,
        configured_profile=(settings.ai_profile or AI_PROFILE_AUTO),
        multiplier=multiplier,
        llm_seconds=llm,
        prose_seconds=prose,
        asr_seconds=asr,
        task_soft_time_limit_seconds=soft,
        task_time_limit_seconds=hard,
    )
