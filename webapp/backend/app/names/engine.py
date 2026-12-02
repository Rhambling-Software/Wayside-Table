"""The name generators (#1257), ported from the feedback site's names page.

Every style is a function ``make(g)`` that returns one name or ``None`` (a join
that did not flow; the caller simply draws again). ``g`` is a :class:`Gen`: the
one ``random.Random`` all randomness goes through, the join helpers, and the
place slot (D330).
"""

import random
import re

from app.names.filters import flows
from app.names.lists import (
    ANIMAL,
    BATTLE,
    BOAT,
    BOOK,
    CAT,
    CAVE,
    CITY,
    COAST,
    COMPANY,
    DEITY,
    DRAGON,
    DWARF,
    ELF,
    FEST,
    FOREST,
    GNOME,
    GOB,
    GUILD,
    HALF,
    HEARTH,
    HOUSE,
    INN,
    ITEM,
    KITSUNE,
    KOBOLD,
    LESHY,
    LODGE,
    MERCHANT,
    MOUNTAIN,
    NORTH,
    ORC,
    RAT,
    REALM,
    SOCIETY,
    STREET,
    SUN,
    TAVERN,
    TEMPLE,
    TENGU,
    TIEF,
    TOWN,
    TOWNS,
    VILLAGE,
    WARSHIP,
    WATER,
    WILD,
)

_IRREGULAR = {
    "Hops": "Hops",
    "Ox": "Oxen",
    "Calf": "Calves",
    "Wolf": "Wolves",
    "Goose": "Geese",
    "Mouse": "Mice",
}
_PLAIN_RIVER = re.compile(r"^(otter|fallow|dove|quill|rill|wend|pell)$", re.I)
_SOUNDS_LIKE_A_WORD = re.compile(
    r"^(melon|moron|zeros|demon|venom|lemon|salon|baron|nylon|kalon|ration"
    r"|lesion|morass|malice|delia|damon)$",
    re.I,
)
_REALM_WORDS = re.compile(r"^(maria|marion|loren|selen|noria|marian|gavrland)$", re.I)


def plural(n: str) -> str:
    if n in _IRREGULAR:
        return _IRREGULAR[n]
    if re.search(r"(s|sh|ch|x)$", n):
        return n + "es"
    if re.search(r"[^aeiou]y$", n):
        return n[:-1] + "ies"
    return n + "s"


def tidy(s: str) -> str:
    s = re.sub(r"([aeiou])\1\1+", r"\1\1", s, flags=re.I)
    s = re.sub(r"([^aeiou])\1\1", r"\1\1", s, flags=re.I)
    return re.sub(r"rr(?=[^aeiou])", "r", s)


def possessive(t: str) -> str:
    if t.endswith("men"):
        return t + "'s"
    return t + "'" if t.endswith("s") else t + "'s"


def elf_says(w: str, max_len: int) -> bool:
    """Elvish has to be soft and sayable: no three vowels running, no doubled
    vowel, at most one vowel pair (qu is a consonant here), no awkward pair, and
    three syllables at most."""
    x = w.lower().replace("qu", "q")
    if (
        len(w) > max_len
        or re.search(r"[aeiouy]{3}", x)
        or re.search(r"([aeiouy])\1", x)
    ):
        return False
    if len(re.findall(r"[aeiouy]{2}", x)) > 1 or re.search(r"(ao|oa|eo|oe|uo)", x):
        return False
    return len(re.findall(r"[aeiouy]+", x)) <= 3


class Gen:
    """One draw's helpers: the random source and the place slot."""

    def __init__(
        self,
        rng: random.Random,
        place: str | None = None,
        *,
        family: str | None = None,
    ):
        self.rng = rng
        self._place = (place or "").strip() or None
        #: The person's family word from their pronouns (#1376): ``she``,
        #: ``he``, ``neutral``, or ``None`` for a name drawn without any.
        self.family = family

    @property
    def supplied_place(self) -> str | None:
        return self._place

    def pick(self, a):
        return self.rng.choice(a)

    def r(self) -> float:
        return self.rng.random()

    def word(self, a: str, b: str | None = None) -> str | None:
        """Two pieces joined into a word that flows, or ``None``."""
        w = a if b is None else a + b
        if b is not None:
            x = a.lower()
            # No doubled letter at the join (Barrowwell) and no echo across it.
            if x[-1:] == b[:1] or (len(b) > 2 and b[:2] in x):
                return None
        w = re.sub(r"([aeiou])\1\1+", r"\1\1", w, flags=re.I)
        w = re.sub(r"([^aeiou])\1\1", r"\1\1", w, flags=re.I)
        return w if flows(w) else None

    def surname(self) -> str | None:
        if self.r() < 0.25:
            return self.pick(HEARTH.trade)
        return self.word(self.pick(HEARTH.place), self.pick(HEARTH.psuf))

    def deity_name(self) -> str | None:
        return self.word(self.pick(DEITY.a), self.pick(DEITY.b))

    def river(self) -> str:
        for _ in range(8):
            rv = self.pick(WATER.river)
            if not _PLAIN_RIVER.match(rv):
                return rv
        return "Arle"

    def place_word(self, test=None) -> str | None:
        for _ in range(8):
            p = self.word(self.pick(TOWN.pre), self.pick(TOWN.suf))
            if p and (test is None or test(p)):
                return p
        return None

    def place(self, kind: str = "town") -> str | None:
        """The place a name is for (D330): the caller's, else one made here.

        *kind* is ``"town"`` (a town or village's name) or ``"region"`` (a
        trading region).
        """
        if self._place:
            return self._place
        if kind == "region":
            return self.pick(COMPANY.region)
        return self.word(self.pick(TOWN.pre), self.pick(TOWN.suf))


# ── The styles, in the page's own order ─────────────────────────────────────


def make_hearth(g):
    a, b = g.pick(HEARTH.first), g.pick(HEARTH.second)
    if a.lower()[-3:] == b[:3]:
        return None
    given = tidy(a + b)
    if g.r() < 0.22:
        family = g.pick(HEARTH.trade)
    else:
        family = g.word(g.pick(HEARTH.place), g.pick(HEARTH.psuf))
    return f"{given} {family}" if family else None


def make_elf(g):
    given = tidy(g.pick(ELF.a) + g.pick(ELF.b) + g.pick(ELF.c))
    family = tidy(g.pick(ELF.fa) + g.pick(ELF.fb))
    return f"{given} {family}" if elf_says(given, 11) and elf_says(family, 11) else None


def make_dwarf(g):
    given = tidy(g.pick(DWARF.a) + g.pick(DWARF.b) + g.pick(DWARF.c))
    x, y = g.pick(DWARF.ka), g.pick(DWARF.kb)
    if x.lower() == y:
        return None
    return f"{given} {x}{y}"


def make_sun(g):
    given = tidy(g.pick(SUN.a) + g.pick(SUN.b))
    if len(given) > 9:
        return None
    if g.r() < 0.3:
        family = tidy(g.pick(SUN.fa) + g.pick(SUN.house))
    else:
        family = "da " + tidy(g.pick(SUN.fa) + g.pick(SUN.fb))
    return f"{given} {family}"


def make_north(g):
    given = tidy(g.pick(NORTH.a) + g.pick(NORTH.b))
    if len(given) > 9 or re.search(r"[aeiou]{2}", given, re.I):
        return None
    if g.r() < 0.3:
        return f"{given} {g.pick(NORTH.ea)}-{g.pick(NORTH.eb)}"
    parent = tidy(g.pick(NORTH.a) + g.pick(NORTH.b))
    if parent == given or len(parent) > 8 or re.search(r"[aeiou]{2}", parent, re.I):
        return None
    # The patronymic follows the person's pronouns (#1376): -sson, -sdottir,
    # or -sbur ("child of") for anyone else. With none given, a coin.
    if g.family == "he":
        tail = "sson"
    elif g.family == "she":
        tail = "sdottir"
    elif g.family == "neutral":
        tail = "sbur"
    else:
        tail = "sson" if g.r() < 0.5 else "sdottir"
    return given + " " + parent + tail


def make_halfling(g):
    given = tidy(g.pick(HALF.a) + g.pick(HALF.b))
    return f"{given} {g.pick(HALF.fa)}{g.pick(HALF.fb)}"


def make_gnome(g):
    given = tidy(g.pick(GNOME.a) + g.pick(GNOME.b) + g.pick(GNOME.c))
    if len(given) > 8:
        return None
    x, y = g.pick(GNOME.fa), g.pick(GNOME.fb)
    return f"{given} {x}{y}"


def make_orc(g):
    given = tidy(g.pick(ORC.a) + g.pick(ORC.b) + g.pick(ORC.c))
    # Hard names: no two vowels together (Makaok, Voruug).
    if len(given) > 8 or re.search(r"[aeiou]{2}", given, re.I):
        return None
    return f"{given} {g.pick(ORC.fa)}{g.pick(ORC.fb)}"


def make_goblin(g):
    given = tidy(g.pick(GOB.a) + g.pick(GOB.b))
    return f"{given} {g.pick(GOB.fa)}{g.pick(GOB.fb)}"


def make_realm(g):
    name = tidy(g.pick(REALM.root) + g.pick(REALM.suf))
    if (
        re.search(r"[aeiouy]{3}", name, re.I)
        or not flows(name)
        or _REALM_WORDS.match(name)
    ):
        return None
    r = g.r()
    if r < 0.72:
        return name
    if r < 0.96:
        return g.pick(REALM.form).replace("%", name)
    return "New " + name if g.r() < 0.5 else "The New Kingdom of " + name


def make_village(g):
    base = g.word(g.pick(TOWN.pre), g.pick(VILLAGE.suf))
    if not base:
        return None
    r = g.r()
    if r < 0.16:
        return g.pick(VILLAGE.lead) + " " + base
    if r < 0.32:
        return base + " " + g.pick(VILLAGE.tail)
    return base


def make_towns(g):
    base = g.word(g.pick(TOWN.pre), g.pick(TOWNS.suf if g.r() < 0.6 else TOWN.suf))
    if not base:
        return None
    r = g.r()
    if r < 0.22:
        return g.pick(TOWNS.lead) + " " + base
    # A town already at a river's mouth or bridge isn't also "on" it.
    if r < 0.36:
        if re.search(r"(mouth|bridge|ford)$", base):
            return None
        return base + "-on-" + g.pick(TOWN.river)
    if r < 0.46:
        return base + " " + g.pick(TOWNS.tail)
    return base


def make_city(g):
    r = g.r()
    if r < 0.6:
        return g.word(g.pick(CITY.old), g.pick(CITY.end))
    if r < 0.75:
        return "Port " + g.pick(TOWN.river)
    if r < 0.92:
        return g.word(g.pick(CITY.crown), g.pick(CITY.seat))
    w = g.word(g.pick(CITY.old), g.pick(CITY.end))
    return w and g.pick(CITY.old2) + " " + w


def make_tavern(g):
    r = g.r()
    if r < 0.45:
        return f"The {g.pick(INN.adj)} {g.pick(INN.noun)}"
    if r < 0.72:
        a, b = g.pick(INN.noun), g.pick(INN.noun)
        return None if a == b else f"The {a} and {b}"
    if r < 0.87:
        return f"The {g.pick(INN.num)} {plural(g.pick(INN.noun))}"
    return f"{g.pick(INN.owner)}'s {g.pick(TAVERN.house)}"


def make_lodging(g):
    r = g.r()
    if r < 0.22:
        return f"The {g.pick(LODGE.who)}'s {g.pick(LODGE.rest)}"
    if r < 0.38:
        if g.r() < 0.75:
            return (
                "The Old " + g.pick(LODGE.house) + (" House" if g.r() < 0.6 else " Inn")
            )
        return f"The Old {g.pick(LODGE.seat)} Inn"
    if r < 0.54:
        p = g.place("town")
        return p and f"{p} {g.pick(LODGE.place)}"
    if r < 0.7:
        return f"{g.pick(INN.owner)}'s {g.pick(LODGE.keep)}"
    if r < 0.88:
        return f"The {g.pick(LODGE.road)} {g.pick(LODGE.stop)}"
    return f"The {g.pick(INN.adj)} {g.pick(INN.noun)} Inn"


def make_forest(g):
    r = g.r()
    if r < 0.11:
        return f"The {g.pick(FOREST.adj)} {g.pick(FOREST.feat)}"
    if r < 0.18:
        return ("The Wood of " if g.r() < 0.6 else "The Forest of ") + g.river()
    # Not "Ashwood Wood", and not a modern-sounding "Eastside Forest".
    p = g.place_word(lambda w: not re.search(r"(wood|holt|hurst|shaw|side)$", w))
    return p and f"{p} {g.pick(FOREST.named)}"


def make_mountain(g):
    r = g.r()
    if r < 0.2:
        return f"The {g.pick(MOUNTAIN.adj)} {g.pick(MOUNTAIN.feat)}"
    if r < 0.62:
        p = g.place_word(lambda w: not w.endswith("side"))
        return p and f"{p} {g.pick(MOUNTAIN.named)}"
    if r < 0.88:
        return "Mount " + g.pick(MOUNTAIN.mount)
    return f"The {g.pick(MOUNTAIN.who)} {g.pick(MOUNTAIN.part)}"


def make_cave(g):
    r = g.r()
    if r < 0.2:
        return f"The {g.pick(CAVE.adj)} {g.pick(CAVE.feat)}"
    if r < 0.7:
        p = g.place_word()
        return p and f"{p} {g.pick(CAVE.named)}"
    who = g.pick(CAVE.who)
    return ("The " if who.endswith("'s") else "") + f"{who} {g.pick(CAVE.part)}"


def make_water(g):
    r = g.r()
    if r < 0.1:
        return "The River " + g.pick(WATER.river)
    if r < 0.24:
        return "River " + g.pick(WATER.river)
    if r < 0.37:
        return "Lake " + g.river()
    if r < 0.43:
        return "Loch " + g.river()
    if r < 0.63:
        p = g.place_word(
            lambda w: not re.search(r"(mere|well|brook|mouth|pool|side)$", w)
        )
        return p and f"{p} {g.pick(WATER.lake)}"
    if r < 0.76:
        return f"{g.pick(WATER.bare)} " + ("Lake" if g.r() < 0.75 else "Tarn")
    if r < 0.9:
        return g.river() + " Falls"
    return f"The {g.pick(WATER.adj)} {g.pick(WATER.fall)}"


def make_coast(g):
    r = g.r()
    if r < 0.11:
        return f"The {g.pick(COAST.adj)} {g.pick(COAST.feat)}"
    if r < 0.27:
        return f"{g.pick(COAST.who)} {g.pick(COAST.feat)}"
    if r < 0.52:
        p = g.place_word()
        return p and f"{p} {g.pick(COAST.named)}"
    if r < 0.77:
        return f"{g.pick(COAST.bare)} {g.pick(COAST.bare_feat)}"
    if r < 0.9:
        return "Cape " + g.river()
    return f"The {g.pick(COAST.sea_adj)} {g.pick(COAST.sea)}"


def make_wild(g):
    if g.r() < 0.24:
        return f"The {g.pick(WILD.adj)} {g.pick(WILD.feat)}"
    n = g.pick(WILD.named)
    ending = re.compile(re.escape(n.lower().rstrip("s")) + "s?$")
    p = g.place_word(lambda w: not ending.search(w))
    return p and f"{p} {n}"


def make_guild(g):
    t, r = g.pick(GUILD.trade), g.r()
    if r < 0.24:
        return "The Guild of " + t
    if r < 0.48:
        return f"The {possessive(t)} Guild"
    if r < 0.62:
        return "The Worshipful Company of " + t
    if r < 0.72:
        return f"The {g.pick(GUILD.honour)} of {t}"
    if r < 0.82:
        return f"The {possessive(t)} {g.pick(GUILD.hall)}"
    p = g.place("town")
    return p and f"The {p} {possessive(t)} Guild"


def make_company(g):
    r = g.r()
    # Small: a shop with its keeper's or its sign's name.
    if r < 0.14:
        return f"{g.pick(COMPANY.given)}'s {g.pick(COMPANY.shop)}"
    if r < 0.24:
        return (
            f"The {g.pick(COMPANY.tag)} {g.pick(COMPANY.thing)} {g.pick(COMPANY.shop)}"
        )
    # Family firms.
    if r < 0.38:
        f = g.surname()
        if not f:
            return None
        k = g.pick(COMPANY.kin)
        extra = ""
        if g.r() < 0.35 and re.search(r"Brothers|Sisters", k):
            extra = " " + g.pick(COMPANY.works)
        return f"{f} {k}{extra}"
    # Medium: partners, works, a town's own.
    if r < 0.52:
        a, b = g.surname(), g.surname()
        if not a or not b or a == b:
            return None
        return f"{a} & {b}" + (", " + g.pick(COMPANY.calling) if g.r() < 0.5 else "")
    if r < 0.64:
        s = g.surname()
        return s and f"{s} {g.pick(COMPANY.works)}"
    if r < 0.72:
        p = g.place("town")
        kinds = [
            "Brewing Company",
            "Carting Company",
            "Milling Company",
            "Building Company",
            "Ropewalk",
            "Bank",
            "Carriers",
        ]
        return p and f"The {p} {g.pick(kinds)}"
    # Large: trading houses and chartered companies.
    if r < 0.84:
        return f"The {g.place('region')} {g.pick(COMPANY.big)}"
    if r < 0.9:
        h = g.surname()
        return h and f"House {h} {g.pick(COMPANY.house)}"
    if r < 0.95:
        return f"The {g.pick(COMPANY.royal)} {g.place('region')} Company"
    if r < 0.975:
        x, y = g.surname(), g.surname()
        return f"{x}, {y} & Co." if x and y and x != y else None
    # A few sellswords.
    if g.r() < 0.5:
        return f"The Free Company of the {g.pick(COMPANY.merc)} {g.pick(SOCIETY.noun)}"
    return f"The {g.pick(COMPANY.merc)} {g.pick(SOCIETY.noun)} Company"


def make_order(g):
    r = g.r()
    if r < 0.24:
        return f"The Order of the {g.pick(SOCIETY.adj)} {g.pick(SOCIETY.noun)}"
    if r < 0.46:
        return f"The {g.pick(SOCIETY.adj)} {g.pick(SOCIETY.group)}"
    if r < 0.62:
        adj = g.pick(SOCIETY.adj) + " " if g.r() < 0.5 else ""
        return f"The {g.pick(SOCIETY.who)} of the {adj}{g.pick(SOCIETY.noun)}"
    if r < 0.76:
        body = g.pick(
            ["Brotherhood", "Sisterhood", "Society", "Fellowship", "Covenant"]
        )
        return f"The {body} of the {g.pick(SOCIETY.adj)} {g.pick(SOCIETY.noun)}"
    return f"The {g.pick(SOCIETY.adj)} {g.pick(SOCIETY.noun)}"


def make_boat(g):
    r = g.r()
    if r < 0.25:
        return f"{g.pick(BOAT.owner)} {g.pick(BOAT.craft)}"
    if r < 0.52:
        return f"{g.pick(BOAT.given)} {g.pick(BOAT.second)}"
    if r < 0.7:
        return "Little " + g.pick(BOAT.small)
    if r < 0.82:
        return g.pick(BOAT.small)
    return g.pick(BOAT.homely)


def make_merchant(g):
    r = g.r()
    if r < 0.24:
        p = g.word(g.pick(MERCHANT.port), g.pick(TOWN.suf))
        return p and f"The {p} {g.pick(MERCHANT.kind)}"
    if r < 0.36:
        q = g.place("town")
        return q and f"Pride of {q}"
    if r < 0.6:
        return f"The {g.pick(MERCHANT.adj)} {g.pick(MERCHANT.goods)}"
    if r < 0.8:
        return f"The {g.pick(MERCHANT.cargo)} {g.pick(MERCHANT.hold)}"
    return f"{g.pick(MERCHANT.owner)} {g.pick(MERCHANT.owned)}"


def make_warship(g):
    r = g.r()
    if r < 0.32:
        return g.pick(WARSHIP.virtue)
    if r < 0.52:
        return f"The {g.pick(WARSHIP.fierce)} {g.pick(WARSHIP.beast)}"
    if r < 0.62:
        return g.pick(WARSHIP.lone)
    if r < 0.78:
        return f"The {g.pick(WARSHIP.fleet)} {g.pick(WARSHIP.virtue)}"
    if r < 0.92:
        n = g.word(g.pick(REALM.root), g.pick(REALM.suf))
        if not n or re.search(r"[aeiouy]{3}", n, re.I):
            return None
        return f"{n}'s {g.pick(WARSHIP.wrath)}"
    return "Sovereign of the " + g.pick(WARSHIP.waters)


def make_kobold(g):
    g1 = g.word(g.pick(KOBOLD.a), g.pick(KOBOLD.b) or None)
    if not g1:
        return None
    if g.r() < 0.2:
        return f"{g1} of the {g.pick(KOBOLD.warren)} {g.pick(KOBOLD.den)}"
    return f"{g1} {g.pick(KOBOLD.fa)}{g.pick(KOBOLD.fb)}"


def make_leshy(g):
    g1 = g.word(g.pick(LESHY.a), g.pick(LESHY.b))
    if not g1:
        return None
    if g.r() < 0.3:
        return f"{g1} of the {g.pick(LESHY.grove)} {g.pick(LESHY.place)}"
    return g1


def make_catfolk(g):
    g1 = g.word(g.pick(CAT.a), g.pick(CAT.b))
    if not g1:
        return None
    return f"{g1} {g.pick(CAT.fa)}-{g.pick(CAT.fb)}"


def make_ratfolk(g):
    b = g.pick(RAT.b)
    g1 = g.word(g.pick(RAT.a), b) if b else g.pick(RAT.a)
    return g1 and f"{g1} {g.pick(RAT.fa)}{g.pick(RAT.fb)}"


def make_kitsune(g):
    g1 = g.pick(KITSUNE.a) + g.pick(KITSUNE.b) + g.pick(KITSUNE.c)
    low = g1.lower()
    # No doubled letter and no syllable said twice (Ririru).
    if len(g1) > 8 or re.search(r"(.)\1", low) or re.search(r"(..).?\1", low):
        return None
    return f"{g1} {g.pick(KITSUNE.fa)}{g.pick(KITSUNE.fb)}"


def make_tengu(g):
    g1 = g.word(g.pick(TENGU.a), g.pick(TENGU.b))
    return g1 and f"{g1} {g.pick(TENGU.fa)}{g.pick(TENGU.fb)}"


def make_dragonborn(g):
    g1 = g.word(g.pick(DRAGON.a), g.pick(DRAGON.b))
    c1 = g.word(g.pick(DRAGON.ca), g.pick(DRAGON.cb))
    c = c1 and g.word(c1, g.pick(DRAGON.cc))
    # The clan must not echo the given name (Qorak Qorarul).
    if not g1 or not c or len(c) > 11 or g1[:3] == c[:3]:
        return None
    return f"{g1} {c}"


def make_tiefling(g):
    if g.r() < 0.35:
        g1 = g.pick(TIEF.virtue)
    else:
        g1 = g.word(g.pick(TIEF.a), g.pick(TIEF.b))
    # Joins that land on a plain word (Mel+on, Zer+os, Mor+on).
    if g1 and _SOUNDS_LIKE_A_WORD.match(g1):
        return None
    f = g.surname()
    return f"{g1} {f}" if g1 and f else None


def make_street(g):
    r = g.r()
    if r < 0.26:
        return f"{g.pick(STREET.trade)}'s {g.pick(STREET.way)}"
    if r < 0.4:
        w = g.word(g.pick(STREET.gatew).replace("'s", "s"), g.pick(STREET.gatek))
        return w and "The " + w
    if r < 0.52:
        return f"{possessive(g.pick(GUILD.trade))} {g.pick(STREET.hall)}"
    if r < 0.66:
        return f"The {g.pick(STREET.old)} {g.pick(STREET.building)}"
    if r < 0.8:
        return f"The {g.pick(STREET.quarter)} {g.pick(STREET.ward)}"
    s = g.surname()
    return s and f"{s} {g.pick(['Street', 'Lane', 'Row', 'Square', 'Walk'])}"


def make_temple(g):
    r = g.r()
    if r < 0.22:
        return f"The Shrine of the {g.pick(TEMPLE.adj)} {g.pick(TEMPLE.place)}"
    if r < 0.36:
        tail = ""
        if g.r() < 0.4:
            tail = " " + g.pick(["Chapel", "Well", "Abbey", "Church", "Priory"])
        return f"St {g.pick(DEITY.saint)}'s{tail}"
    if r < 0.52:
        return f"The {g.pick(TEMPLE.lamp)} {g.pick(TEMPLE.house)}"
    if r < 0.68:
        d = g.deity_name()
        return d and "The Temple of " + d
    if r < 0.84:
        return f"The Chapel of the {g.pick(TEMPLE.adj)} {g.pick(TEMPLE.lamp)}"
    p = g.place("town")
    return p and f"{p} {g.pick(['Abbey', 'Priory', 'Minster', 'Kirk'])}"


_MOTTO_TROUBLES = [
    "Storm",
    "Frost",
    "Fire",
    "Flood",
    "Winter",
    "Darkness",
    "Need",
    "Silence",
    "Grief",
    "Battle",
    "Exile",
    "Plenty",
]
_MOTTOS = [
    "Nothing Unpaid",
    "What Is Ours",
    "Root and Branch",
    "Not Yet",
    "Still Here",
    "None Forgotten",
    "Mind the Tide",
    "Hold the Line",
    "Ask No Quarter",
    "Bread Before Gold",
]


def make_house(g):
    n = g.word(g.pick(HOUSE.noble), g.pick(HOUSE.end)) if g.r() < 0.6 else g.surname()
    seat = g.place("town")
    if not n or not seat:
        return None
    r = g.r()
    if r < 0.18:
        m = "We " + g.pick(HOUSE.verb)
    elif r < 0.32:
        m = f"{g.pick(HOUSE.adv)} {g.pick(HOUSE.adj)}"
    elif r < 0.48:
        a, b = g.pick(HOUSE.noun), g.pick(HOUSE.noun)
        if a == b:
            return None
        m = f"By {a} and {b}"
    elif r < 0.62:
        m = f"The {g.pick(HOUSE.noun)} {g.pick(HOUSE.verbs)}"
    elif r < 0.74:
        m = f"{g.pick(HOUSE.adj)} in {g.pick(_MOTTO_TROUBLES)}"
    elif r < 0.86:
        m = "First to the " + g.pick(
            ["Wall", "Gate", "Breach", "Field", "Bridge", "Fire"]
        )
    else:
        m = g.pick(_MOTTOS)
    return f"House {n} of {seat} — {m}"


def make_deity(g):
    r = g.r()
    if r < 0.34:
        d = g.deity_name()
        return d and f"{d} the {g.pick(DEITY.thing)}-{g.pick(DEITY.doer)}"
    if r < 0.48:
        return f"The {g.pick(DEITY.epithet)} of {g.pick(DEITY.realm)}"
    if r < 0.62:
        e = g.deity_name()
        return e and f"{e} of the {g.pick(DEITY.of)}"
    if r < 0.7:
        f = g.deity_name()
        return f and f"{f} the {g.pick(DEITY.adj)}"
    if r < 0.9:
        return f"Saint {g.pick(DEITY.saint)} of the {g.pick(DEITY.seat)}"
    return f"Saint {g.pick(DEITY.saint)} the {g.pick(DEITY.adj)}"


def make_animal(g):
    r = g.r()
    if r < 0.28:
        return g.pick(ANIMAL.homely)
    if r < 0.42:
        return "Old " + g.pick(ANIMAL.homely)
    if r < 0.58:
        return g.pick(ANIMAL.grand)
    if r < 0.76:
        return f"{g.pick(ANIMAL.tint)} {g.pick(ANIMAL.plain)}"
    if r < 0.9:
        return f"{g.pick(ANIMAL.sir)} {g.pick(ANIMAL.homely)}"
    return g.word(g.pick(ANIMAL.fa), g.pick(ANIMAL.fb))


def make_book(g):
    r = g.r()
    if r < 0.22:
        return f"{g.pick(BOOK.form)} {g.pick(BOOK.topic)}"
    if r < 0.34:
        return f"{g.pick(BOOK.form)} {g.pick(BOOK.placed)} of {g.pick(BOOK.of)}"
    if r < 0.58:
        return f"The {g.pick(BOOK.keeper)} of {g.pick(BOOK.who)}"
    if r < 0.78:
        return f"The {g.pick(BOOK.book)} of {g.pick(BOOK.bookof)}"
    return f"{g.pick(BOOK.num)} {g.pick(BOOK.many)} on {g.pick(BOOK.topic)}"


def make_item(g):
    r = g.r()
    if r < 0.34:
        n = g.word(g.pick(ITEM.a), g.pick(ITEM.b))
        if not n:
            return None
        if g.r() < 0.55:
            return f"{n}, the {g.pick(ITEM.adj)} {g.pick(ITEM.weapon)}"
        return n
    if r < 0.6:
        return f"The {g.pick(ITEM.who)} {g.pick(ITEM.thing)}"
    if r < 0.78:
        return f"{g.pick(ITEM.owner)}'s {g.pick(ITEM.thing)}"
    return f"The {g.pick(ITEM.adj)} {g.pick(ITEM.weapon)}"


_WARS = [
    "Two Crowns",
    "Three Sisters",
    "Broken Oath",
    "Bells",
    "Ledgers",
    "Pale Banners",
    "Seven Ports",
    "Ninth Bridge",
    "Black Sails",
    "Twin Thrones",
    "Salt Roads",
    "Lanterns",
]


def make_battle(g):
    r = g.r()
    if r < 0.3:
        p = g.place("town")
        return p and f"The {g.pick(BATTLE.act)} of {p}"
    if r < 0.46:
        return f"The {g.pick(BATTLE.goods)} {g.pick(BATTLE.unrest)}"
    if r < 0.62:
        return f"The {g.pick(BATTLE.adj)} {g.pick(BATTLE.time)}"
    if r < 0.74:
        return "The War of the " + g.pick(_WARS)
    if r < 0.92:
        q = g.place("town")
        return q and f"The {q} {g.pick(BATTLE.after)}"
    return f"The {g.pick(BATTLE.num)} Days' War"


def make_festival(g):
    r = g.r()
    if r < 0.18:
        return g.word(g.pick(FEST.mas), "mas")
    if r < 0.27:
        return f"The Feast of {g.pick(FEST.feast)} {g.pick(FEST.crop)}"
    if r < 0.36:
        return "The Feast of the " + g.pick(FEST.of)
    if r < 0.58:
        return f"{g.pick(FEST.night)} {g.pick(FEST.when)}"
    if r < 0.72:
        return f"The {g.pick(FEST.fair)} Fair"
    if r < 0.86:
        return f"St {g.pick(DEITY.saint)}'s {g.pick(['Day', 'Eve', 'Night', 'Fair'])}"
    return "The Blessing of the " + g.pick(FEST.bless)


#: style id → its ``make`` function. Ids and order are the catalogue's.
MAKERS = {
    name[len("make_") :]: fn
    for name, fn in globals().items()
    if name.startswith("make_")
}
