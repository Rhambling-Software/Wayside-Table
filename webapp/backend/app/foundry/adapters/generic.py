"""The generic fallback adapter (#10, D357).

For a campaign whose game system has no adapter of its own yet. It sends what
every Foundry system shares: an actor with the NPC's name and portrait, in the
world's NPC type, plus a journal entry with the description, so nothing is lost.
Contract: ``docs/design/foundry-push.md`` ("Generic fallback").

The actor carries **no** ``system`` data: the type is the placeholder ``@npc``,
which the module turns into the world's own NPC type. The journal is GM-only in
Foundry, which is why the GM's text may go in it. A player's blocks and
player-private values never reach an adapter (the service filters them).
"""

from __future__ import annotations

import html
from typing import Any

from app.foundry.adapters.base import (
    ActorDoc,
    NpcSource,
    PlayEvent,
    PlayField,
    generic_play_event,
)
from app.foundry.adapters.markup import cap_bytes, markdown_to_html
from app.foundry.adapters.pf2e import NAME_MAX, safe_img

#: The journal's HTML, in bytes (the module accepts up to 200 KiB).
JOURNAL_MAX_BYTES = 128 * 1024

NPC_PLACEHOLDER = "@npc"


def _row(label: str, value: str) -> str:
    return f"**{label}:** {value}"


def _facts(rows: list[str]) -> str:
    return "\n".join(f"- {row}" for row in rows)


class GenericAdapter:
    system_key = "generic"

    def compendium_ref(self, source_ref: dict, extra: dict) -> dict[str, str] | None:
        return None

    def npc_actor(self, source: NpcSource) -> ActorDoc | None:
        name = (source.name or "").strip()[:NAME_MAX] or "Unnamed"

        about: list[str] = []
        for label, value in (
            ("Occupation", source.occupation),
            ("Pronouns", source.pronouns),
            ("Wants", source.want),
            ("Looks", source.look),
            ("Voice", source.voice_cue),
        ):
            if value:
                about.append(_row(label, value))
        text: list[str] = []
        if about:
            text.append(_facts(about))
        if source.summary_md:
            text.append(source.summary_md)
        if source.body_md:
            text.append(source.body_md)

        gm: list[str] = []
        if source.secret:
            gm.append(_row("Secret", source.secret))
        if source.gm_notes_md:
            gm.append(source.gm_notes_md)

        facts: list[str] = []
        gm_facts: list[str] = []
        for key, value in (source.values or {}).items():
            if value is None or value == "":
                continue
            facts.append(_row(str(key).replace("_", " ").capitalize(), str(value)))
        for row in source.sidebar or []:
            label = str(row.get("label") or "").strip()
            raw = row.get("value")
            value = "" if raw is None else str(raw).strip()
            if label and value:
                # A GM-only row is read by a GM only, so it uses the GM's links
                # (#1429); the rest use what the whole table can read.
                target = gm_facts if row.get("visibility") == "gm" else facts
                target.append(_row(label, value))

        parts: list[str] = []
        body = markdown_to_html("\n\n".join(text), source.public_links)
        if body:
            parts.append(body)
        if gm:
            parts.append(
                "<h2>GM notes</h2>" + markdown_to_html("\n\n".join(gm), source.gm_links)
            )
        if facts:
            parts.append(markdown_to_html(_facts(facts), source.public_links))
        if gm_facts:
            parts.append(markdown_to_html(_facts(gm_facts), source.gm_links))
        journal_html = cap_bytes("".join(parts), JOURNAL_MAX_BYTES)
        if not journal_html:
            journal_html = f"<p>{html.escape(name)}</p>"

        doc: dict[str, Any] = {
            "name": name,
            "type": NPC_PLACEHOLDER,
            "journal": {"title": name, "html": journal_html},
        }
        img = source.img if source.own_img else safe_img(source.img)
        if img:
            doc["img"] = img
            # The token's picture is the portrait's. The only token field the
            # module ever sets (#150).
            doc["prototypeToken"] = {"texture": {"src": img}}
        return doc

    def play_fields(self) -> list[PlayField]:
        """No system paths: a system without its own adapter gets the core
        reading of the play record (#1382), a roll with its total or a chat."""
        return []

    def play_event(self, raw: dict[str, Any]) -> PlayEvent | None:
        return generic_play_event(raw)
