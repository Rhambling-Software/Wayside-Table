"""Fill it in (#1328, docs/design/fill-it-in.md): rolling a fact, a page, a company.

A line-by-line port of ``tools/feedback-site/static/fill-engine.js`` (the whole
company), plus the calls the editor needs that the JS never had: one fact from
``FACT_VALUES``, a link fact as a new page, and "Roll the rest". Names come from
``app.names`` and every random choice from the one ``random.Random`` passed in,
so a fixed seed gives a fixed result.

Pure: no database, no request. The service reads the campaign and hands this
module what it needs. Not byte-identical to the JS (the generators differ);
``tests/fill`` rolls it at volume and checks every property
``fill_engine_check.js`` checks.
"""

from __future__ import annotations

import random
import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field

from app.fill import data as D
from app.fill import kin as K
from app.fill import policy
from app.names import STYLES, generate, styles_for_kind
from app.names.engine import Gen, possessive
from app.names.filters import ok as name_ok
from app.names.pronouns import (
    DEFAULT_MIX,
    PronounMix,
    PronounSet,
    family_of,
    reading_for,
)
from app.names.pronouns import roll as roll_pronouns
from app.services.wiki_facts import list_for

#: ``draw(style, reading=None, family=None)``: a name of *style*; *reading* and
#: *family* (#1376) are passed only for a person whose pronouns were rolled.
Draw = Callable[..., str]

ROLE_LABEL = "Role"
TRAIT_LABEL = "Trait"
RELATION_LABEL = "Relation"


class FillError(ValueError):
    """A request the engine can't roll (a 422 at the route)."""


# ── Names ────────────────────────────────────────────────────────────────────

#: Leshy names are one word or "of the Grove", and a deity's is a saint's
#: title, so neither can share a surname.
NO_FAMILY = frozenset({"leshy", "deity"})


def person_styles() -> list[str]:
    """Styles whose names have a given name and a family name."""
    return [
        sid
        for sid, (_l, kind, _b) in STYLES.items()
        if kind == "person" and sid not in NO_FAMILY
    ]


def make_draw(rng: random.Random, exclude: Iterable[str] = ()) -> Draw:
    """A name of a style, from the names page's own generators, never one in
    *exclude* (the campaign's page titles, so a roll doesn't clash at save)."""
    taken = list(exclude)

    def draw(
        style: str, reading: str | None = None, family: str | None = None
    ) -> str:
        names = generate(
            style, 1, rng=rng, exclude=taken, reading=reading, family=family
        )
        if not names:
            raise FillError(f"could not draw a {style} name")
        return names[0]

    return draw


def _split(full: str) -> tuple[str, str]:
    given, _, surname = full.partition(" ")
    if not surname:
        raise FillError(f"'{full}' has no family name")
    return given, surname


# ── nearly_same ──────────────────────────────────────────────────────────────

_SMALL = frozenset("the a an and of to in for with on at by from".split())


def _words(s: str) -> list[str]:
    s = re.sub(r"[^a-z' ]+", " ", s.lower())
    return [w for w in re.split(r"\s+", s) if w and w not in _SMALL]


def nearly_same(a: str, b: str) -> bool:
    """Two lines say nearly the same thing when, past the small words, most
    of their words are shared (or one is the other)."""
    if a.strip().lower() == b.strip().lower():
        return True
    x, y = _words(a), _words(b)
    if not x or not y:
        return False
    set_y = set(y)
    shared = sum(1 for w in x if w in set_y)
    return shared / min(len(x), len(y)) >= 0.75


# ── Jobs ─────────────────────────────────────────────────────────────────────

_eligible_cache: dict[tuple[str, str], list[dict]] = {}


def eligible_jobs(trade_id: str, size: str) -> list[dict]:
    key = (trade_id, size)
    if key not in _eligible_cache:
        top = D.SIZES.index(size)
        _eligible_cache[key] = [
            j
            for j in D.JOBS
            if trade_id in j["trades"] and D.SIZES.index(j["minSize"]) <= top
        ]
    return _eligible_cache[key]


def _title_of(job: dict, trade_id: str) -> str:
    return (job.get("titles") or {}).get(trade_id) or job["label"]


# ── Text with {slots} ────────────────────────────────────────────────────────

_FAMILY_NAME = re.compile(r"& (Kin|Family|Children)\b")
_PROPER = frozenset(
    "sign kind given given's surname surname2 place town river coast hills water".split()
)
_PLACE_SLOTS = ("river", "coast", "hills", "water")
_SLOT = re.compile(r"\{([a-z0-9']+)\}")


def _cap(s: str) -> str:
    return s[:1].upper() + s[1:]


def _low(s: str) -> str:
    return s[:1].lower() + s[1:]


def _fill(text: str, words: dict[str, list[str]], fixed: dict[str, str], rng) -> str:
    used: set[str] = set()

    def sub(m: re.Match) -> str:
        key = m.group(1)
        if key in fixed:
            v = fixed[key]
        else:
            base = re.sub(r"[0-9]+$", "", key)
            options = words.get(base)
            if not options:
                raise FillError(f"no word list for {{{key}}} in {text}")
            pool = [w for w in options if f"{base}:{w}" not in used]
            v = rng.choice(pool or options)
            used.add(f"{base}:{v}")
        if m.start() == 0 and (key == "company" or key not in fixed):
            return _cap(v)
        if re.sub(r"[0-9]+$", "", key) in _PROPER or key in fixed:
            return v
        return _low(v)

    return _SLOT.sub(sub, text)


def _uses_missing_place(line: str, features: dict[str, str]) -> bool:
    return any(f"{{{k}}}" in line and k not in features for k in _PLACE_SLOTS)


# ── The company ──────────────────────────────────────────────────────────────


@dataclass
class Person:
    job: str
    title: str
    is_owner: bool
    relation: str | None
    name: str
    given: str
    surname: str
    style: str
    trait: str
    blood: bool = False
    #: The rolled pronouns (#1376); the name, relation and title follow them.
    pronouns: PronounSet | None = None
    #: The recipe's neutral relation ("the owner's child"); ``relation`` is the
    #: word written for this person ("the owner's daughter").
    relation_key: str | None = None


@dataclass
class Location:
    place: str
    need: str | None
    features: dict[str, str]
    text: str
    needs_text: str
    #: The names style the place was drawn from (settlement size follows it).
    style: str | None = None
    #: Set when the client named a page it already has.
    existing_id: str | None = None


@dataclass
class Company:
    trade: dict
    size: str
    name: str
    pattern: str
    does: list[str]
    location: Location
    people: list[Person]
    secret: str
    want: str
    fear: str
    rumours: list[str]
    #: Per rumour: the index in ``people`` it is about, or None for the company.
    rumour_subjects: list[int | None]


def _choose_trade(trade_id, size, magic: bool, rng) -> dict:
    if trade_id:
        t = D.TRADES_BY_ID.get(trade_id)
        if t is None:
            raise FillError(f"unknown trade {trade_id}")
        if t.get("magic") and not magic:
            raise FillError("magic is switched off")
        if size and size not in t["sizes"]:
            raise FillError(f"{t['label']} does not come in {size}")
        return t
    pool = [
        t
        for t in D.TRADES
        if (magic or not t.get("magic")) and (not size or size in t["sizes"])
    ]
    if not pool:
        raise FillError("no trade fits")
    return rng.choice(pool)


def _place_style(size: str, rng) -> str:
    if size == "small":
        return rng.choice(["village", "village", "towns"])
    if size == "medium":
        return rng.choice(["towns", "towns", "village", "city"])
    return rng.choice(["city", "city", "towns"])


def _feature_name(need: str, draw: Draw, rng) -> str:
    gen = Gen(rng)
    if need == "river":
        return "River " + gen.river()
    if need == "water":
        return gen.river() + " Brook"
    style = "coast" if need == "coast" else "mountain"
    return re.sub(r"^The ", "the ", draw(style))


def build_company(
    *,
    rng: random.Random,
    trade: str | None = None,
    size: str | None = None,
    magic: bool = True,
    styles: list[str] | None = None,
    draw: Draw | None = None,
    existing_place: tuple[str, str] | None = None,
    mix: PronounMix = DEFAULT_MIX,
) -> Company:
    """One company, rolled (``fill-engine.js`` ``roll``).

    *existing_place* is ``(page id, title)`` of a settlement the client already
    has: it is where the company is, no place is made, and the trade's need for
    a river or the coast is not asked of it.

    Every person's pronouns are rolled from *mix* first (#1376); their given
    name usually follows them, and their relation and job title always do.
    """
    t = _choose_trade(trade, size, magic, rng)
    size = size or rng.choice(t["sizes"])
    if size not in D.SIZES:
        raise FillError(f"unknown size {size}")
    draw = draw or make_draw(rng)
    styles = list(styles) if styles else ["hearth"]
    for sid in styles:
        if sid in NO_FAMILY or sid not in STYLES:
            raise FillError(f"{sid} names cannot be used for a company's people")

    # Where: a place that suits the trade.
    if existing_place is not None:
        location = Location(
            place=existing_place[1],
            need=None,
            features={},
            text=existing_place[1],
            needs_text="",
            existing_id=existing_place[0],
        )
    else:
        need = rng.choice(t["needs"]) if t["needs"] else None
        pstyle = _place_style(size, rng)
        location = Location(
            place=draw(pstyle),
            need=need,
            features={},
            text="",
            needs_text="",
            style=pstyle,
        )
        if need:
            location.features[need] = _feature_name(need, draw, rng)
        f = location.features
        tail = ""
        if need == "river":
            tail = ", on the " + f["river"]
        elif need == "coast":
            tail = ", on the coast, by " + f["coast"]
        elif need == "hills":
            tail = ", under " + f["hills"]
        elif need == "water":
            tail = ", beside the " + f["water"]
        location.text = location.place + tail
        location.needs_text = ", or ".join(D.NEEDS[k] for k in t["needs"])

    # Who: the one who runs it, what the trade requires, then whoever fits.
    lo, hi = t["headcount"][size]
    count = rng.randint(lo, hi)
    jobs: list[dict] = []
    tally: dict[str, int] = {}

    def add(job_id: str) -> None:
        jobs.append(D.JOBS_BY_ID[job_id])
        tally[job_id] = tally.get(job_id, 0) + 1

    add(t["runBy"][size])
    for job_id in t["requires"].get(size) or []:
        add(job_id)
    eligible = eligible_jobs(t["id"], size)
    while len(jobs) < count:
        open_jobs = [j for j in eligible if tally.get(j["id"], 0) < (j.get("max") or 1)]
        if not open_jobs:
            break
        # A job not yet in the company is four times as likely as a second of one.
        bag: list[dict] = []
        for j in open_jobs:
            bag.extend([j] * (1 if tally.get(j["id"]) else 4))
        add(rng.choice(bag)["id"])

    # The people: the owner first, whose name the company may carry.
    owner_style = rng.choice(styles)
    owner_pronouns = roll_pronouns(mix, rng)
    owner_name = draw(
        owner_style, reading_for(owner_pronouns, rng), family_of(owner_pronouns)
    )
    o_given, o_surname = _split(owner_name)
    people: list[Person] = []
    givens = {o_given}
    fulls = {owner_name}
    max_kin = max(1, count // 2)
    kin = 0
    used_traits: set[str] = set()
    partnered = False

    def unused(options: list[str]) -> str | None:
        for _ in range(24):
            c = rng.choice(options)
            if c not in used_traits:
                return c
        left = [c for c in options if c not in used_traits]
        return rng.choice(left) if left else None

    def trait_for(job: dict) -> str:
        c = (
            (rng.random() < 0.65 and unused(job["traits"]))
            or unused(D.GENERAL_TRAITS)
            or unused(job["traits"])
        )
        if not c:
            raise FillError("no trait left")
        used_traits.add(c)
        return c

    for i, job in enumerate(jobs):
        pronouns = owner_pronouns if i == 0 else roll_pronouns(mix, rng)
        family = family_of(pronouns)
        reading = reading_for(pronouns, rng)
        p = Person(
            job=job["id"],
            title=K.title_word(_title_of(job, t["id"]), family),
            is_owner=i == 0,
            relation=None,
            name="",
            given="",
            surname="",
            style="",
            trait="",
            pronouns=pronouns,
        )
        if i == 0:
            p.name, p.given, p.surname, p.style = (
                owner_name,
                o_given,
                o_surname,
                owner_style,
            )
        else:
            kin_here = kin < max_kin and rng.random() < job["relativeChance"]
            pool = [
                r
                for r in D.RELATIONS
                if bool(r["young"]) == bool(job.get("young"))
                # One spouse or partner at most (#1376).
                and not (r["label"] in K.ONE_OF and partnered)
            ]
            relation = rng.choice(pool) if kin_here else None
            if relation and relation["label"] in K.ONE_OF:
                partnered = True
            if relation and not relation.get("inLaw"):
                # The owner's blood kin: a given name from the owner's style,
                # the owner's surname.
                for _ in range(60):
                    k_given, _k = _split(draw(owner_style, reading, family))
                    if k_given in givens:
                        continue
                    p.given, p.surname = k_given, o_surname
                    p.name = f"{k_given} {o_surname}"
                    p.style = owner_style
                    break
                p.relation_key = relation["label"]
                p.relation = K.relation_word(relation["label"], family)
                p.blood = True
                kin += 1
            else:
                for _ in range(200):
                    st = rng.choice(styles)
                    n = draw(st, reading, family)
                    s_given, s_surname = _split(n)
                    if s_given in givens or n in fulls or s_surname == o_surname:
                        continue
                    p.given, p.surname, p.name, p.style = s_given, s_surname, n, st
                    break
                # An in-law married in: kin, but with a family name of their own.
                if relation:
                    p.relation_key = relation["label"]
                    p.relation = K.relation_word(relation["label"], family)
                    kin += 1
            if not p.name:
                raise FillError(f"could not draw a name for {job['id']}")
        givens.add(p.given)
        fulls.add(p.name)
        p.trait = trait_for(job)
        people.append(p)
    owner = people[0]

    # What it is called: a pattern fitted to the trade and the size.
    surname2 = None
    gen = Gen(rng)
    for _ in range(40):
        surname2 = gen.surname()
        if surname2 and surname2 != owner.surname:
            break
    fixed = {
        "given": owner.given,
        "given's": possessive(owner.given),
        "surname": owner.surname,
        "surname2": surname2 or "Marsh",
        "place": location.place,
        "town": location.place,
    }
    for k in _PLACE_SLOTS:
        if location.features.get(k):
            fixed[k] = location.features[k]
    has_blood = any(p.blood for p in people)
    patterns = [
        n
        for n in t["namePatterns"]
        if (not n.get("sizes") or size in n["sizes"])
        # "& Kin", "& Family", "& Children" promise a relative in the business.
        and (has_blood or not _FAMILY_NAME.search(n["p"]))
        and not _uses_missing_place(n["p"], location.features)
    ]
    if not patterns:
        raise FillError(f"no name pattern fits a {t['id']}")
    # "& Sons" and "& Daughters" (#1376, D346 reversed): a family name may name
    # the owner's children who work there, by their pronouns. "& Sons" needs at
    # least one son, "& Daughter" exactly one daughter.
    children = [p for p in people if p.blood and p.relation_key == K.CHILD]
    firm = K.firm_words(
        sum(1 for p in children if family_of(p.pronouns) == "he"),
        sum(1 for p in children if family_of(p.pronouns) == "she"),
    )
    name = None
    chosen = None
    for _ in range(60):
        chosen = rng.choice(patterns)
        if firm and _FAMILY_NAME.search(chosen["p"]) and rng.random() < 0.5:
            chosen = dict(chosen)
            chosen["p"] = _FAMILY_NAME.sub("& " + rng.choice(firm), chosen["p"])
        # A family name that starts with a particle (da Veldi, of the Grove)
        # reads badly at the front of a company's name.
        if "{surname}" in chosen["p"] and owner.surname[:1].islower():
            continue
        made = re.sub(
            r"\s+", " ", _fill(chosen["p"], t["slotWords"], fixed, rng)
        ).strip()
        if name_ok(made):
            name = made
            break
    if not name or chosen is None:
        raise FillError(f"could not name a {t['id']}")

    # What it does: one line for a small place, two for the rest.
    lines = [ln for ln in t["does"] if not _uses_missing_place(ln, location.features)]
    rng.shuffle(lines)
    want = 1 if size == "small" else 2
    does: list[str] = []
    for ln in lines:
        if len(does) >= want:
            break
        filled = _fill(ln, t["slotWords"], fixed, rng)
        # Never the same line twice, nor one that says nearly the same thing.
        if any(nearly_same(d, filled) for d in does):
            continue
        does.append(filled)

    # The owner's secret, want and fear; two rumours.
    in_text = re.sub(r"^The ", "the ", name)  # mid-sentence, "The" is lower case
    own = {"company": in_text, "place": location.place}

    def line(options: list[str]) -> str:
        return _fill(rng.choice(options), {}, own, rng)

    staff = [p for p in people if not p.is_owner]
    folk = list(staff if len(staff) >= 2 else people)
    rng.shuffle(folk)
    other = folk[1] if len(folk) > 1 else owner
    rfixed = {
        "company": in_text,
        "owner": owner.name,
        "place": location.place,
        "trade": t["noun"],
        "person": folk[0].name,
        "other": other.name,
    }
    index = {id(p): i for i, p in enumerate(people)}
    slot_person = {"person": index[id(folk[0])], "other": index[id(other)], "owner": 0}
    about = ["company", "person"]
    rng.shuffle(about)
    rumours: list[str] = []
    subjects: list[int | None] = []
    for a in about:
        r = rng.choice([x for x in D.RUMOURS if x["about"] == a])
        rumours.append(_fill(r["text"], {}, rfixed, rng))
        if a == "company":
            subjects.append(None)
        else:
            first = min(
                (m for m in _SLOT.finditer(r["text"]) if m.group(1) in slot_person),
                key=lambda m: m.start(),
                default=None,
            )
            subjects.append(slot_person[first.group(1)] if first else 0)

    return Company(
        trade=t,
        size=size,
        name=name,
        pattern=chosen["p"],
        does=does,
        location=location,
        people=people,
        secret=line(D.SECRETS),
        want=line(D.WANTS),
        fear=line(D.FEARS),
        rumours=rumours,
        rumour_subjects=subjects,
    )


# ── Facts ────────────────────────────────────────────────────────────────────


@dataclass
class Fact:
    label: str
    value: str | None = None
    #: A fact that is another new page in the same bundle.
    page_key: str | None = None
    related_entry_id: str | None = None
    visibility: str | None = None

    def to_wire(self) -> dict:
        out: dict = {"label": self.label}
        if self.value is not None:
            out["value"] = self.value
        if self.page_key is not None:
            out["page_key"] = self.page_key
        if self.related_entry_id is not None:
            out["related_entry_id"] = self.related_entry_id
        if self.visibility is not None:
            out["visibility"] = self.visibility
        return out


@dataclass
class NewPage:
    key: str
    entry_type: str
    title: str
    facts: list[Fact] = field(default_factory=list)
    body: str = ""
    #: A rolled person's pronouns (#1376), as the page's Pronouns field.
    pronouns: str | None = None

    def to_wire(self) -> dict:
        out = {
            "key": self.key,
            "entry_type": self.entry_type,
            "title": self.title,
            "body": self.body,
            "facts": [f.to_wire() for f in self.facts],
        }
        if self.pronouns is not None:
            out["pronouns"] = self.pronouns
        return out


@dataclass
class Rolled:
    label: str
    kind: str  # "value" or "page"
    value: str | None = None
    new: NewPage | None = None
    #: For a page fact: the page types the "One you have..." menu offers.
    target_types: tuple[str, ...] = ()


class Keys:
    """``n1``, ``n2``... for the new pages of one call."""

    def __init__(self, prefix: str = "n", start: int = 1):
        self.prefix = prefix
        self.n = start - 1

    def next(self) -> str:
        self.n += 1
        return f"{self.prefix}{self.n}"


#: The page types a link fact offers (a new page, or one the campaign has).
LINK_TARGETS: dict[str, tuple[str, ...]] = {
    "Home": ("settlement",),
    "Allegiances": ("organization", "business"),
    "Allegiance": ("organization",),
    "Ruler": ("npc",),
    "Leader": ("npc",),
    "Notable places": ("business", "geography"),
    "Capital": ("settlement",),
    "Religion": ("deity",),
    "Allies": ("organization",),
    "Rivals": ("organization",),
    "Inhabitants": ("creature",),
    "Headquarters": ("settlement",),
    "Owner": ("npc",),
    "Staff": ("npc",),
    "Place": ("settlement",),
    "Involved": ("npc",),
    "Made by": ("npc",),
    "Author": ("npc",),
    "Known to": ("npc",),
}

_SETTLEMENT_STYLES = ["village", "towns", "city"]
_VILLAGE_SIZE = {"village": "Village", "towns": "Town", "city": "City"}


def _find_label(system: str, entry_type: str, label: str) -> dict | None:
    want = label.strip().casefold()
    for item in list_for(system, entry_type):
        if item["label"].casefold() == want:
            return item
    return None


def _entries(spec: dict, system: str, magic: bool) -> list[tuple[str, float]]:
    raw = spec.get(system) or spec["generic"]
    out: list[tuple[str, float]] = []
    seen: set[str] = set()

    def put(text: str, w: float) -> None:
        if text not in seen:
            seen.add(text)
            out.append((text, w))

    for e in raw:
        if isinstance(e, str):
            put(e, 1)
        elif e.get("fromJobs"):
            for j in D.JOBS:
                put(j["label"], 1)
        elif e.get("fromTrades"):
            for t in D.TRADES:
                if magic or not t.get("magic"):
                    put(t["label"], 1)
        else:
            put(e["v"], e.get("w", 1))
    return out


def roll_value(
    system: str,
    entry_type: str,
    label: str,
    *,
    rng: random.Random,
    context: dict[str, str] | None = None,
    magic: bool | None = None,
) -> str:
    """One value from the table for ``FACT_VALUES[entry_type][label]``.
    ``dependsOn`` reads *context* (a settlement's Population from its Size);
    with no usable value there, any base value is chosen."""
    spec = D.FACT_VALUES.get(entry_type, {}).get(label)
    if spec is None:
        raise FillError(f"{label} has no table")
    magic = policy.system_sells_magic(system) if magic is None else magic
    if spec.get("dependsOn"):
        base = (context or {}).get(spec["dependsOn"])
        if base not in spec["by"]:
            base = rng.choice(list(spec["by"]))
        entries = [(v, 1) for v in spec["by"][base]]
    else:
        entries = _entries(spec, system, magic)
    texts = [e[0] for e in entries]
    return rng.choices(texts, weights=[e[1] for e in entries])[0]


def _new_page(
    entry_type: str,
    system: str,
    *,
    rng: random.Random,
    key: str,
    draw: Draw,
    magic: bool | None = None,
    mix: PronounMix = DEFAULT_MIX,
) -> NewPage:
    """A new page from the right generator, its own value facts rolled and its
    own links left empty (D328: one level deep)."""
    facts: list[Fact] = []
    context: dict[str, str] = {}
    for item in list_for(system, entry_type):
        label = item["label"]
        if item.get("known") or label in LINK_TARGETS:
            continue
        if label in D.FACT_VALUES.get(entry_type, {}):
            value = roll_value(
                system, entry_type, label, rng=rng, context=context, magic=magic
            )
            context[label] = value
            facts.append(Fact(label, value))
    if entry_type == "npc":
        style = rng.choice(policy.name_styles_for(system))
    elif entry_type == "settlement":
        style = rng.choice(_SETTLEMENT_STYLES)
    elif entry_type == "deity":
        style = "deity"
    elif entry_type == "business":
        trade_label = context.get("Trade")
        trade = next((t for t in D.TRADES if t["label"] == trade_label), None)
        style = {"tavern": "tavern", "inn": "lodging"}.get(
            trade["id"] if trade else "", "company"
        )
    else:
        options = styles_for_kind(entry_type, system) or []
        if not options:
            raise FillError(f"nothing names a {entry_type}")
        style = rng.choice(options)
    if entry_type == "npc":
        # A new person: pronouns rolled from the campaign's mix, and a name
        # that usually follows them (#1376).
        pronouns = roll_pronouns(mix, rng)
        title = draw(style, reading_for(pronouns, rng), family_of(pronouns))
        return NewPage(
            key=key,
            entry_type=entry_type,
            title=title,
            facts=facts,
            pronouns=pronouns.label,
        )
    return NewPage(key=key, entry_type=entry_type, title=draw(style), facts=facts)


def roll_fact(
    system: str,
    entry_type: str,
    label: str,
    *,
    rng: random.Random,
    context: dict[str, str] | None = None,
    keys: Keys | None = None,
    draw: Draw | None = None,
    magic: bool | None = None,
    mix: PronounMix = DEFAULT_MIX,
) -> Rolled:
    """One suggested fact, rolled: a value from its table, or for a link fact a
    new page (``Rolled.new``). A free fact, a known value and a label the
    page type doesn't suggest are errors."""
    item = _find_label(system, entry_type, label)
    if item is None:
        raise FillError(f"{label} is not a fact of a {entry_type} page")
    label = item["label"]
    if item.get("known"):
        raise FillError(f"{label} is known already")
    if label in LINK_TARGETS:
        targets = LINK_TARGETS[label]
        keys = keys or Keys()
        page = _new_page(
            rng.choice(targets),
            system,
            rng=rng,
            key=keys.next(),
            draw=draw or make_draw(rng),
            magic=magic,
            mix=mix,
        )
        return Rolled(label, "page", new=page, target_types=targets)
    if label in D.FACT_VALUES.get(entry_type, {}):
        return Rolled(
            label,
            "value",
            value=roll_value(
                system, entry_type, label, rng=rng, context=context, magic=magic
            ),
        )
    raise FillError(f"{label} can't be rolled")


def rollable(system: str, entry_type: str, label: str) -> bool:
    item = _find_label(system, entry_type, label)
    return bool(
        item
        and not item.get("known")
        and (
            item["label"] in LINK_TARGETS
            or item["label"] in D.FACT_VALUES.get(entry_type, {})
        )
    )


def roll_page(
    system: str,
    entry_type: str,
    *,
    rng: random.Random,
    filled: dict[str, str] | None = None,
    known: Iterable[str] = (),
    keys: Keys | None = None,
    draw: Draw | None = None,
    magic: bool | None = None,
    mix: PronounMix = DEFAULT_MIX,
) -> list[Rolled]:
    """Roll the rest: every suggested fact that is empty in *filled*, is not a
    known value (D320: never rolled over) and is a table or a link."""
    filled_labels = {
        k.strip().casefold() for k, v in (filled or {}).items() if str(v).strip()
    }
    context = {k: v for k, v in (filled or {}).items() if str(v).strip()}
    known_labels = {k.strip().casefold() for k in known}
    keys = keys or Keys()
    draw = draw or make_draw(rng)
    out: list[Rolled] = []
    for item in list_for(system, entry_type):
        label = item["label"]
        folded = label.casefold()
        if item.get("known") or folded in known_labels or folded in filled_labels:
            continue
        if not rollable(system, entry_type, label):
            continue
        rolled = roll_fact(
            system,
            entry_type,
            label,
            rng=rng,
            context=context,
            keys=keys,
            draw=draw,
            magic=magic,
            mix=mix,
        )
        if rolled.value is not None:
            context[label] = rolled.value
        out.append(rolled)
    return out


# ── The company as pages ─────────────────────────────────────────────────────


@dataclass
class CompanyDraft:
    company: Company
    title: str
    body: str
    facts: list[Fact]
    does: list[str]
    pages: list[NewPage]

    def to_wire(self) -> dict:
        c = self.company
        return {
            "size": c.size,
            "trade": c.trade["id"],
            "title": self.title,
            "body": self.body,
            "facts": [f.to_wire() for f in self.facts],
            "does": self.does,
            "location": {
                "place": c.location.place,
                "need": c.location.need,
                "text": c.location.text,
                "existing_id": c.location.existing_id,
            },
            "pages": [p.to_wire() for p in self.pages],
        }


def roll_company(
    system: str,
    *,
    rng: random.Random,
    size: str | None = None,
    trade: str | None = None,
    magic: bool | None = None,
    styles: list[str] | None = None,
    place: tuple[str, str] | None = None,
    draw: Draw | None = None,
    include_gm: bool = True,
    mix: PronounMix = DEFAULT_MIX,
) -> CompanyDraft:
    """The company template: the business page and its people as new pages.

    *place* is an existing settlement ``(id, title)``, else a new settlement
    page is offered. With *include_gm* off (a player's roll) the secret, want,
    fear and rumours are left out: they could not be saved by that player.
    """
    magic = policy.system_sells_magic(system) if magic is None else magic
    styles = styles or policy.name_styles_for(system)
    draw = draw or make_draw(rng)
    c = build_company(
        rng=rng,
        trade=trade,
        size=size,
        magic=magic,
        styles=styles,
        draw=draw,
        existing_place=place,
        mix=mix,
    )
    keys = Keys("p")
    pages: list[NewPage] = []
    gm_text: dict[int | None, list[str]] = {}
    if include_gm:
        gm_text.setdefault(0, []).append(
            policy.gm_block(policy.SECRET_PREFIX + c.secret)
        )
        for text, subject in zip(c.rumours, c.rumour_subjects):
            gm_text.setdefault(subject, []).append(
                policy.gm_block(policy.RUMOUR_PREFIX + text)
            )
    for i, p in enumerate(c.people):
        facts = [Fact(ROLE_LABEL, p.title), Fact(TRAIT_LABEL, p.trait)]
        if p.relation:
            facts.append(Fact(RELATION_LABEL, p.relation))
        if p.is_owner and include_gm:
            vis = policy.GM_FACT_VISIBILITY
            facts.append(Fact(policy.WANT_LABEL, c.want, visibility=vis))
            facts.append(Fact(policy.FEAR_LABEL, c.fear, visibility=vis))
        pages.append(
            NewPage(
                key=keys.next(),
                entry_type="npc",
                title=p.name,
                facts=facts,
                body="\n\n".join(gm_text.get(i, [])),
                pronouns=p.pronouns.label if p.pronouns else None,
            )
        )
    facts = [
        Fact("Trade", c.trade["label"]),
        Fact("Owner", pages[0].title, page_key=pages[0].key),
    ]
    for page in pages[1:]:
        facts.append(Fact("Staff", page.title, page_key=page.key))
    if c.location.existing_id is not None:
        facts.append(
            Fact("Location", c.location.place, related_entry_id=c.location.existing_id)
        )
    else:
        settlement = NewPage(
            key=keys.next(), entry_type="settlement", title=c.location.place
        )
        size_value = _VILLAGE_SIZE.get(c.location.style or "", "Town")
        settlement.facts.append(Fact("Size", size_value))
        for label in ("Population", "Known for"):
            settlement.facts.append(
                Fact(
                    label,
                    roll_value(
                        system,
                        "settlement",
                        label,
                        rng=rng,
                        context={"Size": size_value},
                    ),
                )
            )
        pages.append(settlement)
        facts.append(Fact("Location", settlement.title, page_key=settlement.key))
    for label in ("Prices", "Hours"):
        facts.append(
            Fact(label, roll_value(system, "business", label, rng=rng, magic=magic))
        )
    body = "\n\n".join(c.does + gm_text.get(None, []))
    return CompanyDraft(
        company=c, title=c.name, body=body, facts=facts, does=list(c.does), pages=pages
    )
