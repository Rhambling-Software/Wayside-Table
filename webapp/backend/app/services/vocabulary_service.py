"""Campaign proper nouns, assembled as ASR vocabulary bias (#355).

Fantasy proper nouns are exactly what a generic speech model gets wrong, and
nothing downstream can repair a name the ASR never heard: the summariser, the
beat extractor and the wiki proposer all read a transcript that already says
"Quill Feather" or "Bramble Wick", and none of them has the audio to know
better. Wayside Table already holds every player character, NPC, place and
faction for the campaign, so the fix is to hand that list to the model before
it listens rather than to repair its output afterwards.

The provider contract (#350) already carries the input — ``vocabulary`` on
:meth:`AsrProvider.submit`, spelled as Whisper's ``initial_prompt`` by the
bundled adapter and as keyterms by a managed one. This module is what fills it.

## Why there is no cache

The list is rebuilt from the database on every transcription. "Refreshed as the
wiki changes" is then true by construction rather than by an invalidation rule
somebody has to remember to fire when an entry is renamed, aliased, trashed or
restored. The cost is a few small SELECTs *once per recorded session* — against
a transcription that takes minutes — so a cache would buy nothing measurable
and would introduce the one failure mode that matters here: a stale list that
biases the model toward a name the campaign no longer uses.

## What the ranking is for

The bundled adapter truncates to 100 terms because Whisper's prompt window is
224 tokens, and a managed provider will have its own cap. So the order is not
cosmetic — it decides what survives. Ranking is therefore deliberate and
testable in isolation: see :func:`select_terms`, which takes candidates and
returns the final list without touching a database.
"""

from __future__ import annotations

import logging
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.audience import AUDIENCE_TABLE
from app.models.campaign_character import CampaignCharacter
from app.models.lore_entry import (
    LoreEntry,
    LoreEntryAlias,
    LoreSessionAppearance,
    LoreType,
)
from app.models.npc import NPC
from app.models.unlinked_member import UnlinkedMember

log = logging.getLogger(__name__)


#: Lore types whose titles are proper nouns worth biasing the model toward.
#:
#: Picked from :class:`LoreType` by asking one question of each: is the title of
#: an entry of this type a *name a person says out loud*? Settlements, countries,
#: regions, organisations, businesses, deities and artifacts all are — "we ride
#: for Greymarch", "the Ashen Covenant wants it back". The four left out are not:
#:
#: * ``historical_event`` — titled as descriptions ("The Sundering of the North
#:   Road"), spoken as paraphrase rather than as a name.
#: * ``concept`` — abstractions ("blood magic"), which is the free-form case the
#:   single-lowercase-word filter exists to catch anyway.
#: * ``document`` — sometimes a real title, often "the duke's letter".
#: * ``creature`` — usually a bestiary type ("dire wolf"), not an individual.
#:
#: Erring toward exclusion is the right bias: every term admitted competes for a
#: fixed prompt budget with a name that is certainly spoken.
PROPER_NOUN_LORE_TYPES: tuple[LoreType, ...] = (
    LoreType.player_character,
    LoreType.npc,
    LoreType.settlement,
    LoreType.country,
    LoreType.geography,
    LoreType.organization,
    LoreType.deity,
    LoreType.business,
    LoreType.artifact,
)

# Source tiers, best first. Under truncation a whole tier survives before the
# next one starts, which is the property that makes the outcome predictable: a
# GM can be certain their party's names went to the model, whatever else did.
TIER_CHARACTER = 0
TIER_TITLE = 1
TIER_ALIAS = 2

# Terms longer than this are phrases, not names. A wiki title like "The Siege of
# the Ashen Gate and What Came After" is legitimate as a title and useless as
# bias: nobody says it that way, and it costs a dozen tokens of a budget the
# adapter measures in hundreds.
_MAX_TERM_WORDS = 6

# Punctuation to shave off the ends of a term. Quotes and brackets come from
# titles written as 'The Ashen Covenant'; the rest from trailing commas and full
# stops in hand-typed alias lists. Internal punctuation is left alone —
# "d'Artagnan" and "Ka-Tet" are the names themselves.
_EDGE_PUNCTUATION = " \t\r\n\"'`‘’“”.,;:!?…()[]{}<>«»*_-–—/\\|"

# The two edge characters that belong to the term rather than to a typo (#574).
#
# Shaving both ends unconditionally sent the campaign's own names to Whisper
# malformed: "Viquilonto (Viq)" went as "Viquilonto (Viq" and "Whispering
# Lantern Supply Co." as "…Supply Co". An unbalanced bracket in an
# `initial_prompt` is one more shape for the decoder to echo back out (#569),
# and a truncated abbreviation is simply the wrong name — the list exists to
# tell the model what this table calls things.
_CLOSING_BRACKETS = {")": "(", "]": "[", "}": "{", ">": "<", "»": "«"}

# Trailing periods that end a word rather than a sentence. Deliberately short:
# missing one costs a term sent without its full stop, which is what happened to
# every such term before this existed — not a reason to guess at a longer list.
_ABBREVIATIONS = frozenset(
    """
    co inc ltd corp mt st jr sr dr mr mrs ms prof rev gen capt sgt
    """.split()
)

# How many database rows to consider per source before ranking. Cleaning drops
# some candidates, so the fetch has to exceed the limit or a wiki full of junk
# titles could starve the list; four times over is generous without letting a
# 5,000-entry campaign pull its whole wiki into a Celery worker.
_CANDIDATE_OVERSAMPLE = 4


@dataclass(frozen=True)
class VocabularyCandidate:
    """One term proposed for the list, with what is known about its prominence.

    *tier* is the source (see ``TIER_*``). *mentions* is how many sessions the
    term's entry has appeared in, where that is recorded. *recency* is when it
    was last touched. Nothing here is a database object, which is what lets
    :func:`select_terms` be tested without one.
    """

    term: str
    tier: int
    mentions: int = 0
    recency: datetime | None = None


def _ends_a_bracket_pair(text: str) -> bool:
    """True when *text*'s last character closes a bracket opened inside it.

    "Viquilonto (Viq)" keeps its ")" because the "(" is part of the name; a
    stray "Aramore)" loses it, because nothing in the term opened it.
    """
    closer = text[-1:]
    opener = _CLOSING_BRACKETS.get(closer)
    if opener is None:
        return False
    body = text[:-1]
    return body.count(opener) > body.count(closer)


def _ends_an_abbreviation(text: str) -> bool:
    """True when *text* ends in a full stop belonging to the word before it."""
    if not text.endswith("."):
        return False
    word = text[:-1].split()[-1] if text[:-1].split() else ""
    return word.casefold() in _ABBREVIATIONS


def _strip_term_edges(text: str) -> str:
    """Shave edge punctuation, keeping the two kinds that are part of the name.

    Leading punctuation goes unconditionally — nothing a GM types in front of a
    name belongs to it. The trailing end is walked one character at a time so
    that "Aramore,\"" still loses both, while the two cases in #574 stop the
    walk.
    """
    text = text.lstrip(_EDGE_PUNCTUATION)
    while text and text[-1] in _EDGE_PUNCTUATION:
        if _ends_a_bracket_pair(text) or _ends_an_abbreviation(text):
            break
        text = text[:-1]
    return text.strip()


def clean_term(raw: str | None) -> str | None:
    """Normalise one candidate, or return None if it should not be sent.

    Rejects, in order:

    * empty or single-character terms — a bare initial biases nothing;
    * a single all-lowercase word, which is what a dictionary word looks like.
      A proper noun list containing "the" or "sword" spends prompt budget
      telling the model about words it already knows, and Whisper treats the
      prompt as *style* as well as vocabulary, so junk in it degrades output
      rather than merely wasting room. The test is skipped for scripts without
      case (Japanese, Chinese, Hebrew), where "no capital letter" says nothing
      about whether a term is a name;
    * phrases longer than :data:`_MAX_TERM_WORDS`.

    Multi-word names survive intact — "Kira Ashvale" and "The Ashen Covenant"
    are how they are said, and splitting them would produce exactly the
    single-lowercase-word noise the rule above rejects. So do a closing bracket
    whose opener is inside the term, and a full stop that ends an abbreviation
    (#574) — see :func:`_strip_term_edges`.
    """
    text = _strip_term_edges(" ".join((raw or "").split()))
    if len(text) < 2:
        return None

    words = text.split()
    if len(words) > _MAX_TERM_WORDS:
        return None
    if len(words) == 1 and text.isalpha():
        # `upper() != text` is the "this script has case" test; for uncased
        # scripts upper() == lower() == text and the rule does not apply.
        if text.lower() == text and text.upper() != text:
            return None
    return text


def _sort_key(candidate: VocabularyCandidate) -> tuple:
    recency = candidate.recency.timestamp() if candidate.recency else float("-inf")
    return (
        candidate.tier,
        -candidate.mentions,
        -recency,
        candidate.term.casefold(),
    )


def select_terms(candidates: list[VocabularyCandidate], *, limit: int) -> list[str]:
    """Rank, clean, dedupe and truncate *candidates* into the final list.

    Pure: no database, no clock, no configuration. The whole of the policy that
    decides *what the model is told* lives here, where it can be tested directly
    rather than inferred from a pipeline run.

    Order is source tier, then how many sessions the term has appeared in, then
    how recently it was touched, then alphabetically so the result is stable for
    a campaign where nothing distinguishes two terms. Duplicates are dropped
    case-insensitively and the first spelling wins — which, because ranking
    happens first, is the spelling from the most prominent source.
    """
    if limit <= 0:
        return []

    seen: set[str] = set()
    out: list[str] = []
    for candidate in sorted(candidates, key=_sort_key):
        term = clean_term(candidate.term)
        if term is None:
            continue
        key = term.casefold()
        if key in seen:
            continue
        seen.add(key)
        out.append(term)
        if len(out) >= limit:
            break
    return out


async def _character_candidates(
    db: AsyncSession, campaign_id: uuid.UUID, *, fetch: int
) -> list[VocabularyCandidate]:
    """Every character name in the campaign, active characters first.

    Both tables are read. ``campaign_characters`` holds the live memberships;
    ``unlinked_members`` holds the ones a backup restore could not re-link to a
    user account, and their characters are played by real people at the table
    whether or not a GM has finished the assignment step.
    """
    rows = (
        await db.execute(
            select(
                CampaignCharacter.name,
                CampaignCharacter.is_active,
                CampaignCharacter.created_at,
                CampaignCharacter.heard_as,
            )
            .where(CampaignCharacter.campaign_id == campaign_id)
            .order_by(
                CampaignCharacter.is_active.desc(),
                CampaignCharacter.position,
                CampaignCharacter.created_at,
            )
            .limit(fetch)
        )
    ).all()
    # Characters have no session-appearance count, so ``mentions`` carries the
    # only prominence signal this table has: the character a member is currently
    # playing is the one being spoken this session, and a retired one is a name
    # the table may not say at all. Same field, same meaning — "rank this
    # higher" — so :func:`select_terms` needs no special case.
    candidates = [
        VocabularyCandidate(
            term=name,
            tier=TIER_CHARACTER,
            mentions=1 if is_active else 0,
            recency=created_at,
        )
        for name, is_active, created_at, _heard_as in rows
    ]

    # The misspellings a GM listed (#579), at the alias tier — behind every
    # character and every wiki title, ahead of nothing else, and first to go
    # when the list is truncated.
    #
    # Sending the model the *wrong* spelling looks backwards and is the point:
    # the snap that follows transcription can only correct a spelling it was
    # told to expect, so what it needs from the decoder is a consistent wrong
    # answer rather than a good one. "Vic" every time is repairable; Vic, then
    # Vick, then Nick is not. The names themselves are already in the list at
    # TIER_CHARACTER, so this costs the real name nothing.
    candidates.extend(
        VocabularyCandidate(
            term=alias,
            tier=TIER_ALIAS,
            mentions=1 if is_active else 0,
            recency=created_at,
        )
        for _name, is_active, created_at, heard_as in rows
        for alias in (heard_as or [])
    )

    stubs = (
        await db.execute(
            select(UnlinkedMember.character_name, UnlinkedMember.created_at)
            .where(
                UnlinkedMember.campaign_id == campaign_id,
                UnlinkedMember.character_name.is_not(None),
            )
            .limit(fetch)
        )
    ).all()
    candidates.extend(
        VocabularyCandidate(term=name, tier=TIER_CHARACTER, recency=created_at)
        for name, created_at in stubs
    )
    return candidates


async def _lore_candidates(
    db: AsyncSession, campaign_id: uuid.UUID, *, fetch: int
) -> list[VocabularyCandidate]:
    """Wiki titles and their aliases, most-appeared-in-sessions first.

    Session appearances are the closest thing the schema has to "how often is
    this name actually said", which is what should survive truncation: an NPC in
    nine sessions is being spoken every week, and a place written up once and
    never revisited is not.

    Bot proposals are excluded. A proposal is a guess the GM has not accepted,
    and feeding an unaccepted spelling back into the ASR would let the pipeline
    teach itself its own mistake. Trashed entries are excluded for the same
    reason every other read path excludes them (#408).
    """
    appearances = (
        select(
            LoreSessionAppearance.lore_entry_id.label("entry_id"),
            func.count().label("mentions"),
        )
        .group_by(LoreSessionAppearance.lore_entry_id)
        .subquery()
    )
    mention_count = func.coalesce(appearances.c.mentions, 0)
    rows = (
        await db.execute(
            select(
                LoreEntry.id,
                LoreEntry.title,
                LoreEntry.updated_at,
                mention_count.label("mentions"),
            )
            .outerjoin(appearances, appearances.c.entry_id == LoreEntry.id)
            .where(
                LoreEntry.campaign_id == campaign_id,
                LoreEntry.deleted_at.is_(None),
                LoreEntry.proposed_by_bot.is_(False),
                # Only pages everyone at the table reads (lane 8): a GM-only
                # page's name must not be prompted into a transcript.
                LoreEntry.audience_kind == AUDIENCE_TABLE,
                # Nor an unidentified item's true name (lane 8 PR 3, IS-122).
                or_(
                    LoreEntry.player_title.is_(None),
                    LoreEntry.identified_at.is_not(None),
                ),
                LoreEntry.entry_type.in_(PROPER_NOUN_LORE_TYPES),
            )
            .order_by(mention_count.desc(), LoreEntry.updated_at.desc(), LoreEntry.id)
            .limit(fetch)
        )
    ).all()

    candidates = [
        VocabularyCandidate(
            term=title, tier=TIER_TITLE, mentions=mentions, recency=updated_at
        )
        for _entry_id, title, updated_at, mentions in rows
    ]

    by_entry = {
        entry_id: (mentions, updated_at)
        for entry_id, _title, updated_at, mentions in rows
    }
    if by_entry:
        # Former names too, the GMs-only ones included, on purpose (#1377):
        # the table may still say them.
        aliases = (
            await db.execute(
                select(LoreEntryAlias.lore_entry_id, LoreEntryAlias.alias)
                .where(LoreEntryAlias.lore_entry_id.in_(list(by_entry)))
                .limit(fetch)
            )
        ).all()
        # An alias inherits its entry's prominence, so a nickname for a
        # nine-session NPC outranks one for an entry nobody has met. It stays
        # behind every title regardless: a title is the name the campaign
        # settled on, and an alias may be one it has moved past.
        candidates.extend(
            VocabularyCandidate(
                term=alias,
                tier=TIER_ALIAS,
                mentions=by_entry[entry_id][0],
                recency=by_entry[entry_id][1],
            )
            for entry_id, alias in aliases
        )
    return candidates


async def _npc_card_candidates(
    db: AsyncSession, campaign_id: uuid.UUID, *, fetch: int
) -> list[VocabularyCandidate]:
    """GM-managed NPC cards.

    Not every NPC has a wiki entry — the NPC card list is where a GM puts the
    ones they have only named — and an NPC nobody has written up yet is
    precisely the name a speech model has never encountered.
    """
    rows = (
        await db.execute(
            select(NPC.name, NPC.updated_at)
            .where(NPC.campaign_id == campaign_id)
            .order_by(NPC.updated_at.desc(), NPC.id)
            .limit(fetch)
        )
    ).all()
    return [
        VocabularyCandidate(term=name, tier=TIER_TITLE, recency=updated_at)
        for name, updated_at in rows
    ]


#: Lore types whose title names a *person*, for :func:`campaign_person_names`.
#: Deities are here because a lone deity name is plausible speech — "Pelor!" is
#: an oath somebody says — and the allow-list this feeds is the conservative side
#: of the hallucination filter.
PERSON_LORE_TYPES: tuple[LoreType, ...] = (
    LoreType.player_character,
    LoreType.npc,
    LoreType.deity,
)

#: Rows read per source by :func:`campaign_person_names`. A safety valve, not a
#: ranking: nothing here is ordered, so being cut off is arbitrary. It is set far
#: above any real campaign, and being cut is harmless anyway — the list is only
#: ever consulted about the ~100 terms that actually went to the ASR.
_PERSON_NAME_FETCH_LIMIT = 5000


async def campaign_person_names(db: AsyncSession, campaign_id: uuid.UUID) -> set[str]:
    """Every name in the campaign that belongs to a *person* (#569).

    The allow-list for the hallucination filter's prompt-echo rule, which drops a
    segment that is nothing but one of the terms this module sent to the ASR. That
    rule is right for a place, an item or an institution — "Office of Prophetic
    Fulfillment" is not something anybody says on its own — and wrong for a name:
    "Wilhelmina?" is a whole utterance at a table.

    Deliberately wider than the session's own speakers. A player character
    belonging to somebody who missed tonight is still a name the table says, and
    resolving this from the campaign rather than from the tracks means an absent
    player's character is not the one utterance the filter eats.

    Not ranked, not truncated, and not deduplicated case-insensitively: the caller
    normalises before comparing, and every name is wanted — this list makes the
    filter *less* aggressive, so a term missing from it is a real risk while an
    extra one costs only a hallucination that survives.
    """
    names: set[str] = set()

    characters = (
        await db.execute(
            select(CampaignCharacter.name)
            .where(CampaignCharacter.campaign_id == campaign_id)
            .limit(_PERSON_NAME_FETCH_LIMIT)
        )
    ).scalars()
    names.update(name for name in characters if name)

    stubs = (
        await db.execute(
            select(UnlinkedMember.character_name)
            .where(UnlinkedMember.campaign_id == campaign_id)
            .limit(_PERSON_NAME_FETCH_LIMIT)
        )
    ).scalars()
    names.update(name for name in stubs if name)

    npcs = (
        await db.execute(
            select(NPC.name)
            .where(NPC.campaign_id == campaign_id)
            .limit(_PERSON_NAME_FETCH_LIMIT)
        )
    ).scalars()
    names.update(name for name in npcs if name)

    entries = (
        await db.execute(
            select(LoreEntry.id, LoreEntry.title)
            .where(
                LoreEntry.campaign_id == campaign_id,
                LoreEntry.deleted_at.is_(None),
                # The same reading of "a real entry" :func:`_lore_candidates`
                # uses, so the two lists cannot disagree about what the wiki
                # contains. It costs nothing here either way: a proposal is never
                # sent to the ASR, so it can never be the term an echo matched.
                LoreEntry.proposed_by_bot.is_(False),
                LoreEntry.audience_kind == AUDIENCE_TABLE,
                LoreEntry.entry_type.in_(PERSON_LORE_TYPES),
            )
            .limit(_PERSON_NAME_FETCH_LIMIT)
        )
    ).all()
    names.update(title for _entry_id, title in entries if title)
    if entries:
        # A nickname is how a name is actually said, so an alias of a person is a
        # person's name too — "Wil" has to be as safe as "Wilhelmina".
        aliases = (
            await db.execute(
                select(LoreEntryAlias.alias)
                .where(LoreEntryAlias.lore_entry_id.in_([row[0] for row in entries]))
                .limit(_PERSON_NAME_FETCH_LIMIT)
            )
        ).scalars()
        names.update(alias for alias in aliases if alias)

    # Counts only, never the names (see :func:`campaign_vocabulary`).
    log.info(
        "Person-name allow-list for campaign %s: %d name(s)", campaign_id, len(names)
    )
    return names


def build_alias_map(
    characters: Sequence[tuple[str, Sequence[str] | None]],
) -> dict[str, str]:
    """``{misspelling: real name}`` for one campaign's characters (#579).

    *characters* is ``(name, heard_as)`` per character. Pure, so the rules below
    can be tested without a campaign — which matters, because every one of them
    exists to stop the snap doing harm rather than nothing:

    * **An alias that is somebody's name is dropped.** The API refuses to store
      one, but a rename afterwards can create the collision without either
      request being wrong, and a restored backup was never checked at all.
      Rewriting every mention of Wyatt to Idani is far worse than leaving
      "Adani" in the transcript.
    * **An alias claimed by two characters is dropped.** "Dani" for both Idani
      and Danica is a question the data cannot answer, and guessing gets one
      player's lines attributed to another's character — the exact failure this
      feature exists to fix, inverted. Both claims are dropped, not the second
      one: which character was written first is not evidence.
    * **Aliases are normalised as the schema stored them** — whitespace
      collapsed, case preserved — so a stray double space in a hand-typed list
      cannot produce an alias that silently matches nothing.

    Nothing here raises. A campaign with no listed misspellings returns ``{}``,
    and :func:`transcript_filter.snap_names` treats that as the no-op it is.
    """
    names = {
        " ".join((name or "").split()).casefold()
        for name, _aliases in characters
        if (name or "").strip()
    }

    claimed: dict[str, set[str]] = {}
    spelling: dict[str, str] = {}
    for name, aliases in characters:
        canonical = " ".join((name or "").split())
        if not canonical:
            continue
        for raw in aliases or []:
            alias = " ".join(str(raw or "").split())
            key = alias.casefold()
            if not alias or key in names:
                continue
            claimed.setdefault(key, set()).add(canonical)
            spelling.setdefault(key, alias)

    return {
        spelling[key]: next(iter(owners))
        for key, owners in claimed.items()
        if len(owners) == 1
    }


async def campaign_character_aliases(
    db: AsyncSession, campaign_id: uuid.UUID
) -> dict[str, str]:
    """Every listed misspelling in the campaign, mapped to the real name (#579).

    All characters, active or not: an absent player's character is still named
    at the table, and a character retired in session 9 is still discussed in
    session 20. The same reading of "the campaign's people" that
    :func:`campaign_person_names` takes, and for the same reason.

    Unlinked member stubs are not read. They carry one character in a flat
    column with nowhere to put a list, so there is nothing here to find — a
    restored campaign gets its aliases back when a GM assigns the stub and the
    character becomes a real row.
    """
    rows = (
        await db.execute(
            select(CampaignCharacter.name, CampaignCharacter.heard_as)
            .where(CampaignCharacter.campaign_id == campaign_id)
            .limit(_PERSON_NAME_FETCH_LIMIT)
        )
    ).all()
    return build_alias_map([(name, heard_as) for name, heard_as in rows])


async def campaign_vocabulary(
    db: AsyncSession, campaign_id: uuid.UUID, *, limit: int
) -> list[str]:
    """Return up to *limit* campaign proper nouns to bias the ASR toward.

    *limit* is the provider's declared ``max_vocabulary_terms``; the caller
    reads it from the capabilities of the adapter that will actually run, so a
    managed provider with a different cap gets a differently-sized list without
    anything here changing.

    Never raises on an empty campaign — a brand-new campaign with no wiki simply
    returns ``[]``, and the caller sends no bias at all.
    """
    if limit <= 0:
        return []

    fetch = limit * _CANDIDATE_OVERSAMPLE
    candidates: list[VocabularyCandidate] = []
    candidates.extend(await _character_candidates(db, campaign_id, fetch=fetch))
    candidates.extend(await _lore_candidates(db, campaign_id, fetch=fetch))
    candidates.extend(await _npc_card_candidates(db, campaign_id, fetch=fetch))

    terms = select_terms(candidates, limit=limit)
    # Counts only, never the terms. A campaign's character and place names are
    # its content, and a log line is the one place in this pipeline that content
    # would otherwise be written somewhere the GM did not put it.
    log.info(
        "ASR vocabulary for campaign %s: %d term(s) from %d candidate(s), limit %d",
        campaign_id,
        len(terms),
        len(candidates),
        limit,
    )
    return terms
