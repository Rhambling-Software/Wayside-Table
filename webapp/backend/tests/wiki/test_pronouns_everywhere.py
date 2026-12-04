"""The AI keeps everyone's pronouns, everywhere it writes (#1378, slice A).

How a pronoun string is written into a prompt (a known label or a five-form
set is spelled out, anything else is passed through as typed), and that the
prompts which had none now carry the block: the GM Workbench's tools, the
instant NPC's rolled pronouns, a name's one-line description and the title
suggestions. The Test the bot summary's own test is in ``test_recording_tests``.
"""

from __future__ import annotations

from unittest.mock import AsyncMock, patch

import pytest

from app.providers.llm import LLMConfig
from app.services import generation_service, name_service, pronoun_context
from app.services.pronoun_context import HEADING, MAX_PRONOUN_CHARS
from tests.wiki.test_pronouns_in_prompts import (
    _pronouns,
    _wiki_people,
)

CFG = LLMConfig(
    endpoint_url="http://fake",
    api_key="",
    model="",
    context_tokens=128_000,
    provider="",
)

SHE = "she/her (she, her, her, hers, herself)"
THEY = "they/them (they, them, their, theirs, themselves)"


# ── The parser and the line ──────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("typed", "written"),
    [
        ("she/her", SHE),
        ("  She / Her ", SHE),
        ("HE/HIM", "he/him (he, him, his, his, himself)"),
        ("they/them", THEY),
        (
            "she/they",
            "she/they (she or they, her or them, her or their, hers or theirs, "
            "herself or themselves)",
        ),
        (
            "he/they",
            "he/they (he or they, him or them, his or their, his or theirs, "
            "himself or themselves)",
        ),
        (
            "he/she",
            "he/she (he or she, him or her, his or her, his or hers, "
            "himself or herself)",
        ),
        (
            "xe/xem/xyr/xyrs/xemself",
            "xe/xem/xyr/xyrs/xemself (xe, xem, xyr, xyrs, xemself)",
        ),
    ],
)
def test_a_known_or_five_form_set_is_spelled_out(typed, written):
    assert pronoun_context.pronoun_text(typed) == written


@pytest.mark.parametrize("typed", ["any", "ask me", "it/its", "xe/xem", "he/him!"])
def test_anything_else_is_passed_through_cleaned(typed):
    assert pronoun_context.parse_pronouns(typed) is None
    assert pronoun_context.pronoun_text(typed) == typed


def test_junk_is_one_short_line_and_empty_is_nothing():
    junk = "ask me\n\n" + "x" * 200
    out = pronoun_context.pronoun_text(junk)
    assert "\n" not in out and len(out) <= MAX_PRONOUN_CHARS
    assert pronoun_context.pronoun_text(None) == ""
    assert pronoun_context.pronoun_text("   ") == ""


def test_a_long_custom_set_is_not_truncated():
    forms = ["a" * 20, "b" * 20, "c" * 20, "d" * 20, "e" * 20]
    typed = "/".join(forms)
    assert len(typed) > MAX_PRONOUN_CHARS
    out = pronoun_context.pronoun_text(typed)
    assert out == f"{typed} ({', '.join(forms)})"
    # Six letters too many is no form: passed through, clipped.
    too_long = "/".join(["a" * 21] * 5)
    assert pronoun_context.parse_pronouns(too_long) is None
    assert len(pronoun_context.pronoun_text(too_long)) <= MAX_PRONOUN_CHARS


def test_a_line_already_written_is_written_again_the_same():
    once = pronoun_context.pronoun_text("xe/xem/xyr/xyrs/xemself")
    assert pronoun_context.pronoun_text(once) == once
    assert pronoun_context.pronoun_text(SHE) == SHE


def test_the_page_line_carries_the_five_forms():
    assert pronoun_context.of_page("Ilse", "they/them") == (
        f"Pronouns of Ilse: {THEY}. Use them for this entry's subject, and "
        "guess nobody else's."
    )
    assert pronoun_context.of_page("Ilse", "ask me").startswith(
        "Pronouns of Ilse: ask me."
    )


# ── Gap 1: the GM Workbench ──────────────────────────────────────────────────


async def _run(db, world, tool_id, params):
    prompts: list[str] = []
    systems: list[str] = []

    async def model(prompt, _cfg, *args, **kwargs):
        prompts.append(prompt)
        systems.append(kwargs.get("system_prompt") or "")
        return "{}"

    tool = generation_service.get_tool(tool_id)
    campaign = await generation_service.load_campaign(db, world.campaign.id)
    with patch.object(generation_service, "generate_structured_text", model):
        # What the model answers is not what is tested; the prompt is.
        try:
            await generation_service.run_tool(
                db, tool, campaign, tool.input_model(**params).model_dump(), CFG
            )
        except Exception:  # noqa: BLE001
            pass
    return prompts[0], systems[0]


async def test_a_workbench_tool_is_told_who_the_gm_names(db, world):
    await _pronouns(db, world)
    await _wiki_people(db, world)
    prompt, _system = await _run(
        db,
        world,
        "loot_parcel",
        {"source": "the strongbox of Captain Ilse Varn, left to Wren Halloway"},
    )
    assert HEADING in prompt
    assert f"- Captain Ilse Varn: {THEY}" in prompt
    assert f"- Wren Halloway: {SHE} (played by Marcus)" in prompt
    # A GM-only page the text does not name, or any page it does not name, is
    # not listed.
    assert "Lord Varrick" not in prompt
    assert "Hesper Coyle" not in prompt


async def test_a_workbench_tool_never_lists_a_gm_only_page_it_names(db, world):
    await _wiki_people(db, world)
    prompt, _system = await _run(
        db, world, "loot_parcel", {"source": "the cabin of Lord Varrick"}
    )
    assert "- Lord Varrick:" not in prompt


# ── Gap 1b: the instant NPC rolls its pronouns ───────────────────────────────


async def test_instant_npc_rolls_from_the_campaigns_mix(db, world):
    world.campaign.pronoun_mix = {
        "weights": {"she": 0, "he": 100, "they": 0, "more": 0},
        "neopronouns": [],
        "custom": [],
    }
    await db.flush()
    prompt, system = await _run(db, world, "instant_npc", {"count": 3})
    assert "1. he/him\n2. he/him\n3. he/him" in prompt
    # The NPCs' own list, not the players' block above it.
    npcs = prompt.split("Pronouns for the NPCs", 1)[1].split("\n\n", 1)[0]
    assert "she/her" not in npcs
    assert "use exactly those" in system


async def test_instant_npc_can_roll_a_neopronoun_set_in_five_forms(db, world):
    world.campaign.pronoun_mix = {
        "weights": {"she": 0, "he": 0, "they": 0, "more": 100},
        "neopronouns": ["xe"],
        "custom": [],
    }
    await db.flush()
    prompt, _system = await _run(db, world, "instant_npc", {"count": 2})
    assert "1. xe/xem/xyr/xyrs/xemself\n2. xe/xem/xyr/xyrs/xemself" in prompt


async def test_instant_npc_with_the_default_mix_rolls_one_set_each(db, world):
    prompt, _system = await _run(db, world, "instant_npc", {"count": 4})
    rolled = [
        line for line in prompt.splitlines() if line[:3] in ("1. ", "2. ", "3. ", "4. ")
    ]
    assert len(rolled) == 4


# ── Gap 2: a name's description ──────────────────────────────────────────────


async def _describe(**kw) -> str:
    transport = AsyncMock(return_value='{"description": "A ferrywoman."}')
    with patch("app.services.llm_service.generate_structured_text", new=transport):
        await name_service.describe(
            llm_cfg=CFG,
            kind="npc",
            style="coast",
            name="Dara Quill",
            campaign_name="The Amberwake Accord",
            system=None,
            **kw,
        )
    return transport.call_args.args[0]


async def test_a_names_description_is_written_with_the_pronouns_the_roll_chose():
    prompt = await _describe(pronouns="they/them")
    assert f"Pronouns of Dara Quill: {THEY}." in prompt
    assert prompt.rstrip().endswith("Write the one line.")


async def test_a_name_with_no_pronouns_adds_no_line():
    assert "Pronouns" not in await _describe()


# ── Gap 4: the title suggestions ─────────────────────────────────────────────


async def test_title_suggestions_carry_the_block_when_given():
    from app.services import audio_service

    transport = AsyncMock(return_value='{"suggestions": []}')
    with patch.object(audio_service, "generate_structured_text", transport):
        await audio_service.generate_session_titles(
            "Campaign: X",
            CFG,
            pronoun_notes=f"{HEADING}\n- Wren: {SHE}\n\n",
        )
    prompt = transport.call_args.args[0]
    assert f"- Wren: {SHE}" in prompt
    assert prompt.index(HEADING) > prompt.index("Campaign: X")
    assert prompt.index(HEADING) < prompt.index("Suggest 3")
