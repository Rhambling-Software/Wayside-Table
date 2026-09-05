"""Tokenisation, numeral normalisation, and word error rate.

Three small things that every scorer in this harness needs and that are all easy
to get subtly, quietly wrong.

## Word boundaries, not substrings

The spike scored marker survival with ``marker.lower() in transcript.lower()``
and it overstated survival by two of eight: ``Varnholt`` "survived" inside
*varnholtz*, ``Ashgrove`` inside *ashgrover*. That is not a rounding error, it
is a metric that points the wrong way -- a mangled word usually keeps the
intended word as a **prefix**, so a substring-matched detection floor drifts
*upward* as the ASR gets *worse*. Everything here matches whole tokens.

## Numerals

Whisper normalises numbers inconsistently *within one session*: the spike had
"fifteen" come back as ``15`` and "twenty" come back as ``twenty``, same voice,
seconds apart. Scoring WER against the authored text without folding those
together reports errors that are not errors. The table below is deliberately
small, static, and reviewed -- it covers the numbers this scene actually says.
Growing it automatically from observed mismatches is how a real error rate
becomes zero by construction.

## Accepted mishearings

``ACCEPTED_VARIANTS`` is the same idea and carries the same warning in stronger
terms. It exists so an assertion can distinguish "attribution is wrong" from
"this assertion has lost its teeth". Every entry is a specific, observed,
reviewed mishearing of a specific word. It must never be generated from a run.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Sequence

_TOKEN_RE = re.compile(r"[a-z0-9']+")

# -- Numerals -----------------------------------------------------------------
#
# Every number word the scene speaks, mapped to the digit form Whisper sometimes
# returns instead. Both directions fold to the *word*, so "15" and "fifteen"
# compare equal without either being privileged.
NUMERAL_WORDS: dict[str, str] = {
    "0": "zero",
    "1": "one",
    "2": "two",
    "3": "three",
    "4": "four",
    "5": "five",
    "6": "six",
    "7": "seven",
    "8": "eight",
    "9": "nine",
    "10": "ten",
    "11": "eleven",
    "12": "twelve",
    "13": "thirteen",
    "14": "fourteen",
    "15": "fifteen",
    "16": "sixteen",
    "17": "seventeen",
    "18": "eighteen",
    "19": "nineteen",
    "20": "twenty",
    "21": "twentyone",
    "22": "twentytwo",
    "23": "twentythree",
    "24": "twentyfour",
    "25": "twentyfive",
    "30": "thirty",
    "40": "forty",
    "50": "fifty",
    "60": "sixty",
    "70": "seventy",
    "80": "eighty",
    "90": "ninety",
    "100": "hundred",
    "1st": "first",
    "2nd": "second",
    "3rd": "third",
    "4th": "fourth",
    "5th": "fifth",
}

# Contractions and spellings the ASR and the author disagree about harmlessly.
# Same rule as the numerals: small, static, reviewed.
ORTHOGRAPHY: dict[str, str] = {
    "okay": "ok",
    "alright": "allright",
    "all": "all",
    "gonna": "goingto",
    "wanna": "wantto",
    "gotta": "gotto",
    "kinda": "kindof",
    "'cause": "because",
    "cause": "because",
    "cos": "because",
    "yeah": "yeah",
    "yep": "yeah",
    "yup": "yeah",
    "mm": "hm",
    "hmm": "hm",
    "mhm": "hm",
    "uh": "uh",
    "um": "uh",
    "erm": "uh",
    "er": "uh",
}

# -- Accepted mishearings -------------------------------------------------------
#
# READ THIS BEFORE ADDING AN ENTRY.
#
# Each key is a word the scene says; each value is the set of things ASR has been
# observed to return for it that the harness will accept as that word. This is a
# reviewed constant, not a cache. Auto-populating it from a failing run turns
# every exact assertion in this harness into "anything matches", which is the
# precise failure mode the assertion exists to prevent -- and it would do so
# silently, because the tests would go green.
#
# Empty on purpose at time of writing: marker screening (``screen_markers.py``)
# selects markers that survive intact, so no marker *needs* a variant. If one
# ever does, the right first response is to drop the marker, not to widen the
# match.
ACCEPTED_VARIANTS: dict[str, frozenset[str]] = {}


def fold_token(token: str) -> str:
    """One token, lowercased and folded through the reviewed tables."""
    token = token.lower().strip("'")
    token = NUMERAL_WORDS.get(token, token)
    return ORTHOGRAPHY.get(token, token)


def tokenise(text: str) -> list[str]:
    """Whole words, lowercased, punctuation dropped, numerals and spellings folded."""
    return [fold_token(t) for t in _TOKEN_RE.findall(text.lower()) if t.strip("'")]


def contains_word(text: str, word: str) -> bool:
    """Is *word* present in *text* **as a whole token**?

    Multi-word markers are matched as a contiguous token run, so ``Halloway
    Reach`` requires both words adjacent and in order rather than anywhere in
    the transcript.
    """
    needle = tokenise(word)
    if not needle:
        return False
    hay = tokenise(text)
    accepted = [ACCEPTED_VARIANTS.get(w, frozenset()) | {w} for w in needle]
    span = len(needle)
    for i in range(len(hay) - span + 1):
        if all(hay[i + j] in accepted[j] for j in range(span)):
            return True
    return False


def count_word(text: str, word: str) -> int:
    """How many times *word* occurs in *text* as a whole token run."""
    needle = tokenise(word)
    if not needle:
        return 0
    hay = tokenise(text)
    accepted = [ACCEPTED_VARIANTS.get(w, frozenset()) | {w} for w in needle]
    span = len(needle)
    hits = 0
    i = 0
    while i <= len(hay) - span:
        if all(hay[i + j] in accepted[j] for j in range(span)):
            hits += 1
            i += span
        else:
            i += 1
    return hits


# -- Word error rate ------------------------------------------------------------


def _levenshtein(reference: Sequence[str], hypothesis: Sequence[str]) -> int:
    """Edit distance over token sequences. Two rows, so a 30-minute session fits."""
    if not reference:
        return len(hypothesis)
    previous = list(range(len(reference) + 1))
    for j, hyp in enumerate(hypothesis, start=1):
        current = [j]
        for i, ref in enumerate(reference, start=1):
            current.append(
                min(
                    previous[i] + 1,  # deletion from hypothesis' view
                    current[i - 1] + 1,  # insertion
                    previous[i - 1] + (ref != hyp),  # substitution
                )
            )
        previous = current
    return previous[-1]


def word_error_rate(reference: str, hypothesis: str) -> float:
    """Standard WER over folded tokens.

    ``0.0`` for two empty strings; ``1.0`` when the reference is empty and the
    hypothesis is not (every hypothesis word is an insertion, and dividing by
    zero reference words is not a rate). Whisper re-segments freely -- ten
    authored utterances became eighteen segments in the spike -- so this is
    computed over a whole track's concatenated text, never per segment.
    """
    ref = tokenise(reference)
    hyp = tokenise(hypothesis)
    if not ref:
        return 0.0 if not hyp else 1.0
    return _levenshtein(ref, hyp) / len(ref)


def joined(texts: Iterable[str]) -> str:
    return " ".join(t.strip() for t in texts if t and t.strip())
