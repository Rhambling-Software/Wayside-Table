"""Whose pronouns a writing model is told (#999, the unbuilt part of #653).

Pronouns were stored and shown everywhere and given to no model, so a saved
recap could misgender a player or a character. This is the one place that
reads them for a prompt.

Three kinds of people, never mixed (#653's thread: a mockup once showed Priya
her character's pronouns, because the nearest field was the wrong one):

* **Players** are the real people at the table: ``users.pronouns``.
* **Characters** are who they play: ``campaign_characters.pronouns`` (every
  character a member runs, the active one first; never the old
  one-character-per-member view). Each line says whose character it is, by
  name only, so the player's pronouns are never printed beside a character.
* **People in the world** are wiki pages that carry pronouns.

Rules every caller gets by going through here:

* Someone with none set is not listed, and the block tells the model not to
  guess for them.
* One campaign only. Players and characters come from
  ``audience_service.load_roster``, so someone who has left the campaign or
  deleted their account is not there to be listed.
* A page is listed only if everyone at the table reads it
  (``wiki_audience.sql_table_pages``, what a prompt may use), it is approved
  and it is not in the bin; it is named by ``wiki_audience.sql_table_title``,
  so an unidentified page goes by the name the party knows (#877, #993); and
  only when the text the model is about to read names it. Nobody is put in
  front of a model who was not already in what it reads.
* Bounded: at most :data:`MAX_PLAYERS`, :data:`MAX_CHARACTERS` and
  :data:`MAX_WORLD` lines (the cap the other entity lists use, #340), each
  name and each pronoun clipped to one short line.
* Nothing here is stored and nothing is logged with a name in it. The block is
  read fresh for each prompt, so a change or a deletion takes effect on the
  next one and leaves no copy behind.
"""

from __future__ import annotations

import logging
import re
import uuid
from dataclasses import dataclass
from typing import Iterable, Mapping

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.names.pronouns import (
    HE,
    MAX_FORM_CHARS,
    SHE,
    THEY,
    PronounSet,
)

log = logging.getLogger(__name__)

#: Line caps. A table has a handful of players; forty is what the wiki
#: context lists are capped at (``lore_service._MAX_CONTEXT_LORE_ENTRIES``,
#: ``audio_service._ASK_MAX_LORE_ENTRIES``).
MAX_PLAYERS = 12
MAX_CHARACTERS = 24
MAX_WORLD = 40

#: A name or a pronoun is typed by a person and goes into a prompt: one line,
#: and no longer than this.
MAX_NAME_CHARS = 80
MAX_PRONOUN_CHARS = 60
#: A parsed five-form set is never cut: five forms of MAX_FORM_CHARS and four
#: slashes (#1378).
MAX_PARSED_PRONOUN_CHARS = 5 * MAX_FORM_CHARS + 4

#: Pages read before the "is it named in the text" filter. A safety valve, not
#: a ranking.
_WORLD_FETCH_LIMIT = 2000

HEADING = "Pronouns, for the people who have given theirs:"
PLAYERS_HEADING = "Players (the real people at the table):"
CHARACTERS_HEADING = "Characters (who the players play in the story):"
WORLD_HEADING = "People in the world:"
#: Names a page used to go by (#1377). A former name may be the GMs' only, but
#: the model still has to know it: the transcript says it, and the summary
#: must write the current name.
FORMER_HEADING = "Former names:"

#: Said once, with the list. A player's and their character's pronouns often
#: differ, and nobody is to be guessed at: the name, or singular they.
INSTRUCTION = (
    "Use these pronouns exactly as given. A player and the character they "
    "play are different people and often use different pronouns: never carry "
    "one's over to the other. Anyone not listed has not given theirs. Do not "
    "guess them from a name, a voice or a role: use the person's name, or "
    "singular they, unless the text you are given already uses a pronoun for "
    "them. This list is only for choosing pronouns; it changes nothing about "
    "who said or did what, or what anyone is called."
)

_WORD_RE = re.compile(r"[a-z0-9']+")

#: Words that say nothing about which page a text names: "Captain" alone
#: must not list every captain in the wiki.
_NAME_STOPWORDS = frozenset(
    """a an and the of de la le van von der den el al
    sir lady lord dame captain mr mrs ms mx dr saint st king queen prince
    princess duke duchess baron baroness count countess master mistress
    brother sister father mother old young""".split()
)


def clean(value: object, limit: int = MAX_PRONOUN_CHARS) -> str:
    """*value* as one short line, or ``""``."""
    if value is None:
        return ""
    return " ".join(str(value).split())[:limit].strip()


#: The short labels a person types for a known set, lower-case with no spaces,
#: and the sets each one means (more than one for a mixed label).
_KNOWN_LABELS: dict[str, tuple[PronounSet, ...]] = {
    "she/her": (SHE,),
    "she/her/hers": (SHE,),
    "he/him": (HE,),
    "he/him/his": (HE,),
    "they/them": (THEY,),
    "they/them/theirs": (THEY,),
    "she/they": (SHE, THEY),
    "he/they": (HE, THEY),
    "he/she": (HE, SHE),
    "she/he": (SHE, HE),
}
_FORM_RE = re.compile(r"^[^\W\d_][\w'\u2019-]*$")


def parse_pronouns(value: object) -> tuple[str, tuple[PronounSet, ...]] | None:
    """``(label, sets)`` for a pronoun string that is a known short label or a
    slash-separated set of five forms, or ``None`` for anything else ("any",
    "ask me", ``he/him`` typed with a note). Case and spaces are ignored."""
    text = "".join(str(value or "").split()).lower()
    if not text:
        return None
    known = _KNOWN_LABELS.get(text)
    if known is not None:
        return text, known
    parts = text.split("/")
    if len(parts) == 5 and all(
        len(p) <= MAX_FORM_CHARS and _FORM_RE.match(p) for p in parts
    ):
        return text, (PronounSet(*parts),)
    return None


def pronoun_text(value: object) -> str:
    """A person's pronouns as a prompt writes them (#1378), or ``""``.

    A set that parses is written with its five forms, so no model has to guess
    one: ``they/them (they, them, their, theirs, themselves)``; a mixed set
    says both are right: ``she/they (she or they, her or them, ...)``. Anything
    else ("any", "ask me") is passed through cleaned and clipped, under the
    block's instruction not to guess."""
    parsed = parse_pronouns(value)
    if parsed is None and isinstance(value, str) and value.rstrip().endswith(")"):
        # Already written by this function (a prompt's own entry dict): write
        # it again the same, never clipped to the unparsed limit.
        parsed = parse_pronouns(value.split("(", 1)[0])
    if parsed is None:
        return clean(value)
    label, sets = parsed
    forms = [
        " or ".join(dict.fromkeys(group)) for group in zip(*(s.forms for s in sets))
    ]
    return f"{label} ({', '.join(forms)})"


@dataclass(frozen=True)
class Listed:
    """One line: a name, the pronouns they gave, and what to say after."""

    name: str
    pronouns: str
    note: str = ""

    def line(self) -> str:
        return f"- {self.name}: {self.pronouns}" + (
            f" ({self.note})" if self.note else ""
        )


@dataclass(frozen=True)
class PronounNotes:
    """The three lists, kept apart."""

    players: tuple[Listed, ...] = ()
    characters: tuple[Listed, ...] = ()
    world: tuple[Listed, ...] = ()
    #: One line each: a page's current name was once another (#1377).
    former: tuple[str, ...] = ()

    def __bool__(self) -> bool:
        return bool(self.players or self.characters or self.world or self.former)

    def render(self) -> str:
        """The block as a model reads it, ending in a blank line; ``""`` when
        nobody has given any."""
        if not self:
            return ""
        parts: list[str] = []
        if self.players or self.characters or self.world:
            parts.append(HEADING)
            for heading, people in (
                (PLAYERS_HEADING, self.players),
                (CHARACTERS_HEADING, self.characters),
                (WORLD_HEADING, self.world),
            ):
                if people:
                    parts.append(heading)
                    parts.extend(person.line() for person in people)
            parts.append(INSTRUCTION)
        if self.former:
            parts.append(FORMER_HEADING)
            parts.extend(self.former)
        return "\n".join(parts) + "\n\n"


def of_page(title: str, pronouns: object) -> str:
    """One line for a prompt that is about a single page: its own pronouns,
    or ``""`` when it has none. *title* is the name the prompt already calls
    the page (``wiki_audience.table_title`` for an unidentified one)."""
    given = pronoun_text(pronouns)
    if not given:
        return ""
    return (
        f"Pronouns of {clean(title, MAX_NAME_CHARS)}: {given}. Use them for "
        "this entry's subject, and guess nobody else's."
    )


def page_pronouns(entry) -> str:
    """A page's pronouns as a prompt may print them beside that page.

    For a prompt that already lists its wiki entries. Read by the rule the
    page's text is read by (``wiki_audience.table_text``): a page narrower
    than the table has none for a model, exactly as it has no text. Such a
    list names a GM's page by title and nothing more, and its pronouns are
    part of the more.
    """
    from app.models.audience import AUDIENCE_TABLE
    from app.services import wiki_audience

    if wiki_audience.page_audience(entry).kind != AUDIENCE_TABLE:
        return ""
    return pronoun_text(getattr(entry, "pronouns", None))


def page_field(entry) -> dict:
    """``{"pronouns": ...}`` for an entry's dict in a prompt, or ``{}``."""
    given = page_pronouns(entry)
    return {"pronouns": given} if given else {}


def _name_words(name: str) -> set[str]:
    words = set(_WORD_RE.findall(name.lower()))
    telling = {w for w in words if len(w) >= 3 and w not in _NAME_STOPWORDS}
    return telling or words


def named_in(text: str | None, names: Iterable[tuple[str, str]]) -> list[Listed]:
    """Those of ``(name, pronouns)`` the *text* names, best match first.

    Word overlap, the measure the other context lists are ranked by
    (``llm_service.rank_by_word_overlap``), with one difference: no overlap
    means not listed at all, rather than listed last.
    """
    said = set(_WORD_RE.findall((text or "").lower()))
    if not said:
        return []
    scored: list[tuple[int, str, Listed]] = []
    for name, pronouns in names:
        hits = len(_name_words(name) & said)
        if hits:
            scored.append((-hits, name.casefold(), Listed(name, pronouns)))
    scored.sort(key=lambda row: row[:2])
    return [listed for _hits, _key, listed in scored[:MAX_WORLD]]


async def speaker_names(db: AsyncSession, identities) -> dict[uuid.UUID, str]:
    """``user id → the name the transcript has for them``, for the linked
    speakers of a recording (``speaker_service.SpeakerIdentity``).

    The bot captures the name the table uses on Discord, and a transcript
    label for a player with no single character is that name; the account's
    own display name can differ. Only used to *name* someone
    :func:`load` already lists.
    """
    from app.models.platform_link import PlatformLink, PlatformType
    from app.services.speaker_service import is_unresolved_name

    by_owner = {
        str(ident.owner_id): ident.display_name
        for ident in (identities or [])
        if ident.owner_id and not is_unresolved_name(ident.display_name, ident.owner_id)
    }
    if not by_owner:
        return {}
    rows = await db.execute(
        select(PlatformLink.user_id, PlatformLink.platform_user_id).where(
            PlatformLink.platform == PlatformType.discord,
            PlatformLink.platform_user_id.in_(list(by_owner)),
        )
    )
    return {row.user_id: by_owner[row.platform_user_id] for row in rows}


async def _world(
    db: AsyncSession,
    campaign_id: uuid.UUID,
    text: str | None,
    *,
    skip_ids: set[uuid.UUID],
    skip_names: set[str],
) -> list[Listed]:
    """Wiki pages with pronouns that *text* names, by the table's title."""
    from app.models.lore_entry import LoreEntry
    from app.services import wiki_audience

    if not (text or "").strip():
        return []
    name = wiki_audience.sql_table_title().label("name")
    rows = await db.execute(
        select(LoreEntry.id, name, LoreEntry.pronouns)
        .where(
            LoreEntry.campaign_id == campaign_id,
            # A proposal is a guess nobody has accepted; the bin is the bin.
            LoreEntry.proposed_by_bot.is_(False),
            LoreEntry.deleted_at.is_(None),
            # Only pages everyone at the table reads: a recap is read by
            # players, and a GM's page must not be named to its writer.
            wiki_audience.sql_table_pages(),
            func.coalesce(LoreEntry.pronouns, "") != "",
        )
        .order_by(name, LoreEntry.id)
        .limit(_WORLD_FETCH_LIMIT)
    )
    candidates: list[tuple[str, str]] = []
    for row in rows:
        title = clean(row.name, MAX_NAME_CHARS)
        pronouns = pronoun_text(row.pronouns)
        if not title or not pronouns:
            continue
        # A character's own page repeats the character's line.
        if row.id in skip_ids or title.casefold() in skip_names:
            continue
        candidates.append((title, pronouns))
    return named_in(text, candidates)


def _said(text: str, name: str) -> bool:
    """Whether *name* is in *text* as a whole word or phrase, any case."""
    return bool(
        re.search(rf"(?<!\w){re.escape(name)}(?!\w)", text, flags=re.IGNORECASE)
    )


async def _former(
    db: AsyncSession, campaign_id: uuid.UUID, text: str | None
) -> list[str]:
    """A line for each page on the table that was renamed (#1377), when the
    text names the page or its former name.

    Whoever may read a former name, the model is told it: the summary then
    writes the current name. Only pages the whole table reads are looked at,
    and an unidentified item is left out (its title here would be the true
    one). The line is for the model; nothing here is shown to a reader.
    """
    from app.models.lore_entry import FORMER_KIND, LoreEntry, LoreEntryAlias
    from app.services import wiki_audience

    if not (text or "").strip():
        return []
    name = wiki_audience.sql_table_title().label("name")
    rows = await db.execute(
        select(LoreEntry.id, name, LoreEntry.title, LoreEntryAlias.alias)
        .join(LoreEntryAlias, LoreEntryAlias.lore_entry_id == LoreEntry.id)
        .where(
            LoreEntry.campaign_id == campaign_id,
            LoreEntry.proposed_by_bot.is_(False),
            LoreEntry.deleted_at.is_(None),
            wiki_audience.sql_table_pages(),
            LoreEntryAlias.kind == FORMER_KIND,
        )
        .order_by(name, LoreEntryAlias.alias, LoreEntryAlias.id)
        .limit(_WORLD_FETCH_LIMIT)
    )
    lines: list[str] = []
    for row in rows:
        if row.name != row.title:
            continue
        title = clean(row.name, MAX_NAME_CHARS)
        former = clean(row.alias, MAX_NAME_CHARS)
        if not title or not former:
            continue
        if not (_said(text or "", title) or _said(text or "", former)):
            continue
        line = (
            f"- {title} was formerly called {former}: write {title}, "
            "except inside a direct quote."
        )
        if line not in lines:
            lines.append(line)
    return lines[:MAX_WORLD]


async def load(
    db: AsyncSession,
    campaign_id: uuid.UUID,
    *,
    players: bool = True,
    characters: bool = True,
    world_text: str | None = None,
    names: Mapping[uuid.UUID, str] | None = None,
) -> PronounNotes:
    """The campaign's people who have given pronouns.

    *players* and *characters* choose the lists; a prompt with no transcript
    in it has no player to name. *world_text* is what the model is about to
    read: pages it names are listed, and with ``None`` none are (a prompt
    that prints its own wiki entries puts each page's pronouns on the entry
    instead). *names* is :func:`speaker_names`.
    """
    from app.services.audience_service import load_roster

    roster = await load_roster(db, campaign_id)
    names = names or {}

    def called(user_id: uuid.UUID) -> str:
        person = roster.people.get(user_id)
        return clean(
            names.get(user_id) or (person.name if person else ""), MAX_NAME_CHARS
        )

    listed_players: list[Listed] = []
    if players:
        rows = []
        for person in roster.people.values():
            pronouns, name = pronoun_text(person.pronouns), called(person.user_id)
            if pronouns and name:
                rows.append(
                    (
                        # Tonight's speakers before the rest of the table.
                        person.user_id not in names,
                        name.casefold(),
                        Listed(name, pronouns, "the GM" if person.is_gm else ""),
                    )
                )
        rows.sort(key=lambda row: row[:2])
        listed_players = [listed for *_key, listed in rows[:MAX_PLAYERS]]

    listed_characters: list[Listed] = []
    # Read even when the list is not wanted: a character's own wiki page must
    # not be listed a second time as somebody in the world.
    character_pages = {
        c.lore_entry_id for c in roster.characters.values() if c.lore_entry_id
    }
    character_names = {
        clean(c.name, MAX_NAME_CHARS).casefold() for c in roster.characters.values()
    }
    if characters:
        rows = []
        for character in roster.characters.values():
            pronouns = pronoun_text(character.pronouns)
            name = clean(character.name, MAX_NAME_CHARS)
            # A character belongs to a member; one whose member is gone is
            # gone with them (the foreign key cascades), so this is a guard.
            if not pronouns or not name or character.user_id not in roster.people:
                continue
            player = called(character.user_id)
            rows.append(
                (
                    not character.is_active,
                    name.casefold(),
                    Listed(name, pronouns, f"played by {player}" if player else ""),
                )
            )
        rows.sort(key=lambda row: row[:2])
        listed_characters = [listed for *_key, listed in rows[:MAX_CHARACTERS]]

    world = await _world(
        db,
        campaign_id,
        world_text,
        skip_ids=character_pages,
        skip_names=character_names if characters else set(),
    )
    return PronounNotes(
        players=tuple(listed_players),
        characters=tuple(listed_characters),
        world=tuple(world),
        former=tuple(await _former(db, campaign_id, world_text)),
    )


async def notes(
    db: AsyncSession,
    campaign_id: uuid.UUID | None,
    *,
    players: bool = True,
    characters: bool = True,
    world_text: str | None = None,
    identities=None,
    context: str = "",
) -> str:
    """:func:`load`, rendered — and never the reason a prompt is not built.

    A summary written without this block is the summary every release before
    this one wrote; a recording that fails because a roster query did is
    worse. So a failure is logged (the error only: no name is in it) and the
    block is empty. The read runs in a savepoint, so a failed statement does
    not poison the caller's transaction.
    """
    if campaign_id is None:
        return ""
    try:
        async with db.begin_nested():
            names = await speaker_names(db, identities) if identities else {}
            found = await load(
                db,
                campaign_id,
                players=players,
                characters=characters,
                world_text=world_text,
                names=names,
            )
    except Exception as exc:  # noqa: BLE001 — see the docstring
        log.warning(
            "Could not read pronouns for the prompt%s: %s — it will be built "
            "without them",
            f" ({context})" if context else "",
            type(exc).__name__,
        )
        return ""
    # Counts only. Who is at a table is not for a log file.
    log.info(
        "Pronouns in the prompt%s: %d player(s), %d character(s), %d from the wiki, "
        "%d former name(s)",
        f" ({context})" if context else "",
        len(found.players),
        len(found.characters),
        len(found.world),
        len(found.former),
    )
    return found.render()
