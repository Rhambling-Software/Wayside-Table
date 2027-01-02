"""Drawing from the written lists (#1858): an NPC, a voice, and 1 line of either."""

import random
import re
from collections.abc import Sequence

from app.names.pronouns import PronounSet
from app.prep_lists.people import HIDES, LOOKS, OCCUPATIONS, WANTS
from app.prep_lists.voices import HABITS, SAYINGS, SPEECH

#: The lines "Change" can replace, by the field a made NPC keeps them in.
NPC_LINES: dict[str, tuple[str, ...]] = {
    "occupation": OCCUPATIONS,
    "want": WANTS,
    "secret": HIDES,
    "look": LOOKS,
    "voice_cue": SPEECH,
}
VOICE_LINES: dict[str, tuple[str, ...]] = {
    "speech": SPEECH,
    "habit": HABITS,
    "says": SAYINGS,
}

_SLOT = re.compile(r"\{(they|them|their|theirs|themself)\}")


def fill(line: str, pronouns: PronounSet) -> str:
    """*line* with the person's own pronouns in it."""
    forms = {
        "they": pronouns.subject,
        "them": pronouns.object,
        "their": pronouns.determiner,
        "theirs": pronouns.possessive,
        "themself": pronouns.reflexive,
    }
    return _SLOT.sub(lambda m: forms[m.group(1)], line)


def line(
    options: Sequence[str],
    pronouns: PronounSet,
    rng: random.Random,
    *,
    instead_of: str | None = None,
) -> str:
    """1 line, never the one it replaces."""
    filled = [fill(x, pronouns) for x in options]
    return rng.choice([x for x in filled if x != instead_of])


def npc_lines(pronouns: PronounSet, rng: random.Random) -> dict[str, str]:
    return {k: line(v, pronouns, rng) for k, v in NPC_LINES.items()}


def voice_lines(pronouns: PronounSet, rng: random.Random) -> dict[str, str]:
    return {k: line(v, pronouns, rng) for k, v in VOICE_LINES.items()}
