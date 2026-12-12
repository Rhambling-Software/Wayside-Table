"""What the engine tests share: the checks of ``fill_engine_check.js``, ported.

``check_company`` is ``checkCompany`` line for line; ``check_data`` is
``checkData``; names are drawn ahead of time into pools (as the JS check does)
so the bulk of the rolls test the recipes, not the speed of the name engine.
"""

from __future__ import annotations

import os
import random
import re

from app.fill import data as D
from app.fill import engine as E
from app.names import STYLES
from app.names.engine import MAKERS, Gen, possessive
from app.names.filters import ok
from app.names.pronouns import family_of
from app.names.readings import reading_of, wanted

#: Rolls per trade and size (the contract: 300 in CI, 2,000 locally).
ROLLS = int(os.environ.get("QB_FILL_ROLLS", "300"))
LIVE = max(20, round(ROLLS / 40))  # rolls per trade and size that draw names live

IN_LAWS = {r["label"] for r in D.RELATIONS if r.get("inLaw")}
_pools: dict[str, list[str]] = {}
_held: dict[tuple[str, str], list[str]] = {}


def pool_draw_for(rng: random.Random):
    def draw(style: str, reading: str | None = None, family: str | None = None) -> str:
        if style not in _pools:
            kind = STYLES[style][1]
            make, g = MAKERS[style], Gen(random.Random(style))
            out: list[str] = []
            for _ in range(60000):
                if len(out) >= 1500:
                    break
                n = make(g)
                if n and ok(n, kind):
                    out.append(n)
            _pools[style] = out
        # A rolled person's name follows the reading asked (#1376), as
        # ``generate`` holds it.
        hold = wanted(style, reading)
        if hold is not None:
            # Filtered once per style and reading: reading every pooled name
            # on every draw made a few thousand rolls take minutes.
            if (style, hold) not in _held:
                _held[style, hold] = [
                    n for n in _pools[style] if reading_of(style, n) == hold
                ]
            fits = _held[style, hold]
            if fits:
                return rng.choice(fits)
        return rng.choice(_pools[style])

    return draw


def check_company(c: E.Company, trade: dict, size: str, tag: str) -> list[str]:
    fails: list[str] = []

    def fail(msg: str) -> None:
        fails.append(f"{tag}: {msg}")

    ids = [p.job for p in c.people]
    lo, hi = trade["headcount"][size]
    if not lo <= len(c.people) <= hi:
        fail(f"headcount {len(c.people)} outside {lo}-{hi}")
    if c.trade["id"] != trade["id"] or c.size != size:
        fail("wrong trade or size")
    if ids[0] != trade["runBy"][size]:
        fail("the first person is not the one who runs it")
    tally: dict[str, int] = {}
    for i in ids:
        tally[i] = tally.get(i, 0) + 1
    need: dict[str, int] = {}
    for i in [trade["runBy"][size], *(trade["requires"].get(size) or [])]:
        need[i] = need.get(i, 0) + 1
    for i, n in need.items():
        if tally.get(i, 0) < n:
            fail(f"required job {i} is missing")
    eligible = {j["id"] for j in E.eligible_jobs(trade["id"], size)}
    for i, n in tally.items():
        if i not in eligible:
            fail(f"{i} does not belong in this trade and size")
        if n > (D.JOBS_BY_ID[i].get("max") or 1):
            fail(f"too many of {i}")
    traits = [p.trait for p in c.people]
    if len(set(traits)) != len(traits):
        fail("a trait is repeated")
    names = [p.name for p in c.people]
    if len(set(names)) != len(names):
        fail("two people share a name")

    # The name of the company agrees with the rolled owner.
    owner = c.people[0]
    if not owner.is_owner or any(p.is_owner for p in c.people[1:]):
        fail("exactly the first person is the owner")
    if "{given's}" in c.pattern and possessive(owner.given) not in c.name:
        fail(f"'{c.name}' does not carry the owner's given name {owner.given}")
    elif "{given}" in c.pattern and owner.given not in c.name:
        fail(f"'{c.name}' does not carry {owner.given}")
    if "{surname}" in c.pattern and owner.surname not in c.name:
        fail(f"'{c.name}' does not carry the owner's surname {owner.surname}")
    if "{place}" in c.pattern and c.location.place not in c.name:
        fail(f"'{c.name}' does not carry its place")
    if re.search(r"[{}]", c.name):
        fail(f"an unfilled slot in the name '{c.name}'")

    # Blood relatives share the owner's surname; an in-law married in and
    # keeps their own; nobody else shares it.
    for p in c.people[1:]:
        in_law = bool(p.relation and p.relation_key in IN_LAWS)
        if p.relation and not in_law and p.surname != owner.surname:
            fail(f"relative {p.name} does not share the owner's surname")
        if in_law and p.surname == owner.surname:
            fail(f"in-law {p.name} shares the owner's surname")
        if not p.relation and p.surname == owner.surname:
            fail(f"{p.name} shares the owner's surname but is not marked as kin")
        if p.name != f"{p.given} {p.surname}":
            fail(f"name parts do not make the name for {p.name}")
    if sum(1 for p in c.people if p.relation) > max(1, len(c.people) // 2):
        fail("too many relatives")

    # The place suits the trade.
    if c.location.existing_id is None:
        if trade["needs"]:
            if c.location.need not in trade["needs"] or not c.location.features.get(
                c.location.need
            ):
                fail("the place does not suit the trade")
        elif c.location.need:
            fail("a place was needed that the trade does not ask for")

    # Nothing left unfilled, and the right amount of it.
    texts = [*c.does, c.secret, c.want, c.fear, *c.rumours, c.location.text]
    for x in texts:
        if re.search(r"[{}]|undefined|null", x):
            fail(f"unfilled or broken text: {x}")
    for p in c.people:
        if not p.title or not p.trait or re.search(r"[{}]", p.title + p.trait):
            fail("a person lacks a title or trait")
    if len(c.does) != (1 if size == "small" else 2):
        fail("wrong number of what-it-does lines")
    if len(set(c.does)) != len(c.does):
        fail("the same line twice")
    if len(c.does) == 2 and E.nearly_same(c.does[0], c.does[1]):
        fail(f"two what-it-does lines say nearly the same: {' | '.join(c.does)}")
    # "& Sons" and "& Daughters" only with a son or daughter of the owner's
    # in the business, by their pronouns, and "& Daughter" with exactly one
    # (#1376); a family name only with a blood relative.
    children = [p for p in c.people if p.blood and p.relation_key == E.K.CHILD]
    count = {
        w: sum(1 for p in children if family_of(p.pronouns) == w) for w in ("he", "she")
    }
    for word, fam, exact in (
        ("Sons", "he", False),
        ("Son", "he", True),
        ("Daughters", "she", False),
        ("Daughter", "she", True),
    ):
        if re.search(rf"& {word}\b", c.name):
            if count[fam] < 1 or (exact and count[fam] != 1):
                fail(f"'{c.name}' without the kin it names")
    for p in c.people:
        if p.pronouns is None:
            fail(f"{p.name} has no pronouns")
    if re.search(r"& (Kin|Family|Children|Sons?|Daughters?)\b", c.name):
        if not any(p.relation and p.relation_key not in IN_LAWS for p in c.people):
            fail(
                f"'{c.name}' names the family but nobody in it is the owner's blood kin"
            )
    if len(c.rumours) != 2 or c.rumours[0] == c.rumours[1]:
        fail("rumours")
    if len(c.rumour_subjects) != 2 or c.rumour_subjects.count(None) != 1:
        fail("rumours are one about the company and one about a person")
    if c.name != c.name.strip() or re.search(r"\s{2,}", c.name):
        fail("whitespace in the name")
    if c.name[:1] != c.name[:1].upper():
        fail("name does not start with a capital")
    return fails


def check_data() -> list[str]:
    """``checkData`` of the JS check."""
    fails: list[str] = []

    def fail(msg: str) -> None:
        fails.append(msg)

    if len(D.JOBS_BY_ID) != len(D.JOBS):
        fail("two jobs share an id")
    if len(D.TRADES_BY_ID) != len(D.TRADES):
        fail("two trades share an id")
    if len(D.TRADES) != 23:
        fail(f"expected 23 trades, found {len(D.TRADES)}")
    if sum(1 for t in D.TRADES if t.get("magic")) != 1:
        fail("exactly one trade should be flagged magic")
    for name, lst in (
        ("GENERAL_TRAITS", D.GENERAL_TRAITS),
        ("SECRETS", D.SECRETS),
        ("WANTS", D.WANTS),
        ("FEARS", D.FEARS),
        ("RUMOURS", D.RUMOURS),
    ):
        if len(lst) < 40:
            fail(f"{name} has {len(lst)}, needs 40")
        texts = [x if isinstance(x, str) else x["text"] for x in lst]
        if len(set(texts)) != len(texts):
            fail(f"{name} has a duplicate")
    if not any(r["about"] == "company" for r in D.RUMOURS) or not any(
        r["about"] == "person" for r in D.RUMOURS
    ):
        fail("rumours need both kinds")
    if len(set(D.GENERAL_TRAITS)) != len(D.GENERAL_TRAITS):
        fail("a general trait is repeated")

    for j in D.JOBS:
        if not j["trades"]:
            fail(f"{j['id']} works in no trade")
        if len(j["traits"]) < 4:
            fail(f"{j['id']} has fewer than four traits")
        if len(set(j["traits"])) != len(j["traits"]):
            fail(f"{j['id']} repeats a trait")
        if j["minSize"] not in D.SIZES:
            fail(f"{j['id']} has a bad minSize")
        if not 0 <= j["relativeChance"] <= 1:
            fail(f"{j['id']} has a bad relativeChance")
        for t in j["trades"]:
            if t not in D.TRADES_BY_ID:
                fail(f"{j['id']} lists unknown trade {t}")
        if len(set(j["trades"])) != len(j["trades"]):
            fail(f"{j['id']} lists a trade twice")
        for t in j.get("titles") or {}:
            if t not in j["trades"]:
                fail(f"{j['id']} has a title for {t}, which it does not work in")

    place_keys = ["river", "coast", "hills", "water"]
    fixed_keys = {
        "given",
        "given's",
        "surname",
        "surname2",
        "place",
        "town",
        *place_keys,
    }
    for t in D.TRADES:
        where = f"trade {t['id']}"
        if any(n not in D.NEEDS for n in t["needs"]):
            fail(f"{where} needs a place that NEEDS does not describe")
        if not t["sizes"]:
            fail(f"{where} has no sizes")
        for s in t["sizes"]:
            hc = t["headcount"].get(s) or []
            if not hc or not hc[0] or hc[1] < hc[0]:
                fail(f"{where} has no headcount for {s}")
                continue
            lo, hi = hc
            runner = D.JOBS_BY_ID.get(t["runBy"][s])
            if runner is None:
                fail(f"{where} {s}: runBy {t['runBy'][s]} is not a job")
                continue
            req = t["requires"].get(s) or []
            if any(i not in D.JOBS_BY_ID for i in req):
                fail(f"{where} {s}: a required job is not a job")
                continue
            jobs = [runner, *(D.JOBS_BY_ID[i] for i in req)]
            eligible = E.eligible_jobs(t["id"], s)
            for j in jobs:
                if j not in eligible:
                    fail(f"{where} {s}: {j['id']} is not eligible")
            tally: dict[str, int] = {}
            for j in jobs:
                tally[j["id"]] = tally.get(j["id"], 0) + 1
            for i, n in tally.items():
                if n > (D.JOBS_BY_ID[i].get("max") or 1):
                    fail(f"{where} {s}: {i} is required more often than its max")
            if len(jobs) > lo:
                fail(
                    f"{where} {s}: the runner and required jobs exceed the lowest headcount {lo}"
                )
            places = sum(j.get("max") or 1 for j in eligible)
            if places < hi:
                fail(f"{where} {s}: only {places} places for a headcount of {hi}")
            if len(eligible) < hi - 1:
                fail(
                    f"{where} {s}: only {len(eligible)} different jobs for a headcount of {hi}"
                )
            if not any(
                not n.get("sizes") or s in n["sizes"] for n in t["namePatterns"]
            ):
                fail(f"{where} {s} has no name pattern")
        for s in t["headcount"]:
            if s not in t["sizes"]:
                fail(f"{where} has a headcount for {s}, which it does not come in")
        if len(t["namePatterns"]) < 4:
            fail(f"{where} has fewer than four name patterns")
        if not any(
            re.search(r"\{(given|given's|surname)\}", n["p"]) for n in t["namePatterns"]
        ):
            fail(f"{where} has no pattern on the owner's name")
        if len(t["does"]) < 4:
            fail(f"{where} has fewer than four what-it-does lines")
        for n in t["namePatterns"]:
            if re.search(r"& (Sons|Daughters?)\b", n["p"]):
                fail(f"{where} has a gendered family name pattern: {n['p']} (D346)")
        bare = [re.sub(r"\{[^}]*\}", " ", line) for line in t["does"]]
        for a in range(len(bare)):
            for b in range(a + 1, len(bare)):
                if E.nearly_same(bare[a], bare[b]):
                    fail(
                        f"{where} has two what-it-does lines that say nearly the same: "
                        f"{t['does'][a]} | {t['does'][b]}"
                    )
        slots = re.findall(
            r"\{[a-z0-9']+\}",
            " ".join([*(n["p"] for n in t["namePatterns"]), *t["does"]]),
        )
        for raw in slots:
            k = raw[1:-1]
            base = re.sub(r"[0-9]+$", "", k)
            if k not in fixed_keys and base not in t["slotWords"]:
                fail(f"{where} uses {{{k}}} with no word list")
            if k in place_keys and k not in t["needs"]:
                fail(f"{where} uses {{{k}}} but does not need it")
        for k, words in t["slotWords"].items():
            if len(words) < 4:
                fail(f"{where} slotWords.{k} has fewer than four words")
        free = [
            line
            for line in t["does"]
            if not re.search(r"\{(river|coast|hills|water)\}", line)
        ]
        if len(free) < 2:
            fail(f"{where} has fewer than two lines that need no place")
    return fails
