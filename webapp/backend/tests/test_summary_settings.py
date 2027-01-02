"""How a campaign's summaries are written: the length and instructions (#1869).

What a GM chooses reaches the call that writes the prose and nothing else, is
kept with the summary it wrote, and with nothing chosen every prompt is the one
from before. The compose request itself is checked on the wire in
``test_summary_recompose``.
"""

from __future__ import annotations

import uuid
from importlib import util
from pathlib import Path

import pytest
from sqlalchemy import text

from app.models.campaign import SUMMARY_LENGTHS, CampaignMember, MemberRole
from app.models.session_beat import SummarisationRun
from app.services import beat_service, summary_style, summary_writer
from app.services.summary_style import SummaryStyle

WRITING_PROMPTS = {
    "events": beat_service.COMPOSE_SYSTEM_PROMPT,
    "transcript": summary_writer._SUMMARISE_SYSTEM_PROMPT,
    "notes": summary_writer._REDUCE_SYSTEM_PROMPT,
}
MIGRATION = (
    Path(__file__).resolve().parent.parent
    / "alembic"
    / "versions"
    / "a1869b2c3d4e_summary_settings.py"
)


# ── The prompts ──────────────────────────────────────────────────────────────


@pytest.mark.parametrize("prompt", WRITING_PROMPTS.values(), ids=WRITING_PROMPTS)
def test_nothing_chosen_changes_no_prompt(prompt):
    assert SummaryStyle().apply(prompt) == prompt
    assert SummaryStyle().event_limit == beat_service._COMPOSE_MAX_BEATS


@pytest.mark.parametrize("prompt", WRITING_PROMPTS.values(), ids=WRITING_PROMPTS)
@pytest.mark.parametrize("length", ["short", "long"])
def test_a_length_replaces_the_one_the_prompt_asks_for(prompt, length):
    """A prompt reworded so its length is not found would quietly keep it."""
    wanted = {
        "short": summary_style._SHORT_PARAGRAPHS,
        "long": summary_style._LONG_PARAGRAPHS,
    }[length]
    asked = SummaryStyle(length).apply(prompt)
    assert asked.count(wanted) == 1
    assert not [p for p in summary_style._STANDARD_PARAGRAPHS if p in asked]


@pytest.mark.parametrize(
    ("events", "asked"),
    [(5, "2-3"), (12, "2-3"), (20, "2-5"), (36, "6-9"), (48, "7-12"), (60, "7-12")],
)
def test_a_long_summary_of_few_events_is_not_padded(events, asked):
    prompt = SummaryStyle("long").apply(
        beat_service.COMPOSE_SYSTEM_PROMPT, events=events
    )
    assert f"({asked} paragraphs)" in prompt
    assert "never add scenery" in prompt


def test_a_longer_summary_is_written_from_more_events():
    limits = [SummaryStyle(length).event_limit for length in SUMMARY_LENGTHS]
    assert limits == sorted(set(limits))


def test_the_rules_are_said_again_after_the_instructions():
    asked = SummaryStyle(instructions="Present tense.").apply(
        beat_service.COMPOSE_SYSTEM_PROMPT
    )
    assert asked.startswith(beat_service.COMPOSE_SYSTEM_PROMPT)
    after = asked.split("Present tense.")[1]
    for kept in ("who did it", "pronouns", "add nothing"):
        assert kept in after


async def test_only_the_last_call_over_notes_gets_the_style(monkeypatch):
    """The notes are what happened; the summary from them is the writing."""
    asked = []

    async def _dispatch(prompt, *, target, system_prompt, record=None):
        asked.append(system_prompt)
        return "Some prose."

    monkeypatch.setattr(summary_writer, "_dispatch_prose", _dispatch)
    from app.providers.llm import LLMConfig

    await summary_writer._summarise_chunked(
        "[00:00:01] GM: You arrive.\n" * 1200,
        header="",
        target=LLMConfig(
            endpoint_url="http://box.lan", api_key="", model="m", context_tokens=8192
        ),
        style=SummaryStyle("short", "Present tense."),
    )
    assert len(asked) > 2
    assert not [p for p in asked[:-1] if "Present tense." in p]
    assert "Present tense." in asked[-1]


# ── The setting ──────────────────────────────────────────────────────────────


async def test_a_gm_sets_both_and_clears_the_instructions(gm_client, campaign):
    url = f"/api/campaigns/{campaign.id}"
    first = (await gm_client.get(url)).json()
    assert (first["summary_length"], first["summary_instructions"]) == (
        "standard",
        None,
    )
    saved = await gm_client.patch(
        url, json={"summary_length": "short", "summary_instructions": " Dry. "}
    )
    assert saved.status_code == 200
    assert saved.json()["summary_length"] == "short"
    assert saved.json()["summary_instructions"] == "Dry."
    cleared = await gm_client.patch(url, json={"summary_instructions": "  "})
    assert cleared.json()["summary_instructions"] is None
    assert cleared.json()["summary_length"] == "short"


@pytest.mark.parametrize(
    "body",
    [
        {"summary_length": "epic"},
        {"summary_length": None},
        {"summary_instructions": "x" * 501},
    ],
)
async def test_what_is_not_a_setting_is_refused(gm_client, campaign, body):
    answer = await gm_client.patch(f"/api/campaigns/{campaign.id}", json=body)
    assert answer.status_code == 422


async def test_a_player_does_not_read_the_instructions(
    player_client, db, campaign, player_user
):
    """They can name what the players have not found out."""
    campaign.summary_instructions = "Never mention that Oda is the traitor."
    db.add(
        CampaignMember(
            campaign_id=campaign.id, user_id=player_user.id, role=MemberRole.player
        )
    )
    await db.commit()
    answer = await player_client.get(f"/api/campaigns/{campaign.id}")
    assert answer.status_code == 200
    assert "traitor" not in answer.text


# ── What a summary was written with ──────────────────────────────────────────


async def _latest(client, session):
    answer = await client.get(f"/api/sessions/{session.id}/summarisation-runs/latest")
    assert answer.status_code == 200
    return answer.json()


async def test_a_run_says_what_it_was_written_with_and_whether_that_changed(
    gm_client, db, campaign, confirmed_session
):
    # A run from before the settings: standard, with no instructions.
    run = SummarisationRun(session_id=confirmed_session.id, used_beats=True)
    db.add(run)
    await db.commit()
    got = await _latest(gm_client, confirmed_session)
    assert (got["summary_length"], got["summary_instructions"]) == ("standard", None)
    assert got["summary_settings_changed"] is False

    campaign.summary_length = "long"
    await db.commit()
    assert (await _latest(gm_client, confirmed_session))["summary_settings_changed"]

    run.summary_length, run.summary_instructions = "long", "Dry."
    await db.commit()
    got = await _latest(gm_client, confirmed_session)
    assert (got["summary_length"], got["summary_instructions"]) == ("long", "Dry.")
    assert got["summary_settings_changed"] is True

    campaign.summary_instructions = "Dry."
    await db.commit()
    got = await _latest(gm_client, confirmed_session)
    assert got["summary_settings_changed"] is False


# ── The migration ────────────────────────────────────────────────────────────


async def test_a_voice_becomes_the_instructions_and_comes_back(engine):
    from alembic.migration import MigrationContext
    from alembic.operations import Operations

    spec = util.spec_from_file_location("a1869b2c3d4e", MIGRATION)
    module = util.module_from_spec(spec)
    spec.loader.exec_module(module)
    assert module._PREFIX == summary_style.VOICE_PREFIX

    def _step(sync_conn, step):
        with Operations.context(MigrationContext.configure(sync_conn)):
            getattr(module, step)()

    schema = f"mig1869_{uuid.uuid4().hex[:8]}"
    async with engine.connect() as conn:
        transaction = await conn.begin()
        try:
            await conn.execute(text(f"CREATE SCHEMA {schema}"))
            await conn.execute(text(f"SET LOCAL search_path TO {schema}"))
            await conn.execute(
                text(
                    "CREATE TABLE campaigns (id INT PRIMARY KEY, narrative_style TEXT)"
                )
            )
            await conn.execute(text("CREATE TABLE summarisation_runs (id INT)"))
            await conn.execute(
                text(
                    "INSERT INTO campaigns VALUES "
                    "(1, 'A bard '), (2, NULL), (3, '  '), (4, :long)"
                ),
                {"long": "y" * 900},
            )
            await conn.run_sync(_step, "upgrade")
            rows = (
                await conn.execute(
                    text(
                        "SELECT summary_length, summary_instructions "
                        "FROM campaigns ORDER BY id"
                    )
                )
            ).all()
            assert [tuple(row) for row in rows[:3]] == [
                ("standard", "Write in this style: A bard"),
                ("standard", None),
                ("standard", None),
            ]
            assert len(rows[3][1]) == summary_style.MAX_INSTRUCTIONS_CHARS

            await conn.run_sync(_step, "downgrade")
            voices = (
                await conn.execute(
                    text("SELECT narrative_style FROM campaigns ORDER BY id")
                )
            ).scalars()
            assert list(voices)[:3] == ["A bard", None, None]
        finally:
            await transaction.rollback()
