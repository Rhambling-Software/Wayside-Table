"""Resolve Discord track owners to campaign identities, deterministically (#329).

Attribution used to be settled twice — half in code, half in the prompt — and the
two halves disagreed. `_apply_character_names` relabelled linked players with a
character name before building the transcript, producing a *mixed* transcript;
the prompt then still instructed the model to "use character names (not player
names)", asking it to perform a rename it could not verify across thousands of
lines. A separate block told it the GM "may also voice NPCs, so use context to
distinguish narration from roleplay" — an explicit invitation to reassign the
speaker of a line by guesswork.

Everything here happens in code instead, before the model sees anything, so the
model is never asked to decide who said something.

Three properties the rest of the pipeline depends on:

* **Ownership is authoritative.** A label is derived from the Discord user id the
  bot named the track file after — never from the transcription server's echoed
  speaker string, which is advisory at most (#342).
* **Labels are unique within a session.** Two members may legally share a Discord
  display name; before this, both collapsed into one transcript speaker and both
  mapped to whichever `character_map` entry won a last-write-wins dict insert.
  Uniqueness also means a server that returns segments keyed by label can be
  mapped back to a track unambiguously (#344).
* **The GM is always `GM`.** Even when the GM's own member row carries a
  character name — which previously relabelled all GM narration as that
  character while the GM-context block still named their display name, leaving
  the prompt pointing at a name that no longer appeared in the transcript.

The legend this produces is consumed by the summarisation prompt and, later, by
the beat validator (#333), which checks that a claimed actor is the resolved
speaker of a cited line.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.campaign import CampaignMember, MemberRole
from app.models.platform_link import PlatformLink, PlatformType

# Reserved label for the game master. Lines carrying it are narration or NPC
# dialogue, never a player character's action.
GM_LABEL = "GM"


def resolved_speaker_name(name: str | None, discord_id: str) -> str:
    """Return *name*, or a readable stand-in when it is missing or a snowflake.

    The backend half of #344's snowflake guard, and the reason it is symmetric
    rather than a plain ``or``.

    A bare Discord id must never reach the transcript: the LLM reads
    ``[00:12:01] 184623847362: ...`` as a person's name and merges it into, or
    guesses at, a real player. The bot stopped *writing* those in 2114f42 — but
    that only fixed the producer, and ``speakers.get(stem) or default`` catches
    just a *missing* key. A snowflake present as the value is perfectly truthy
    and passes straight through.

    Which is a live path, not a hypothetical. Every ``speakers.json`` written
    before that fix has exactly that shape; the per-session audio directory is
    never deleted automatically; and reprocess is one of four documented routes
    back into ``process_audio``. So an old recording reprocessed on a new
    backend reproduces the original bug in full.

    Mirrors ``recording_status.unknown_speaker_label`` on the bot side — the same
    string from both directions, so a track handled by either path reads the same
    to a GM.
    """
    cleaned = (name or "").strip()
    if not cleaned or cleaned == str(discord_id):
        return unknown_speaker_label(discord_id)
    return cleaned


def unknown_speaker_label(discord_id: str) -> str:
    """The readable stand-in for a speaker whose name could not be resolved.

    Mirrors ``recording_status.unknown_speaker_label`` on the bot side, so a
    track handled by either path reads the same to a GM.
    """
    return f"Unknown speaker {str(discord_id)[-4:]}"


def is_unresolved_name(name: str | None, discord_id: str) -> bool:
    """True when *name* is a placeholder rather than a real display name.

    Either side can fail to name a speaker — the bot on a cache miss, the
    backend on a ``speakers.json`` that never had the entry — and both produce
    the same stand-in. Recognising it is what lets the backend recover a name the
    bot could not find (#344).
    """
    cleaned = (name or "").strip()
    return not cleaned or cleaned in {
        str(discord_id),
        unknown_speaker_label(discord_id),
    }


@dataclass(frozen=True)
class SpeakerIdentity:
    """One track owner, resolved to the identity that appears in the transcript."""

    owner_id: str
    """Discord user id — the track filename stem, and the authoritative key."""

    label: str
    """What appears before the colon in the transcript. Unique within a session."""

    role: str
    """``gm``, ``player``, or ``unknown`` (present in voice but not a linked member)."""

    display_name: str
    """The Discord display name the bot captured at recording time."""

    character_name: str | None = None
    """The character this speaker was playing — their active one, or the one a
    GM pinned for this session. ``None`` for the GM and for unlinked speakers."""

    characters: tuple[str, ...] = ()
    """Every character this member runs, active first (#330).

    A Discord account carries every character its owner plays, and audio cannot
    say which one spoke a given line. Rather than pick one and be quietly wrong,
    the pipeline carries all of them: the legend names them and the beat
    validator accepts any as a valid actor for this speaker's lines. With one
    character — the overwhelmingly common case — this is just that name.
    """

    @property
    def is_gm(self) -> bool:
        return self.role == "gm"

    @property
    def plays_several(self) -> bool:
        return len(self.characters) > 1


def _disambiguate(preferred: list[tuple[str, str]]) -> dict[str, str]:
    """Map owner_id → a unique label, given (owner_id, preferred_label) pairs.

    Collisions are resolved by qualifying with the display name, and only if
    that still collides by a short id suffix. Uniqueness matters more than
    prettiness here: two different people sharing one transcript label is a
    silent misattribution, which is exactly what this exists to prevent.
    """
    counts: dict[str, int] = {}
    for _, label in preferred:
        counts[label] = counts.get(label, 0) + 1

    resolved: dict[str, str] = {}
    used: set[str] = set()
    for owner_id, label in preferred:
        candidate = label
        if counts[label] > 1:
            candidate = f"{label} ({owner_id[-4:]})"
        # Guard against a qualified label colliding with a literal one.
        suffix = 2
        while candidate in used:
            candidate = f"{label} ({owner_id[-4:]}-{suffix})"
            suffix += 1
        used.add(candidate)
        resolved[owner_id] = candidate
    return resolved


def _best_display_name(
    owner_id: str, speakers: dict[str, str], users_by_discord: dict[str, str]
) -> str:
    """The best name available for a track owner.

    The bot's answer wins when it has one: it reads Discord directly and prefers
    the guild nickname, which is normally what the table calls each other. Only
    when it produced a placeholder does the linked account's own display name
    take over — the backend knowing who somebody is while the transcript calls
    them "Unknown speaker 7362" is the gap #344's last criterion describes, and
    recovering the name is a better answer than flagging that it is missing.

    A speaker who is neither named by the bot nor linked to a member keeps the
    placeholder, and surfaces to the GM through
    ``session.attendance_unmatched_speakers`` — the attendance screen being
    exactly where someone goes to say who an unrecognised speaker was.
    """
    from_bot = speakers.get(owner_id)
    if not is_unresolved_name(from_bot, owner_id):
        return str(from_bot).strip()
    return users_by_discord.get(owner_id) or resolved_speaker_name(from_bot, owner_id)


async def resolve_speakers(
    db: AsyncSession,
    campaign_id: uuid.UUID,
    speakers: dict[str, str],
    session_id: uuid.UUID | None = None,
) -> list[SpeakerIdentity]:
    """Resolve every recorded track owner to a transcript identity.

    *speakers* is the bot's ``speakers.json``: Discord user id → display name.
    Every entry gets an identity, including owners who are not linked campaign
    members — a guest at the table still speaks, and dropping them would silently
    lose their lines rather than attribute them imprecisely.

    *session_id*, when given, applies that session's character overrides (#330),
    so re-running attribution over an old recording labels it with the character
    that player was running *then* rather than the one they run now.
    """
    if not speakers:
        return []

    discord_ids = list(speakers)
    links = (
        (
            await db.execute(
                select(PlatformLink).where(
                    PlatformLink.platform == PlatformType.discord,
                    PlatformLink.platform_user_id.in_(discord_ids),
                )
            )
        )
        .scalars()
        .all()
    )

    discord_by_user: dict[uuid.UUID, str] = {
        link.user_id: link.platform_user_id for link in links
    }

    members_by_discord: dict[str, CampaignMember] = {}
    if discord_by_user:
        members = (
            (
                await db.execute(
                    select(CampaignMember).where(
                        CampaignMember.campaign_id == campaign_id,
                        CampaignMember.user_id.in_(list(discord_by_user)),
                    )
                )
            )
            .scalars()
            .all()
        )
        for member in members:
            discord_id = discord_by_user.get(member.user_id)
            if discord_id:
                members_by_discord[discord_id] = member

    # Account display names for linked members, used only to recover a speaker
    # the *bot* could not name (#344). The bot resolves names from Discord and
    # prefers the guild nickname, which is normally what a table calls each
    # other — so its answer wins whenever it has one. But on a cache miss it
    # writes a placeholder, and for a linked member with no character set that
    # placeholder became the transcript label even though this database knows
    # exactly who they are. Recovering the name is better than flagging it.
    users_by_discord: dict[str, str] = {}
    if discord_by_user:
        from app.models.user import User

        users = (
            (await db.execute(select(User).where(User.id.in_(list(discord_by_user)))))
            .scalars()
            .all()
        )
        for user in users:
            discord_id = discord_by_user.get(user.id)
            name = (user.display_name_override or user.display_name or "").strip()
            if discord_id and name:
                users_by_discord[discord_id] = name

    gm_ids = {
        discord_id
        for discord_id, member in members_by_discord.items()
        if member.role == MemberRole.gm
    }

    # Which character each member was running for this session, if a GM pinned
    # one. Absent an override the member's active character applies.
    overrides: dict[uuid.UUID, str] = {}
    if session_id is not None:
        from app.services import campaign_character_service

        overrides = {
            user_id: character.name
            for user_id, character in (
                await campaign_character_service.session_overrides(db, session_id)
            ).items()
        }

    def characters_for(member: CampaignMember | None) -> tuple[str, ...]:
        if member is None:
            return ()
        names = list(member.character_names)
        pinned = overrides.get(member.user_id)
        if pinned and pinned in names:
            names.remove(pinned)
            names.insert(0, pinned)
        return tuple(names)

    preferred: list[tuple[str, str]] = []
    for owner_id in discord_ids:
        display_name = _best_display_name(owner_id, speakers, users_by_discord)
        member = members_by_discord.get(owner_id)
        characters = characters_for(member)
        if owner_id in gm_ids:
            # Always GM, even if this member row carries a character name.
            preferred.append((owner_id, GM_LABEL))
        elif len(characters) == 1:
            preferred.append((owner_id, characters[0]))
        elif len(characters) > 1:
            # Several characters through one Discord account (#330). Labelling
            # every line with the active character would assert something no
            # evidence supports — the familiar's lines would be filed under the
            # main. The player is what the track actually proves, so that leads,
            # with the character they were mainly running named after it. The
            # legend carries the rest, and the beat validator accepts any of
            # them, so a correctly-attributed sidekick action still passes.
            preferred.append((owner_id, f"{display_name} ({characters[0]})"))
        else:
            preferred.append((owner_id, display_name))

    labels = _disambiguate(preferred)

    identities: list[SpeakerIdentity] = []
    for owner_id in discord_ids:
        display_name = _best_display_name(owner_id, speakers, users_by_discord)
        member = members_by_discord.get(owner_id)
        if owner_id in gm_ids:
            role = "gm"
        elif member is not None:
            role = "player"
        else:
            role = "unknown"
        characters = characters_for(member) if role == "player" else ()
        identities.append(
            SpeakerIdentity(
                owner_id=owner_id,
                label=labels[owner_id],
                role=role,
                display_name=display_name,
                character_name=characters[0] if characters else None,
                characters=characters,
            )
        )
    return identities


def format_legend(identities: list[SpeakerIdentity]) -> str:
    """Render the speaker legend for the summarisation prompt.

    Deliberately descriptive rather than instructive. The labels in the
    transcript are already correct, so the model is told who each speaker *is*
    and is never asked to translate one name into another.
    """
    if not identities:
        return ""

    lines: list[str] = []
    for ident in sorted(identities, key=lambda i: (not i.is_gm, i.label)):
        if ident.is_gm:
            lines.append(f"- {ident.label} — the game master (narration and all NPCs)")
        elif ident.plays_several:
            others = ", ".join(ident.characters[1:])
            lines.append(
                f"- {ident.label} — one player running several characters: "
                f"{', '.join(ident.characters)}. Mostly {ident.characters[0]}, "
                f"but any line may be {others}"
            )
        elif ident.character_name:
            lines.append(f"- {ident.label} — a player character")
        else:
            lines.append(f"- {ident.label} — a player, character unknown")

    has_gm = any(ident.is_gm for ident in identities)
    has_multi = any(ident.plays_several for ident in identities)

    rules = (
        "Attribute an action only to the speaker of the line that performs it. "
        "Treat suggestions and table talk as proposed, not performed.\n"
    )
    if has_gm:
        rules += (
            f"Lines labelled {GM_LABEL} are narration and NPC dialogue — never "
            f"attribute a {GM_LABEL} line's action to a player character. When "
            f"{GM_LABEL} speaks across several consecutive lines they are usually "
            "describing the world, an NPC, a location, or revealing lore; treat "
            "that as important worldbuilding and give it prominent coverage.\n"
        )
    if has_multi:
        # Said once, plainly. The alternative — leaving the model to infer that
        # a speaker label covering two characters means it may name either — is
        # the kind of unstated assumption #329 removed from this prompt.
        rules += (
            "A speaker listed with several characters plays all of them through "
            "one microphone. Name whichever of that speaker's characters the "
            "line itself indicates, and their listed main character when the "
            "line gives you nothing to go on.\n"
        )

    return (
        "Speakers in this session, already labelled correctly in the transcript:\n"
        + "\n".join(lines)
        + "\n\n"
        + rules
        + "\n"
    )
