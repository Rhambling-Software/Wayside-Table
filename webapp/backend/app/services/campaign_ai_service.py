"""Storage for a campaign's own AI providers (#128).

Row access and key encryption only. The decision of *which* config a given
piece of work runs against — campaign override or instance default — lives in
one place per side in ``settings_service``, deliberately not here: a second
function that could answer "which provider" is how one condition grows eight
behaviours, which is the lesson #287 already paid for.

This module must not import ``settings_service``. The dependency runs the other
way (``settings_service`` reads rows through here), and the router is what
brings the two together for writes.
"""

import logging
import uuid

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.crypto import UndecryptableSettingError, decrypt_secret, encrypt_secret
from app.models.campaign_ai_settings import CampaignAiSettings

log = logging.getLogger(__name__)


async def get_row(
    db: AsyncSession, campaign_id: uuid.UUID
) -> CampaignAiSettings | None:
    """Return this campaign's override row, or ``None`` if it has never set one.

    One primary-key lookup. The resolvers call it on every LLM/ASR resolution
    that has a campaign in scope, so it is deliberately the cheapest query the
    schema can express.
    """
    return await db.scalar(
        select(CampaignAiSettings).where(CampaignAiSettings.campaign_id == campaign_id)
    )


async def delete_row(db: AsyncSession, campaign_id: uuid.UUID) -> bool:
    """Drop this campaign's overrides entirely. Returns whether a row existed."""
    result = await db.execute(
        delete(CampaignAiSettings).where(CampaignAiSettings.campaign_id == campaign_id)
    )
    await db.commit()
    return bool(result.rowcount)


def encode_api_key(plaintext: str) -> str:
    """Ciphertext for storage. Never call ``str()`` on the result and log it."""
    return encrypt_secret(plaintext)


def decode_api_key(row: CampaignAiSettings, field: str) -> str:
    """Decrypt one of the row's key columns, or return ``""`` if unreadable.

    **An unreadable key does not become the instance's key.** The obvious
    alternative — treat the whole override as absent and fall back — would take
    a campaign that deliberately points at its own provider and quietly send its
    transcripts to the admin's instead. That is a privacy change made silently
    on the operator's behalf, which is worse than a failure: the failure is
    visible and reversible, and the group's audio going somewhere they did not
    choose is neither.

    So the endpoint the GM configured is still used, with an empty credential.
    Against a managed provider that is an immediate, legible 401; against a
    self-hosted endpoint that needs no key it is simply correct. Either way the
    error below names the campaign and says what to do.
    """
    try:
        return decrypt_secret(getattr(row, field, None))
    except UndecryptableSettingError:
        _warn_undecryptable_once(row.campaign_id, field)
        return ""


# (campaign_id, field) pairs already reported. Resolution happens on every task
# and every /ask, so without this one broken row fills the log.
_undecryptable_warned: set[tuple[uuid.UUID, str]] = set()


def _warn_undecryptable_once(campaign_id: uuid.UUID, field: str) -> None:
    if (campaign_id, field) in _undecryptable_warned:
        return
    _undecryptable_warned.add((campaign_id, field))
    log.error(
        "Campaign %s has a %s that cannot be decrypted with this SECRET_KEY, so "
        "requests to its configured endpoint will be sent without a credential. "
        "The GM must re-enter it in the campaign's AI settings. This host's "
        "SECRET_KEY differs from the one that wrote the row — usually a database "
        "restored without its .env.",
        campaign_id,
        field,
    )


async def upsert_row(
    db: AsyncSession,
    campaign_id: uuid.UUID,
    *,
    updated_by_id: uuid.UUID | None,
    values: dict,
) -> CampaignAiSettings:
    """Create or update the override row from already-validated *values*.

    *values* holds column names mapped to their final stored form — the caller
    has normalised the URLs, validated the provider names and encrypted the
    keys. Nothing in here inspects a plaintext credential, so nothing in here
    can log one.
    """
    row = await get_row(db, campaign_id)
    if row is None:
        row = CampaignAiSettings(campaign_id=campaign_id)
        db.add(row)
    for column, value in values.items():
        setattr(row, column, value)
    row.updated_by_id = updated_by_id
    await db.commit()
    await db.refresh(row)
    return row
