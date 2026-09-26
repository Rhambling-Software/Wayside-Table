"""Turning a scripted scene file into an hour of table.

A writer scripts 25 to 40 exchanges: the story. A real hour at the table is
mostly not story — it is rules questions, dice, "who has the rope", someone's
cat, a break for pizza — and a transcript made only of story reads like a
novel, not like a session. So the engine lays the scripted lines out across
0-3600 s in blocks, and fills the gaps between them with **table talk** drawn
deterministically from the templates below.

Filler is never cited by an event and never quoted: the events and highlights
come only from scripted lines, so what the summary says is always something a
writer wrote on purpose.
"""

from __future__ import annotations

import random
from dataclasses import dataclass

from demo.content import SessionScript

SESSION_SECONDS = 3600.0

#: Seconds of speech per word, and the floor and ceiling of one line.
_PER_WORD = 0.38
_MIN_LINE = 1.4
_MAX_LINE = 24.0


@dataclass
class Segment:
    start: float
    end: float
    #: A character key, or None for the GM.
    speaker: str | None
    text: str
    #: The index of the scripted line this is, or None for filler.
    scripted: int | None = None


def _duration(text: str) -> float:
    return max(_MIN_LINE, min(_MAX_LINE, 0.8 + _PER_WORD * len(text.split())))


# Each exchange is a list of (role, template). Roles: "GM", "A", "B", "C" —
# three different characters present that evening. Placeholders are filled
# from _slots(). "~" before a line makes it cross-talk: it starts before the
# previous line has finished.
_EXCHANGES: tuple[tuple[tuple[str, str], ...], ...] = (
    # Rules questions
    (("A", "Is that a {save} save or a check?"), ("GM", "{save} save. DC {dc}.")),
    (
        ("A", "Does flanking work if Pike is on the other side?"),
        ("GM", "Pike counts. You're flanking."),
    ),
    (
        ("A", "Can I Step and then Strike, or is that my whole turn?"),
        ("GM", "That's two actions. You've got one left."),
    ),
    (
        ("A", "How long does {cond} last again?"),
        ("GM", "Until the end of your next turn."),
    ),
    (
        ("A", "Wait, does {cond} stack with frightened?"),
        ("GM", "No. Take the worse one."),
    ),
    (
        ("A", "Am I still off-guard from last round?"),
        ("GM", "No, that ended when your turn started."),
    ),
    (
        ("A", "What's the DC to Recall Knowledge on this?"),
        ("GM", "Call it {dc}. Roll {skill}."),
    ),
    (
        ("A", "Is there cover behind the crates?"),
        ("GM", "Lesser cover. Plus one to AC."),
    ),
    (("A", "Can I Aid {b}?"), ("GM", "Sure. You need a fifteen on the Aid check.")),
    (("A", "Do I get my reaction back at the top of my turn?"), ("GM", "You do.")),
    (
        ("A", "How many hero points do I have?"),
        ("GM", "Two."),
        ("A", "I'm spending one. Rerolling."),
    ),
    (
        ("A", "Does the antidote give a bonus or a reroll?"),
        ("GM", "Plus two item bonus, for six hours."),
    ),
    (
        ("A", "Can I use Thievery for that, or does it have to be Athletics?"),
        ("GM", "Thievery works. DC {dc}."),
    ),
    (
        ("A", "What's the attack penalty with an agile weapon?"),
        ("GM", "Minus four, then minus eight."),
    ),
    (
        ("A", "Is it dim light down here or proper dark?"),
        ("GM", "Dim, from the lamps. For now."),
    ),
    (
        ("A", "If I Take Cover, does that stack with the shield?"),
        ("B", "It doesn't, I tried that last week."),
        ("GM", "{b} is right."),
    ),
    (
        ("A", "Can I Seek for traps while we walk?"),
        ("GM", "At half speed, yes. Roll Perception."),
        ("A", "{d}."),
    ),
    (
        ("A", "Does Pike get his own turn or does he go on mine?"),
        ("GM", "He acts on Keir's turn, one action a round."),
    ),
    # Dice
    (("A", "{d} to hit."), ("GM", "That hits.")),
    (("A", "Natural twenty!"), ("B", "Finally."), ("GM", "Double it.")),
    (("A", "Natural one. Of course."), ("B", "The dice remember everything.")),
    (("A", "Rolling {skill}. {d}."), ("GM", "That's enough. Just.")),
    (("A", "Can someone roll for me? My dice app froze."), ("B", "Got it. Fourteen.")),
    (
        ("A", "Is it plus seven or plus nine? I can never remember."),
        ("B", "Plus nine with the item bonus."),
    ),
    (("A", "{d} damage, piercing."), ("GM", "It's still standing. Barely.")),
    (("A", "That's a crit!"), ("GM", "Okay. Roll it, all of it.")),
    (
        ("A", "Who has the good dice tonight?"),
        ("B", "Not me."),
        ("C", "Not me either."),
    ),
    (
        ("A", "I'm rolling the purple one. The purple one likes me."),
        ("B", "The purple one betrayed you last week."),
    ),
    (("A", "Seventeen. Is that a success?"), ("GM", "It is.")),
    # Bookkeeping
    (("GM", "Mark off a ration, everyone."), ("A", "Done.")),
    (("A", "I'm writing that down."), ("B", "Write down the name, too.")),
    (("GM", "Give me a second, I need to find the map."),),
    (("A", "Who's got the rope?"), ("B", "{c} has the rope.")),
    (
        ("A", "How much is in the party fund?"),
        ("GM", "It's on the loot page. Check before you spend it."),
    ),
    (("A", "Can someone put that in the notes?"), ("B", "On it.")),
    (("GM", "Hold on, I'm checking my notes."),),
    (
        ("A", "Sorry, what was the surveyor's name again?"),
        ("GM", "Odile. Odile Marsh."),
    ),
    (("A", "Is Pike still with us?"), ("GM", "Pike is always with you.")),
    (("A", "How much XP are we at?"), ("GM", "I'll put it in after.")),
    (
        ("A", "Who's carrying the ledger right now?"),
        ("B", "I think {c} is."),
        ("C", "I am. It's damp."),
    ),
    (
        ("A", "Did we ever pay Tamsin back?"),
        ("B", "We carried a crate. That was the deal."),
    ),
    # Cross-talk and the room
    (("A", "Wait, who has the lantern?"), ("~B", "Don't look at me.")),
    (("A", "Can someone pass the crisps?"), ("B", "Here.")),
    (("A", "Sorry, my cat is walking on the keyboard."), ("GM", "Say hi to the cat.")),
    (("A", "Sorry, I was muted."), ("GM", "We got most of it.")),
    (("A", "Your mic's echoing a bit."), ("B", "Better?"), ("A", "Better.")),
    (
        ("A", "I'm not saying it's a trap. I'm saying it's shaped like one."),
        ("~B", "Everything's shaped like a trap to you."),
    ),
    (
        ("A", "Can we go back to talking to the dog?"),
        ("GM", "The dog has nothing further to add."),
    ),
    (("A", "Hang on, doorbell."), ("GM", "Go, we'll wait."), ("A", "Back. Sorry.")),
    (
        ("A", "This is the best plan we've had, and it's a bad plan."),
        ("~B", "Agreed on both counts."),
    ),
    (("A", "I have a terrible idea."), ("~B", "No."), ("~C", "Let him say it.")),
    (
        ("A", "Is it just me or is it really quiet down there?"),
        ("GM", "It is really quiet down there."),
    ),
    (
        ("A", "Okay, but hypothetically, if we just left?"),
        ("B", "Then the ledger stays down here."),
        ("A", "Fine."),
    ),
    (
        ("A", "Somebody remind me why we trust the ferryman."),
        ("B", "Because she didn't want our money."),
    ),
    (("A", "How is it already nine?"), ("~B", "Time flies when you're drowning.")),
    # Pacing
    (("GM", "Okay. What do you do?"),),
    (("GM", "Anyone else before we move on?"), ("A", "I'm good.")),
    (("GM", "Right. Let's keep moving."),),
    (
        ("GM", "Take a second, talk it over."),
        ("A", "I think we go in."),
        ("~B", "I think we wait."),
        ("C", "I think we eat first."),
    ),
    (
        ("GM", "I'll give you a minute to plan."),
        ("A", "Thank you."),
    ),
    (("GM", "{a}, you've been quiet. Anything?"), ("A", "Just listening. For now.")),
)

#: Words in the templates that belong to the story, and the session they
#: enter it. Filler naming Pike before Session 7 would be a small lie about
#: the campaign, so an exchange is only used once all its names have arrived.
_INTRODUCED = {
    "Odile": 2,
    "surveyor": 2,
    "Pike": 7,
    "dog": 7,
    "Tamsin": 12,
    "ferryman": 12,
    "crate": 12,
    "ledger": 13,
    "drowning": 13,
}


def _allowed(exchange, number: int) -> bool:
    text = " ".join(line for _, line in exchange)
    return all(number >= since for word, since in _INTRODUCED.items() if word in text)


_OPENING = (
    ("GM", "Okay, is everyone here?"),
    ("A", "Here."),
    ("B", "Here, sorry, just getting a drink."),
    ("GM", "Right. Let's get started."),
)

_BREAK_START = (
    ("GM", "Let's take five. Get a drink, stretch."),
    ("A", "Pizza's here anyway."),
    ("~B", "Save me a slice."),
)

_BREAK_END = (
    ("GM", "Okay, everyone back?"),
    ("A", "Back."),
    ("GM", "Right. Where were we."),
    ("B", "{scene}."),
)

_CLOSING = (
    ("GM", "Okay, let's stop there."),
    ("A", "Good session."),
    ("~B", "That was a good one."),
    ("GM", "Same time next week. Thanks, everyone."),
)


def _slots(
    rng: random.Random, cast: dict[str, str | None], names: dict[str | None, str]
) -> dict[str, str]:
    return {
        "save": rng.choice(("Reflex", "Fortitude", "Will")),
        "dc": str(rng.choice((15, 17, 18, 19, 20, 22, 24))),
        "skill": rng.choice(
            (
                "Athletics",
                "Stealth",
                "Perception",
                "Society",
                "Thievery",
                "Survival",
                "Nature",
                "Crafting",
            )
        ),
        "cond": rng.choice(("slowed", "clumsy", "sickened", "enfeebled", "stupefied")),
        "d": str(rng.randint(8, 31)),
        "a": names[cast["A"]],
        "b": names[cast["B"]],
        "c": names[cast["C"]],
    }


def expand(
    script: SessionScript,
    present: list[str],
    names: dict[str | None, str],
    rng: random.Random,
) -> list[Segment]:
    """Lay *script* out over an hour, with table talk between its blocks.

    *present* is the character keys at the table; *names* maps a character key
    (or None, the GM) to the short name used inside filler lines. Returns the
    segments in start order.
    """
    # 1. The scripted lines, in blocks of 3 to 6 consecutive lines of a scene.
    blocks: list[list[int]] = []
    current: list[int] = []
    target = rng.randint(3, 6)
    for index, line in enumerate(script.lines):
        if current and (
            len(current) >= target or script.lines[current[-1]].scene != line.scene
        ):
            blocks.append(current)
            current = []
            target = rng.randint(3, 6)
        current.append(index)
    if current:
        blocks.append(current)

    scripted_time = sum(_duration(line.text) + 2.2 for line in script.lines)
    break_length = float(rng.randint(240, 330))
    usable = SESSION_SECONDS - 20.0 - scripted_time - break_length - 40.0
    gaps = len(blocks) + 1
    per_gap = max(20.0, usable / gaps)
    break_after = len(blocks) // 2

    segments: list[Segment] = []
    t = 3.0 + rng.random() * 2

    def pick_cast() -> dict[str, str | None]:
        a, b, c = rng.sample(present, 3) if len(present) >= 3 else (present * 3)[:3]
        return {"GM": None, "A": a, "B": b, "C": c}

    def say(exchange, scene: str) -> None:
        nonlocal t
        cast = pick_cast()
        slots = _slots(rng, cast, names)
        slots["scene"] = scene or "the landing"
        previous: Segment | None = None
        for role, template in exchange:
            overlap = role.startswith("~")
            role = role.lstrip("~")
            text = template.format(**slots)
            length = _duration(text)
            if overlap and previous is not None:
                start = previous.start + (previous.end - previous.start) * rng.uniform(
                    0.45, 0.8
                )
            else:
                start = t
            segment = Segment(
                round(start, 2), round(start + length, 2), cast[role], text
            )
            segments.append(segment)
            t = max(t, segment.end) + rng.uniform(0.8, 3.5)
            previous = segment
        t += rng.uniform(2.0, 9.0)

    usable_exchanges = [e for e in _EXCHANGES if _allowed(e, script.number)]

    def fill_until(end: float, scene: str) -> None:
        nonlocal t
        order = list(range(len(usable_exchanges)))
        rng.shuffle(order)
        index = 0
        while t < end - 6:
            say(usable_exchanges[order[index % len(order)]], scene)
            index += 1
            # Real tables have silences: long descriptions, thinking, a GM
            # reading. Leave some air between exchanges.
            if rng.random() < 0.35:
                t += rng.uniform(6.0, 22.0)

    first_scene = script.lines[0].scene
    say(_OPENING, first_scene)
    fill_until(t + per_gap * rng.uniform(0.6, 0.9), first_scene)

    for number, block in enumerate(blocks):
        for index in block:
            line = script.lines[index]
            length = _duration(line.text)
            segments.append(
                Segment(
                    round(t, 2), round(t + length, 2), line.character, line.text, index
                )
            )
            t += length + rng.uniform(1.2, 3.2)
        scene = script.lines[block[-1]].scene
        if number == break_after:
            say(_BREAK_START, scene)
            t += break_length
            say(_BREAK_END, scene)
        if number < len(blocks) - 1:
            fill_until(t + per_gap * rng.uniform(0.8, 1.2), scene)

    last_scene = script.lines[-1].scene
    fill_until(SESSION_SECONDS - 45.0, last_scene)
    say(_CLOSING, last_scene)

    segments.sort(key=lambda s: (s.start, s.end))
    # Squeeze, never truncate: if the last lines run past the hour, scale the
    # whole timeline down so the session still ends inside 3600 s.
    last_end = max(s.end for s in segments)
    if last_end > SESSION_SECONDS - 2:
        factor = (SESSION_SECONDS - 2) / last_end
        for s in segments:
            s.start = round(s.start * factor, 2)
            s.end = round(s.end * factor, 2)
    return segments
