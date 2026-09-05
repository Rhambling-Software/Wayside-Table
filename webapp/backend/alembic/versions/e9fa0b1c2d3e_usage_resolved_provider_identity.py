"""record which endpoint and model a run actually used (#502)

``session_usage`` recorded an ASR *provider* and nothing else about the
transcription side, and the provider it recorded was the configured string. Two
consequences, and this migration is the second one's fix.

The first needs no schema change: an operator who left the provider select on
"Detect from the URL" — the default — stored an empty string, which
``usage_service._is_self_hosted`` reads as the bundled server, so a managed run
against Groq was reported as free compute. That is fixed by storing the
resolved adapter name in the column that already exists.

The second does. ``openai`` is a *wire shape*, not a vendor: OpenAI, Groq and
any compatible self-hosted server all select that one adapter, at hourly rates
differing by ninefold or not existing at all. No rate can be keyed on it. The
host is what names a vendor and the model is what names a rate inside one, so
both are recorded here and ``ai_pricing.ASR_HOURLY_USD`` keys on the pair.

``llm_endpoint_host`` is the same fact for the other side. Pricing does not
read it — the Anthropic and OpenAI token tables key on the adapter and the
model — but a reader of the row cannot otherwise tell ``openai`` at
api.openai.com from ``openai`` at somebody's own gateway, which is the exact
ambiguity that made the ASR column wrong.

All three are additive and nullable. Existing rows read back as NULL, meaning
"this run did not record it", and nothing is backfilled: the endpoint a run six
weeks ago used is not knowable from here, and writing today's configuration
onto it would invent provenance rather than recover it. Those rows keep the
costs they were priced with, under the ``pricing_as_of`` they were priced
under, which is the guarantee that column exists for.

Revision ID: e9fa0b1c2d3e
Revises: c7d8e9fa0b1c
Create Date: 2026-09-05

"""

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision = "e9fa0b1c2d3e"
down_revision = "c7d8e9fa0b1c"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("session_usage", sa.Column("asr_model", sa.Text(), nullable=True))
    op.add_column(
        "session_usage", sa.Column("asr_endpoint_host", sa.Text(), nullable=True)
    )
    op.add_column(
        "session_usage", sa.Column("llm_endpoint_host", sa.Text(), nullable=True)
    )


def downgrade() -> None:
    op.drop_column("session_usage", "llm_endpoint_host")
    op.drop_column("session_usage", "asr_endpoint_host")
    op.drop_column("session_usage", "asr_model")
