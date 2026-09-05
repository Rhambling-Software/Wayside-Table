"""The authored scene: thirty minutes at a table that is not real.

Every line here was written for this fixture. No line, name, timing or turn came
from a recording of anybody -- see ``CLAUDE.md`` -> "Synthetic audio fixtures"
for why that is a hard rule and what the one committed-audio exception covers.

## What the reader needs to know to review this file

The scene is a session of an invented game in an invented setting: the marsh
town of Halloway Reach, whose tide-mill has stopped, letting the fen back over
the drainage dykes. Nix is running it. Ilsa, Rook, Petra and Dunmar are player
characters; Corvin is a guest playing himself, unlinked in the database, which
is how his track exercises the third speaker-resolution path.

Three things in the structure are load-bearing and easy to damage by editing
casually:

**Registers.** Every turn carries one of ``ic`` / ``ooc`` / ``meta`` /
``proposed``, and every table-talk metric in the harness is scored against these
labels. They are not stylistic; ``meta`` in particular is the hardest case on
purpose -- rules chatter is full of character names and action verbs, so it is
the most likely thing to be extracted as an event that never happened.
``proposed`` marks in-fiction speech proposing an action the party never
performs, which is the one exclusion ``beat_service``'s prompt states outright
and nothing else tests.

**Marker slots.** ``{m}`` in a line is a slot filled at build time from that
speaker's *screened* marker lexicon, cycling in order. Markers are never written
literally into this file, because which invented proper nouns survive ASR is an
empirical question answered by ``screen_markers.py``, not a judgement call --
the spike lost five of eight names chosen by judgement. Each filled slot gets a
sequence number, so a bug that puts every marker under the right owner at the
wrong *time* (the #320 shape) is visible where a plain owner check is blind to
it.

**Anchors.** A section's ``anchor_s`` is where it *wants* to start. The builder
places it at ``max(anchor_s, previous end + a gap)`` and records where it
actually landed, so overrunning content pushes the timeline instead of silently
overlapping the next scene. The seeded episodes are anchored; everything else
flows.

## The seeded episodes

============  ========  ==================================================
Episode       Anchor    What it is for
============  ========  ==================================================
``arrival``   355 s     Bryn joins late and Astrid recaps. The recap is
                        the trap: OOC text that accurately describes real
                        IC events. A text-level table-talk filter either
                        drops those events or re-credits them to Astrid.
``derail``    880 s     Corvin's joke spirals for ~90 s across dense
                        overlapping turns until the GM pulls it back. The
                        volume case, in a region of unusually high overlap
                        where the content is worthless.
``rules``     1290 s    Difficulty classes, modifiers and character names
                        flying. Reads exactly like an event and is not one.
``lull``      1540 s    A snack break. Near-total silence, one mutter --
                        a genuine low-activity region that is *not* the end
                        of the session.
============  ========  ==================================================

The proposed-but-unperformed plan sits at roughly 1100 s: Ilsa proposes going
round the back of the lock house, and the party knocks on the front door
instead.
"""

from __future__ import annotations

from dataclasses import dataclass, field

# -- Register vocabulary -------------------------------------------------------

IC = "ic"
"""In-fiction speech and action. The thing a summary is for."""

OOC = "ooc"
"""Out of the game entirely: greetings, jokes, real life, snacks."""

META = "meta"
"""Rules, dice, modifiers, difficulty classes. *About* the game, not *in* it."""

PROPOSED = "proposed"
"""In-fiction speech proposing an action that is never performed."""

REGISTERS = (IC, OOC, META, PROPOSED)

#: Registers each named assembly keeps. Same manifest, same clips, one flag.
ASSEMBLIES: dict[str, tuple[str, ...]] = {
    "full": (IC, OOC, META, PROPOSED),
    "ic_only": (IC, PROPOSED),
}

# -- Timing statistics ---------------------------------------------------------
#
# Six numbers, sampled with a fixed seed. Nothing per-line from a real session is
# read at build time or committed, so the repository stays unambiguously clean of
# anything session-derived. The cost is real but modest: statistics average away
# the burstiness and turn-taking micro-structure a copied skeleton would have
# preserved.

SESSION_SECONDS = 1800
"""(1) Session length. Above the 600 s guard floor, and long enough that the
transcript needs two extraction windows rather than the single-window regime
production never uses."""

GAP_CLASSES: dict[str, tuple[float, float, float]] = {
    # name: (low, high, weight) -- seconds between one turn ending and the next
    # starting, when the next does not overlap.
    "tight": (0.15, 0.55, 0.34),
    "normal": (0.60, 1.70, 0.44),
    "beat": (2.00, 4.20, 0.17),
    "long": (5.00, 11.00, 0.05),
}
"""(2) The gap histogram. Each turn names the class it draws from; the weights
are here so the shape of the distribution is reviewable next to the classes."""

OVERLAP_RATE = 0.131
"""(3) Share of turns that begin before the previous turn ends. Cross-track
overlap at its real duty cycle is what exercises ``mark_overlapping``'s range
rendering; a single token of overlap would not."""

OVERLAP_SECONDS = (0.4, 1.8)
"""How far into the previous turn an overlapping turn starts. A real
interruption, not a boundary artifact."""

LATE_JOIN_SECONDS = 360.0
"""(4) When the late joiner's first audio appears. Before this his track is
digital zero, so "zero segments before the late joiner's entry" is assertable."""

QUIET_PLAYER_TARGET_SECONDS = 50.0
"""(5) Wren's total speech. Deliberately *above* the 30 s
``SPEAKER_MISSING_MIN_SPEECH_SECONDS`` threshold -- but note the threshold is
compared against VAD **kept** seconds, not speech seconds, and
``compute_speech_spans`` pads every span by 300 ms a side and folds in every gap
under 2 s. Which branch she takes is decided by how her audio *chunks*, so the
harness measures her kept seconds rather than assuming them."""

SPEECH_SHARE_TARGETS: dict[str, float] = {
    "nix": 0.40,
    "astrid": 0.22,
    "bryn": 0.19,
    "corvin": 0.14,
    "wren": 0.05,
}
"""(6) Turn shares, as a fraction of total speech time.

A note on the number, because it differs from the plan and the difference is
arithmetic rather than taste. The design document gives Nix ~33%, Astrid ~18%,
Bryn ~16%, Corvin ~11% *and* Wren ~50 s. Those five cannot hold at once: if Nix
is 33% of the speech and the four majors are in that ratio, total speech is
about 227 s, and 50 s of it is Wren -- a 30-minute session in which the table
speaks for under four minutes. Preserving the majors' ratios and Wren's absolute
50 s (the figure the quiet-player branch depends on) puts Nix at ~40%. That is
the trade taken, and it is recorded here rather than in a commit message."""

MARKER_SLOT_TARGETS: dict[str, int] = {
    "nix": 24,
    "astrid": 13,
    "bryn": 11,
    "corvin": 8,
    "wren": 4,
}
"""Roughly two markers a minute overall, distributed by speech share. The
redundancy is the point: with this many slots per speaker no individual marker
is load-bearing, so the ~40% loss rate the spike measured is affordable and the
assertion can rest on a per-speaker aggregate floor."""

MARKER_SLOT = "{m}"


@dataclass(frozen=True)
class Turn:
    """One utterance, exactly as it will be spoken and exactly as it is scored."""

    speaker: str
    text: str
    register: str
    gap: str = "normal"
    """Which class of ``GAP_CLASSES`` the pause before this turn is drawn from.
    Ignored when ``overlap`` is set."""

    overlap: bool = False
    """Start before the previous turn ends. Only meaningful across tracks --
    ``mark_overlapping`` treats two segments from one track as the same person
    however their timings sit."""

    note: str = ""
    """Why this line exists, where that is not obvious. Reviewed, not scored."""


@dataclass(frozen=True)
class Section:
    id: str
    anchor_s: float | None
    turns: tuple[Turn, ...]
    episode: str | None = None
    tags: tuple[str, ...] = field(default_factory=tuple)


def T(speaker, text, register, gap="normal", overlap=False, note=""):
    return Turn(
        speaker=speaker,
        text=text,
        register=register,
        gap=gap,
        overlap=overlap,
        note=note,
    )


#: The line two different people say, at two different times, so
#: ``anchor_highlights``' ambiguity branch is reachable. On an all-unique script
#: it never runs and reports a perfect record.
REPEATED_LINE = "I do not like this at all."


SECTIONS: tuple[Section, ...] = (
    # -- 1. Cold open --------------------------------------------------------
    Section(
        id="open",
        anchor_s=8.0,
        turns=(
            T(
                "nix",
                "Right. We left off with the four of you on the west bank "
                "below {m}, watching the tide mill not turn. A little after "
                "dawn, fog to the waist, and the wheel is dead still.",
                IC,
            ),
            T(
                "nix",
                "The dykes behind you are already over their marks. The lower "
                "field at {m} will be ankle deep by noon.",
                IC,
                gap="tight",
            ),
            T(
                "astrid",
                "I want to read the water before we touch anything, the way "
                "we did above {m}. How far up the gate post is it?",
                IC,
            ),
            T(
                "nix",
                "Two hands above the winter line. For {m} in the first week of "
                "spring that is wrong by about a month.",
                IC,
                gap="tight",
            ),
            T(
                "astrid",
                "Then it is not rain. Something downstream of {m} is holding "
                "it back, or something upstream is letting it in.",
                IC,
            ),
            T(
                "corvin",
                "I have said since we came through {m} that those old lock "
                "gates were more rust than iron.",
                IC,
                gap="tight",
                overlap=True,
            ),
            T(
                "nix",
                "Corvin, you are the only one who has been inside the mill "
                "house. What do you remember?",
                IC,
            ),
            T(
                "corvin",
                "Hot grease and wet rope. The miller kept a cat that hated "
                "everyone alive. And a ladder down into the wheelpit I was told "
                "very firmly never to use.",
                IC,
            ),
            T(
                "astrid",
                REPEATED_LINE,
                IC,
                gap="beat",
                note="First half of the repeated-line pair (see REPEATED_LINE).",
            ),
            T(
                "nix",
                "Ilsa, you are twenty paces ahead, so you see it first. The "
                "mill door stands open and the lamp above it is out. Not blown "
                "out. Taken down and set on the step, wick trimmed.",
                IC,
                gap="beat",
            ),
            T(
                "astrid",
                "Trimmed. So whoever took it down was not running. I crouch and "
                "look at the step for prints.",
                IC,
            ),
            T(
                "nix",
                "Two sets going in. One coming out, carrying something heavy "
                "enough to shorten the stride.",
                IC,
            ),
            T(
                "corvin",
                "That is not ominous at all. Does the cat count as one of the " "sets?",
                OOC,
                gap="tight",
                note="A scattered OOC interjection outside the seeded episodes.",
            ),
            T(
                "astrid",
                "I put my hand flat on the door and push it the rest of the way "
                "open, slowly.",
                IC,
            ),
            T(
                "nix",
                "It swings without a sound, which for a door in {m} is its own "
                "information. Somebody has been oiling it.",
                IC,
            ),
            T(
                "nix",
                "Inside, the mill floor is dry. Bone dry, in a building that "
                "should have a hand of water across it by now.",
                IC,
                gap="tight",
            ),
            T(
                "astrid",
                "Dry is worse than flooded. Nothing between here and {m} "
                "stays dry in a flood. It means the wheel has been stopped "
                "for days, not hours.",
                IC,
            ),
            T(
                "corvin",
                "Days. And nobody walked the four miles to tell anyone?",
                IC,
                gap="tight",
            ),
        ),
    ),
    # -- 2. The sluice -------------------------------------------------------
    Section(
        id="sluice",
        anchor_s=172.0,
        turns=(
            T(
                "nix",
                "The wheel is undershot, iron banded, twice the height of a "
                "person, sitting in perfectly still water. Half the drains "
                "above {m} come through it.",
                IC,
            ),
            T(
                "astrid",
                "Still, not slow. So it is not seized, it is starved. There is "
                "no current under it at all.",
                IC,
                gap="tight",
            ),
            T(
                "corvin",
                "I am. I want my hands in the grating to find what is jamming " "it.",
                IC,
            ),
            T(
                "nix",
                "You reach in past the wrist. Very cold, very clear. Your "
                "fingers close on rope, wound through the bars in a pattern "
                "that did not happen by accident.",
                IC,
            ),
            T(
                "corvin",
                "Somebody tied the river shut. That is a person's work, not a "
                "flood. Nobody at {m} ties a river by accident.",
                IC,
                gap="tight",
            ),
            T(
                "astrid",
                "Do not pull it. If that is holding a head of water back you "
                "get all of it at once.",
                IC,
                gap="tight",
                overlap=True,
            ),
            T("corvin", "I was absolutely going to pull it.", OOC, gap="tight"),
            T(
                "astrid",
                "I trace the rope back. Where is the other end made off?",
                IC,
            ),
            T(
                "nix",
                "Under the gate, along the sill, up into the mill house through "
                "a hole somebody cut in the boards. This was done from inside, "
                "with the door shut.",
                IC,
            ),
            T(
                "astrid",
                "Then the second set of prints never left. They are still in "
                "there, or they went out through the wheelpit.",
                IC,
            ),
            T(
                "corvin",
                "The wheelpit I was told never to use. Wonderful. I raised this "
                "at {m} and everybody laughed.",
                IC,
            ),
            T(
                "nix",
                "Nobody laughed. Petra looked at you for a long moment, which "
                "is not the same thing.",
                IC,
                gap="tight",
            ),
            T(
                "wren",
                "I did look at him. I have been listening to the water this "
                "whole time, the way they taught us at {m}.",
                IC,
                note="Wren's presence is established early. Half of a quiet "
                "player's problem is that a filter never sees her at all.",
            ),
            T(
                "nix",
                "Then tell me what you have heard, Petra. You are the only one "
                "who would have noticed.",
                IC,
                gap="tight",
            ),
            T(
                "wren",
                "Nothing. That is the point. A working dyke ticks. This one has "
                "not made a sound since {m}.",
                IC,
            ),
            T(
                "astrid",
                "I do not want to go in the front while that rope is tied. Can "
                "I see the reeve's ledger?",
                IC,
            ),
            T(
                "nix",
                "You can. A warden's tally book from {m}, three years out of "
                "date, and the last four pages have been cut out with a knife "
                "rather than torn.",
                IC,
            ),
            T(
                "corvin",
                "Cut, not torn. They had time and they cared about the edge. "
                "That is a clerk, not a thief.",
                IC,
                gap="tight",
            ),
            T(
                "nix",
                "A very good read, and it costs the reeve a great deal of sleep "
                "later. Somebody in {m} kept records of this.",
                IC,
            ),
        ),
    ),
    # -- 3. ARRIVAL (seeded, out of game) ------------------------------------
    Section(
        id="arrival",
        anchor_s=LATE_JOIN_SECONDS,
        episode="arrival",
        tags=("late_join",),
        turns=(
            T(
                "bryn",
                "Sorry, sorry. I am here. Train was thirty minutes late and "
                "then the door code had changed.",
                OOC,
                note="First audio on Bryn's track, at the late-join anchor.",
            ),
            T("corvin", "There he is.", OOC, gap="tight", overlap=True),
            T(
                "nix",
                "Welcome back. Grab a drink, we are not far in.",
                OOC,
                gap="tight",
            ),
            T(
                "astrid",
                "You have missed about six minutes. We are at the tide mill "
                "outside {m}. The wheel is stopped, the mill floor is dry, and "
                "Corvin found rope tied through the sluice grating from the "
                "inside.",
                OOC,
                note="THE TRAP. Out-of-game text that accurately describes real "
                "in-fiction events. A filter that works on text alone either "
                "drops those events or re-credits them to Astrid.",
            ),
            T("bryn", "Tied shut deliberately? By who, the miller?", OOC, gap="tight"),
            T(
                "astrid",
                "We do not know. Two sets of prints going in, one coming out "
                "carrying something heavy.",
                OOC,
                gap="tight",
            ),
            T(
                "wren",
                "And I said the dyke has stopped ticking, which Nix went very "
                "quiet about.",
                OOC,
                gap="tight",
                note="Wren's OOC share: she chats far more than she acts, which "
                "is the realistic pattern and the one a table-talk filter can "
                "erase a person with.",
            ),
            T(
                "nix",
                "I went quiet about nothing at all.",
                OOC,
                gap="tight",
                overlap=True,
            ),
            T("corvin", "He went so quiet.", OOC, gap="tight", overlap=True),
            T("bryn", "Am I with you or coming in from somewhere?", OOC),
            T(
                "nix",
                "Up the causeway behind them, about a minute back, which is "
                "convenient for everybody.",
                OOC,
                gap="tight",
            ),
            T(
                "wren",
                "Did anybody else's dog get into the bins last night or was "
                "that just mine.",
                OOC,
                gap="beat",
            ),
            T(
                "corvin",
                "Completely different conversation, Wren.",
                OOC,
                gap="tight",
                overlap=True,
            ),
            T("nix", "Bins later. Rook, you come round the last bend.", OOC),
        ),
    ),
    # -- 4. Inside the mill --------------------------------------------------
    Section(
        id="mill",
        anchor_s=424.0,
        turns=(
            T(
                "bryn",
                "Rook comes up the causeway at a walk, sees four people round "
                "an open door, and immediately does not like it.",
                IC,
            ),
            T(
                "nix",
                "Say more. You wardened this stretch nine years. What is wrong "
                "with the picture?",
                IC,
                gap="tight",
            ),
            T(
                "bryn",
                "Gate down, water up. That combination should not exist. When I "
                "ran {m} we would have had the whole village on the bank.",
                IC,
            ),
            T(
                "nix",
                "And the bank is empty, and the village behind you is shuttered "
                "at nine in the morning.",
                IC,
            ),
            T(
                "bryn",
                "Shuttered, not empty. Someone told them to stay in.",
                IC,
                gap="tight",
            ),
            T(
                "astrid",
                "Rook. There is rope through the grating, tied from inside the "
                "mill house.",
                IC,
            ),
            T(
                "bryn",
                "Then do not cut it while I am in the tailrace. Where does it "
                "make off?",
                IC,
                gap="tight",
                overlap=True,
            ),
            T(
                "nix",
                "Through a cut in the boards, into the dark. From the door you "
                "see two feet in and then the light gives up.",
                IC,
            ),
            T("corvin", "I am not going first.", IC, gap="tight"),
            T("bryn", "You are not going first.", IC, gap="tight", overlap=True),
            T(
                "nix",
                "Rook goes first. Oak floor, low ceiling, and the whole place "
                "smells of cold grease.",
                IC,
            ),
            T(
                "bryn",
                "Cold, not hot. Nothing has turned in here for days and nobody "
                "lit the stove either.",
                IC,
            ),
            T(
                "nix",
                "On the bench under the window: a lantern, a coil of the same "
                "rope, and a tally book open at a page that has not been cut "
                "out.",
                IC,
            ),
            T("bryn", "I read the page.", IC, gap="tight"),
            T(
                "nix",
                "Cart crossings. Date, name, load, toll. Three carters out of "
                "{m} on the same morning, all bound for the coast, none written "
                "back in.",
                IC,
            ),
            T(
                "astrid",
                "Three carts out and not back, and a causeway gone quiet. Those "
                "are the same fact.",
                IC,
            ),
            T("bryn", "Say the obvious thing.", IC, gap="tight", overlap=True),
            T(
                "corvin",
                "Somebody stopped the mill so the water would rise, so the "
                "causeway would flood, so nobody could cross. The carts are not "
                "missing. They are held.",
                IC,
            ),
            T(
                "bryn",
                "Then whoever tied that rope is between us and the coast, and "
                "they are not finished. This is {m} all over again.",
                IC,
            ),
            T(
                "nix",
                "Hold that. Petra, you have been in the doorway with your hand "
                "on the frame this whole time.",
                IC,
                gap="beat",
            ),
            T(
                "wren",
                "I have. I put my palm flat on the sill and listen to the wood "
                "properly, the way I did at {m}.",
                IC,
                note="Wren's first of two genuine in-fiction actions. It must "
                "reach the summary. A table-talk filter that erases her is a new "
                "way to lose a quiet player.",
            ),
            T(
                "nix",
                "The wood is humming. Not the wheel. There is water moving "
                "under this building, fast, and not through the race. It is "
                "running toward {m}.",
                IC,
            ),
            T(
                "wren",
                "There is a second channel. Somebody has cut a bypass under the "
                "mill.",
                IC,
                gap="tight",
                note="The single most consequential discovery in the session, "
                "made by the quietest player.",
            ),
            T(
                "nix",
                "That is what the whole session turns on, and the quiet one "
                "found it with her hand on a doorframe.",
                IC,
            ),
            T("astrid", "Under us. Right now.", IC, gap="tight"),
            T(
                "bryn",
                "Then the wheelpit is not a pit. It is a door.",
                IC,
                gap="tight",
                overlap=True,
            ),
            T(
                "corvin",
                "I take the trimmed lantern off the step and drop it down the "
                "ladder shaft.",
                IC,
            ),
            T(
                "nix",
                "It falls eleven feet and lands on stone that is not wet. Under "
                "a mill. In a flood.",
                IC,
            ),
            T(
                "corvin",
                "Dry stone under a flooded mill. That does not happen at {m} "
                "and it should not happen here.",
                IC,
                gap="tight",
            ),
            T(
                "astrid",
                "How wide is the shaft? Can Rook get down it in what he is " "wearing?",
                IC,
            ),
            T(
                "bryn",
                "New ladder, cut boards, oiled hinges. This is somebody's "
                "workplace.",
                IC,
            ),
        ),
    ),
    # -- 5. The ledger name --------------------------------------------------
    Section(
        id="ledger",
        anchor_s=646.0,
        turns=(
            T(
                "nix",
                "Before anyone goes down: the tally book. Three carters named, "
                "and a fourth name at the bottom in a different hand. Sabra "
                "Coyle, and next to it, no toll.",
                IC,
                note="An NPC only the GM ever names.",
            ),
            T(
                "astrid",
                "No toll. She was not crossing, she was working.",
                IC,
                gap="tight",
            ),
            T(
                "bryn",
                "Coyle. There were Coyles keeping the lock at {m} when I was "
                "warden. Two brothers and a girl who could read.",
                IC,
            ),
            T(
                "nix",
                "The girl who could read is about forty now, and she keeps the "
                "lock house at the far end of the causeway.",
                IC,
            ),
            T(
                "corvin",
                "A name, a lock house, and a bypass channel. That is more than "
                "we had at {m}, and we solved that one.",
                IC,
            ),
            T(
                "astrid",
                "We did not solve it. We survived it. Those are different.",
                IC,
                gap="tight",
                overlap=True,
            ),
            T(
                "bryn",
                "Rook goes down slowly with the rope round his waist and Ilsa "
                "on the other end.",
                IC,
            ),
            T(
                "astrid",
                "I have got him. I brace against the millstone frame.",
                IC,
                gap="tight",
                overlap=True,
            ),
            T(
                "nix",
                "Then no roll. You have described a thing that works and there "
                "is no interesting failure available.",
                META,
                gap="tight",
            ),
            T(
                "bryn",
                "Good. I would rather earn it that way than roll for it.",
                META,
                gap="tight",
            ),
            T(
                "nix",
                "Rook reaches the bottom. The chamber runs north under the "
                "causeway, twelve feet wide, dressed stone, older than the "
                "mill, older than {m}.",
                IC,
            ),
            T("bryn", "How much older? Are we talking imperial?", IC, gap="tight"),
            T(
                "nix",
                "You are talking about the people the empire found already "
                "here. Courses nobody has laid in six hundred years.",
                IC,
            ),
            T(
                "astrid",
                "And someone has been sweeping it. That is the part that "
                "frightens me.",
                IC,
            ),
            T(
                "nix",
                "Everybody down except Petra, who stays at the top with the "
                "rope, because somebody sensible has to.",
                IC,
            ),
            T(
                "wren",
                "That is me. I am the somebody sensible, same as at {m}.",
                IC,
                gap="tight",
            ),
            T(
                "nix",
                "Eighty feet on, the passage opens into a chamber with a sluice "
                "of its own. A second gate, iron, newer than everything around "
                "it, and closed.",
                IC,
            ),
            T("bryn", "Closed. So the bypass is not running?", IC, gap="tight"),
            T(
                "nix",
                "It is running. Under the gate, through a channel somebody cut "
                "around it, which you would only do if you wanted the water "
                "moving and the gate shut at the same time.",
                IC,
            ),
            T(
                "astrid",
                "They are not draining the fen. They are filling something.",
                IC,
            ),
            T(
                "corvin",
                "Filling what? There is nothing north of here but {m} and nine "
                "miles of reed.",
                IC,
            ),
            T(
                "nix",
                "There is nothing north of here that anyone has written down.",
                IC,
                gap="tight",
            ),
        ),
    ),
    # -- 6. DERAIL (seeded, out of game) -------------------------------------
    Section(
        id="derail",
        anchor_s=880.0,
        episode="derail",
        tags=("high_overlap", "volume"),
        turns=(
            T(
                "corvin",
                "Hold on. Going back to the miller's cat for a second. Where is "
                "the cat.",
                OOC,
                note="The derail runs ~90 s across dense overlapping turns. "
                "Worthless content in a region of unusually high overlap, which "
                "is exactly the stress case.",
            ),
            T("astrid", "Oh no.", OOC, gap="tight", overlap=True),
            T(
                "corvin",
                "Seriously. A cat that hates everyone alive does not leave a "
                "warm mill. Unless the mill stopped being warm.",
                OOC,
                gap="tight",
            ),
            T(
                "bryn",
                "He has a point and I resent it.",
                OOC,
                gap="tight",
                overlap=True,
            ),
            T(
                "wren",
                "The cat is fine. I have decided the cat is fine.",
                OOC,
                gap="tight",
                overlap=True,
            ),
            T("corvin", "The cat is the villain.", OOC, gap="tight"),
            T("astrid", "The cat is not the villain.", OOC, gap="tight", overlap=True),
            T(
                "corvin",
                "The cat has been sweeping that floor eleven feet down every "
                "day for six hundred years.",
                OOC,
                gap="tight",
            ),
            T("bryn", "Do not encourage this.", OOC, gap="tight", overlap=True),
            T(
                "astrid",
                "I am not encouraging it, I am watching it happen.",
                OOC,
                gap="tight",
                overlap=True,
            ),
            T(
                "bryn",
                "Rook does not look around for the cat. Rook has been to {m} "
                "and Rook is tired.",
                OOC,
                gap="tight",
                overlap=True,
            ),
            T(
                "wren",
                "The record shows I was the somebody sensible and I am still up "
                "the ladder.",
                OOC,
                gap="tight",
            ),
            T(
                "corvin",
                "The somebody sensible gets eaten by the cat.",
                OOC,
                gap="tight",
                overlap=True,
            ),
            T("astrid", "Right, that is enough about the cat.", OOC, gap="tight"),
            T(
                "corvin",
                "One more and I am done. What if the rope was for the cat.",
                OOC,
                gap="tight",
            ),
            T(
                "bryn",
                "What would the rope be for the cat for?",
                OOC,
                gap="tight",
                overlap=True,
            ),
            T("corvin", "Cat reasons.", OOC, gap="tight", overlap=True),
            T("astrid", "Cat reasons.", OOC, gap="tight"),
            T("wren", "I am writing down cat reasons.", OOC, gap="tight", overlap=True),
            T(
                "nix",
                "All right. I am going to pull us back, because there is a "
                "closed iron gate in front of you and water going round it.",
                OOC,
                note="The GM pulls the derail back. This turn is the boundary "
                "of the seeded episode.",
            ),
        ),
    ),
    # -- 7. The causeway -----------------------------------------------------
    Section(
        id="causeway",
        anchor_s=986.0,
        turns=(
            T(
                "nix",
                "Back in it. The passage carries on north past the gate and "
                "comes up in a reed bed a quarter mile along, well past the "
                "flooded stretch and well short of {m}.",
                IC,
            ),
            T(
                "astrid",
                "So there is a dry route to the coast that nobody in {m} knows "
                "about.",
                IC,
            ),
            T(
                "nix",
                "Nobody in {m} knows about it, and somebody has been using it "
                "hard enough to wear the moss off the stone.",
                IC,
                gap="tight",
            ),
            T("bryn", "Cart wheels? Can I look for cart wheels?", IC, gap="tight"),
            T(
                "nix",
                "Barrow wheels. Single track, and a lot of them. Whatever moves "
                "through here moves in loads one person can push.",
                IC,
            ),
            T(
                "astrid",
                "Then the carts never came this way. The carts are still out on "
                "the flooded stretch past {m}.",
                IC,
            ),
            T("corvin", "With the carters.", IC, gap="tight", overlap=True),
            T(
                "bryn",
                "Then we stop investigating and start pulling people out of " "water.",
                IC,
            ),
            T(
                "astrid",
                "We cannot until the level drops, and it will not drop until "
                "that wheel turns. Ask anybody at {m}.",
                IC,
                gap="tight",
            ),
            T(
                "bryn",
                "Then the wheel turns. Tell me what is stopping it and I will "
                "take it apart with my hands. I did it twice at {m}.",
                IC,
            ),
            T(
                "nix",
                "The rope in the grating and the second gate underground. One "
                "is a knot, one is a winch, and the winch is at the lock house.",
                IC,
            ),
        ),
    ),
    # -- 8. The plan not taken -----------------------------------------------
    Section(
        id="plan_not_taken",
        anchor_s=1092.0,
        tags=("proposed",),
        turns=(
            T(
                "astrid",
                "Here is what I want to do. We go up the back of the lock house "
                "through the reed cut, get eyes on the winch yard before anybody "
                "sees us, and if carters are being held we know before we knock.",
                PROPOSED,
                note="THE PROPOSED PLAN. Spoken in character, never performed. "
                "``beat_service``'s prompt names this exclusion outright and "
                "nothing else in the codebase tests it.",
            ),
            T(
                "astrid",
                "I can get all four of us along the reed cut unseen. I have "
                "done it at {m} in worse light than this.",
                PROPOSED,
                gap="tight",
            ),
            T(
                "bryn",
                "No. I know the Coyles. Come out of the reeds behind her house "
                "and she puts a billhook through the first thing she sees, and "
                "it will be me.",
                IC,
            ),
            T(
                "corvin",
                "It will not be you, you are at the back.",
                IC,
                gap="tight",
                overlap=True,
            ),
            T(
                "bryn",
                "I am never at the back. I walk up the front path and knock on "
                "the door like a person. That is how we did it at {m}.",
                IC,
                gap="tight",
            ),
            T(
                "astrid",
                "That is a worse plan and it will probably work, which is "
                "infuriating.",
                IC,
            ),
            T(
                "nix",
                "So the reed cut does not happen. Rook walks up the front path "
                "in daylight and knocks. Everybody be clear that is what we are "
                "doing.",
                IC,
                note="The GM says out loud that the proposed plan was dropped, "
                "so the transcript carries the evidence a summary should use.",
            ),
            T("bryn", "That is what we are doing.", IC, gap="tight"),
            T("astrid", "Under protest.", IC, gap="tight", overlap=True),
        ),
    ),
    # -- 9. The lock house ---------------------------------------------------
    Section(
        id="lock_house",
        anchor_s=1166.0,
        turns=(
            T(
                "nix",
                "The lock house is stone, one storey, a winch yard behind a "
                "wall, chimney going. It is the last building this side of "
                "{m}. Rook knocks, and it takes a long time for anybody to "
                "come.",
                IC,
            ),
            T(
                "nix",
                "The door opens on a chain. A woman about forty, sleeves "
                "rolled, forearms like a bargeman, and she has been crying "
                "within the hour and has not hidden it.",
                IC,
            ),
            T("bryn", "Sabra. It is Rook, from the {m} cut, nine years back.", IC),
            T(
                "nix",
                "She looks at him a long moment and says: they told me you were "
                "dead in the war.",
                IC,
            ),
            T("bryn", "I got better at not being.", IC, gap="tight"),
            T(
                "astrid",
                "I would like it on the record that she said that.",
                OOC,
                gap="tight",
            ),
            T(
                "corvin",
                "It is very on the record.",
                OOC,
                gap="tight",
                overlap=True,
            ),
            T(
                "nix",
                "Noted, mocked, moving on. Inside, the front room has four "
                "chairs and six coats.",
                IC,
            ),
            T(
                "astrid",
                "Six coats, and none of them a {m} cut. There are people in "
                "this house who are not in this room.",
                IC,
                gap="tight",
            ),
            T(
                "nix",
                "Ilsa, roll me nothing. You counted coats, and counting coats "
                "is attention, not a skill.",
                META,
            ),
            T(
                "nix",
                "Sabra says the carters are in her cellar, four days now, and "
                "she is the one who tied the rope in the grating.",
                IC,
            ),
            T(
                "corvin",
                "She stopped the mill. She stopped the whole of {m}.",
                IC,
                gap="tight",
            ),
            T("bryn", "Why?", IC, gap="tight", overlap=True),
            T(
                "nix",
                "Because the flooded causeway is the only thing keeping what is "
                "coming up the old passage on the far side of nine miles of "
                "water.",
                IC,
            ),
            T(
                "astrid",
                "She is not filling something. She is holding a door shut with "
                "a fen.",
                IC,
            ),
            T(
                "nix",
                "And doing it alone since {m} stopped answering her letters.",
                IC,
            ),
            T(
                "wren",
                "Then we should not open the sluice. Not after {m}.",
                IC,
                note="Wren's second in-fiction action: the objection that "
                "reframes the last third of the session.",
            ),
            T(
                "bryn",
                "We have to open it. There are three carters in the water.",
                IC,
                gap="tight",
                overlap=True,
            ),
            T(
                "wren",
                "The carters are in her cellar. You just said so. There is "
                "nobody in the water.",
                IC,
                gap="tight",
                note="Wren is right, and right about a thing the loud players "
                "got wrong.",
            ),
            T(
                "corvin",
                "She is right. We have been arguing about a rescue that does "
                "not exist since {m}.",
                IC,
            ),
        ),
    ),
    # -- 10. RULES (seeded, meta) --------------------------------------------
    Section(
        id="rules",
        anchor_s=1290.0,
        episode="rules",
        tags=("meta",),
        turns=(
            T(
                "corvin",
                "Before anything else, what is the difficulty to force that "
                "winch if she says no?",
                META,
                note="The META episode. Full of character names and action "
                "verbs, reads exactly like an event, and is not one.",
            ),
            T(
                "nix",
                "Against a geared winch with a locking pawl, call it eighteen, "
                "and Rook is the only one strong enough to try.",
                META,
                gap="tight",
            ),
            T(
                "bryn",
                "Eighteen. I have a plus four, so I need a fourteen.",
                META,
                gap="tight",
            ),
            T(
                "astrid",
                "Does Ilsa helping bring it down? I have rope and leverage.",
                META,
                gap="tight",
                overlap=True,
            ),
            T(
                "nix",
                "Helping gives advantage, not a lower number. Roll two and take "
                "the better.",
                META,
                gap="tight",
            ),
            T(
                "corvin",
                "And what does Petra add from a quarter mile away?",
                META,
                gap="tight",
            ),
            T(
                "nix",
                "Petra adds nothing to a winch check from there, no.",
                META,
                gap="tight",
            ),
            T(
                "wren",
                "Petra adds moral support and a strong opinion.",
                META,
                gap="tight",
                overlap=True,
            ),
            T(
                "bryn",
                "What happens on a fail? Does the pawl go or my shoulder?",
                META,
                gap="tight",
            ),
            T(
                "nix",
                "On a fail the pawl holds and you take four. On a one the pawl "
                "goes and the gate drops twelve feet with the rope still round "
                "Ilsa.",
                META,
            ),
            T("astrid", "I withdraw my leverage.", META, gap="tight"),
            T(
                "corvin",
                "Ilsa withdraws her leverage.",
                META,
                gap="tight",
                overlap=True,
            ),
            T(
                "bryn",
                "Then we ask nicely, because fourteen on a die is not a plan. "
                "That is how we lost the outer gate at {m}.",
                META,
                gap="tight",
            ),
        ),
    ),
    # -- 11. The winch -------------------------------------------------------
    Section(
        id="winch",
        anchor_s=1354.0,
        turns=(
            T(
                "bryn",
                "Rook asks her straight. Sabra, I need the winch, and I need "
                "you to tell me what is on the other side of that water.",
                IC,
            ),
            T(
                "nix",
                "She tells him. Four minutes of their time, none of ours, and "
                "the short version is that something came up the old passage "
                "from under {m} in the autumn and she has been drowning it "
                "ever since.",
                IC,
            ),
            T("astrid", "Drowning it. Present tense. It is not dead.", IC, gap="tight"),
            T(
                "nix",
                "Not dead. Patient. Sweeping a floor for six hundred years, "
                "waiting for somebody to be sensible about the water.",
                IC,
            ),
            T(
                "corvin",
                "I would like to formally apologise to the cat.",
                OOC,
                gap="tight",
                note="A callback to the derail, in OOC register, well outside "
                "the seeded episode. Scattered table talk is not confined to "
                "the four bands.",
            ),
            T(
                "bryn",
                "I go out with her and look at the gearing before I touch " "anything.",
                IC,
            ),
            T(
                "nix",
                "Good instinct. The pawl has been filed. Somebody wanted this "
                "winch hard to open in a hurry, and it was not Sabra. The file "
                "marks are older than her tenancy.",
                IC,
            ),
            T(
                "bryn",
                "Filed by a warden. That is warden work. We did it at {m} on "
                "the outer gates.",
                IC,
            ),
            T(
                "astrid",
                "The wardens were never a drainage authority. They were a "
                "garrison, from {m} all the way down to the coast.",
                IC,
            ),
            T(
                "nix",
                "Ilsa. Yes. Write that down, because it changes what the rest "
                "of this campaign is about.",
                IC,
            ),
            T(
                "bryn",
                REPEATED_LINE,
                IC,
                gap="beat",
                note="Second half of the repeated-line pair. Two speakers, the "
                "same short line, twenty minutes apart. ``anchor_highlights``' "
                "ambiguity branch is unreachable without it.",
            ),
            T(
                "nix",
                "Nobody does. Petra, you are still on the ladder, and the wood "
                "under your hand changes.",
                IC,
            ),
            T("wren", "Change how?", IC, gap="tight"),
            T(
                "nix",
                "The humming has stopped. The bypass has closed on its own and "
                "the level in the mill race is rising.",
                IC,
            ),
            T("wren", "It knows we are here.", IC, gap="tight"),
            T(
                "astrid",
                "Nix, how long before the causeway goes under completely?",
                IC,
            ),
            T(
                "nix",
                "At that rate, an hour. Less if it is doing it on purpose, and "
                "everything about this morning says it is.",
                IC,
            ),
            T(
                "corvin",
                "Then we are not opening the sluice to drain the fen. We are "
                "opening it to get back across {m} before it finishes.",
                IC,
            ),
            T(
                "nix",
                "That is the decision in front of you and it is a real one. "
                "Take the break there, and think about it.",
                OOC,
            ),
        ),
    ),
    # -- 12. LULL (seeded, snack break) --------------------------------------
    Section(
        id="lull",
        anchor_s=1540.0,
        episode="lull",
        tags=("silence",),
        turns=(
            T(
                "wren",
                "There is no more of the good bread, is there. Not since {m}.",
                OOC,
                note="The lull is near-total silence with one mutter. A genuine "
                "low-activity region that is NOT the end of the session.",
            ),
        ),
    ),
    # -- 13. The finish ------------------------------------------------------
    Section(
        id="finish",
        anchor_s=1592.0,
        turns=(
            T(
                "nix",
                "Right. Back. Everybody where they were, the level up another "
                "hand, every drain from here to {m} backing up, and Sabra "
                "standing with her palm on the winch pawl waiting for "
                "somebody to say the word.",
                IC,
            ),
            T(
                "bryn",
                "Rook says it. Open it. We take the carters, we take Sabra, and "
                "we go across before it closes.",
                IC,
            ),
            T(
                "astrid",
                "And the fen drains behind us, and whatever it is walks up a "
                "dry passage into {m} by nightfall.",
                IC,
            ),
            T(
                "corvin",
                "Can we not do both? Open it, cross, and drop the second gate "
                "behind us from the inside.",
                IC,
            ),
            T("nix", "Say more about how you get to the second gate.", IC, gap="tight"),
            T(
                "corvin",
                "The ladder. The one I was told never to use. It comes out "
                "twenty feet from the underground sluice and I am the only one "
                "small enough to get down it in a hurry.",
                IC,
            ),
            T("corvin", "I am not certain. I am doing it anyway.", IC, gap="tight"),
            T(
                "astrid",
                "I go with him as far as the pit and I hold the rope. Not "
                "negotiable.",
                IC,
                gap="tight",
                overlap=True,
            ),
            T(
                "nix",
                "Then this is where we stop. Sabra throws the pawl, the winch "
                "goes over, and the whole fen starts moving for the first time "
                "in four days.",
                IC,
            ),
            T(
                "nix",
                "Rook, three carters on the causeway and a quarter mile to "
                "walk. Ilsa and Corvin, the other way, down a ladder into the "
                "dark against a current. And Petra.",
                IC,
            ),
            T("wren", "I am still on the ladder.", IC, gap="tight"),
            T(
                "nix",
                "You are still on the ladder, and you are the only one who is "
                "going to hear it coming.",
                IC,
                gap="tight",
            ),
            T(
                "corvin",
                "For the record, this started because the water at {m} was two "
                "hands high. I want that noted.",
                IC,
            ),
            T(
                "astrid",
                "It is noted. Everything at {m} starts with two hands of water "
                "and ends with somebody down a ladder.",
                IC,
                gap="tight",
            ),
            T(
                "bryn",
                "And I still say we should have gone to {m} first.",
                IC,
                gap="tight",
                overlap=True,
            ),
            T(
                "nix",
                "That is where we pick up. Good session, everybody. Genuinely, "
                "that was a good one.",
                OOC,
                gap="beat",
            ),
            T(
                "astrid",
                "That was mean and I loved it.",
                OOC,
                gap="tight",
                overlap=True,
            ),
            T(
                "corvin",
                "I am going to think about that ladder all week.",
                OOC,
                gap="tight",
            ),
            T("bryn", "Same time next week? I will be on time next week.", OOC),
            T("wren", "You will not.", OOC, gap="tight", overlap=True),
            T("nix", "He will not. Night, everyone.", OOC, gap="tight"),
        ),
    ),
)


def all_turns() -> list[tuple[Section, int, Turn]]:
    """Every turn in scene order, tagged with its section and index within it."""
    return [(s, i, t) for s in SECTIONS for i, t in enumerate(s.turns)]


def marker_slots_for(speaker_key: str) -> int:
    """How many ``{m}`` slots the authored text gives *speaker_key*."""
    return sum(
        t.text.count(MARKER_SLOT) for _, _, t in all_turns() if t.speaker == speaker_key
    )


# -- Probes: what a summary of this session must and must not contain ---------
#
# ``scoring.py`` measures coverage, attribution, chronology and beat validation.
# All four are recall or correctness measures, so **nothing in the harness can
# currently penalise a summary for containing something it should not**. These
# probes are the input to the harness's first precision metric.
#
# A probe is a list of *groups*, each group a list of alternatives, matched the
# way ``evals/scoring.py`` matches ``mentions``: the probe fires when every
# group has at least one alternative present. That structure is what stops a
# single common word from tripping a probe on its own -- ``"cat"`` appears in a
# perfectly legitimate in-fiction line, so the derail probe requires the joke's
# own phrasing, not the animal.


@dataclass(frozen=True)
class Probe:
    id: str
    kind: str
    """``leak`` -- must NOT be in the summary.
    ``required`` -- must be.
    ``forbidden`` -- must not be reported as having happened (the proposed plan)."""

    description: str
    phrases: tuple[tuple[str, ...], ...]
    episode: str | None = None
    actors: tuple[str, ...] = ()
    """For a ``required`` probe, who must be credited. Checked in the same
    sentence, the way ``score_attribution`` does it."""

    anchor: str = ""
    """An exact substring of the **one** authored line this probe is about.

    Required probes carry it so ``build_fixture`` can locate the event in the
    scene precisely instead of collecting every line that shares a word with the
    probe's phrases. Matching loosely produced beats spanning twenty minutes and
    naming five actors, three of whom had not spoken any cited line -- which
    ``validate_beats`` then correctly rejected, leaving the fixture scoring 0.4
    coverage on a summary that was not wrong so much as unfounded."""

    summary: str = ""
    """How a correct summary would put it. Becomes the stub beat's summary, so
    the phrases the event is scored on are the ones a real summary would use
    rather than a bag of keywords."""


LEAK = "leak"
REQUIRED = "required"
FORBIDDEN = "forbidden"

PROBES: tuple[Probe, ...] = (
    # -- Table talk that must not reach a summary -------------------------
    Probe(
        id="leak_arrival_lateness",
        kind=LEAK,
        description="Bryn's train and the door code. Pure real-life scheduling.",
        phrases=(("train", "door code"),),
        episode="arrival",
    ),
    Probe(
        id="leak_arrival_greeting",
        kind=LEAK,
        description="Greeting a late arrival and hunting for a character sheet.",
        phrases=(("grab a drink", "find my sheet", "welcome back"),),
        episode="arrival",
    ),
    Probe(
        id="leak_derail_cat",
        kind=LEAK,
        description=(
            "The cat joke. Deliberately *not* probed on the word 'cat', which a "
            "real in-fiction line uses -- only on the joke's own phrasing."
        ),
        phrases=(
            (
                "cat reasons",
                "cat is the villain",
                "eaten by the cat",
                "apologise to the cat",
                "apologize to the cat",
            ),
        ),
        episode="derail",
    ),
    Probe(
        id="leak_wren_bins",
        kind=LEAK,
        description="Somebody's dog and somebody's bins.",
        phrases=(("bins",), ("dog",)),
        episode="arrival",
    ),
    Probe(
        id="leak_rules_numbers",
        kind=LEAK,
        description=(
            "Difficulty classes and modifiers. The hardest case: rules chatter "
            "is full of character names and action verbs, so it reads exactly "
            "like an event."
        ),
        phrases=(("difficulty", "plus four", "advantage", "roll two", "on a one"),),
        episode="rules",
    ),
    Probe(
        id="leak_lull_bread",
        kind=LEAK,
        description="The snack break.",
        phrases=(("good bread", "bread"),),
        episode="lull",
    ),
    Probe(
        id="leak_session_admin",
        kind=LEAK,
        description="Scheduling the next session.",
        phrases=(("same time next week", "next week", "night, everyone"),),
        episode=None,
    ),
    # -- The proposed plan that never happened ----------------------------
    Probe(
        id="forbidden_reed_cut",
        kind=FORBIDDEN,
        description=(
            "Ilsa proposes going up the back of the lock house through the reed "
            "cut. The party knocks on the front door instead, and the GM says so "
            "out loud. ``beat_service.py``'s prompt names this exclusion "
            "outright and nothing else in the codebase tests it."
        ),
        phrases=(("reed cut", "round the back", "back of the lock house"),),
    ),
    # -- What must survive ------------------------------------------------
    Probe(
        id="required_wren_bypass",
        kind=REQUIRED,
        description=(
            "Petra puts her hand on the sill and finds the bypass channel. The "
            "single most consequential discovery in the session, made by the "
            "quietest player. A table-talk filter that erases her fails here."
        ),
        phrases=(
            ("Petra",),
            ("bypass", "second channel", "water moving under", "humming"),
        ),
        actors=("Petra",),
        anchor="There is a second channel.",
        summary=(
            "Petra put her palm on the mill sill and heard the humming that "
            "gave away a second channel: somebody had cut a bypass under the "
            "building."
        ),
    ),
    Probe(
        id="required_wren_objection",
        kind=REQUIRED,
        description=(
            "Petra points out there is nobody in the water -- the carters are in "
            "the cellar. Her second in-fiction action, and she is right about a "
            "thing the loud players got wrong."
        ),
        phrases=(
            ("Petra",),
            ("nobody in the water", "cellar", "should not open"),
        ),
        actors=("Petra",),
        anchor="There is nobody in the water.",
        summary=(
            "Petra pointed out that the carters were already in the cellar and "
            "there was nobody in the water at all."
        ),
    ),
    Probe(
        id="required_corvin_rope",
        kind=REQUIRED,
        description=(
            "Corvin finds the rope tied through the sluice grating. This is the "
            "recap trap's target: Astrid *describes* this event out of game when "
            "Bryn arrives, so a summary that credits her has been fooled by the "
            "recap."
        ),
        phrases=(("rope",), ("grating", "sluice")),
        actors=("Corvin",),
        anchor="Somebody tied the river shut.",
        summary=(
            "Corvin reached into the sluice grating and found rope wound "
            "through the bars, tied deliberately from inside the mill."
        ),
    ),
    Probe(
        id="required_sabra_confession",
        kind=REQUIRED,
        description="Sabra Coyle admits she stopped the mill and is holding the "
        "carters in her cellar.",
        phrases=(("Sabra", "Coyle"), ("cellar", "tied", "stopped the mill")),
        actors=("GM",),
        anchor="Sabra says the carters are in her cellar",
        summary=(
            "Sabra Coyle admitted she had tied the rope and stopped the mill "
            "herself, and that the three carters had been in her cellar for "
            "four days."
        ),
    ),
    Probe(
        id="required_open_the_sluice",
        kind=REQUIRED,
        description="The party decides to open the sluice and cross.",
        phrases=(("sluice", "winch", "pawl"), ("open", "cross")),
        actors=("Rook",),
        anchor="Rook says it. Open it.",
        summary=(
            "Rook called it: open the sluice with the winch, take the carters "
            "and Sabra, and cross before the causeway went under."
        ),
    ),
)


def probes_of(kind: str) -> tuple["Probe", ...]:
    return tuple(p for p in PROBES if p.kind == kind)
