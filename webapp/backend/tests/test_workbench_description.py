"""Tests for the GM Workbench read-aloud description generator (#141).

Covers the ``description`` tool registered in ``GENERATOR_TOOLS`` (the first
generic-path tool) end to end through the shared
``POST …/workbench/{tool_id}/generate`` endpoint, plus the reusable
result-landing actions the next five generators reuse:

* generate → a ``ready`` GenerationResult shaped ``{one_liner, paragraph}``,
  persisted and visible via the #138 history surface; GM-only; 422 when neither
  a subject nor an entry is supplied;
* the entry-scoped path folds the picked lore entry into the prompt (verifying
  the generic engine now threads ``params`` into context builders);
* "Append to entry" → a ``ready`` review draft (no LLM call) reviewable/approvable
  in the wiki draft rail; one draft per entry;
* "Save as lore entry" → the existing lore-create endpoint accepts a tool's
  ``{entry_type, title, body}`` output.

The LLM is mocked at the ``generation_service.generate_structured_text`` seam
(the transport the generic path calls).
"""

from unittest.mock import AsyncMock, patch

from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.campaign import Campaign
from app.models.lore_entry import LoreEntry, LoreType
from app.providers.llm import LLMConfig

_LLM_CFG = LLMConfig(
    endpoint_url="https://api.openai.com/v1/chat/completions",
    api_key="test-key",
    model="gpt-4o-mini",
    context_tokens=128_000,
    provider="",
)

_READ_ALOUD = (
    '{"one_liner": "A drowned bell tolls somewhere beneath the waves.", '
    '"paragraph": "You step onto the salt-rotted pier as a cold mist coils '
    "around your ankles. The air tastes of brine and tar, and every plank "
    "groans underfoot. Far out in the grey water, a bell tolls once, muffled, "
    'as though rung from the seabed itself."}'
)


async def _create_lore_entry(client: AsyncClient, campaign_id, **overrides) -> dict:
    body = {
        "entry_type": "settlement",
        "title": "Saltmarsh",
        "body": "A crumbling fishing town on the grey coast.",
    }
    body.update(overrides)
    resp = await client.post(f"/api/campaigns/{campaign_id}/lore", json=body)
    assert resp.status_code == 201, resp.text
    return resp.json()


# ── Generate: happy path + persistence ─────────────────────────────────────────


@patch(
    "app.services.generation_service.generate_structured_text", new_callable=AsyncMock
)
@patch("app.services.settings_service.get_llm_config", new_callable=AsyncMock)
async def test_description_returns_one_liner_and_paragraph(
    mock_llm_config,
    mock_generate,
    gm_client: AsyncClient,
    campaign: Campaign,
):
    mock_llm_config.return_value = _LLM_CFG
    mock_generate.return_value = _READ_ALOUD

    resp = await gm_client.post(
        f"/api/campaigns/{campaign.id}/workbench/description/generate",
        json={"subject": "a haunted fishing pier at dusk", "tone": "grim horror"},
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["tool_id"] == "description"
    assert body["status"] == "ready"
    assert body["error"] is None
    assert set(body["output"].keys()) == {"one_liner", "paragraph"}
    assert body["output"]["one_liner"].startswith("A drowned bell")
    assert "salt-rotted pier" in body["output"]["paragraph"]
    # Blank tone/subject normalisation keeps the stored params clean.
    assert body["params"]["subject"] == "a haunted fishing pier at dusk"
    assert body["params"]["tone"] == "grim horror"
    assert body["params"]["entry_id"] is None

    # Persisted and visible through the #138 history surface.
    history = (
        await gm_client.get(f"/api/campaigns/{campaign.id}/workbench/history")
    ).json()
    assert len(history) == 1
    assert history[0]["id"] == body["id"]
    assert history[0]["output"]["paragraph"] == body["output"]["paragraph"]


@patch(
    "app.services.generation_service.generate_structured_text", new_callable=AsyncMock
)
@patch("app.services.settings_service.get_llm_config", new_callable=AsyncMock)
async def test_description_falls_back_when_model_returns_bare_prose(
    mock_llm_config,
    mock_generate,
    gm_client: AsyncClient,
    campaign: Campaign,
):
    """A model that ignores the JSON contract still yields both keys."""
    mock_llm_config.return_value = _LLM_CFG
    mock_generate.return_value = "The hall is silent. Dust hangs in the torchlight."

    resp = await gm_client.post(
        f"/api/campaigns/{campaign.id}/workbench/description/generate",
        json={"subject": "an abandoned hall"},
    )
    assert resp.status_code == 200, resp.text
    out = resp.json()["output"]
    assert out["paragraph"].startswith("The hall is silent.")
    # one_liner is derived from the first sentence when the model omits it.
    assert out["one_liner"] == "The hall is silent."


# ── Entry-scoped generation folds lore context ─────────────────────────────────


@patch(
    "app.services.generation_service.generate_structured_text", new_callable=AsyncMock
)
@patch("app.services.settings_service.get_llm_config", new_callable=AsyncMock)
async def test_description_with_entry_folds_lore_into_prompt(
    mock_llm_config,
    mock_generate,
    gm_client: AsyncClient,
    campaign: Campaign,
):
    """Picking a lore entry renders it into the prompt via the entry context
    builder — proving the generic engine now threads params into builders."""
    mock_llm_config.return_value = _LLM_CFG
    mock_generate.return_value = _READ_ALOUD

    entry = await _create_lore_entry(
        gm_client,
        campaign.id,
        title="The Rusted Lighthouse",
        body="A leaning lighthouse whose lamp has been dark for a generation.",
    )

    resp = await gm_client.post(
        f"/api/campaigns/{campaign.id}/workbench/description/generate",
        json={"entry_id": entry["id"], "tone": "melancholy"},
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["params"]["entry_id"] == entry["id"]

    # The prompt handed to the transport carries the picked entry's canon.
    user_prompt = mock_generate.await_args.args[0]
    assert "The Rusted Lighthouse" in user_prompt
    assert "lamp has been dark" in user_prompt


async def test_description_requires_subject_or_entry(
    gm_client: AsyncClient, campaign: Campaign
):
    resp = await gm_client.post(
        f"/api/campaigns/{campaign.id}/workbench/description/generate",
        json={},
    )
    assert resp.status_code == 422

    resp = await gm_client.post(
        f"/api/campaigns/{campaign.id}/workbench/description/generate",
        json={"entry_id": "not-a-uuid"},
    )
    assert resp.status_code == 422


async def test_description_is_gm_only(
    player_client: AsyncClient, campaign_with_player: Campaign
):
    resp = await player_client.post(
        f"/api/campaigns/{campaign_with_player.id}/workbench/description/generate",
        json={"subject": "a tavern"},
    )
    assert resp.status_code == 403


# ── Result-landing action: append to entry (review draft) ──────────────────────


async def test_append_to_entry_starts_reviewable_draft(
    gm_client: AsyncClient, campaign: Campaign
):
    """ "Append to entry" seeds a ready review draft (no LLM) that approves into
    the entry body — never auto-writing it."""
    entry = await _create_lore_entry(gm_client, campaign.id)
    paragraph = "You round the headland and the town sprawls below, lamps guttering."

    resp = await gm_client.post(
        f"/api/campaigns/{campaign.id}/lore/{entry['id']}/append-draft",
        json={"text": paragraph},
    )
    assert resp.status_code == 201, resp.text
    draft = resp.json()
    assert draft["status"] == "ready"
    assert draft["mode"] == "rephrase"
    # The draft appends — the original body is preserved and the new text added.
    assert "A crumbling fishing town" in draft["current_body"]
    assert paragraph in draft["current_body"]

    # It is reviewable in the draft rail.
    got = await gm_client.get(f"/api/campaigns/{campaign.id}/lore/{entry['id']}/draft")
    assert got.status_code == 200
    assert got.json()["id"] == draft["id"]

    # Approving writes it to the entry body.
    approved = await gm_client.post(
        f"/api/campaigns/{campaign.id}/lore/{entry['id']}/drafts/{draft['id']}/approve"
    )
    assert approved.status_code == 200, approved.text
    assert paragraph in approved.json()["body"]


async def test_append_to_entry_one_draft_per_entry(
    gm_client: AsyncClient, campaign: Campaign
):
    entry = await _create_lore_entry(gm_client, campaign.id)
    first = await gm_client.post(
        f"/api/campaigns/{campaign.id}/lore/{entry['id']}/append-draft",
        json={"text": "First landing."},
    )
    assert first.status_code == 201
    second = await gm_client.post(
        f"/api/campaigns/{campaign.id}/lore/{entry['id']}/append-draft",
        json={"text": "Second landing."},
    )
    assert second.status_code == 409


async def test_append_to_missing_entry_is_404(
    gm_client: AsyncClient, campaign: Campaign
):
    import uuid

    resp = await gm_client.post(
        f"/api/campaigns/{campaign.id}/lore/{uuid.uuid4()}/append-draft",
        json={"text": "text"},
    )
    assert resp.status_code == 404


async def test_append_to_entry_is_gm_only(
    player_client: AsyncClient,
    campaign_with_player: Campaign,
    db: AsyncSession,
):
    # Seed the entry directly rather than via gm_client: requesting both
    # gm_client and player_client in one test collides on the shared
    # get_current_user override (conftest _build_overrides), so the "player"
    # would actually act as the GM and the gate would appear to pass.
    entry = LoreEntry(
        campaign_id=campaign_with_player.id,
        entry_type=LoreType.settlement,
        title="Saltmarsh",
        body="A crumbling fishing town on the grey coast.",
    )
    db.add(entry)
    await db.flush()
    resp = await player_client.post(
        f"/api/campaigns/{campaign_with_player.id}/lore/{entry.id}/append-draft",
        json={"text": "text"},
    )
    assert resp.status_code == 403


# ── Result-landing action: save as new lore entry ──────────────────────────────


async def test_save_as_lore_entry_creates_entry(
    gm_client: AsyncClient, campaign: Campaign, db: AsyncSession
):
    """The "Save as lore entry" action reuses the generic lore-create endpoint
    with a tool's {entry_type, title, body} output."""
    resp = await gm_client.post(
        f"/api/campaigns/{campaign.id}/lore",
        json={
            "entry_type": "concept",
            "title": "The Drowned Bell",
            "body": "You step onto the salt-rotted pier as a cold mist coils around you.",
        },
    )
    assert resp.status_code == 201, resp.text
    created = resp.json()
    assert created["title"] == "The Drowned Bell"
    assert created["entry_type"] == "concept"

    listing = (await gm_client.get(f"/api/campaigns/{campaign.id}/lore")).json()
    assert any(e["id"] == created["id"] for e in listing)
