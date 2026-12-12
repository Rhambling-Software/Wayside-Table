"""How a generated given name conventionally reads (#1376, D377).

A name's sound is not a person's gender. This module never says who anyone is:
it says only whether a given name, by the ending its pieces leave, reads
**feminine**, **masculine** or **either** by convention (Hearthland's Wil +
fled reads feminine, Ald + ric masculine, Elvish's Ael + ith either). Pronouns
are rolled separately (:mod:`app.names.pronouns`), and a person's name usually
follows them, but not always.

The tags are endings, per person style (all 17), matched on the given name, the
first word of the name. The longest ending that matches wins, so Sunreach's
``-lia`` beats nothing and Dragonborn's ``-thar`` beats ``-ar``. A name whose
ending is in neither list reads "either", unless it starts with one of its
style's strongly masculine pieces (:data:`MASCULINE_HEADS`), which the owner's
names review asked for. Invented-syllable styles (Elvish,
Kitsune, Leshy) are mostly "either", with a few marked endings; Leshy has none,
being plant spirits, so asking it for a feminine or masculine name gives an
"either" one.

The tags are applied after a name is drawn (:func:`app.names.generate`), so a
draw with no reading asked is exactly what it was before this module.
"""

from __future__ import annotations

FEMININE = "feminine"
MASCULINE = "masculine"
EITHER = "either"
#: A given name whose pieces pull both ways (Hearthland's Rod + run): it is
#: never drawn for a reading, only when none is asked (owner's review, #1376).
MIXED = "mixed"
#: A reading a caller may ask for. ``any`` (or ``None``) is no filter at all.
ANY = "any"
READINGS = (FEMININE, MASCULINE, EITHER, ANY)


def _e(s: str) -> tuple[str, ...]:
    return tuple(s.split())


#: style → (feminine endings, masculine endings). Everything else is "either".
ENDINGS: dict[str, tuple[tuple[str, ...], tuple[str, ...]]] = {
    # Ald+ric, Os+wald, Ed+mund; Wil+fled, Eld+hild, Os+burga, Bryn+wen.
    "hearth": (
        _e("fled hild run burga wen wyn"),
        _e("ric wald mund stan helm ward gar bert red wulf ulf hard noth ston"),
    ),
    # Ari+wen, Cel+essa, Lia+anne; Ael+orn, Ili+ivar. Most Elvish is either.
    "elf": (
        _e("wen wyn anne essa ise ara ree rae une"),
        _e("orn ivar oth ian nor mir"),
    ),
    # Hel+dis, Gud+hild, Bel+na; Bor+grim, Thar+dun, Kar+mund.
    "dwarf": (
        _e("dis hild na ra ga"),
        _e("grim dun rak mek dum gar mund thur drun uk ur ik ain rin mir"),
    ),
    # Sunreach: -a reads feminine, -o masculine (Marina, Alessandro).
    "sun": (_e("a"), _e("o")),
    # As+dis, Ing+gerd, Sig+run; Bjor+olf, Kol+bjorn, Rag+vald.
    "north": (
        _e("a dis gerd hild run unn ra"),
        _e("mund olf rik stein ulf vald bjorn brand dan fast leif nar mar"),
    ),
    # Ros+ie, Lil+la; Pip+pin, Bil+bo.
    "halfling": (_e("nie rie la ta"), _e("bo mo to wick kin pin")),
    "gnome": (_e("sy ri net"), _e("bik nock go mo kin")),
    # Orcish is mostly hard and masculine-reading; -za and -a are the marked
    # feminine endings.
    "orc": (_e("za a"), _e("ak ug ok rug gash gor dush rim")),
    "goblin": (_e("ka le kle ny"), _e("nik ter bit sik")),
    "kobold": (_e("a i ra zi"), _e("o ko ak")),
    "leshy": ((), ()),
    "catfolk": (_e("ssa sha ya la ne wen mi sa ra"), _e("ru ren lo")),
    "ratfolk": (_e("ie ly a le"), _e("o ik et")),
    # -ko, -mi, -e read feminine (Hanako, Yumi); -ru, -to, -ta masculine.
    "kitsune": (_e("ko mi ka e na ne sa"), _e("ru to shi")),
    "tengu": (_e("a ra"), _e("o ro ek ok")),
    "dragonborn": (_e("ra ys inn"), _e("ar ak dar thar zar ok ul")),
    # Tiefling virtue names (Hope, Mercy) are either.
    "tiefling": (_e("ia ara ira ena ith ys"), _e("ion ius os on ax osh")),
}

#: style → first pieces that read masculine whatever follows (owner's names
#: review, 2026-12-11: Hearthland's "either" names Brandlac, Grimlac, Rodmer
#: and Stanmer read plainly masculine, and Garrun and Rodrun did not read as
#: feminine). A name starting with one reads masculine when its ending says
#: "either", and "mixed" (never drawn for a reading) when its ending says
#: feminine. Matched case-insensitively against the given name's start.
MASCULINE_HEADS: dict[str, tuple[str, ...]] = {
    "hearth": _e("brand grim rod stan gar wulf ulf cuth theod god"),
    "dwarf": _e("grim thrag"),
    "north": _e("sven bjor grim rag ulf"),
}

#: style → first pieces that read feminine whatever follows (Northmarch's
#: Hild-, Sif-, Ylv-: "Hildulf" did not read as masculine). A name starting
#: with one reads feminine when its ending says "either", and "mixed" when
#: its ending says masculine.
FEMININE_HEADS: dict[str, tuple[str, ...]] = {
    "north": _e("hild sif ylv"),
}

PERSON_STYLES: tuple[str, ...] = tuple(ENDINGS)


def given_name(name: str) -> str:
    """The given name: the first word."""
    return name.strip().split(" ", 1)[0]


def reading_of(style: str, name: str) -> str:
    """How *name*'s given name reads in *style*: feminine, masculine or either.

    A style with no tags (a place, a ship) reads everything "either"."""
    fem, masc = ENDINGS.get(style, ((), ()))
    given = given_name(name).lower()
    best, best_len = EITHER, 0
    for reading, endings in ((FEMININE, fem), (MASCULINE, masc)):
        for end in endings:
            if len(end) > best_len and given.endswith(end) and len(given) > len(end):
                best, best_len = reading, len(end)

    def led_by(heads: tuple[str, ...]) -> bool:
        return any(given.startswith(h) and len(given) > len(h) for h in heads)

    if led_by(MASCULINE_HEADS.get(style, ())):
        if best == EITHER:
            return MASCULINE
        if best == FEMININE:
            return MIXED
    if led_by(FEMININE_HEADS.get(style, ())):
        if best == EITHER:
            return FEMININE
        if best == MASCULINE:
            return MIXED
    return best


def has_reading(style: str, reading: str) -> bool:
    """Whether *style* has any ending tagged *reading* (Leshy has none)."""
    fem, masc = ENDINGS.get(style, ((), ()))
    if reading == FEMININE:
        return bool(fem)
    if reading == MASCULINE:
        return bool(masc)
    return True


def wanted(style: str, reading: str | None) -> str | None:
    """The reading a draw is held to: *reading*, or "either" where the style
    has none of the asked one, or ``None`` for no filter."""
    if reading in (None, ANY):
        return None
    if reading not in READINGS:
        raise ValueError(f"Unknown reading: {reading}")
    if style not in ENDINGS:
        return None
    return reading if has_reading(style, reading) else EITHER
