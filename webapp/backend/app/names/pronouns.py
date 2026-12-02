"""Rolled pronouns for generated people (#1376, D377, D378).

Names and pronouns are separate. A generated person's pronouns are rolled from
the campaign's mix first, and then their name is drawn, usually following the
pronouns but not always (:func:`reading_for`). The generator never labels anyone
cis or trans: being trans is not a rolled trait and does not show in a name. A
GM writes it on a page as an ordinary fact if they want it there.

**Sets.** Every set is held in five forms (subject, object, possessive
determiner, possessive pronoun, reflexive) so nothing has to guess a form:
``xe, xem, xyr, xyrs, xemself``. The common sets are written on a page as their
usual short label (``she/her``, ``they/them``, ``she/they``); a neopronoun set
or one a GM typed is written in all five forms (``xe/xem/xyr/xyrs/xemself``),
since the short form of an unfamiliar set does not tell a reader the rest.

**The mix** (Q284 (b), owner 2026-12-02): she/her 40, he/him 40, and they/them
plus the mixed sets she/they and he/they 20. Neopronouns (xe/xem, ze/hir,
fae/faer) and sets a GM types are opt-in: a GM switches them on in campaign
settings and gives them a weight. The campaign stores only what differs from
the default (``campaigns.pronoun_mix``, NULL for the default).

**Family words follow pronouns, never names.** she/her gives daughter, sister,
wife; he/him gives son, brother, husband; every other set gives child, sibling,
spouse (:func:`family_of`). A mixed set (she/they) is "every other set": the
person has said they is theirs too, and child is never wrong.
"""

from __future__ import annotations

import random
from collections.abc import Mapping
from dataclasses import dataclass

from app.names.readings import ANY, EITHER, FEMININE, MASCULINE


@dataclass(frozen=True)
class PronounSet:
    """One set in its five forms, and how it is written on a page."""

    subject: str
    object: str
    determiner: str
    possessive: str
    reflexive: str
    #: The short label for a common set; ``None`` writes all five forms.
    short: str | None = None

    @property
    def forms(self) -> tuple[str, str, str, str, str]:
        return (
            self.subject,
            self.object,
            self.determiner,
            self.possessive,
            self.reflexive,
        )

    @property
    def label(self) -> str:
        """How the set is written in a page's Pronouns field."""
        return self.short or "/".join(self.forms)


SHE = PronounSet("she", "her", "her", "hers", "herself", "she/her")
HE = PronounSet("he", "him", "his", "his", "himself", "he/him")
THEY = PronounSet("they", "them", "their", "theirs", "themselves", "they/them")
#: Mixed sets: either set is right, so a template that ever needs one form
#: uses the first.
SHE_THEY = PronounSet("she", "her", "her", "hers", "herself", "she/they")
HE_THEY = PronounSet("he", "him", "his", "his", "himself", "he/they")

XE = PronounSet("xe", "xem", "xyr", "xyrs", "xemself")
ZE = PronounSet("ze", "hir", "hir", "hirs", "hirself")
FAE = PronounSet("fae", "faer", "faer", "faers", "faerself")

#: The opt-in neopronoun sets, by the key the campaign setting stores.
NEOPRONOUNS: dict[str, PronounSet] = {"xe": XE, "ze": ZE, "fae": FAE}

#: The default weights (Q284 (b)): the 20 for "they" is shared by they/them
#: (half) and the two mixed sets (a quarter each).
DEFAULT_WEIGHTS: dict[str, int] = {"she": 40, "he": 40, "they": 20, "more": 0}
WEIGHT_KEYS = tuple(DEFAULT_WEIGHTS)
_THEY_SPLIT = ((THEY, 2), (SHE_THEY, 1), (HE_THEY, 1))

#: Limits on the setting, checked where it is saved.
MAX_CUSTOM_SETS = 8
MAX_FORM_CHARS = 20
MAX_WEIGHT = 100


@dataclass(frozen=True)
class PronounMix:
    """A campaign's mix: the weights, the neopronoun sets switched on, and any
    sets the GM typed (each in five forms)."""

    weights: Mapping[str, int]
    neopronouns: tuple[str, ...] = ()
    custom: tuple[PronounSet, ...] = ()

    @property
    def more(self) -> tuple[PronounSet, ...]:
        """The opt-in sets the "more" weight draws from."""
        return tuple(NEOPRONOUNS[k] for k in self.neopronouns) + self.custom

    def to_json(self) -> dict:
        return {
            "weights": {k: int(self.weights.get(k, 0)) for k in WEIGHT_KEYS},
            "neopronouns": list(self.neopronouns),
            "custom": [list(s.forms) for s in self.custom],
        }


DEFAULT_MIX = PronounMix(weights=dict(DEFAULT_WEIGHTS))


class MixError(ValueError):
    """A mix the setting can't hold (a 422 at the route)."""


def _form(value: object) -> str:
    text = " ".join(str(value or "").split()).strip().lower()
    if not text or len(text) > MAX_FORM_CHARS or "/" in text:
        raise MixError(
            "Each form of a pronoun set is one short word, with no slash."
        )
    return text


def custom_set(forms: object) -> PronounSet:
    """A set a GM typed, from its five forms."""
    if not isinstance(forms, (list, tuple)) or len(forms) != 5:
        raise MixError(
            "A pronoun set needs all five forms: they, them, their, theirs, "
            "themselves."
        )
    return PronounSet(*(_form(f) for f in forms))


def parse_mix(raw: object, *, strict: bool = False) -> PronounMix:
    """The mix a stored or sent value describes.

    Stored values are read leniently (anything unreadable is the default, so a
    bad row never stops a roll); a sent value is read with *strict* and refused
    with :class:`MixError`."""
    if raw is None:
        return DEFAULT_MIX
    try:
        if not isinstance(raw, Mapping):
            raise MixError("The pronoun mix isn't valid.")
        weights_in = raw.get("weights") or {}
        if not isinstance(weights_in, Mapping):
            raise MixError("The pronoun mix isn't valid.")
        weights: dict[str, int] = {}
        for k in WEIGHT_KEYS:
            v = weights_in.get(k, DEFAULT_WEIGHTS[k])
            if isinstance(v, bool) or not isinstance(v, int):
                raise MixError("Each weight is a whole number.")
            if v < 0 or v > MAX_WEIGHT:
                raise MixError(f"Each weight is between 0 and {MAX_WEIGHT}.")
            weights[k] = v
        unknown = set(weights_in) - set(WEIGHT_KEYS)
        if unknown:
            raise MixError("The pronoun mix isn't valid.")
        neo_in = raw.get("neopronouns") or []
        if not isinstance(neo_in, list) or any(k not in NEOPRONOUNS for k in neo_in):
            raise MixError("Unknown neopronoun set.")
        neo = tuple(k for k in NEOPRONOUNS if k in neo_in)
        custom_in = raw.get("custom") or []
        if not isinstance(custom_in, list) or len(custom_in) > MAX_CUSTOM_SETS:
            raise MixError(f"At most {MAX_CUSTOM_SETS} sets of your own.")
        custom = tuple(custom_set(f) for f in custom_in)
        if sum(weights.values()) <= 0:
            raise MixError("At least one weight must be more than 0.")
        return PronounMix(weights=weights, neopronouns=neo, custom=custom)
    except MixError:
        if strict:
            raise
        return DEFAULT_MIX


def stored_mix(mix: PronounMix) -> dict | None:
    """What the campaign column holds: ``None`` for the default."""
    data = mix.to_json()
    return None if data == DEFAULT_MIX.to_json() else data


def roll(mix: PronounMix, rng: random.Random) -> PronounSet:
    """One set, from *mix*. The "more" weight counts only when the GM has
    switched on at least one set for it."""
    more = mix.more
    buckets = [
        (k, mix.weights.get(k, 0))
        for k in WEIGHT_KEYS
        if mix.weights.get(k, 0) > 0 and (k != "more" or more)
    ]
    if not buckets:
        buckets = [(k, v) for k, v in DEFAULT_WEIGHTS.items() if v > 0]
    total = sum(w for _k, w in buckets)
    x = rng.random() * total
    chosen = buckets[-1][0]
    for k, w in buckets:
        if x < w:
            chosen = k
            break
        x -= w
    if chosen == "she":
        return SHE
    if chosen == "he":
        return HE
    if chosen == "they":
        sets, weights = zip(*_THEY_SPLIT)
        return rng.choices(sets, weights=weights)[0]
    return rng.choice(more)


def family_of(pronouns: PronounSet | str | None) -> str:
    """The family word a person takes: ``she`` (daughter, sister, wife), ``he``
    (son, brother, husband) or ``neutral`` (child, sibling, spouse).

    Only she/her and he/him are binary here; a mixed set, they/them, a
    neopronoun or a typed set is neutral, and so is someone with none set."""
    label = pronouns.label if isinstance(pronouns, PronounSet) else pronouns
    text = " ".join(str(label or "").lower().split())
    if text in ("she/her", "she/her/hers", "she/her/her/hers/herself"):
        return "she"
    if text in ("he/him", "he/him/his", "he/him/his/his/himself"):
        return "he"
    return "neutral"


def reading_for(pronouns: PronounSet, rng: random.Random) -> str:
    """The reading a person's name is drawn with (D377): usually following
    their pronouns, not always. she/her draws a feminine-reading name four
    times in five and an "either" one otherwise; he/him the same with
    masculine; a mixed set leans the same way half the time; they/them and
    every other set draw an "either" name or any name, evenly."""
    x = rng.random()
    if pronouns == SHE:
        return FEMININE if x < 0.8 else EITHER
    if pronouns == HE:
        return MASCULINE if x < 0.8 else EITHER
    if pronouns == SHE_THEY:
        return FEMININE if x < 0.5 else EITHER
    if pronouns == HE_THEY:
        return MASCULINE if x < 0.5 else EITHER
    return EITHER if x < 0.5 else ANY


#: Family words by family kind: (feminine word, masculine word, neutral word).
def word_for(family: str, she: str, he: str, neutral: str) -> str:
    return {"she": she, "he": he}.get(family, neutral)
