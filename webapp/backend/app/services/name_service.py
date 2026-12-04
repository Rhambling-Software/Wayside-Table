"""The Names drawer's server side (#1257, D330, D331).

Names are drawn by :mod:`app.names` with no model. This module is the part that
knows about a campaign: what it was offered before, what its wiki already
holds, and the one line a model may write under a name the GM asks about.
"""

import random
import uuid

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.lore_entry import LoreEntry, LoreEntryAlias
from app.models.name_offer import NameOffer
from app.names import STYLES, generate, name_key, styles_for_kind

NO_AI_DETAIL = "No AI is set up for this campaign, so names come without a description."

_DESCRIBE_SYSTEM_PROMPT = (
    "You write one short line of description for a name in a tabletop RPG "
    'campaign. Return only JSON shaped like {"description": "..."}. The line is '
    "a single sentence, concrete and usable at the table, and fits the kind of "
    "thing named. Do not repeat the name at the start and do not add commentary. "
    "If pronouns are given, use them for the person and guess nothing else."
)
_DESCRIBE_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "properties": {"description": {"type": "string"}},
    "required": ["description"],
}


def style_rows(kind: str, system_key: str | None) -> list[dict] | None:
    """The styles a kind offers, ``{id, label, blurb}`` each, in order; ``None``
    for a kind that is not a wiki page type."""
    ids = styles_for_kind(kind, system_key)
    if ids is None:
        return None
    return [
        {"id": sid, "label": STYLES[sid][0], "blurb": STYLES[sid][2]} for sid in ids
    ]


async def excluded_keys(db: AsyncSession, campaign_id: uuid.UUID) -> set[str]:
    """Every name key a draw for this campaign must leave out: what it was
    offered before, and every live wiki page's title and aliases."""
    keys = set(
        await db.scalars(
            select(NameOffer.name_key).where(NameOffer.campaign_id == campaign_id)
        )
    )
    # Compared and never shown: the GM-only drawer's draw leaves out a page's
    # name, whoever the page hides it from.
    for title in await db.scalars(
        select(LoreEntry.title).where(
            LoreEntry.campaign_id == campaign_id, LoreEntry.deleted_at.is_(None)
        )
    ):
        keys.add(name_key(title))
    for alias in await db.scalars(
        select(LoreEntryAlias.alias)
        .join(LoreEntry, LoreEntry.id == LoreEntryAlias.lore_entry_id)
        .where(LoreEntry.campaign_id == campaign_id, LoreEntry.deleted_at.is_(None))
    ):
        keys.add(name_key(alias))
    keys.discard("")
    return keys


async def record_offers(
    db: AsyncSession, campaign_id: uuid.UUID, names: list[str]
) -> None:
    """Remember these names as offered to the campaign."""
    keys = {name_key(n) for n in names} - {""}
    if not keys:
        return
    await db.execute(
        pg_insert(NameOffer)
        .values([{"campaign_id": campaign_id, "name_key": k} for k in keys])
        .on_conflict_do_nothing()
    )
    await db.flush()


async def draw(
    db: AsyncSession,
    campaign_id: uuid.UUID,
    style: str,
    count: int = 10,
    *,
    place: str | None = None,
    rng: random.Random | None = None,
) -> list[dict]:
    """A set of *count* names of *style* for a campaign, as ``{name,
    description}`` options, recorded as offered. No model is called."""
    exclude = await excluded_keys(db, campaign_id)
    names = generate(
        style, count, rng=rng or random.Random(), exclude=exclude, place=place
    )
    await record_offers(db, campaign_id, names)
    return [{"name": n, "description": ""} for n in names]


async def describe(
    *,
    llm_cfg,
    kind: str,
    style: str,
    name: str,
    campaign_name: str,
    system: str | None,
    pronouns: str | None = None,
) -> str:
    """One line about a name, written by the campaign's own model.

    *pronouns* are the ones the roll chose for the person (#1378); the line is
    written with them, never guessed from the name."""
    from app.services import pronoun_context

    from app.services.llm_service import extract_json_object, generate_structured_text

    label = STYLES[style][0] if style in STYLES else style
    context = campaign_name + (f" ({system})" if system else "")
    raw = await generate_structured_text(
        f"Campaign: {context}\n"
        f"Kind of thing: {kind.replace('_', ' ')}\n"
        f"Style of name: {label}\n"
        f"Name: {name}\n"
        + (pronoun_context.of_page(name, pronouns) + "\n" if pronouns else "")
        + "Write the one line.",
        llm_cfg,
        system_prompt=_DESCRIBE_SYSTEM_PROMPT,
        max_tokens=None,
        json_schema=_DESCRIBE_SCHEMA,
    )
    text = str(extract_json_object(raw).get("description") or "").strip()
    if not text:
        raise RuntimeError("The AI did not write a description.")
    return text
