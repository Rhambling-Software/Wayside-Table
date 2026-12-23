"""The merge's properties, and a fuzzer over random ``:::`` placements
(lane 8 PR 1, #734, the survey's §3.1).

``merge_edit`` is the riskiest code in the wiki: a player's save, an LLM
draft and "Make it canon" all go through it, and it must never lose a block
the writer couldn't see, never move one where someone new can read it, and
never let the writer's markers open, close or re-scope one.

There is no property-testing library in the dependencies, so this is a seeded
generator: every run is the same run, and a failure prints the seed and the
case. Every content line carries a unique token (``T17``), so "who can read
this line" is asked of each line by name, before and after.

Properties, for every generated text, every reader and every edit:

1. **GM view = stored text**, exactly.
2. **Identity:** merging a reader's own view back, unchanged, is the stored
   text (for any text a writer could have saved).
3. **Round trip:** after a merge, the writer reads exactly what they saved.
4. **Nothing hidden is lost:** every line the writer couldn't read is still
   in the text.
5. **Nothing hidden is widened:** a line the writer couldn't read is read,
   afterwards, only by people who could read it before.
6. **Writes are checked:** an edit is refused (422) exactly when
   :func:`check_writable` refuses it, and the "couldn't keep them" guard
   (409) never fires.
"""

from __future__ import annotations

import random
import re

import pytest

from app.services import wiki_text as wt
from tests.wiki.text_world import ROSTER, viewer

READERS = ("dana", "priya", "marcus", "tomas", "ines", "ade")
VIEWERS = {name: viewer(name) for name in READERS}
VIEWERS["table"] = wt.TABLE_VIEWER

HEADERS = [
    ":::gm",
    ":::party",
    ":::for Ossian Vale",
    ":::for Wren Halloway, Nix Tallow",
    ":::for @Tomás",
    ":::for @Priya, Bastian Crowe",
    ":::for Old Bastian",
    ":::for Sister Quill",  # nobody
]
TOKEN = re.compile(r"\bT\d+\b")


class _Gen:
    def __init__(self, seed: int):
        self.rng = random.Random(seed)
        self.n = 0

    def token(self) -> str:
        self.n += 1
        return f"T{self.n}"

    def line(self) -> str:
        return f"{self.token()} {self.rng.choice(['words', 'more words', '- a list', '# Heading'])}"

    def block(self, header: str | None = None) -> list[str]:
        header = header or self.rng.choice(HEADERS)
        body = [self.line() for _ in range(self.rng.randint(0, 3))]
        if self.rng.random() < 0.2:
            body.insert(self.rng.randint(0, len(body)), "")
        block = [header, *body, ":::"]
        if self.rng.random() < 0.2:
            # Inside a quotation: the same block, every line with its ``>``.
            return [f"> {line}".rstrip() for line in block]
        return block

    def valid_text(self) -> str:
        """Paragraphs and blocks, as a writer could have saved them."""
        lines: list[str] = []
        for _ in range(self.rng.randint(0, 8)):
            r = self.rng.random()
            if r < 0.45:
                lines.extend(self.line() for _ in range(self.rng.randint(1, 3)))
            elif r < 0.85:
                lines.extend(self.block())
            else:
                lines.append("")
            if self.rng.random() < 0.6:
                lines.append("")
        if self.rng.random() < 0.3:
            lines.append("")  # a trailing newline
        return "\n".join(lines)

    def raw_text(self) -> str:
        """Anything at all: nesting, unclosed blocks, stray closers, unknown
        kinds, escapes, fences — what an old body or a raw write might hold."""
        lines = self.valid_text().split("\n")
        for _ in range(self.rng.randint(1, 4)):
            at = self.rng.randint(0, len(lines))
            lines.insert(
                at,
                self.rng.choice(
                    [
                        ":::",
                        ":::gm",
                        ":::party",
                        ":::weird",
                        "  :::for Ossian Vale",
                        "\\:::gm",
                        "```",
                        "> :::gm",
                        "> :::",
                        "> > :::",
                        self.line(),
                    ]
                ),
            )
        return "\n".join(lines)

    def edit(self, view: str, writer: str) -> str:
        """A random edit of a reader's view."""
        lines = view.split("\n")
        own = {
            "dana": ":::gm",
            "priya": ":::for @Priya",
            "marcus": ":::for Wren Halloway",
            "tomas": ":::for Bastian Crowe",
            "ines": ":::for @Ines",
            "ade": ":::for @Ade",
            "table": ":::gm",  # a draft's GM writer
        }[writer]
        for _ in range(self.rng.randint(1, 5)):
            op = self.rng.random()
            if op < 0.25 and lines:
                lines.pop(self.rng.randrange(len(lines)))
            elif op < 0.5:
                lines.insert(self.rng.randint(0, len(lines)), self.line())
            elif op < 0.65 and lines:
                i = self.rng.randrange(len(lines))
                if not wt.MARKER.match(lines[i]):
                    lines[i] = self.line()
            elif op < 0.75:
                lines.insert(self.rng.randint(0, len(lines)), "")
            elif op < 0.9:
                at = self.rng.randint(0, len(lines))
                lines[at:at] = self.block(own)
            elif lines:
                # Move a stretch of lines somewhere else.
                i = self.rng.randrange(len(lines))
                j = min(len(lines), i + self.rng.randint(1, 3))
                chunk = lines[i:j]
                del lines[i:j]
                at = self.rng.randint(0, len(lines))
                lines[at:at] = chunk
        return "\n".join(lines)


def _readers_of_each_token(text: str) -> dict[str, frozenset[str]]:
    """Token → who reads the line it is on."""
    out: dict[str, set[str]] = {}
    for name, v in VIEWERS.items():
        for token in TOKEN.findall(wt.render_for(text, v, ROSTER)):
            out.setdefault(token, set()).add(name)
    for token in TOKEN.findall(text):
        out.setdefault(token, set())
    return {k: frozenset(v) for k, v in out.items()}


def _valid(text: str) -> bool:
    """Well formed. A name nobody has is allowed: it is what a block for a
    character renamed since looks like."""
    known = frozenset(
        line.strip() for line in text.split("\n") if wt.MARKER.match(line)
    )
    try:
        wt.check_writable(text, ROSTER, VIEWERS["dana"], known_headers=known)
    except wt.WikiTextError:
        return False
    return True


@pytest.mark.parametrize("seed", range(40))
def test_a_gms_view_is_the_stored_text(seed):
    gen = _Gen(seed)
    for _ in range(25):
        text = gen.raw_text()
        assert wt.render_for(text, VIEWERS["dana"], ROSTER) == text


@pytest.mark.parametrize("seed", range(40))
def test_saving_your_own_view_unchanged_is_the_identity(seed):
    gen = _Gen(1000 + seed)
    for _ in range(25):
        text = gen.valid_text()
        assert _valid(text), text
        for name, v in VIEWERS.items():
            view = wt.render_for(text, v, ROSTER)
            writer = VIEWERS["dana"] if name == "table" else v
            merged = wt.merge_edit(text, view, v, ROSTER, writer=writer)
            assert merged == text, (seed, name, text, view, merged)


def _check_merge(seed: int, text: str, name: str, edited: str) -> None:
    v = VIEWERS[name]
    writer = VIEWERS["dana"] if name == "table" else v
    before = _readers_of_each_token(text)
    view = wt.render_for(text, v, ROSTER)
    hidden = [t for t in TOKEN.findall(text) if t not in TOKEN.findall(view)]
    stored_headers = frozenset(
        line.strip() for line in text.split("\n") if wt.MARKER.match(line)
    )
    try:
        wt.check_writable(edited, ROSTER, writer, known_headers=stored_headers)
        writable = True
    except wt.WikiTextError:
        writable = False

    try:
        merged = wt.merge_edit(text, edited, v, ROSTER, writer=writer)
    except wt.WikiTextError as exc:
        if exc.reason == "nested":
            # A hidden block inside one the writer sees: refused, whatever
            # the edit. Only a raw text can hold one.
            assert exc.status == 409 and not _valid(text), (seed, name, text)
            return
        assert exc.status == 422, (seed, name, text, edited, exc.detail)
        assert not writable, (seed, name, text, edited, exc.detail)
        return
    assert writable, (seed, name, text, edited)

    case = (seed, name, text, edited, merged)
    # 3. The reader reads back what was saved: exactly, when they are the
    # writer; up to blank lines when a GM added, to the table's view, a
    # block the table can't read (two hidden runs side by side share one).
    back = wt.render_for(merged, v, ROSTER)
    if writer is v:
        assert back == wt.render_for(edited, v, ROSTER), case
    else:
        assert wt._prose(back) == wt._prose(wt.render_for(edited, v, ROSTER)), case
    after = _readers_of_each_token(merged)
    for token in hidden:
        # 4. Nothing hidden is lost…
        assert token in after, (token, *case)
        # 5. …and nobody new can read it.
        assert after[token] <= before[token], (
            token,
            before[token],
            after[token],
            *case,
        )
    # The writer's hidden blocks never nest inside anything of the writer's.
    if _valid(text):
        assert _valid(merged), case


@pytest.mark.parametrize("seed", range(60))
def test_the_fuzzer_over_saved_texts(seed):
    gen = _Gen(5000 + seed)
    for _ in range(20):
        text = gen.valid_text()
        name = gen.rng.choice(list(VIEWERS))
        view = wt.render_for(text, VIEWERS[name], ROSTER)
        _check_merge(seed, text, name, gen.edit(view, name))


@pytest.mark.parametrize("seed", range(60))
def test_the_fuzzer_over_raw_texts(seed):
    """Old bodies and raw writes: malformed stored text still never loses or
    widens a line the writer couldn't read."""
    gen = _Gen(9000 + seed)
    for _ in range(20):
        text = gen.raw_text()
        name = gen.rng.choice([n for n in VIEWERS if n != "dana"])
        view = wt.render_for(text, VIEWERS[name], ROSTER)
        _check_merge(seed, text, name, gen.edit(view, name))


@pytest.mark.parametrize("seed", range(20))
def test_hostile_edits_never_reach_a_hidden_block(seed):
    """A writer typing markers of every kind, anywhere: refused, or harmless."""
    gen = _Gen(20000 + seed)
    for _ in range(25):
        text = gen.valid_text()
        name = gen.rng.choice(["priya", "marcus", "tomas", "ines", "ade"])
        view = wt.render_for(text, VIEWERS[name], ROSTER).split("\n")
        for _ in range(gen.rng.randint(1, 4)):
            view.insert(
                gen.rng.randint(0, len(view)),
                gen.rng.choice(
                    [
                        ":::",
                        ":::gm",
                        ":::party",
                        ":::for Ossian Vale",
                        "```",
                        "> :::",
                        "> :::gm",
                    ]
                ),
            )
        _check_merge(seed, text, name, "\n".join(view))


@pytest.mark.parametrize("seed", range(20))
def test_the_old_pages_boxes_round_trip_whatever_they_hold(seed):
    rng = random.Random(30000 + seed)
    pieces = ["", "x", ":::", ":::gm", "> :::", "a\n\nb", "  \n", "\\:::", "T1 words"]
    for _ in range(50):
        gm = "\n".join(rng.choice(pieces) for _ in range(rng.randint(0, 3)))
        private = "\n".join(rng.choice(pieces) for _ in range(rng.randint(0, 3)))
        body = _Gen(rng.randint(0, 10**6)).valid_text().strip("\n")
        text = wt.compose_legacy(gm, body, private, ":::for Ossian Vale")
        assert _valid(text), text
        split = wt.split_legacy(text)
        if gm.strip():
            assert split.gm_notes == gm.strip("\n"), (gm, text)
        if private.strip():
            assert split.private_notes == private.strip("\n"), (private, text)
        again = wt.compose_legacy(
            split.gm_notes, split.body, split.private_notes, split.private_header
        )
        assert again == text
