"""Four of the owner's decisions, in one place (#1328, Q255 to Q258).

The owner took the recommended answer to each (D347 to D350). Each lives here,
behind one name, so a change of mind is a small change in this file and nowhere
else.
"""

from __future__ import annotations

# ── FX1 (Q255): the name styles a rolled person draws from ──────────────────
# Recommended: from the campaign's game system. The humans always, and for a
# system with its own peoples the core ancestries in rough proportion (a style
# listed twice is twice as likely). Only styles whose names have a given name
# and a family name can be used (a company's kin share a surname).
_HUMANS = ["hearth", "hearth", "hearth", "sun", "sun", "north", "north"]
SYSTEM_NAME_STYLES: dict[str, list[str]] = {
    "generic": ["hearth", "sun", "north"],
    "pf2e": _HUMANS + ["elf", "dwarf", "halfling", "gnome"],
    "dnd5e": _HUMANS + ["elf", "dwarf", "halfling", "gnome", "dragonborn", "tiefling"],
}


def name_styles_for(system: str | None) -> list[str]:
    """The person-name styles for a rolled person in a campaign of *system*."""
    return list(SYSTEM_NAME_STYLES.get(system or "", SYSTEM_NAME_STYLES["generic"]))


# ── FX2 (Q256): which rolled pages get the AI one-line summary ──────────────
# Recommended: only a page with body text. ``"with_text"`` or ``"always"``.
SUMMARISE_ROLLED_PAGES = "with_text"


def should_summarise(body: str) -> bool:
    """Whether a rolled page, once saved, is queued for the one-line summary.
    (The summary path itself also skips a page whose text is all GM blocks.)"""
    if SUMMARISE_ROLLED_PAGES == "always":
        return True
    return bool((body or "").strip())


# ── FX3 (Q257): where the magic trade is offered ─────────────────────────────
# Recommended: where the system sells magic.
SYSTEMS_THAT_SELL_MAGIC = frozenset({"pf2e", "dnd5e"})


def system_sells_magic(system: str | None) -> bool:
    return (system or "") in SYSTEMS_THAT_SELL_MAGIC


# ── FX4 (Q258): where the company's extras go ────────────────────────────────
# Recommended: what it does in the business page's text; the secret and the
# rumours in ``:::gm`` blocks on the page they are about; want and fear as
# GM-only facts on the owner.
DOES_IN = "business_text"
SECRET_BLOCK = True  # a :::gm block on the owner's page
RUMOUR_BLOCK = True  # a :::gm block on the page the rumour is about
WANT_LABEL = "Want"
FEAR_LABEL = "Fear"
GM_FACT_VISIBILITY = "gm"
SECRET_PREFIX = "Secret: "
RUMOUR_PREFIX = "Rumor: "


def gm_block(text: str) -> str:
    """One ``:::gm`` block (``wiki_text``'s syntax)."""
    return f":::gm\n{text}\n:::"
