"""Who may edit the wiki (lane 8 PR 2a, #779, IS-053, IS-054).

The campaign's ``wiki_edit_mode`` (Settings → Wiki, lane 2b's four choices)
decides, and **every** wiki write path asks here — creating a page, saving
one, its relationships — instead of deciding for itself. A GM may always
edit. For everyone else:

==============  =========================================================
``gm_only``     "Only me": players read the wiki and write nothing.
``own_pages``   "Players write their own pages" (the default, and how it
                worked before): their character's page — one they play, or
                own — and anything they made. They may start new pages.
``everyone``    "Players write anything": every page they can see.
``suggest``     "Players suggest, I decide": whatever a player writes
                arrives in Suggested wiki updates, and nothing changes until
                a GM accepts it (IS-054).
==============  =========================================================

A right is :data:`EDIT` (write it), :data:`SUGGEST` (write it, and it waits
for a GM) or ``None``. The GM-only tools — deleting, putting a version back,
owners, pictures, the LLM's drafts — stay a GM's in every mode.
"""

from __future__ import annotations

import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.campaign import WIKI_EDIT_MODE_DEFAULT, WIKI_EDIT_MODES, Campaign
from app.services.audience_service import Roster, Viewer

EDIT = "edit"
SUGGEST = "suggest"

GM_ONLY, OWN_PAGES, EVERYONE, SUGGEST_MODE = WIKI_EDIT_MODES

#: What a refused player is told, per mode (said on the page, not a callout).
REFUSALS = {
    GM_ONLY: "In this campaign the GMs write the wiki.",
    OWN_PAGES: (
        "In this campaign you write your own character's page and the pages "
        "you made. Everything else is the GMs'."
    ),
    EVERYONE: "You can't edit this page.",
    SUGGEST_MODE: "In this campaign players suggest changes, and a GM decides.",
}

#: What a player's suggestion answers (202).
SUGGESTED = (
    "Sent to the GMs as a suggestion. Nothing changes until one of them accepts it."
)


async def campaign_mode(db: AsyncSession, campaign_id: uuid.UUID) -> str:
    mode = await db.scalar(
        select(Campaign.wiki_edit_mode).where(Campaign.id == campaign_id)
    )
    return mode if mode in WIKI_EDIT_MODES else WIKI_EDIT_MODE_DEFAULT


def _kind(entry) -> str:
    value = getattr(entry, "entry_type", None)
    return getattr(value, "value", value)


def owns_page(entry, viewer: Viewer, roster: Roster | None) -> bool:
    """A player's own page: one of their characters' (by the character's
    link, or as an owner of a player-character page — today's rule), or one
    they made."""
    if entry.created_by is not None and entry.created_by == viewer.user_id:
        return True
    if roster is not None and roster.plays_page(viewer.user_id, entry.id):
        return True
    if _kind(entry) == "player_character":
        for owner in entry.__dict__.get("owners") or []:
            if owner.user_id == viewer.user_id:
                return True
    return False


def page_right(mode: str, viewer: Viewer, entry, roster: Roster | None) -> str | None:
    """What *viewer* may do to *entry* (which they can already see)."""
    if not viewer.is_member:
        return None
    if viewer.is_gm:
        return EDIT
    if mode == GM_ONLY:
        return None
    if mode == SUGGEST_MODE:
        return SUGGEST
    if mode == EVERYONE:
        return EDIT
    return EDIT if owns_page(entry, viewer, roster) else None


def create_right(mode: str, viewer: Viewer) -> str | None:
    """Whether *viewer* may start a new page."""
    if not viewer.is_member:
        return None
    if viewer.is_gm:
        return EDIT
    if mode == GM_ONLY:
        return None
    if mode == SUGGEST_MODE:
        return SUGGEST
    return EDIT


def refusal(mode: str) -> str:
    return REFUSALS.get(mode, REFUSALS[OWN_PAGES])


__all__ = [
    "EDIT",
    "SUGGEST",
    "SUGGESTED",
    "campaign_mode",
    "create_right",
    "owns_page",
    "page_right",
    "refusal",
]
