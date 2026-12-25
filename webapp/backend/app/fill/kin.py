"""Family words and job titles that follow a person's pronouns (#1376, D378).

The recipes (``fill_data.json``) hold the neutral words: "the owner's child",
"the owner's sibling", "Stable boy". A rolled person has pronouns, and the word
written on their page follows them: she/her gives daughter, sister, wife and
Stable girl; he/him gives son, brother, husband and Stable boy; every other set
gives child, sibling, spouse and Stable person (:func:`app.names.pronouns.family_of`).
Neutral job titles take "person" (owner, 2026-12-04, wording bc-012): Delivery
person, not Delivery runner.
Husband, wife and partner follow each person's own pronouns, so a same-gender
couple rolls as naturally as any.

The feedback site's companies page (``fill-engine.js``) keeps the neutral
words; this is Wayside Table's side only.
"""

from __future__ import annotations

import re

#: Neutral relation → (she, he). A relation not listed reads the same for
#: everyone (cousin, partner, ward, guardian, found family).
RELATION_WORDS: dict[str, tuple[str, str]] = {
    "the owner's child": ("the owner's daughter", "the owner's son"),
    "the owner's sibling's child": ("the owner's niece", "the owner's nephew"),
    "the owner's godchild": ("the owner's goddaughter", "the owner's godson"),
    "the owner's grandchild": ("the owner's granddaughter", "the owner's grandson"),
    "the owner's sibling": ("the owner's sister", "the owner's brother"),
    "the owner's in-law": ("the owner's sister-in-law", "the owner's brother-in-law"),
    "the owner's old friend's child": (
        "the owner's old friend's daughter",
        "the owner's old friend's son",
    ),
    "the owner's spouse": ("the owner's wife", "the owner's husband"),
}

#: The relation a family firm's "& Sons" and "& Daughters" count (#1376).
CHILD = "the owner's child"

#: Relations a company has at most one of between them: the owner has one
#: spouse or partner.
ONE_OF = frozenset({"the owner's spouse", "the owner's partner"})


#: Neutral relations whose recipe label is not the word a page shows
#: (wording bc-010): the recipes say "in-law", a page says "sibling-in-law".
NEUTRAL_WORDS: dict[str, str] = {
    "the owner's in-law": "the owner's sibling-in-law",
}


def relation_word(label: str, family: str) -> str:
    """*label* (a neutral relation from the recipes) for a person of
    *family* (``she``, ``he`` or ``neutral``)."""
    pair = RELATION_WORDS.get(label)
    if pair is None or family not in ("she", "he"):
        return NEUTRAL_WORDS.get(label, label)
    return pair[0] if family == "she" else pair[1]


#: Titles the recipes write for one gender, by (she, he, everyone else).
#: Trade ranks used for anyone (Master brewer, Journeyman, Ferryman) are left
#: as they are; these are the ones that name a boy, a maid or a lord.
TITLE_WORDS: dict[str, tuple[str, str, str]] = {
    "Chambermaid": ("Chambermaid", "Chamber servant", "Chamber servant"),
    "Lord marshal": ("Lady marshal", "Lord marshal", "Marshal"),
    "Potboy": ("Potgirl", "Potboy", "Pot washer"),
    "Delivery boy": ("Delivery girl", "Delivery boy", "Delivery person"),
    "Copy boy": ("Copy girl", "Copy boy", "Copy person"),
    # Not "Call girl", which means something else.
    "Call boy": ("Call person", "Call boy", "Call person"),
}
_BOY = re.compile(r"\bboy\b")
_MAN = re.compile(r"'s man\b")


def title_word(title: str, family: str) -> str:
    """A job title for a person of *family*. The recipes write "Stable boy"
    and "Insurer's man"; she/her reads "Stable girl" and "Insurer's woman",
    he/him keeps them, and everyone else reads "Stable person" and "Insurer's
    agent". A title with no gendered word is unchanged."""
    if title in TITLE_WORDS:
        she, he, other = TITLE_WORDS[title]
        return {"she": she, "he": he}.get(family, other)
    if family == "he":
        return title
    if _BOY.search(title):
        if family == "she":
            return _BOY.sub("girl", title)
        if "'s boy" in title:
            return title.replace("'s boy", "'s apprentice")
        return _BOY.sub("person", title)
    if _MAN.search(title):
        return _MAN.sub("'s woman" if family == "she" else "'s agent", title)
    return title


def firm_words(sons: int, daughters: int) -> list[str]:
    """The gendered family words a firm may carry, given how many of the
    owner's children work there by their pronouns: "Sons" and "Daughters" each
    need at least one, "Son" and "Daughter" exactly one."""
    words: list[str] = []
    if sons >= 1:
        words.append("Sons")
    if sons == 1:
        words.append("Son")
    if daughters >= 1:
        words.append("Daughters")
    if daughters == 1:
        words.append("Daughter")
    return words
