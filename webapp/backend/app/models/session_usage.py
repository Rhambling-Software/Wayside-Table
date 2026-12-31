"""What one processing run of a session actually consumed (#357).

A hosted tier cannot be priced, and a self-hoster cannot size a GPU, from a
projection. The review that started this milestone put a managed stack at
roughly $0.95 a session, dominated by ASR, with a VAD pre-pass worth about 72%
of the audio — every one of those numbers is a guess, because nothing in the
product had ever recorded what a session cost. This table is where the guess
becomes a measurement.

## One row per *run*, not per session

A session can be processed more than once — a retry after a dropped Whisper
connection, an admin reprocess, an erasure regenerate — and every one of those
runs spends real money. Last-write-wins would make three attempts look like one
cheap session, which is precisely backwards: the sessions that cost the most are
the ones that had to be run more than once. So runs are appended, the same call
``summarisation_runs`` made for the same reason (#332), and ``retry_count``
records which attempt this was.

**A failed run is recorded too.** Transcription is the expensive half and it
completes long before most failures do; a run that transcribed three hours of
audio and then fell over in summarisation has already been paid for. Recording
only successes would systematically under-report the cost of exactly the
deployments having trouble.

## Both currencies

``asr_cost_usd`` / ``llm_cost_usd`` are for the managed case and are **list-rate
estimates** (see :mod:`app.services.ai_pricing`) — ``cost_is_estimate`` and
``pricing_as_of`` say so on every row, because a number rendered in dollars is
read as authoritative unless it is visibly labelled otherwise. No bundled
provider reports what it actually billed; if one ever does, it sets
``cost_is_estimate=False`` and the column keeps its meaning.

``asr_seconds`` and ``llm_seconds`` are the self-hosted currency: wall time on
the operator's own hardware, which is what "what does this cost me" means when
there is no invoice. They are recorded for hosted runs too — latency is worth
watching either way — so a deployment that moves from local llama.cpp to a
managed API can compare the two directly.

## Denormalised campaign_id

The rollup this exists to serve is "what does a campaign cost per month", and
joining through ``sessions`` for every row of it is a join for a column that
never changes: a session cannot move between campaigns. Stored here so the
monthly aggregate is one indexed scan.

## Deleted with the session

``ON DELETE CASCADE`` on both foreign keys. Usage rows describe a specific
recording, so they are personal data by association and must not outlive the
thing they describe — an account deletion or a campaign purge that left cost
telemetry behind would be a quiet retention bug. The trade is that historical
rollups change when a campaign is purged, which is the right way round.
"""

import uuid
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    Text,
    text,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base

#: The run produced a transcript and a summary.
USAGE_STATUS_SUCCEEDED = "succeeded"
#: The run raised. It still spent whatever it spent before it did.
USAGE_STATUS_FAILED = "failed"

#: A run that processed a real session.
USAGE_PURPOSE_SESSION = "session"
#: A run of "Test the bot" (D124, D227) — real spend, but not a session.
USAGE_PURPOSE_TEST = "test"

# Any other purpose is the name of an AI feature (``ai_use.Feature``, #1143).


class SessionUsage(Base):
    """One processing run of one session, and what it consumed."""

    __tablename__ = "session_usage"

    #: Not saved, only told to an add-on (``app/addons/events.py``): who owned the
    #: campaign when the run began, and whether a run that failed kept its
    #: transcript.
    began_with_owner = None
    transcript_saved = False

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    session_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("sessions.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    """Set on a ``session`` row only. A recording test is deliberately not a
    session (D227, see ``app.models.recording_test``). ``purpose`` says which this
    row is; the two are pinned together by ``ck_session_usage_purpose_session_id``
    so a reader never has to infer one from the other."""

    recording_test_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("recording_tests.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    """Which test this run belongs to, when it belongs to one. ``SET NULL``,
    not CASCADE: a kept test's results can be deleted by its GM, or swept
    unkept after a day, while its spend stays in the campaign's ledger — the
    whole reason D227 exists. ``purpose`` still reads ``test`` after that, so
    the row keeps being counted and marked even once this goes NULL."""

    purpose: Mapped[str] = mapped_column(
        Text, nullable=False, server_default=text("'session'")
    )
    """``session``, ``test`` (D227), or the AI feature that was used, such as
    ``wiki.draft`` (#1143)."""

    campaign_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("campaigns.id", ondelete="CASCADE"),
        nullable=False,
    )
    """Denormalised from the session so a per-campaign monthly rollup does not
    have to join to get a column that cannot change."""

    by_administrator: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    """An administrator started it from Admin, to help the campaign (#1396)."""

    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    finished_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    wall_clock_seconds: Mapped[float] = mapped_column(
        Float, nullable=False, server_default=text("0")
    )
    """End to end, including the parts that are neither ASR nor LLM.

    Not the sum of the two phase timers: a run also reads WAVs, writes segments
    and commits. The gap between this and ``asr_seconds + llm_seconds`` is what
    the pipeline itself costs, which is worth being able to see separately from
    what the providers cost.
    """

    retry_count: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default="0"
    )
    """Celery's ``self.request.retries`` for this attempt. A session whose rows
    run 0, 1, 2 was paid for three times."""

    audio_seconds_submitted: Mapped[float] = mapped_column(
        Float, nullable=False, server_default=text("0")
    )
    """Total per-speaker audio *before* the VAD pre-pass.

    Summed across tracks, not the wall-clock length of the session: five players
    recorded for three hours is fifteen track-hours, and a managed ASR provider
    bills every one of them.
    """

    audio_seconds_transcribed: Mapped[float] = mapped_column(
        Float, nullable=False, server_default=text("0")
    )
    """What was actually sent to ASR, after VAD trimming. Equal to
    ``audio_seconds_submitted`` when VAD is off, so the reduction is always
    computable and reads as 0% rather than as missing data."""

    asr_provider: Mapped[str | None] = mapped_column(Text, nullable=True)
    """The **resolved** adapter this run used — ``local_whisper`` or ``openai``
    — never the configured string (#502).

    Those differ exactly when the operator left the provider select on "Detect
    from the URL", which is the default and therefore the common case. The
    configured string is then empty, and empty reads as self-hosted, so a
    managed run pointed at Groq was recorded as free compute. What was billed
    is decided by the adapter that ran, so that is what is stored.
    """

    asr_model: Mapped[str | None] = mapped_column(Text, nullable=True)
    """The transcription model actually requested, after per-host defaults.

    Not the configured string either: a blank model on ``api.openai.com``
    resolves to ``whisper-1`` and on Groq to ``whisper-large-v3-turbo``
    (``asr_openai.default_model_for``), and the resolved one is what the
    invoice is for. NULL on the bundled server, which chooses its own model at
    startup and exposes no id to record.
    """

    asr_endpoint_host: Mapped[str | None] = mapped_column(Text, nullable=True)
    """The ``host:port`` this run's transcription went to.

    Stored because the adapter name cannot price the run on its own: ``openai``
    names a *wire shape*, and OpenAI, Groq and a self-hosted compatible server
    all wear it at rates differing by an order of magnitude
    (:data:`~app.services.ai_pricing.ASR_HOURLY_USD` keys on this). It also
    makes the row answer "which endpoint was this?" for a reader, which the
    adapter name alone never could.
    """

    asr_own_keys: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    llm_own_keys: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    """Whether the campaign's own AI settings were used, not the server's."""

    asr_seconds: Mapped[float] = mapped_column(
        Float, nullable=False, server_default=text("0")
    )
    """Wall time of the transcription phase. For a self-hosted Whisper this is
    the GPU time the run occupied."""

    llm_provider: Mapped[str | None] = mapped_column(Text, nullable=True)
    """The resolved adapter name, for the same reason ``asr_provider`` is.

    Usually the meter's, which has always recorded ``capabilities.name``. The
    fallback used on a run that died before its first LLM call did not, and
    that is precisely the run whose provider matters — a failure still costs
    whatever it spent.
    """

    llm_model: Mapped[str | None] = mapped_column(Text, nullable=True)
    llm_endpoint_host: Mapped[str | None] = mapped_column(Text, nullable=True)
    """The ``host:port`` the LLM calls went to.

    Not read by pricing — Anthropic and OpenAI token rates key on the adapter
    and the model, and both adapters speak to one vendor each. It is here so
    the row can be read: ``openai`` against ``api.openai.com`` and ``openai``
    against somebody's own vLLM box are the same string and very different
    bills, and the ASR side of this table learned that lesson the expensive way.
    """

    llm_calls: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    llm_prompt_tokens: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default="0"
    )
    llm_completion_tokens: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default="0"
    )
    llm_cached_tokens: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default="0"
    )
    """Prompt tokens the provider billed at its cached rate.

    Read where the provider reports it — Anthropic's ``cache_read_input_tokens``
    plus ``cache_creation_input_tokens``, OpenAI's
    ``prompt_tokens_details.cached_tokens``. The two spell the *relationship*
    differently as well: OpenAI's ``prompt_tokens`` includes them and
    Anthropic's ``input_tokens`` does not, which ``ai_pricing`` accounts for.
    """

    llm_seconds: Mapped[float] = mapped_column(
        Float, nullable=False, server_default=text("0")
    )
    """Wall time spent inside the metered LLM phases (``usage_meter``)."""

    asr_cost_usd: Mapped[Decimal | None] = mapped_column(Numeric(12, 6), nullable=True)
    llm_cost_usd: Mapped[Decimal | None] = mapped_column(Numeric(12, 6), nullable=True)
    """NULL means "no dollar figure applies", which is the normal state on a
    self-hosted deployment and also what an unknown model gets. It is
    deliberately not 0.00 — free and unpriceable are different claims, and only
    one of them should be summed into a monthly total."""

    cost_is_estimate: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("true")
    )
    """True for anything ``ai_pricing`` computed from published list rates.

    Which is everything today. A provider that returned what it actually charged
    would write False, and the distinction is the reason this is a column rather
    than a constant in the UI.
    """

    pricing_as_of: Mapped[date | None] = mapped_column(Date, nullable=True)
    """The date of the rate table this row's costs were computed from.

    Stored per row, not read from the table at display time: rates change, and a
    figure recomputed against today's prices would silently rewrite what last
    quarter cost. NULL when nothing on the row could be priced.
    """

    status: Mapped[str] = mapped_column(Text, nullable=False)
    """``succeeded`` or ``failed``. Text rather than an enum — see the migration;
    a Postgres enum buys nothing here and costs a migration to extend."""

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        # clock_timestamp(), not now(), for the reason SummarisationRun gives:
        # now() is transaction-start time, so rows written in one transaction
        # tie and "newest first" stops ordering anything.
        server_default=text("clock_timestamp()"),
        nullable=False,
    )

    __table_args__ = (
        # The rollup's access pattern: one campaign, a window of time.
        Index("ix_session_usage_campaign_started", "campaign_id", "started_at"),
        Index("ix_session_usage_started", "started_at"),
        CheckConstraint(
            "(purpose = 'session') = (session_id IS NOT NULL)",
            name="ck_session_usage_purpose_session_id",
        ),
    )

    @property
    def vad_reduction_pct(self) -> float:
        """How much audio the VAD pre-pass removed before ASR saw it, 0-100.

        Derived rather than stored: it is a ratio of two columns on the same
        row, and a stored copy is a third thing that can disagree with them.
        0.0 when VAD is off (the two are equal) or when nothing was submitted,
        which reads correctly as "the pre-pass saved nothing here".
        """
        submitted = float(self.audio_seconds_submitted or 0.0)
        if submitted <= 0:
            return 0.0
        kept = float(self.audio_seconds_transcribed or 0.0)
        return max(0.0, min(100.0, (1.0 - (kept / submitted)) * 100.0))

    @property
    def compute_seconds(self) -> float:
        """ASR + LLM wall time: the self-hosted answer to "what did this cost"."""
        return float(self.asr_seconds or 0.0) + float(self.llm_seconds or 0.0)

    @property
    def est_cost_usd(self) -> Decimal | None:
        """Total estimated spend, or None when nothing on the row is priceable."""
        parts = [c for c in (self.asr_cost_usd, self.llm_cost_usd) if c is not None]
        return sum(parts, Decimal("0")) if parts else None
