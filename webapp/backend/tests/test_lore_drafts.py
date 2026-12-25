"""Tests for the wiki LLM draft pipeline (foundation item)."""

import uuid
from unittest.mock import AsyncMock, patch

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.campaign import Campaign
from app.models.lore_entry import LoreEntry, LoreType
from app.models.lore_entry_draft import LoreDraftStatus, LoreEntryDraft
from app.models.lore_entry_version import LoreEntryVersion
from app.models.user import User
from app.providers.llm import LLMConfig


# ── Prompt regression guards ───────────────────────────────────────────────────
#
# The user explicitly requires that LLM passes preserve [[wiki-links]] and
# markdown formatting. These guards fail loudly if either prompt loses the
# clause that tells the model to do so.


def test_rephrase_prompt_preserves_wiki_links_and_markdown():
    from app.services.audio_service import _LORE_REPHRASE_SYSTEM_PROMPT

    assert "[[Title]]" in _LORE_REPHRASE_SYSTEM_PROMPT
    assert "markdown" in _LORE_REPHRASE_SYSTEM_PROMPT.lower()


def test_merge_prompt_preserves_wiki_links_and_markdown():
    from app.services.audio_service import _LORE_MERGE_SYSTEM_PROMPT

    assert "[[Title]]" in _LORE_MERGE_SYSTEM_PROMPT
    assert "markdown" in _LORE_MERGE_SYSTEM_PROMPT.lower()


# ── Helpers ────────────────────────────────────────────────────────────────────


async def _make_entry(
    db: AsyncSession,
    campaign: Campaign,
    *,
    title: str = "The Old Mill",
    body: str = "An ancient watermill on the river.",
    entry_type: LoreType = LoreType.settlement,
) -> LoreEntry:
    entry = LoreEntry(
        campaign_id=campaign.id,
        entry_type=entry_type,
        title=title,
        body=body,
    )
    db.add(entry)
    await db.flush()
    return entry


# ── Service-level tests (Celery task patched out) ──────────────────────────────


async def test_start_rephrase_creates_generating_draft(
    db: AsyncSession, campaign: Campaign, gm_user: User
):
    from app.services import draft_service

    entry = await _make_entry(db, campaign)

    with patch("app.services.draft_service._enqueue_llm_task") as enqueue:
        draft = await draft_service.start_rephrase_draft(
            db, entry, directives="tighten the prose", requested_by=gm_user.id
        )

    assert draft.status == LoreDraftStatus.generating
    assert draft.current_body == entry.body
    assert draft.last_directive == "tighten the prose"
    assert draft.iteration_count == 0
    enqueue.assert_called_once_with(draft.id)


async def test_start_rephrase_rejects_duplicate(
    db: AsyncSession, campaign: Campaign, gm_user: User
):
    from app.services import draft_service

    entry = await _make_entry(db, campaign)
    with patch("app.services.draft_service._enqueue_llm_task"):
        await draft_service.start_rephrase_draft(
            db, entry, directives=None, requested_by=gm_user.id
        )
        with pytest.raises(draft_service.DraftAlreadyExistsError):
            await draft_service.start_rephrase_draft(
                db, entry, directives=None, requested_by=gm_user.id
            )


async def test_iterate_blocked_while_generating(
    db: AsyncSession, campaign: Campaign, gm_user: User
):
    from app.services import draft_service

    entry = await _make_entry(db, campaign)
    with patch("app.services.draft_service._enqueue_llm_task"):
        draft = await draft_service.start_rephrase_draft(
            db, entry, directives=None, requested_by=gm_user.id
        )

    # Still generating — iteration must be blocked.
    with pytest.raises(draft_service.DraftNotReadyError):
        await draft_service.iterate_draft(db, draft, comments="add more detail")


async def test_iterate_increments_count_and_requeues(
    db: AsyncSession, campaign: Campaign, gm_user: User
):
    from app.services import draft_service

    entry = await _make_entry(db, campaign)
    with patch("app.services.draft_service._enqueue_llm_task") as enqueue:
        draft = await draft_service.start_rephrase_draft(
            db, entry, directives=None, requested_by=gm_user.id
        )
        # Pretend the worker finished.
        draft.status = LoreDraftStatus.ready
        draft.current_body = "rewritten body"
        await db.flush()

        updated = await draft_service.iterate_draft(
            db, draft, comments="be more concise"
        )

    assert updated.status == LoreDraftStatus.generating
    assert updated.iteration_count == 1
    assert updated.last_directive == "be more concise"
    # Task enqueued twice: once on create, once on iterate.
    assert enqueue.call_count == 2


async def test_approve_writes_version_and_deletes_draft(
    db: AsyncSession, campaign: Campaign, gm_user: User
):
    from app.services import draft_service

    entry = await _make_entry(db, campaign, body="Original body.")
    with patch("app.services.draft_service._enqueue_llm_task"):
        draft = await draft_service.start_rephrase_draft(
            db, entry, directives=None, requested_by=gm_user.id
        )
    draft.status = LoreDraftStatus.ready
    draft.current_body = "Rephrased body."
    await db.flush()

    updated = await draft_service.approve_draft(db, draft, editor_id=gm_user.id)

    assert updated.body == "Rephrased body."
    # Draft row is gone.
    leftover = await db.scalar(
        select(LoreEntryDraft).where(LoreEntryDraft.lore_entry_id == entry.id)
    )
    assert leftover is None
    # A version snapshot of the *previous* body now exists.
    versions_result = await db.execute(
        select(LoreEntryVersion).where(LoreEntryVersion.lore_entry_id == entry.id)
    )
    versions = versions_result.scalars().all()
    assert len(versions) == 1
    assert versions[0].body == "Original body."


async def test_approve_blocked_when_not_ready(
    db: AsyncSession, campaign: Campaign, gm_user: User
):
    from app.services import draft_service

    entry = await _make_entry(db, campaign)
    with patch("app.services.draft_service._enqueue_llm_task"):
        draft = await draft_service.start_rephrase_draft(
            db, entry, directives=None, requested_by=gm_user.id
        )
    # Status still 'generating' — approve must refuse.
    with pytest.raises(draft_service.DraftNotReadyError):
        await draft_service.approve_draft(db, draft, editor_id=gm_user.id)


async def test_approve_merge_draft_deletes_source_proposal(
    db: AsyncSession, campaign: Campaign, gm_user: User
):
    from app.services import draft_service

    target = await _make_entry(db, campaign, title="The Tavern", body="Existing body.")
    proposal = LoreEntry(
        campaign_id=campaign.id,
        entry_type=LoreType.settlement,
        title="The Tavern",
        body="New session detail.",
        proposed_by_bot=True,
        proposed_for_entry_id=target.id,
    )
    db.add(proposal)
    await db.flush()

    with patch("app.services.draft_service._enqueue_llm_task"):
        draft = await draft_service.start_merge_draft(
            db, target, proposal, requested_by=gm_user.id
        )
    draft.status = LoreDraftStatus.ready
    draft.current_body = "Merged body containing both."
    await db.flush()

    await draft_service.approve_draft(db, draft, editor_id=gm_user.id)

    # Proposal is gone too.
    proposal_leftover = await db.scalar(
        select(LoreEntry).where(LoreEntry.id == proposal.id)
    )
    assert proposal_leftover is None


async def test_discard_keeps_source_proposal(
    db: AsyncSession, campaign: Campaign, gm_user: User
):
    from app.services import draft_service

    target = await _make_entry(db, campaign)
    proposal = LoreEntry(
        campaign_id=campaign.id,
        entry_type=target.entry_type,
        title="Proposal",
        body="...",
        proposed_by_bot=True,
        proposed_for_entry_id=target.id,
    )
    db.add(proposal)
    await db.flush()

    with patch("app.services.draft_service._enqueue_llm_task"):
        draft = await draft_service.start_merge_draft(
            db, target, proposal, requested_by=gm_user.id
        )

    await draft_service.discard_draft(db, draft)

    # Proposal survives the discard so the GM can retry.
    survivor = await db.scalar(select(LoreEntry).where(LoreEntry.id == proposal.id))
    assert survivor is not None


# ── Endpoint tests ─────────────────────────────────────────────────────────────


async def test_create_and_get_draft_endpoints(
    gm_client: AsyncClient, campaign: Campaign, db: AsyncSession
):
    entry = await _make_entry(db, campaign)

    with patch("app.services.draft_service._enqueue_llm_task"):
        resp = await gm_client.post(
            f"/api/campaigns/{campaign.id}/lore/{entry.id}/drafts",
            json={"directives": "tighten the prose"},
        )
    assert resp.status_code == 201, resp.text
    body = resp.json()
    assert body["status"] == "generating"
    assert body["lore_entry_id"] == str(entry.id)
    assert body["last_directive"] == "tighten the prose"

    resp = await gm_client.get(f"/api/campaigns/{campaign.id}/lore/{entry.id}/draft")
    assert resp.status_code == 200
    assert resp.json()["id"] == body["id"]


async def test_create_draft_returns_409_when_one_exists(
    gm_client: AsyncClient, campaign: Campaign, db: AsyncSession
):
    entry = await _make_entry(db, campaign)
    with patch("app.services.draft_service._enqueue_llm_task"):
        first = await gm_client.post(
            f"/api/campaigns/{campaign.id}/lore/{entry.id}/drafts", json={}
        )
        assert first.status_code == 201
        second = await gm_client.post(
            f"/api/campaigns/{campaign.id}/lore/{entry.id}/drafts", json={}
        )
    assert second.status_code == 409


async def test_create_draft_forbidden_for_non_gm(
    player_client: AsyncClient, campaign_with_player: Campaign, db: AsyncSession
):
    entry = await _make_entry(db, campaign_with_player)
    resp = await player_client.post(
        f"/api/campaigns/{campaign_with_player.id}/lore/{entry.id}/drafts",
        json={},
    )
    assert resp.status_code == 403


async def test_patch_draft_inline_edit(
    gm_client: AsyncClient, campaign: Campaign, db: AsyncSession
):
    entry = await _make_entry(db, campaign)
    with patch("app.services.draft_service._enqueue_llm_task"):
        create = await gm_client.post(
            f"/api/campaigns/{campaign.id}/lore/{entry.id}/drafts", json={}
        )
    draft_id = create.json()["id"]
    edit = {
        "url": f"/api/campaigns/{campaign.id}/lore/{entry.id}/drafts/{draft_id}",
        "json": {"current_body": "GM edited body."},
    }

    # While it is being written, the model's text would replace the edit (#1694).
    assert (await gm_client.patch(**edit)).status_code == 409

    draft = await db.get(LoreEntryDraft, uuid.UUID(draft_id))
    draft.status = LoreDraftStatus.ready
    await db.flush()
    resp = await gm_client.patch(**edit)
    assert resp.status_code == 200
    assert resp.json()["current_body"] == "GM edited body."


async def test_iterate_endpoint_requires_ready_status(
    gm_client: AsyncClient, campaign: Campaign, db: AsyncSession
):
    entry = await _make_entry(db, campaign)
    with patch("app.services.draft_service._enqueue_llm_task"):
        create = await gm_client.post(
            f"/api/campaigns/{campaign.id}/lore/{entry.id}/drafts", json={}
        )
    draft_id = create.json()["id"]

    resp = await gm_client.post(
        f"/api/campaigns/{campaign.id}/lore/{entry.id}/drafts/{draft_id}/iterate",
        json={"comments": "more detail please"},
    )
    # Still generating.
    assert resp.status_code == 409


async def test_approve_endpoint_persists_draft(
    gm_client: AsyncClient, campaign: Campaign, db: AsyncSession
):
    entry = await _make_entry(db, campaign, body="Old body.")
    with patch("app.services.draft_service._enqueue_llm_task"):
        create = await gm_client.post(
            f"/api/campaigns/{campaign.id}/lore/{entry.id}/drafts", json={}
        )
    draft_id = uuid.UUID(create.json()["id"])

    # Simulate the worker finishing.
    draft = await db.get(LoreEntryDraft, draft_id)
    draft.status = LoreDraftStatus.ready
    draft.current_body = "New rephrased body."
    await db.flush()

    resp = await gm_client.post(
        f"/api/campaigns/{campaign.id}/lore/{entry.id}/drafts/{draft_id}/approve"
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["body"] == "New rephrased body."

    # Draft is gone.
    assert await db.get(LoreEntryDraft, draft_id) is None


async def test_discard_endpoint_removes_draft(
    gm_client: AsyncClient, campaign: Campaign, db: AsyncSession
):
    entry = await _make_entry(db, campaign)
    with patch("app.services.draft_service._enqueue_llm_task"):
        create = await gm_client.post(
            f"/api/campaigns/{campaign.id}/lore/{entry.id}/drafts", json={}
        )
    draft_id = uuid.UUID(create.json()["id"])

    resp = await gm_client.delete(
        f"/api/campaigns/{campaign.id}/lore/{entry.id}/drafts/{draft_id}"
    )
    assert resp.status_code == 204
    assert await db.get(LoreEntryDraft, draft_id) is None


async def test_get_draft_returns_404_when_none(
    gm_client: AsyncClient, campaign: Campaign, db: AsyncSession
):
    entry = await _make_entry(db, campaign)
    resp = await gm_client.get(f"/api/campaigns/{campaign.id}/lore/{entry.id}/draft")
    assert resp.status_code == 404


# ── Worker task: rephrase path produces the LLM output ─────────────────────────


async def test_worker_rephrase_writes_llm_result(
    db: AsyncSession, campaign: Campaign, gm_user: User
):
    """Drives the testable worker core directly with the per-test session."""
    from app.services import draft_service
    from app.tasks.reminder_tasks import run_lore_entry_draft_generation

    entry = await _make_entry(db, campaign, body="Verbose original.")
    with patch("app.services.draft_service._enqueue_llm_task"):
        draft = await draft_service.start_rephrase_draft(
            db, entry, directives="be concise", requested_by=gm_user.id
        )

    fake_llm_cfg = LLMConfig(
        endpoint_url="http://fake",
        api_key="",
        model="",
        context_tokens=128_000,
        provider="",
    )

    with patch(
        "app.services.settings_service.get_llm_config",
        new=AsyncMock(return_value=fake_llm_cfg),
    ), patch(
        "app.services.audio_service.rephrase_lore_entry_body",
        new=AsyncMock(return_value="Concise rephrased body."),
    ):
        await run_lore_entry_draft_generation(db, draft.id)

    await db.refresh(draft)
    assert draft.status == LoreDraftStatus.ready
    assert draft.current_body == "Concise rephrased body."
    assert draft.last_error is None


async def test_worker_merge_uses_proposal_body(
    db: AsyncSession, campaign: Campaign, gm_user: User
):
    """Merge path calls merge_lore_entry_body with the proposal's body."""
    from app.services import draft_service
    from app.tasks.reminder_tasks import run_lore_entry_draft_generation

    target = await _make_entry(db, campaign, title="Tavern", body="Existing body.")
    proposal = LoreEntry(
        campaign_id=campaign.id,
        entry_type=LoreType.settlement,
        title="Tavern",
        body="The owner's name is Mira.",
        proposed_by_bot=True,
        proposed_for_entry_id=target.id,
    )
    db.add(proposal)
    await db.flush()

    with patch("app.services.draft_service._enqueue_llm_task"):
        draft = await draft_service.start_merge_draft(
            db, target, proposal, requested_by=gm_user.id
        )

    fake_llm_cfg = LLMConfig(
        endpoint_url="http://fake",
        api_key="",
        model="",
        context_tokens=128_000,
        provider="",
    )
    merge_mock = AsyncMock(return_value="Existing body. Owner: Mira.")

    with patch(
        "app.services.settings_service.get_llm_config",
        new=AsyncMock(return_value=fake_llm_cfg),
    ), patch(
        "app.services.audio_service.merge_lore_entry_body",
        new=merge_mock,
    ):
        await run_lore_entry_draft_generation(db, draft.id)

    # Confirm merge was called with the proposal's body, not the empty seed.
    call_args = merge_mock.await_args
    assert call_args is not None
    existing_arg, new_arg = call_args.args[0], call_args.args[1]
    assert existing_arg == "Existing body."
    assert new_arg == "The owner's name is Mira."

    await db.refresh(draft)
    assert draft.status == LoreDraftStatus.ready
    assert draft.current_body == "Existing body. Owner: Mira."


# ── #1195: a merge draft is a merge or a failure, never a silent append ──────

_MERGE_CFG = LLMConfig(
    endpoint_url="http://fake",
    api_key="",
    model="",
    context_tokens=128_000,
    provider="",
)


async def test_the_merge_asks_for_an_uncapped_reply():
    """A cap let a thinking model spend it all before answering (#1195)."""
    from app.services import audio_service

    model = AsyncMock(return_value="Merged.")
    with patch.object(audio_service, "generate_structured_text", new=model):
        out = await audio_service.merge_lore_entry_body(
            "Old.", "New.", "Tavern", _MERGE_CFG
        )
    assert out == "Merged."
    assert model.await_args.kwargs["max_tokens"] is None


@pytest.mark.parametrize(
    "reply",
    [AsyncMock(return_value="  "), AsyncMock(side_effect=RuntimeError("empty"))],
)
async def test_the_direct_approval_still_falls_back_to_an_append(reply):
    from app.services import audio_service

    with patch.object(audio_service, "generate_structured_text", new=reply):
        out = await audio_service.merge_lore_entry_body(
            "Old.", "New.", "Tavern", _MERGE_CFG
        )
    assert out == "Old.\n\nNew."


@pytest.mark.parametrize(
    "reply",
    [AsyncMock(return_value="  "), AsyncMock(side_effect=RuntimeError("empty"))],
)
async def test_without_the_fallback_a_failed_merge_raises(reply):
    from app.services import audio_service

    with patch.object(audio_service, "generate_structured_text", new=reply):
        with pytest.raises(RuntimeError):
            await audio_service.merge_lore_entry_body(
                "Old.", "New.", "Tavern", _MERGE_CFG, fallback_append=False
            )


async def test_a_merge_draft_whose_model_returns_nothing_fails_unchanged(
    db: AsyncSession, campaign: Campaign, gm_user: User
):
    """The draft fails with its seed untouched, so the GM can start it over,
    rather than reading an append as a merge (#1195)."""
    from app.services import audio_service, draft_service
    from app.tasks.reminder_tasks import run_lore_entry_draft_generation

    target = await _make_entry(db, campaign, title="Tavern", body="Existing body.")
    proposal = LoreEntry(
        campaign_id=campaign.id,
        entry_type=LoreType.settlement,
        title="Tavern",
        body="The owner's name is Mira.",
        proposed_by_bot=True,
        proposed_for_entry_id=target.id,
    )
    db.add(proposal)
    await db.flush()
    with patch("app.services.draft_service._enqueue_llm_task"):
        draft = await draft_service.start_merge_draft(
            db, target, proposal, requested_by=gm_user.id
        )

    with patch(
        "app.services.settings_service.get_llm_config",
        new=AsyncMock(return_value=_MERGE_CFG),
    ), patch.object(
        audio_service, "generate_structured_text", new=AsyncMock(return_value="")
    ):
        await run_lore_entry_draft_generation(db, draft.id)

    await db.refresh(draft)
    assert draft.status == LoreDraftStatus.failed
    assert draft.last_error
    assert draft.current_body == "Existing body."


async def test_worker_records_failure_on_llm_error(
    db: AsyncSession, campaign: Campaign, gm_user: User
):
    from app.services import draft_service
    from app.tasks.reminder_tasks import run_lore_entry_draft_generation

    entry = await _make_entry(db, campaign)
    with patch("app.services.draft_service._enqueue_llm_task"):
        draft = await draft_service.start_rephrase_draft(
            db, entry, directives=None, requested_by=gm_user.id
        )

    fake_llm_cfg = LLMConfig(
        endpoint_url="http://fake",
        api_key="",
        model="",
        context_tokens=128_000,
        provider="",
    )

    with patch(
        "app.services.settings_service.get_llm_config",
        new=AsyncMock(return_value=fake_llm_cfg),
    ), patch(
        "app.services.audio_service.rephrase_lore_entry_body",
        new=AsyncMock(side_effect=RuntimeError("LLM exploded")),
    ):
        await run_lore_entry_draft_generation(db, draft.id)

    refreshed = await db.scalar(
        select(LoreEntryDraft).where(LoreEntryDraft.id == draft.id)
    )
    assert refreshed is not None
    assert refreshed.status == LoreDraftStatus.failed
    assert "LLM exploded" in (refreshed.last_error or "")


# ── A rewrite that stops half way is not a rewrite (#1689) ───────────────────


def _cut_short_transport():
    """A provider whose reply ends at its length limit."""
    from unittest.mock import MagicMock

    reply = MagicMock()
    reply.status_code = 200
    reply.raise_for_status = MagicMock()
    reply.json.return_value = {
        "choices": [{"message": {"content": "The mill is"}, "finish_reason": "length"}],
        "usage": {"prompt_tokens": 40, "completion_tokens": 900},
    }
    return patch("httpx.AsyncClient.post", new=AsyncMock(return_value=reply))


_CUT_SHORT_CFG = LLMConfig(
    endpoint_url="http://fake/v1/chat/completions",
    api_key="",
    model="m",
    context_tokens=128_000,
    provider="",
)


async def test_a_draft_cut_short_fails_with_the_page_untouched(
    db: AsyncSession, campaign: Campaign, gm_user: User
):
    from app.services import draft_service
    from app.services.llm_service import ReplyCutShort
    from app.tasks.reminder_tasks import run_lore_entry_draft_generation

    entry = await _make_entry(db, campaign)
    before = entry.body
    with patch("app.services.draft_service._enqueue_llm_task"):
        draft = await draft_service.start_rephrase_draft(
            db, entry, directives=None, requested_by=gm_user.id
        )
    with patch(
        "app.services.settings_service.get_llm_config",
        new=AsyncMock(return_value=_CUT_SHORT_CFG),
    ), _cut_short_transport():
        await run_lore_entry_draft_generation(db, draft.id)

    await db.refresh(draft)
    assert draft.status == LoreDraftStatus.failed
    assert draft.last_error == str(ReplyCutShort())
    assert draft.current_body == before
    assert entry.body == before


@pytest.mark.parametrize("helper", ["merge", "rephrase", "expand", "promote"])
async def test_no_page_text_is_taken_from_a_reply_cut_short(helper):
    from app.services import audio_service
    from app.services.llm_service import ReplyCutShort

    cfg = _CUT_SHORT_CFG
    call = {
        "merge": lambda: audio_service.merge_lore_entry_body(
            "Old.", "New.", "Mill", cfg, fallback_append=False
        ),
        "rephrase": lambda: audio_service.rephrase_lore_entry_body("Old.", "Mill", cfg),
        "expand": lambda: audio_service.expand_lore_entry_backstory(
            "Old.", "Mill", "npc", None, None, cfg
        ),
        "promote": lambda: audio_service.promote_lore_entry_body(
            "Old.", "New.", "Mill", "npc", "", cfg
        ),
    }[helper]
    with _cut_short_transport(), pytest.raises(ReplyCutShort):
        await call()


async def test_a_direct_merge_cut_short_appends_instead():
    from app.services import audio_service

    with _cut_short_transport():
        out = await audio_service.merge_lore_entry_body(
            "Old.", "New.", "Mill", _CUT_SHORT_CFG
        )
    assert out == "Old.\n\nNew."


# ── What a draft shows, and to whom (#1692) ──────────────────────────────────


@pytest.mark.parametrize(
    ("method", "tail", "payload"),
    [
        ("GET", "draft", None),
        ("PATCH", "drafts/{id}", {"current_body": "Mine now."}),
        ("POST", "drafts/{id}/iterate", {"comments": "Shorter."}),
        ("POST", "drafts/{id}/approve", None),
        ("POST", "drafts/{id}/reset", None),
        ("DELETE", "drafts/{id}", None),
    ],
)
async def test_a_player_can_do_nothing_with_a_draft(
    player_client: AsyncClient,
    db: AsyncSession,
    campaign: Campaign,
    gm_user: User,
    method,
    tail,
    payload,
):
    from app.services import draft_service

    entry = await _make_entry(db, campaign)
    before = entry.body
    with patch("app.services.draft_service._enqueue_llm_task") as enqueue:
        draft = await draft_service.start_rephrase_draft(
            db, entry, directives=None, requested_by=gm_user.id
        )
        draft.status = LoreDraftStatus.ready
        draft.current_body = "What only the GMs have read."
        await db.commit()
        enqueue.reset_mock()
        response = await player_client.request(
            method,
            f"/api/campaigns/{campaign.id}/lore/{entry.id}/" + tail.format(id=draft.id),
            json=payload,
        )
        enqueue.assert_not_called()
    assert response.status_code == 403, response.text
    assert "What only the GMs" not in response.text
    await db.refresh(draft)
    await db.refresh(entry)
    assert draft.current_body == "What only the GMs have read."
    assert entry.body == before


async def test_a_gm_block_in_a_draft_is_kept_and_never_sent(
    db: AsyncSession, campaign: Campaign, gm_user: User
):
    from app.services import audio_service, draft_service
    from app.tasks.reminder_tasks import run_lore_entry_draft_generation

    entry = await _make_entry(db, campaign)
    with patch("app.services.draft_service._enqueue_llm_task"):
        draft = await draft_service.start_rephrase_draft(
            db, entry, directives=None, requested_by=gm_user.id
        )
    secret = "The miller is the Duke's spy."
    draft.current_body = f"An old mill.\n\n:::gm\n{secret}\n:::\n"
    await db.commit()

    model = AsyncMock(return_value="A mill older than the town.")
    with patch(
        "app.services.settings_service.get_llm_config",
        new=AsyncMock(return_value=_CUT_SHORT_CFG),
    ), patch.object(audio_service, "generate_structured_text", new=model):
        await run_lore_entry_draft_generation(db, draft.id)

    model.assert_awaited_once()
    sent = f"{model.await_args.args} {model.await_args.kwargs}"
    assert "An old mill." in sent
    assert secret not in sent
    await db.refresh(draft)
    assert draft.status == LoreDraftStatus.ready
    assert "A mill older than the town." in draft.current_body
    assert f":::gm\n{secret}\n:::" in draft.current_body
