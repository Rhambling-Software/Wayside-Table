"""What a draw must never land on (#1257), and the flow check.

Ported from the feedback site's names page: a famous character's name, a
famous inn or place, an example name printed in a rulebook, anything rude across
a join, and (for people) a word the tongue trips on.
"""

import re

#: The example names printed in the rulebooks, which a draw must never land on.
PUBLISHED = re.compile(
    r"^(akmenos|amnon|barakas|damakos|ekemon|iados|kairon|leucis|melech|mordai"
    r"|morthos|pelaios|skamos|therai|akta|anakis|bryseis|criella|damaia|kallista"
    r"|lerissa|makaria|nemeia|orianna|phelaia|rieta|arjhan|balasar|bharash|donaar"
    r"|ghesh|heskan|kriv|medrash|mehen|nadarr|pandjed|patrin|rhogar|shamash"
    r"|shedinn|tarhun|torinn|akra|biri|daar|farideh|harann|havilar|jheri|kava"
    r"|korinn|mishann|nala|perra|raiann|sora|surina|thava|uadjit|kepeshkmolik"
    r"|myastan|delmirev|nemmonis|norixius|kerrhylon|kimbatuul|turnuroth|yarjerit"
    r"|clethtinthiallor|daardendrian|drachedandion|fenkenkabradon|ophinshtalajiir"
    r"|prexijandilin|shestendeliath|verthisathurgiesh|linxakasendalor|meepo"
    r"|deekin|nualia|amiri|harsk|kyra|lem|lini|merisiel|seoni|valeros|ezren"
    r"|seelah|feiya|sajan)$",
    re.I,
)

#: Never offer a famous character's name.
FAMOUS = re.compile(
    r"^(frodo|bilbo|samwise|meriadoc|pippin|peregrin|gandalf|aragorn|boromir"
    r"|faramir|eowyn|legolas|elrond|galadriel|arwen|elendil|feanor|luthien"
    r"|thranduil|celeborn|earendil|glorfindel|haldir|finrod|idril|tauriel|elwing"
    r"|nimrodel|amroth|celebrian|gimli|thorin|balin|dwalin|bofur|bombur|gloin|oin"
    r"|dain|drizzt|elminster|tasslehoff|raistlin)\b",
    re.I,
)

#: Famous inns, ships and places from books and published settings.
FAMOUS_PLACE = re.compile(
    r"\b(prancing pony|green dragon|leaky cauldron|three broomsticks"
    r"|yawning portal|golden perch|ivy bush|mended drum|broken drum|elfsong"
    r"|hog'?s head|black pearl|flying dutchman|rivendell|mordor|gondor|rohan"
    r"|shire|neverwinter|waterdeep|baldur|candlekeep|absalom|golarion|sandpoint"
    r"|varisia|castle black|winterfell|king'?s landing|hogwarts|diagon"
    r"|dragonreach|whiterun|riften|solitude|ankh|unseen university|bree"
    r"|mirkwood|isengard|moria|erebor|dale|lonely mountain)\b",
    re.I,
)

_FAMOUS_ANY = re.compile(r"tinkerbell|baggins|gamgee|brandybuck", re.I)

# Each word on its own: inside a word, anything; as a whole word or a word's
# start, the short ones.
RUDE_IN = re.compile(
    r"(fuck|shit|cunt|piss|twat|wank|slut|whore|nazi|retard|bitch|bastard|sperm)",
    re.I,
)
RUDE_WORD = re.compile(
    r"^(cock|dick|tits?|anal|arse|ass|crap|damn|fag|nig|nigg\w*|kike|spic|chink"
    r"|coon|homo|rape|semen|cum|poo|turd|knob|prick|slag)$",
    re.I,
)
RUDE_START = re.compile(r"^(arse|anal|fag|nigg|kike|cunt|wank)", re.I)

_HARD_STOPS = re.compile(r"[bdgkpt][bdgkpt]|hh")
_RUNS = re.compile(r"[^aeiouy\s'-]{3,}")
_SAYS_AS_ONE = re.compile(r"th|sh|ch|ng|ck|st")
_EASY_RUN = re.compile(r"^(ndr|ldr|ntr|mbr|mbl|ndl|rdr|lfr|rtr|nkl)$")


def flows(word: str) -> bool:
    """Whether a word can be said aloud without tripping.

    Within a word, two hard stops side by side (the d|g of "Godgyth") or four
    consonants running trip the tongue; three running are fine only when they
    hold a pair we say as one sound (th, sh, ch, ng, ck, st) or are an easy run
    like ndr or mbl.
    """
    w = word.lower()
    if _HARD_STOPS.search(w.replace("ck", "k")):
        return False
    for run in _RUNS.findall(w):
        if len(run) > 3:
            return False
        if not (_SAYS_AS_ONE.search(run) or _EASY_RUN.match(run)):
            return False
    return True


def ok(name: str | None, kind: str | None = None) -> bool:
    """Whether a drawn name may be offered.

    *kind* is the style's kind of word; a ``"person"`` is also held to the flow
    check and may not be a rulebook's example name.
    """
    if not name:
        return False
    if FAMOUS.search(name) or FAMOUS_PLACE.search(name) or _FAMOUS_ANY.search(name):
        return False
    if kind == "person":
        words = [w for w in re.split(r"[\s-]+", name)]
        if not all(flows(w) for w in words):
            return False
        if any(PUBLISHED.search(w) for w in words):
            return False
    return all(
        not (RUDE_IN.search(w) or RUDE_WORD.search(w) or RUDE_START.search(w))
        for w in re.split(r"[\s'-]+", name)
    )
