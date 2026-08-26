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
    """Set only for a linked player with a character on this campaign."""

    @property
    def is_gm(self) -> bool:
        return self.role == "gm"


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


async def resolve_speakers(
    db: AsyncSession,
    campaign_id: uuid.UUID,
    speakers: dict[str, str],
) -> list[SpeakerIdentity]:
    """Resolve every recorded track owner to a transcript identity.

    *speakers* is the bot's ``speakers.json``: Discord user id → display name.
    Every entry gets an identity, including owners who are not linked campaign
    members — a guest at the table still speaks, and dropping them would silently
    lose their lines rather than attribute them imprecisely.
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

    gm_ids = {
        discord_id
        for discord_id, member in members_by_discord.items()
        if member.role == MemberRole.gm
    }

    preferred: list[tuple[str, str]] = []
    for owner_id in discord_ids:
        display_name = speakers.get(owner_id) or owner_id
        member = members_by_discord.get(owner_id)
        if owner_id in gm_ids:
            # Always GM, even if this member row carries a character name.
            preferred.append((owner_id, GM_LABEL))
        elif member is not None and member.character_name:
            preferred.append((owner_id, member.character_name))
        else:
            preferred.append((owner_id, display_name))

    labels = _disambiguate(preferred)

    identities: list[SpeakerIdentity] = []
    for owner_id in discord_ids:
        display_name = speakers.get(owner_id) or owner_id
        member = members_by_discord.get(owner_id)
        if owner_id in gm_ids:
            role = "gm"
        elif member is not None:
            role = "player"
        else:
            role = "unknown"
        identities.append(
            SpeakerIdentity(
                owner_id=owner_id,
                label=labels[owner_id],
                role=role,
                display_name=display_name,
                character_name=(
                    member.character_name
                    if member is not None and role == "player"
                    else None
                ),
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
        elif ident.character_name:
            lines.append(f"- {ident.label} — a player character")
        else:
            lines.append(f"- {ident.label} — a player, character unknown")

    has_gm = any(ident.is_gm for ident in identities)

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

    return (
        "Speakers in this session, already labelled correctly in the transcript:\n"
        + "\n".join(lines)
        + "\n\n"
        + rules
        + "\n"
    )
