"""A page's summary never tells the table what an edit took away (#1646)."""

from __future__ import annotations

import uuid
from contextlib import asynccontextmanager
from unittest.mock import AsyncMock, patch

import pytest

from app.models.lore_entry import LoreEntry
from app.providers.llm import LLMConfig
from app.services import lore_service
from app.services.llm_service import ReplyCutShort
from tests.wiki.test_wiki_edit_api import _create, _lore, _read, _save

ENQUEUE = "app.services.lore_service.enqueue_lore_entry_summary"
SECRET = "Hesta is secretly the duke's daughter."


async def _summarised(api, world, db, title, body, summary, **kw) -> LoreEntry:
    page = await _create(api, world, title, body, **kw)
    entry = await db.get(LoreEntry, uuid.UUID(page["id"]))
    entry.summary = summary
    await db.flush()
    return entry


async def _identity(api, world, entry, **body):
    r = await api("dana", "PUT", _lore(world, entry.id, "identity"), json=body)
    assert r.status_code == 200, r.text


@pytest.mark.parametrize(
    "text",
    [
        f"She keeps the inn.\n\n:::gm\n{SECRET}\n:::",
        "She keeps the inn.",
        f":::gm\nShe keeps the inn.\n\n{SECRET}\n:::",
    ],
    ids=["hidden", "deleted", "all hidden"],
)
async def test_text_taken_from_the_table_takes_the_summary_with_it(
    api, world, db, text
):
    entry = await _summarised(
        api, world, db, "Hesta", f"She keeps the inn.\n\n{SECRET}", SECRET
    )
    r = await _save(api, world, "dana", entry.id, text=text)
    assert r.status_code == 200, r.text

    seen = await _read(api, world, "priya", entry.id)
    assert not seen["summary"]
    assert "daughter" not in str(seen)
    listed = await api("priya", "GET", _lore(world))
    assert "daughter" not in listed.text


async def test_text_only_added_keeps_the_summary_until_the_new_one(api, world, db):
    entry = await _summarised(
        api, world, db, "Hesta", "She keeps the inn.", "Hesta keeps the inn."
    )
    r = await _save(
        api, world, "dana", entry.id, text="She keeps the inn.\n\nShe hates rats."
    )
    assert r.status_code == 200, r.text
    seen = await _read(api, world, "priya", entry.id)
    assert seen["summary"] == "Hesta keeps the inn."


async def test_a_gms_own_note_keeps_the_summary(api, world, db):
    entry = await _summarised(
        api, world, db, "Hesta", "She keeps the inn.", "Hesta keeps the inn."
    )
    with patch(ENQUEUE, new=AsyncMock()) as queued:
        r = await _save(
            api,
            world,
            "dana",
            entry.id,
            text=f"She keeps the inn.\n\n:::gm\n{SECRET}\n:::",
        )
    assert r.status_code == 200, r.text
    await db.refresh(entry)
    assert entry.summary == "Hesta keeps the inn."
    queued.assert_not_awaited()


async def test_a_linked_page_renamed_keeps_this_pages_summary(api, world, db):
    """The rename rewrites the link here; what the table reads is the same."""
    inn = await _create(api, world, "The Gilded Rat", "An inn.")
    entry = await _summarised(
        api, world, db, "Hesta", "She keeps [[The Gilded Rat]].", "Hesta keeps an inn."
    )
    target = await db.get(LoreEntry, uuid.UUID(inn["id"]))
    await lore_service.update_lore_entry(db, target, {"title": "The Silver Rat"})
    await db.refresh(entry)
    assert entry.summary == "Hesta keeps an inn."


async def test_a_rename_drops_the_summary(api, world, db):
    entry = await _summarised(
        api, world, db, "Lady Vex, the vampire", "A noble.", "The vampire Vex is noble."
    )
    await lore_service.update_lore_entry(db, entry, {"title": "Lady Vex"})
    await db.refresh(entry)
    assert entry.summary is None


async def test_hiding_an_items_name_drops_the_summary_that_used_it(api, world, db):
    entry = await _summarised(
        api,
        world,
        db,
        "Crown of Vhal",
        "A dull iron circlet.",
        "The Crown of Vhal is a dull iron circlet.",
        entry_type="artifact",
    )
    with patch(ENQUEUE, new=AsyncMock()) as queued:
        await _identity(
            api, world, entry, player_title="Iron circlet", identified=False
        )
    assert "Vhal" not in str(await _read(api, world, "priya", entry.id))
    queued.assert_awaited_once()

    # Changing nothing the table reads costs nothing.
    entry.summary = "An iron circlet."
    await db.flush()
    with patch(ENQUEUE, new=AsyncMock()) as queued:
        await _identity(
            api, world, entry, player_title="Iron circlet", identified=False
        )
    queued.assert_not_awaited()
    await db.refresh(entry)
    assert entry.summary == "An iron circlet."


async def _run_task(db, entry, model) -> None:
    from app.tasks.reminder_tasks import _generate_lore_entry_summary_async

    @asynccontextmanager
    async def same():
        yield db

    config = LLMConfig(
        endpoint_url="http://llm.local",
        api_key="",
        model="m",
        context_tokens=128_000,
        provider="",
    )
    with (
        patch(
            "app.services.settings_service.get_llm_config",
            new=AsyncMock(return_value=config),
        ),
        patch("app.services.audio_service.generate_structured_text", new=model),
        patch("app.database.task_session", same),
    ):
        await _generate_lore_entry_summary_async(str(entry.id))


async def test_a_summary_of_text_hidden_meanwhile_is_not_stored(api, world, db):
    from sqlalchemy import update

    entry = await _summarised(api, world, db, "Hesta", SECRET, None)

    async def slow(prompt, target, **kwargs):
        assert SECRET in prompt
        # Another request's save, while the model writes.
        await db.execute(
            update(LoreEntry)
            .where(LoreEntry.id == entry.id)
            .values(body=f":::gm\n{SECRET}\n:::")
            .execution_options(synchronize_session=False)
        )
        return SECRET

    await _run_task(db, entry, slow)
    await db.refresh(entry)
    assert entry.summary is None


async def test_the_summary_is_stored_when_nothing_changed(api, world, db):
    entry = await _summarised(api, world, db, "Hesta", "She keeps the inn.", None)

    async def quick(prompt, target, **kwargs):
        return "Hesta keeps the inn."

    await _run_task(db, entry, quick)
    await db.refresh(entry)
    assert entry.summary == "Hesta keeps the inn."


async def test_a_summary_cut_short_leaves_the_one_there_is(api, world, db):
    """Half a sentence is refused by the model call, so the old line stays
    (#1689)."""
    entry = await _summarised(
        api, world, db, "Hesta", "She keeps the inn.", "Hesta keeps the inn."
    )

    async def cut_short(prompt, target, *, whole=False, **kwargs):
        if whole:
            raise ReplyCutShort()
        return "Hesta keeps the"

    await _run_task(db, entry, cut_short)
    await db.refresh(entry)
    assert entry.summary == "Hesta keeps the inn."
