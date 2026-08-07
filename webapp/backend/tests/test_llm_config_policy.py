"""Resolving "is an LLM configured?" behaves one way, not eight (#287).

The same condition was handled independently at two dozen call sites, and the
``None`` branch drifted into eight different behaviours — some raised, some
logged and returned, one silently produced a worse result. This pins the parts
that are now shared:

* ``require_llm_config`` is the single "the feature needs an LLM" path, and it
  raises the typed, non-retryable error rather than a bare ``RuntimeError``.
* ``get_llm_config`` no longer swallows a rejected endpoint URL without trace —
  a typo'd endpoint used to be indistinguishable from an unconfigured one.
* ``approve_lore_proposal``'s degraded merge says so. Producing a visibly worse
  entry in silence is the failure mode behind #279 and #285.
"""

import logging
import uuid

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.campaign import Campaign
from app.models.lore_entry import LoreEntry, LoreType
from app.models.user import User
from app.services import lore_service, settings_service
from app.services.settings_service import (
    KEY_LLM,
    LlmNotConfiguredError,
    get_llm_config,
    require_llm_config,
    set_setting,
)

# ── require_llm_config ───────────────────────────────────────────────────────


async def test_require_raises_typed_error_when_unconfigured(db: AsyncSession):
    """Typed, not a bare RuntimeError — the retry handler keys off the type."""
    with pytest.raises(LlmNotConfiguredError) as caught:
        await require_llm_config(db)

    # The message has to tell a GM what to actually do about it.
    assert "Admin" in str(caught.value)


async def test_llm_not_configured_error_is_a_runtime_error():
    """Pins the subclass relationship.

    Call sites converted from ``raise RuntimeError(...)`` sit inside blanket
    ``except Exception``/``except RuntimeError`` handlers that record a failed
    status. If this stopped being a RuntimeError those handlers would silently
    stop catching it and the status would strand again — the exact bug #287
    was filed for.
    """
    assert issubclass(LlmNotConfiguredError, RuntimeError)


async def test_require_returns_the_config_when_set(db: AsyncSession):
    await set_setting(
        db,
        KEY_LLM,
        {"endpoint_url": "http://llm.example.com:8090", "model": "qwen3.5"},
    )

    cfg = await require_llm_config(db)

    assert cfg.model == "qwen3.5"
    assert cfg.endpoint_url.startswith("http://llm.example.com")


# ── get_llm_config: unset vs unusable ────────────────────────────────────────


async def test_unconfigured_returns_none_without_warning(
    db: AsyncSession, caplog: pytest.LogCaptureFixture
):
    """An install that never set an endpoint is not a misconfiguration."""
    with caplog.at_level(logging.WARNING, logger="app.services.settings_service"):
        assert await get_llm_config(db) is None

    assert caplog.records == []


async def test_endpoint_rejected_by_url_policy_is_logged(
    db: AsyncSession, caplog: pytest.LogCaptureFixture
):
    """A configured-but-invalid endpoint used to vanish silently.

    ``normalize_service_url`` raises, the caller returned None, and every
    downstream site then reported "LLM not configured" — sending the GM to a
    settings page that already had a value in it.
    """
    await set_setting(db, KEY_LLM, {"endpoint_url": "not a url at all", "model": "m"})

    with caplog.at_level(logging.WARNING, logger="app.services.settings_service"):
        assert await get_llm_config(db) is None

    assert any(
        "URL policy" in r.message for r in caplog.records
    ), "a rejected endpoint must leave a diagnostic, not fail silently"


async def test_rejected_endpoint_url_is_never_logged(
    db: AsyncSession, caplog: pytest.LogCaptureFixture
):
    """The URL is admin-supplied and may embed credentials — log the reason only."""
    secret = "http://user:hunter2@internal.invalid:9/"
    await set_setting(db, KEY_LLM, {"endpoint_url": secret, "model": "m"})

    with caplog.at_level(logging.WARNING, logger="app.services.settings_service"):
        await get_llm_config(db)

    assert not any("hunter2" in r.getMessage() for r in caplog.records)


# ── the degraded merge announces itself ──────────────────────────────────────


async def _merge_proposal(db, campaign, gm_user):
    """An approved entry plus a bot proposal targeting it."""
    target = LoreEntry(
        id=uuid.uuid4(),
        campaign_id=campaign.id,
        created_by=gm_user.id,
        entry_type=LoreType.npc,
        title="Selle",
        body="Runs the Gilded Anchor.",
    )
    db.add(target)
    await db.flush()

    proposal = LoreEntry(
        id=uuid.uuid4(),
        campaign_id=campaign.id,
        created_by=gm_user.id,
        entry_type=LoreType.npc,
        title="Selle",
        body="Keeps a hidden ledger beneath the bar.",
        proposed_by_bot=True,
        proposed_for_entry_id=target.id,
    )
    db.add(proposal)
    await db.flush()
    return target, proposal


async def test_merge_without_an_llm_appends_and_says_so(
    db: AsyncSession,
    campaign: Campaign,
    gm_user: User,
    caplog: pytest.LogCaptureFixture,
):
    """The fallback is defensible; doing it quietly is not.

    Without an LLM the two bodies are concatenated verbatim instead of merged.
    That is better than refusing the approval, but the GM ends up with a visibly
    worse entry, so it has to be visible in the logs.
    """
    target, proposal = await _merge_proposal(db, campaign, gm_user)

    with caplog.at_level(logging.WARNING, logger="app.services.lore_service"):
        updated = await lore_service.approve_lore_proposal(db, proposal, llm_cfg=None)

    assert "Runs the Gilded Anchor." in updated.body
    assert "Keeps a hidden ledger beneath the bar." in updated.body
    assert any(
        "instead of merging" in r.getMessage() for r in caplog.records
    ), "a degraded merge must not pass unremarked"


async def test_merge_with_an_llm_does_not_warn(
    db: AsyncSession,
    campaign: Campaign,
    gm_user: User,
    caplog: pytest.LogCaptureFixture,
    monkeypatch: pytest.MonkeyPatch,
):
    """The guard must not fire on the healthy path."""
    target, proposal = await _merge_proposal(db, campaign, gm_user)

    async def _fake_merge(existing, new, title, *args, **kwargs):
        return "Selle runs the Gilded Anchor and hides a ledger beneath the bar."

    monkeypatch.setattr("app.services.audio_service.merge_lore_entry_body", _fake_merge)
    cfg = settings_service.LLMConfig(
        endpoint_url="http://llm.example.com:8090", api_key="", model="qwen3.5"
    )

    with caplog.at_level(logging.WARNING, logger="app.services.lore_service"):
        updated = await lore_service.approve_lore_proposal(db, proposal, llm_cfg=cfg)

    assert "hides a ledger" in updated.body
    assert not any("instead of merging" in r.getMessage() for r in caplog.records)
