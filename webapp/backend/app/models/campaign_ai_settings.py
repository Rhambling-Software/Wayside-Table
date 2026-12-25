"""One campaign's own AI providers, when the instance allows it (#128).

Whisper and the LLM have been instance-global since the beginning: one
``app_settings`` row each, set by an admin, used by every campaign on the box.
That is the right default and it is the wrong *only* option. One Wayside Table
instance routinely hosts several groups who have nothing to do with each other
beyond sharing a host, and "whose OpenAI bill is this" is a question those
groups have to be able to answer separately. It is also the groundwork for a
hosted tier, where the answer must be "the group's own".

## A row is an override, not a configuration

Every column is optional. A campaign with no row, or a row whose
``llm_endpoint_url`` is blank, uses the instance default for that side — which
is the state every existing campaign is in and stays in. The two sides are
independent on purpose: bringing your own LLM key while transcribing on the
instance's bundled Whisper is a normal thing to want, and the reverse (your own
managed ASR, the admin's local llama.cpp) is just as reasonable.

## The admin still holds the switch

Nothing here has any effect unless the instance-level
``allow_campaign_ai_overrides`` setting is on. Turning it off makes every
override on every campaign inert *without deleting anything* — an admin who
discovers their instance is fanning out to a dozen third-party endpoints needs
one switch that stops it, not a data-migration. Turning it back on restores
exactly what each GM had configured.

## Keys are ciphertext at rest

``llm_api_key`` and ``asr_api_key`` hold the output of
:func:`app.crypto.encrypt_secret` — the same AES-256-GCM scheme, under the same
``SECRET_KEY``-derived key, that protects the instance's own secrets. That
matters more here than it does there: these are *other people's* credentials,
sitting in the same ``pg_dump`` as everything else. The API never returns them,
only whether one is set.

The corollary is the one an operator has to know: a database restored onto a
host with a different ``SECRET_KEY`` cannot read them. See
:func:`app.services.campaign_ai_service.decode_api_key` for what happens then,
and why it is not a fallback to the instance's key.
"""

import uuid
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Integer, Text, func
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class CampaignAiSettings(Base):
    """A campaign's per-side AI provider overrides. One row per campaign, at most."""

    __tablename__ = "campaign_ai_settings"

    campaign_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("campaigns.id", ondelete="CASCADE"),
        primary_key=True,
    )
    """Primary key as well as foreign key: a campaign has one override set or
    none, and ``ON DELETE CASCADE`` means a purged campaign takes its GM's
    credentials with it rather than leaving them in the database."""

    # ── LLM side ───────────────────────────────────────────────────────────────
    llm_endpoint_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    """The switch for this side. Blank or NULL means "use the instance's LLM";
    anything else means every LLM call made for this campaign goes here."""

    llm_api_key: Mapped[str | None] = mapped_column(Text, nullable=True)
    """Ciphertext from :func:`app.crypto.encrypt_secret`, never plaintext."""

    llm_model: Mapped[str | None] = mapped_column(Text, nullable=True)
    llm_provider: Mapped[str | None] = mapped_column(Text, nullable=True)
    """Adapter name from ``registry.LLM_PROVIDERS``, or blank to sniff the URL
    exactly as the instance config does."""

    llm_context_tokens: Mapped[int | None] = mapped_column(Integer, nullable=True)
    """Usable window. NULL/0 resolves through the same ``_KNOWN_CONTEXT_TOKENS``
    rule the instance config uses — a GM pointing at their own llama.cpp needs
    this for the same reason an admin does."""

    # ── ASR side ───────────────────────────────────────────────────────────────
    asr_endpoint_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    """The switch for this side, independently of the LLM one."""

    asr_api_key: Mapped[str | None] = mapped_column(Text, nullable=True)
    """Ciphertext, as above."""

    asr_provider: Mapped[str | None] = mapped_column(Text, nullable=True)
    asr_model: Mapped[str | None] = mapped_column(Text, nullable=True)

    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )
    updated_by_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    """Who last changed it. ``SET NULL`` rather than cascade: the campaign's
    providers must not vanish because the GM who typed them in deleted their
    account — the group is still paying that bill."""
