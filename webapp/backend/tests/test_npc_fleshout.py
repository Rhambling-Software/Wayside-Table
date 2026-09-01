"""Tests for the one-click NPC/creature "flesh out" draft flows (#130).

Both actions (expand backstory, generate stat block) reuse the existing LLM
draft-review rail, distinguished by the new ``LoreEntryDraft.mode`` column.
"""

from unittest.mock import AsyncMock, patch

from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.campaign import Campaign
from app.models.lore_entry import LoreEntry, LoreType
from app.models.lore_entry_draft import LoreDraftMode, LoreDraftStatus, LoreEntryDraft
from app.models.lore_entry_version import LoreEntryVersion
from app.models.user import User

_FAKE_LLM_CFG = type(
    "LLM",
    (),
    {
        "endpoint_url": "http://fake",
        "api_key": "",
        "model": "",
        "context_tokens": 128_000,
        "provider": "",
    },
)()


async def _make_entry(
    db: AsyncSession,
    campaign: Campaign,
    *,
    title: str = "Grix the Sly",
    body: str = "A sneaky goblin who runs the black market.",
    entry_type: LoreType = LoreType.npc,
    sidebar_fields: list[dict] | None = None,
) -> LoreEntry:
    entry = LoreEntry(
        campaign_id=campaign.id,
        entry_type=entry_type,
        title=title,
        body=body,
        sidebar_fields=sidebar_fields or [],
    )
    db.add(entry)
    await db.flush()
    return entry


def _patch_llm(generator_name: str, mock: AsyncMock):
    return (
        patch(
            "app.services.settings_service.get_llm_config",
            new=AsyncMock(return_value=_FAKE_LLM_CFG),
        ),
        patch(f"app.services.audio_service.{generator_name}", new=mock),
    )


# ── Prompt regression guards ───────────────────────────────────────────────────


def test_backstory_prompt_is_append_only_and_preserves_markdown():
    from app.services.audio_service import _BACKSTORY_EXPAND_SYSTEM_PROMPT

    assert "APPEND-ONLY" in _BACKSTORY_EXPAND_SYSTEM_PROMPT
    assert "## Backstory" in _BACKSTORY_EXPAND_SYSTEM_PROMPT
    assert "[[Title]]" in _BACKSTORY_EXPAND_SYSTEM_PROMPT


def test_statblock_prompt_requests_json_and_coherence():
    from app.services.audio_service import _STATBLOCK_SYSTEM_PROMPT

    assert "JSON ONLY" in _STATBLOCK_SYSTEM_PROMPT
    assert "sidebar_fields" in _STATBLOCK_SYSTEM_PROMPT
    assert "backstory" in _STATBLOCK_SYSTEM_PROMPT.lower()


# ── npc/creature gate ──────────────────────────────────────────────────────────


async def test_statblock_rejected_on_non_npc_entry(
    gm_client: AsyncClient, campaign: Campaign, db: AsyncSession
):
    entry = await _make_entry(db, campaign, entry_type=LoreType.settlement)
    with patch("app.services.draft_service._enqueue_llm_task"):
        resp = await gm_client.post(
            f"/api/campaigns/{campaign.id}/lore/{entry.id}/drafts",
            json={"mode": "generate_statblock"},
        )
    assert resp.status_code == 400, resp.text
    assert "NPC and creature" in resp.json()["detail"]


async def test_backstory_rejected_on_non_npc_entry(
    gm_client: AsyncClient, campaign: Campaign, db: AsyncSession
):
    entry = await _make_entry(db, campaign, entry_type=LoreType.organization)
    with patch("app.services.draft_service._enqueue_llm_task"):
        resp = await gm_client.post(
            f"/api/campaigns/{campaign.id}/lore/{entry.id}/drafts",
            json={"mode": "expand_backstory"},
        )
    assert resp.status_code == 400, resp.text


async def test_statblock_allowed_on_npc_entry(
    gm_client: AsyncClient, campaign: Campaign, db: AsyncSession
):
    entry = await _make_entry(db, campaign, entry_type=LoreType.npc)
    with patch("app.services.draft_service._enqueue_llm_task"):
        resp = await gm_client.post(
            f"/api/campaigns/{campaign.id}/lore/{entry.id}/drafts",
            json={"mode": "generate_statblock", "directives": "level 3 thief"},
        )
    assert resp.status_code == 201, resp.text
    body = resp.json()
    assert body["mode"] == "generate_statblock"
    assert body["status"] == "generating"


async def test_backstory_allowed_on_creature_entry(
    gm_client: AsyncClient, campaign: Campaign, db: AsyncSession
):
    entry = await _make_entry(db, campaign, entry_type=LoreType.creature)
    with patch("app.services.draft_service._enqueue_llm_task"):
        resp = await gm_client.post(
            f"/api/campaigns/{campaign.id}/lore/{entry.id}/drafts",
            json={"mode": "expand_backstory"},
        )
    assert resp.status_code == 201, resp.text
    assert resp.json()["mode"] == "expand_backstory"


async def test_unknown_mode_rejected_422(
    gm_client: AsyncClient, campaign: Campaign, db: AsyncSession
):
    entry = await _make_entry(db, campaign, entry_type=LoreType.npc)
    resp = await gm_client.post(
        f"/api/campaigns/{campaign.id}/lore/{entry.id}/drafts",
        json={"mode": "make_it_cooler"},
    )
    assert resp.status_code == 422


# ── mode defaulting keeps rephrase/merge unchanged ─────────────────────────────


async def test_rephrase_draft_defaults_to_rephrase_mode(
    db: AsyncSession, campaign: Campaign, gm_user: User
):
    from app.services import draft_service

    entry = await _make_entry(db, campaign, entry_type=LoreType.settlement)
    with patch("app.services.draft_service._enqueue_llm_task"):
        draft = await draft_service.start_rephrase_draft(
            db, entry, directives=None, requested_by=gm_user.id
        )
    assert draft.mode == LoreDraftMode.rephrase
    assert draft.current_sidebar_fields is None


# ── Worker task: stat block ────────────────────────────────────────────────────


async def test_worker_statblock_stages_gm_rows_and_appends_markdown(
    db: AsyncSession, campaign: Campaign, gm_user: User
):
    from app.services import draft_service
    from app.tasks.reminder_tasks import run_lore_entry_draft_generation

    entry = await _make_entry(
        db, campaign, body="A sneaky goblin.", entry_type=LoreType.npc
    )
    with patch("app.services.draft_service._enqueue_llm_task"):
        draft = await draft_service.start_generate_statblock_draft(
            db, entry, directives="level 3 thief", requested_by=gm_user.id
        )
    assert draft.mode == LoreDraftMode.generate_statblock

    result = {
        "markdown": "## Stat Block\n**AC** 14  **HP** 22",
        "sidebar_fields": [
            {"label": "AC", "value": "14"},
            {"label": "HP", "value": "22"},
        ],
    }
    cfg_patch, gen_patch = _patch_llm(
        "generate_lore_entry_statblock", AsyncMock(return_value=result)
    )
    with cfg_patch, gen_patch:
        await run_lore_entry_draft_generation(db, draft.id)

    await db.refresh(draft)
    assert draft.status == LoreDraftStatus.ready
    # Append-only: original body preserved, markdown appended after a blank line.
    assert (
        draft.current_body == "A sneaky goblin.\n\n## Stat Block\n**AC** 14  **HP** 22"
    )
    # Structured rows staged, each defaulted to gm visibility.
    assert draft.current_sidebar_fields == [
        {"label": "AC", "value": "14", "visibility": "gm"},
        {"label": "HP", "value": "22", "visibility": "gm"},
    ]


async def test_patch_can_flip_staged_row_visibility(
    gm_client: AsyncClient, db: AsyncSession, campaign: Campaign, gm_user: User
):
    """The GM can toggle a staged stat-row's player-visibility in review (PATCH)."""
    from app.services import draft_service
    from app.tasks.reminder_tasks import run_lore_entry_draft_generation

    entry = await _make_entry(db, campaign, body="A goblin.", entry_type=LoreType.npc)
    with patch("app.services.draft_service._enqueue_llm_task"):
        draft = await draft_service.start_generate_statblock_draft(
            db, entry, directives="level 3", requested_by=gm_user.id
        )
    cfg_patch, gen_patch = _patch_llm(
        "generate_lore_entry_statblock",
        AsyncMock(
            return_value={
                "markdown": "## Stat Block\n**AC** 14",
                "sidebar_fields": [{"label": "AC", "value": "14"}],
            }
        ),
    )
    with cfg_patch, gen_patch:
        await run_lore_entry_draft_generation(db, draft.id)
    await db.commit()

    # GM opts the AC row into player-visible; an invalid visibility clamps to gm.
    resp = await gm_client.patch(
        f"/api/campaigns/{campaign.id}/lore/{entry.id}/drafts/{draft.id}",
        json={
            "current_sidebar_fields": [
                {"label": "AC", "value": "14", "visibility": "public"},
                {"label": "HP", "value": "22", "visibility": "bogus"},
            ]
        },
    )
    assert resp.status_code == 200
    rows = resp.json()["current_sidebar_fields"]
    assert rows == [
        {"label": "AC", "value": "14", "visibility": "public"},
        {"label": "HP", "value": "22", "visibility": "gm"},
    ]


async def test_worker_expand_backstory_sets_full_body(
    db: AsyncSession, campaign: Campaign, gm_user: User
):
    from app.services import draft_service
    from app.tasks.reminder_tasks import run_lore_entry_draft_generation

    entry = await _make_entry(
        db, campaign, body="Original prose.", entry_type=LoreType.npc
    )
    with patch("app.services.draft_service._enqueue_llm_task"):
        draft = await draft_service.start_expand_backstory_draft(
            db, entry, directives=None, requested_by=gm_user.id
        )

    full_body = "Original prose.\n\n## Backstory\nBorn in the marshes, Grix..."
    cfg_patch, gen_patch = _patch_llm(
        "expand_lore_entry_backstory", AsyncMock(return_value=full_body)
    )
    with cfg_patch, gen_patch:
        await run_lore_entry_draft_generation(db, draft.id)

    await db.refresh(draft)
    assert draft.status == LoreDraftStatus.ready
    assert draft.current_body == full_body
    # Backstory drafts never stage structured rows.
    assert draft.current_sidebar_fields is None


async def test_worker_statblock_failure_marks_failed(
    db: AsyncSession, campaign: Campaign, gm_user: User
):
    from app.services import draft_service
    from app.tasks.reminder_tasks import run_lore_entry_draft_generation

    entry = await _make_entry(db, campaign, entry_type=LoreType.npc)
    with patch("app.services.draft_service._enqueue_llm_task"):
        draft = await draft_service.start_generate_statblock_draft(
            db, entry, directives=None, requested_by=gm_user.id
        )

    cfg_patch, gen_patch = _patch_llm(
        "generate_lore_entry_statblock",
        AsyncMock(side_effect=RuntimeError("LLM returned garbage")),
    )
    with cfg_patch, gen_patch:
        await run_lore_entry_draft_generation(db, draft.id)

    refreshed = await db.scalar(
        select(LoreEntryDraft).where(LoreEntryDraft.id == draft.id)
    )
    assert refreshed is not None
    assert refreshed.status == LoreDraftStatus.failed
    assert "LLM returned garbage" in (refreshed.last_error or "")


async def test_worker_statblock_fails_when_llm_unconfigured(
    db: AsyncSession, campaign: Campaign, gm_user: User
):
    from app.services import draft_service
    from app.tasks.reminder_tasks import run_lore_entry_draft_generation

    entry = await _make_entry(db, campaign, entry_type=LoreType.npc)
    with patch("app.services.draft_service._enqueue_llm_task"):
        draft = await draft_service.start_generate_statblock_draft(
            db, entry, directives=None, requested_by=gm_user.id
        )

    with patch(
        "app.services.settings_service.get_llm_config",
        new=AsyncMock(return_value=None),
    ):
        await run_lore_entry_draft_generation(db, draft.id)

    await db.refresh(draft)
    assert draft.status == LoreDraftStatus.failed
    assert "not configured" in (draft.last_error or "").lower()


# ── Approve applies staged sidebar rows + snapshots a version ───────────────────


async def test_approve_statblock_appends_rows_preserving_existing(
    db: AsyncSession, campaign: Campaign, gm_user: User
):
    from app.services import draft_service
    from app.tasks.reminder_tasks import run_lore_entry_draft_generation

    entry = await _make_entry(
        db,
        campaign,
        body="A goblin.",
        entry_type=LoreType.npc,
        sidebar_fields=[{"label": "Role", "value": "Fence", "visibility": "public"}],
    )
    with patch("app.services.draft_service._enqueue_llm_task"):
        draft = await draft_service.start_generate_statblock_draft(
            db, entry, directives=None, requested_by=gm_user.id
        )

    result = {
        "markdown": "## Stat Block\n**AC** 14",
        "sidebar_fields": [{"label": "AC", "value": "14"}],
    }
    cfg_patch, gen_patch = _patch_llm(
        "generate_lore_entry_statblock", AsyncMock(return_value=result)
    )
    with cfg_patch, gen_patch:
        await run_lore_entry_draft_generation(db, draft.id)
    await db.refresh(draft)

    updated = await draft_service.approve_draft(db, draft, editor_id=gm_user.id)

    rows = {(r["label"], r["visibility"]) for r in updated.sidebar_fields}
    # Existing public row preserved; generated row appended as gm.
    assert ("Role", "public") in rows
    assert ("AC", "gm") in rows
    assert len(updated.sidebar_fields) == 2
    # Body reflects the appended markdown.
    assert "## Stat Block" in updated.body
    # A version was snapshotted (sidebar_fields/body changed).
    versions = (
        (
            await db.execute(
                select(LoreEntryVersion).where(
                    LoreEntryVersion.lore_entry_id == entry.id
                )
            )
        )
        .scalars()
        .all()
    )
    assert len(versions) >= 1
    # Draft row is gone.
    gone = await db.scalar(select(LoreEntryDraft).where(LoreEntryDraft.id == draft.id))
    assert gone is None
