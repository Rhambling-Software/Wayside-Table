"""The generated half of ``BIBLE.md``: the session outlines and the wiki list.

``BIBLE.md`` is written by hand except for the text between its
``<!-- generated:start -->`` and ``<!-- generated:end -->`` markers, which is
built from :mod:`demo.world` so the bible and the seed cannot disagree about a
title, a slug or who was at which session.

    python -m demo.bible          # print the generated block
    python -m demo.bible --write  # replace the block in BIBLE.md

``tests/test_demo_seed.py`` fails if the block in ``BIBLE.md`` is stale.
"""

from __future__ import annotations

import sys
from pathlib import Path

from demo import world

BIBLE = Path(__file__).resolve().parent / "BIBLE.md"
START = "<!-- generated:start -->"
END = "<!-- generated:end -->"

_KIND_HEADINGS = (
    ("player_character", "People: the player characters"),
    ("npc", "People: everyone else"),
    ("creature", "Creatures"),
    ("settlement", "Places: settlements"),
    ("geography", "Places: the land and the water"),
    ("country", "Places: countries"),
    ("organization", "Groups: organisations"),
    ("business", "Groups: businesses"),
    ("deity", "Deities"),
    ("historical_event", "Events"),
    ("artifact", "Things"),
    ("concept", "Lore: ideas"),
    ("document", "Lore: documents"),
)


def _names(keys) -> str:
    return ", ".join(world.CHAR_BY_KEY[k].name for k in keys) or "nobody"


def _loot(number: int) -> str:
    items = [
        item.name for item in world.LOOT if item.session == number and not item.deleted
    ]
    return "; ".join(items) or "none"


def _quests(keys) -> str:
    return ", ".join(world.QUEST_BY_KEY[k].title for k in keys) or "none"


def generate() -> str:
    out: list[str] = []
    out.append("## The sessions, one paragraph each\n")
    out.append(
        "Numbers are the product's (D86): given at creation, never reused, so the two "
        "cancelled sessions keep theirs. Each played session's script is "
        "`content/sessions/session-NN.md`; the seed reports which are still to write.\n"
    )
    cancelled = {c.number: c for c in world.CANCELLED_PAST}
    for number in range(1, world.LAST_PLAYED + 1):
        if number in cancelled:
            c = cancelled[number]
            out.append(f"### Session {number} · {c.title} (cancelled)\n")
            out.append(f"Cancelled: “{c.reason}”\n")
            continue
        p = world.PLAYED_BY_NUMBER[number]
        present = [c for c in world.characters_at(number) if c.key not in p.absent]
        out.append(f"### Session {number} · {p.title}\n")
        out.append(f"*{p.line}*\n")
        out.append(p.outline + "\n")
        out.append(
            "\n".join(
                [
                    f"- **At the table:** {_names(c.key for c in present)}"
                    + (f"; absent: {_names(p.absent)}" if p.absent else ""),
                    f"- **Who shines:** {_names(p.shines)}",
                    f"- **Loot:** {_loot(number)}",
                    f"- **XP:** {p.xp} each",
                    f"- **Quests opened:** {_quests(p.opens)}; **closed:** {_quests(p.closes)}",
                    "- **Wiki:** " + ", ".join(f"`{s}`" for s in p.wiki),
                    f"- **Afterwards:** {p.after.replace('_', ' ')}"
                    + ("; made by the weekly series" if p.series else ""),
                ]
            )
            + "\n"
        )
    out.append("### Upcoming\n")
    for u in world.UPCOMING:
        title = u.title or "(no title yet)"
        out.append(
            f"- **Session {u.number} · {title}** — {u.state.replace('_', ' ')}, {u.weeks} week(s) after the last played session. {u.line}".rstrip()
        )
    out.append("")
    out.append("## The wiki: every article, fixed\n")
    out.append(
        f"{len(world.WIKI)} articles. A writer fills in `content/wiki/<slug>.md` for a slug below and "
        "nothing else; the title and kind must match exactly. The seed reports which are still to write.\n"
    )
    for kind, heading in _KIND_HEADINGS:
        articles = [a for a in world.WIKI if a.kind == kind]
        out.append(f"### {heading} ({len(articles)})\n")
        out.append("| Slug | Title | Kind | One line |")
        out.append("|---|---|---|---|")
        for a in articles:
            out.append(f"| `{a.slug}` | {a.title} | {a.kind} | {a.line} |")
        out.append("")
    return "\n".join(out).rstrip() + "\n"


def current_block() -> str:
    text = BIBLE.read_text(encoding="utf-8")
    start = text.index(START) + len(START)
    end = text.index(END)
    return text[start:end].strip("\n") + "\n"


def write() -> None:
    text = BIBLE.read_text(encoding="utf-8")
    start = text.index(START) + len(START)
    end = text.index(END)
    BIBLE.write_text(
        text[:start] + "\n" + generate() + text[end:], encoding="utf-8", newline="\n"
    )


if __name__ == "__main__":
    if "--write" in sys.argv:
        write()
    else:
        sys.stdout.write(generate())
