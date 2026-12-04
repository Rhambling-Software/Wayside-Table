"""Tests for next-session title suggestions (#23).

Covers three layers:
  * ``audio_service.generate_session_titles`` in isolation — the LLM call
    (``generate_structured_text``) is monkeypatched, following the
    ``test_highlights.py::_run`` convention, so no network or DB is needed.
  * The campaign endpoints (GET stored suggestions / POST regenerate).
  * The Celery task, with a mocked LLM config + generator.
"""

import json
from datetime import datetime, timezone
from unittest.mock import AsyncMock, patch

from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.campaign import Campaign
from app.models.session import SchedulingMode, Session, SessionStatus
from app.services import audio_service
from app.providers.llm import DEFAULT_CONTEXT_TOKENS, LLMConfig


def _target(
    endpoint_url: str,
    *,
    api_key: str = "",
    model: str = "",
    context_tokens: int = DEFAULT_CONTEXT_TOKENS,
    provider: str = "",
) -> LLMConfig:
    """A real LLMConfig, never a stand-in for one.

    A double that drifts from the dataclass is a test that keeps passing while
    production breaks, which is the whole reason the target travels as one
    object (#484).
    """
    return LLMConfig(
        endpoint_url=endpoint_url,
        api_key=api_key,
        model=model,
        context_tokens=context_tokens,
        provider=provider,
    )


# ── Generator: audio_service.generate_session_titles ─────────────────────────


async def _run(fake_response: str, **kwargs):
    async def _fake_generate(*args, **_kw):
        return fake_response

    orig = audio_service.generate_structured_text
    audio_service.generate_structured_text = _fake_generate
    try:
        return await audio_service.generate_session_titles(
            "Campaign context: the party just stormed the Obsidian Keep.",
            _target("http://llm.local", api_key="", model="model"),
            **kwargs,
        )
    finally:
        audio_service.generate_structured_text = orig


async def test_valid_json_yields_parsed_suggestions():
    response = json.dumps(
        {
            "suggestions": [
                {
                    "title": "The Obsidian Gambit",
                    "description": "Fallout from the keep.",
                },
                {"title": "Ashes of the Keep", "description": "The party regroups."},
                {
                    "title": "What the Keep Concealed",
                    "description": "Secrets uncovered.",
                },
            ]
        }
    )
    results = await _run(response)
    assert len(results) == 3
    assert results[0] == {
        "title": "The Obsidian Gambit",
        "description": "Fallout from the keep.",
    }


async def test_plain_string_items_are_accepted():
    response = json.dumps({"suggestions": ["Bare Title One", "Bare Title Two"]})
    results = await _run(response)
    assert len(results) == 2
    assert results[0] == {"title": "Bare Title One", "description": ""}


async def test_dedupes_by_title_case_insensitive():
    response = json.dumps(
        {
            "suggestions": [
                {"title": "The Obsidian Gambit", "description": "First."},
                {
                    "title": "the obsidian gambit",
                    "description": "Duplicate, different case.",
                },
                {"title": "Ashes of the Keep", "description": "Distinct."},
            ]
        }
    )
    results = await _run(response)
    assert len(results) == 2
    titles = {r["title"] for r in results}
    assert titles == {"The Obsidian Gambit", "Ashes of the Keep"}


async def test_capped_at_count():
    response = json.dumps(
        {
            "suggestions": [
                {"title": "Title One", "description": ""},
                {"title": "Title Two", "description": ""},
                {"title": "Title Three", "description": ""},
            ]
        }
    )
    results = await _run(response, count=2)
    assert len(results) == 2


async def test_malformed_json_returns_empty_list():
    assert await _run("this is not json at all") == []
    assert await _run("") == []
    assert await _run("Sorry, I could not comply.") == []


async def test_empty_suggestions_list_returns_empty():
    assert await _run(json.dumps({"suggestions": []})) == []


async def test_missing_suggestions_key_returns_empty():
    assert await _run(json.dumps({"unexpected": "shape"})) == []


async def test_llm_exception_returns_empty_list_never_raises():
    async def _boom(*args, **kwargs):
        raise RuntimeError("endpoint down")

    orig = audio_service.generate_structured_text
    audio_service.generate_structured_text = _boom
    try:
        results = await audio_service.generate_session_titles(
            "context", _target("http://llm.local", api_key="", model="model")
        )
    finally:
        audio_service.generate_structured_text = orig
    assert results == []


# ── Endpoints ──────────────────────────────────────────────────────────────────


async def test_get_suggestions_returns_stored_set_for_member(
    gm_client: AsyncClient, campaign: Campaign, db: AsyncSession
):
    campaign.next_session_title_suggestions = [
        {"title": "The Obsidian Gambit", "description": "Fallout from the keep."},
    ]
    campaign.next_session_title_suggestions_generated_at = datetime.now(timezone.utc)
    await db.flush()

    resp = await gm_client.get(
        f"/api/campaigns/{campaign.id}/session-title-suggestions"
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["suggestions"] == [
        {"title": "The Obsidian Gambit", "description": "Fallout from the keep."}
    ]
    assert body["generated_at"] is not None


async def test_get_suggestions_empty_when_none_generated_yet(
    gm_client: AsyncClient, campaign: Campaign
):
    resp = await gm_client.get(
        f"/api/campaigns/{campaign.id}/session-title-suggestions"
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["suggestions"] == []
    assert body["generated_at"] is None


async def test_get_suggestions_visible_to_player_member(
    player_client: AsyncClient, campaign_with_player: Campaign, db: AsyncSession
):
    campaign_with_player.next_session_title_suggestions = [
        {"title": "Ashes of the Keep", "description": "The party regroups."}
    ]
    await db.flush()

    resp = await player_client.get(
        f"/api/campaigns/{campaign_with_player.id}/session-title-suggestions"
    )
    assert resp.status_code == 200
    assert len(resp.json()["suggestions"]) == 1


async def test_get_suggestions_non_member_forbidden(
    player_client: AsyncClient, campaign: Campaign
):
    # player_user is not a member of `campaign` (only gm_user is).
    resp = await player_client.get(
        f"/api/campaigns/{campaign.id}/session-title-suggestions"
    )
    assert resp.status_code == 403


@patch("app.tasks.reminder_tasks.generate_session_title_suggestions")
async def test_post_generate_is_gm_only_and_returns_202(
    mock_task, gm_client: AsyncClient, campaign: Campaign
):
    mock_task.delay = lambda *a, **kw: None
    resp = await gm_client.post(
        f"/api/campaigns/{campaign.id}/session-title-suggestions/generate"
    )
    assert resp.status_code == 202
    assert resp.json() == {"detail": "Generation queued."}


async def test_post_generate_non_gm_member_forbidden(
    player_client: AsyncClient, campaign_with_player: Campaign
):
    resp = await player_client.post(
        f"/api/campaigns/{campaign_with_player.id}/session-title-suggestions/generate"
    )
    assert resp.status_code == 403


# ── Celery task ────────────────────────────────────────────────────────────────
#
# `same_task_session` (patches `app.database.task_session`) is shared via
# conftest.py — see #457.


async def test_task_stores_suggestions_on_campaign(
    campaign: Campaign, db: AsyncSession, same_task_session
):
    from app.tasks.reminder_tasks import _generate_session_title_suggestions_async

    fake_llm_cfg = _target("http://llm.local", model="m", context_tokens=128_000)

    with (
        patch(
            "app.services.settings_service.get_llm_config",
            new=AsyncMock(return_value=fake_llm_cfg),
        ),
        patch(
            "app.services.audio_service.generate_session_titles",
            new=AsyncMock(
                return_value=[{"title": "The Obsidian Gambit", "description": "d"}]
            ),
        ),
    ):
        await _generate_session_title_suggestions_async(str(campaign.id))

    await db.refresh(campaign)
    assert campaign.next_session_title_suggestions == [
        {"title": "The Obsidian Gambit", "description": "d"}
    ]
    assert campaign.next_session_title_suggestions_generated_at is not None


async def test_task_is_noop_when_llm_not_configured(
    campaign: Campaign, db: AsyncSession, same_task_session
):
    from app.tasks.reminder_tasks import _generate_session_title_suggestions_async

    with (
        patch(
            "app.services.settings_service.get_llm_config",
            new=AsyncMock(return_value=None),
        ),
    ):
        await _generate_session_title_suggestions_async(str(campaign.id))

    await db.refresh(campaign)
    assert campaign.next_session_title_suggestions is None
    assert campaign.next_session_title_suggestions_generated_at is None


async def test_confirmed_session_with_summary_is_included_in_context(
    campaign: Campaign, gm_user, db: AsyncSession, same_task_session
):
    """A 'confirmed' (not just 'completed') summarised session must feed the
    context — process_audio fires before auto_complete_sessions, so a
    just-summarised session is often still 'confirmed'."""
    from app.tasks.reminder_tasks import _generate_session_title_suggestions_async

    s = Session(
        campaign_id=campaign.id,
        title="The Obsidian Keep",
        scheduling_mode=SchedulingMode.direct,
        status=SessionStatus.confirmed,
        created_by=gm_user.id,
        summary="The party stormed the Obsidian Keep and freed the prisoners.",
    )
    db.add(s)
    await db.flush()

    fake_llm_cfg = _target("http://llm.local", model="m", context_tokens=128_000)

    captured_context = {}

    async def _fake_generate_session_titles(context, *args, **kwargs):
        captured_context["value"] = context
        return [{"title": "Fake Title", "description": "d"}]

    with (
        patch(
            "app.services.settings_service.get_llm_config",
            new=AsyncMock(return_value=fake_llm_cfg),
        ),
        patch(
            "app.services.audio_service.generate_session_titles",
            new=_fake_generate_session_titles,
        ),
    ):
        await _generate_session_title_suggestions_async(str(campaign.id))

    assert "The Obsidian Keep" in captured_context["value"]
    assert "stormed the Obsidian Keep" in captured_context["value"]


async def test_llm_failure_leaves_prior_suggestions_and_timestamp_untouched(
    campaign: Campaign, db: AsyncSession, same_task_session
):
    from app.tasks.reminder_tasks import _generate_session_title_suggestions_async

    prior_suggestions = [{"title": "Old Title", "description": "kept"}]
    prior_generated_at = datetime(2020, 1, 1, tzinfo=timezone.utc)
    campaign.next_session_title_suggestions = prior_suggestions
    campaign.next_session_title_suggestions_generated_at = prior_generated_at
    await db.flush()

    fake_llm_cfg = _target("http://llm.local", model="m")

    with (
        patch(
            "app.services.settings_service.get_llm_config",
            new=AsyncMock(return_value=fake_llm_cfg),
        ),
        patch(
            "app.services.audio_service.generate_session_titles",
            new=AsyncMock(side_effect=RuntimeError("LLM timeout")),
        ),
    ):
        await _generate_session_title_suggestions_async(str(campaign.id))

    await db.refresh(campaign)
    assert campaign.next_session_title_suggestions == prior_suggestions
    assert campaign.next_session_title_suggestions_generated_at == prior_generated_at


async def test_the_task_gives_the_titles_the_characters_pronouns_block(
    campaign: Campaign, db: AsyncSession, same_task_session, monkeypatch
):
    """#1378: no player is in the context, so none is listed; the pages the
    context names are looked up from that very text."""
    from app.services import pronoun_context
    from app.tasks.reminder_tasks import _generate_session_title_suggestions_async

    asked: dict = {}

    async def _notes(_db, campaign_id, **kw):
        asked.update(kw, campaign_id=campaign_id)
        return "THE BLOCK\n\n"

    seen: dict = {}

    async def _titles(context, *args, **kwargs):
        seen.update(kwargs, context=context)
        return []

    monkeypatch.setattr(pronoun_context, "notes", _notes)
    with (
        patch(
            "app.services.settings_service.get_llm_config",
            new=AsyncMock(return_value=_target("http://llm.local", model="m")),
        ),
        patch("app.services.audio_service.generate_session_titles", new=_titles),
    ):
        await _generate_session_title_suggestions_async(str(campaign.id))

    assert seen["pronoun_notes"] == "THE BLOCK\n\n"
    assert asked["players"] is False
    assert asked["campaign_id"] == campaign.id
    assert asked["world_text"] == seen["context"]
