"""What a recognizer invents, and the names it misspells.

Part of what was one file, ``audio_service.py`` (#1669).
"""

from collections.abc import Collection, Iterable, Sequence
from dataclasses import dataclass
import re
import unicodedata


# ── Hallucination filtering (#569) ────────────────────────────────────────────
#
# Whisper writes text for audio that has no speech in it. VAD trimming reduces
# how often that happens but cannot remove it: a span bounded by silence at
# -45 dB still contains breath, keyboard noise and room tone, and the decoder is
# obliged to emit *something* for whatever it is handed. What it emits is
# recognisable — it is the training set showing through. A real six-speaker
# session stored 1,778 segments of which 143 were not speech: 41 caption credits
# ("Sous-titrage ST' 501", "Closed Captioning by …", "Red Bee Media"), 78 bare
# "Thank you.", 24 lone dots, and single terms echoed straight back out of the
# vocabulary prompt.
#
# They are not free. Each costs tokens in a context this pipeline already has to
# window (#331, #423), the beat extractor cites them as evidence, and a
# summariser reading "Thank you." eighty times will write about how polite
# everyone was.
#
# ## Why a deterministic filter and not a model
#
# Because the failure is deterministic. These phrases are a small closed set that
# comes out of Whisper verbatim, and matching them exactly is a claim that can be
# read, reviewed and tested. A classifier would be a second thing to be wrong —
# unreviewably, about text that is already gone.
#
# ## The bias, stated once
#
# Every rule is whole-segment: a line goes only when the *entire* utterance is
# the artefact. "Thank you." goes; "Thank you, Kira, that was genuinely heroic"
# stays, because that is not the shape Whisper produces on silence. So the cost
# of a false positive is one contentless line, which is what lets the rules be
# exact rather than clever.
#
# The one rule with a real edge is the prompt echo: the vocabulary list handed to
# the ASR (#355) comes back out of it on quiet audio, so a segment that is
# exactly one campaign term is almost always the prompt talking. Almost — a
# *person's* name alone is plausible speech ("Wilhelmina?"), where "Office of
# Prophetic Fulfillment" alone is not. Hence the *people* allow-list, and hence a
# caller that cannot resolve one disabling the rule instead of running it blind.
#
# Nothing here is ever logged with its text. Counts only — the module docstring's
# rule, and why :class:`DroppedSegment` carries a reason code and not a message.

#: Reason codes. Stable strings: they are counted per run and stored (see
#: ``SummarisationRecord.hallucination_drops``), so renaming one silently
#: rewrites what an older run is understood to have said.
DROP_ARTEFACT = "artefact"
DROP_REPETITION = "repetition"
DROP_PROMPT_ECHO = "prompt_echo"
DROP_SCRIPT_MISMATCH = "script_mismatch"
DROP_NO_SPEECH = "no_speech"

#: Whole-segment matches, on the punctuation-free key (see :func:`_drop_key`).
#: "S.T." and "S.T.T." are Whisper's abbreviation of the caption-house credits
#: below; "Outro" is a video chapter marker. All three arrived as complete
#: segments, on several speakers, in the session that motivated this.
#: The Japanese sign-off is here too, and needs no pinned language to catch it.
#: It is the single most reported Whisper hallucination there is, it appears on
#: English audio, and the script rule below cannot help a campaign that has not
#: told us what it speaks — which is the default.
_ARTEFACT_KEYS = frozenset(
    {
        "st",
        "stt",
        "outro",
        "ご視聴ありがとうございました",
        "ご視聴ありがとうございます",
    }
)

#: Prefixes of the same key. A caption credit carries a varying tail — a number,
#: a broadcaster, a volunteer's name — so the family is matched by its head.
#:
#: Only entries no sentence could *begin* with belong here. "Thanks for watching"
#: is deliberately not one of them: "Thanks for watching my back there" is a real
#: thing to say at a table, so it is an anchored pattern below instead.
_ARTEFACT_PREFIXES = (
    "soustitrage",  # "Sous-titrage ST' 501"
    "soustitres",
    "closedcaption",  # "Closed Captioning by …", "Closed Captions", bare
    "subtitlesby",
    "subtitlingby",
    "subtitledby",
    "redbeemedia",
    "societeradiocanada",
    "sociétéradiocanada",  # casefolding keeps accents; both spellings occur
)

#: The families that need more than a prefix.
_ARTEFACT_PATTERNS = (
    # "Thank you." and any run of it — the commonest artefact there is. A bare
    # thank-you is dropped even though a person could have said one: it carries
    # no session information either way, and it was 78 of 1,778 segments.
    re.compile(r"^(?:thankyou|thanks)+$"),
    re.compile(r"^thankyou(?:verymuch|somuch)$"),
    # Anchored, with only the tails Whisper actually emits — see the note above
    # ``_ARTEFACT_PREFIXES``.
    re.compile(r"^thanksforwatching(?:everyone|this|thevideo|thisvideo)?$"),
    # "Subtitles by the Amara.org community" — the substring is the signature.
    re.compile(r"amaraorg"),
)

#: Repeats of one token before a segment reads as a decoder loop rather than as
#: speech. Six, so "Bark, bark, bark." — a GM voicing a dog — is nowhere near it.
_REPETITION_MIN_TOKENS = 6

#: Languages written in Latin script, from ``language_service.ALIGNABLE_LANGUAGES``.
#:
#: An allow-list, not "everything except the non-Latin ones", because the two
#: fail in opposite directions. A language missing from this set turns the script
#: rule *off* for that campaign; a language wrongly *in* it would drop every
#: segment of a session recorded in its own script. The second is unrecoverable,
#: so the set is enumerated and a code this build does not know is left alone.
_LATIN_SCRIPT_LANGUAGES = frozenset(
    "en fr de es it nl pt cs pl hu fi tr da vi ca no nn sk sl hr ro eu gl lv tl".split()
)

#: Share of a segment's letters that must be Latin to survive the script rule.
#: A half is deliberately generous: a Latin-script line quoting a foreign word
#: keeps its majority, while the artefact shape — a segment that is *only* CJK,
#: Cyrillic or Arabic — has no Latin letters at all.
_MIN_LATIN_LETTER_SHARE = 0.5

#: Thresholds for the optional confidence signal. Both scores must be present,
#: both past their threshold, and the segment short, before scores alone drop
#: anything: a genuinely quiet utterance also scores badly, and this must not
#: become the rule that eats the shy player (#343).
#:
#: Nothing populates these keys today — :func:`transcribe_track` deliberately
#: drops per-segment confidence on the way into the dict, because no reader could
#: compare a local alignment score against a managed API's logprob. The rule is
#: here because #569 asks for it as an optional signal, and so a provider that
#: does carry them (OpenAI's ``verbose_json``) needs no change here to be used.
_NO_SPEECH_PROB_MIN = 0.9
_AVG_LOGPROB_MAX = -1.0
_NO_SPEECH_MAX_TOKENS = 4

_NON_WORD_RE = re.compile(r"[\W_]+", re.UNICODE)


@dataclass(frozen=True)
class DroppedSegment:
    """One segment the filter removed, and which rule removed it.

    The segment is carried unmodified — the same dict the transcriber produced —
    so a caller can count, group or (in a test) inspect it without the filter
    deciding in advance what a caller will want. *reason* is one of the ``DROP_*``
    codes and never a sentence: the counts in the log line and on the run record
    are derived from these, and neither may contain transcript text.
    """

    segment: dict
    reason: str


def _drop_key(text: str) -> str:
    """*text* reduced to the form the artefact list is written in.

    Case-folded with every non-alphanumeric character removed, so one entry covers
    every way Whisper punctuates the same credit: "Sous-titrage ST' 501", "sous
    titrage ST 501" and "Sous-Titrage: ST 501" are one key. Letters outside ASCII
    survive — ``\\w`` is Unicode-aware — which is what lets "Société Radio-Canada"
    be matched as itself and leaves the script rule as the only thing that judges
    a segment by its alphabet.
    """
    return _NON_WORD_RE.sub("", text.casefold())


def _drop_tokens(text: str) -> list[str]:
    """*text* as case-folded, punctuation-free words.

    The rules that count repeats need the word boundaries the key throws away.
    Punctuation becomes a space rather than nothing, so "Thank you.Thank you" is
    four words and not one.
    """
    return _NON_WORD_RE.sub(" ", text.casefold()).split()


def _is_known_artefact(key: str) -> bool:
    """True for the caption credits, the thank-yous and the chapter markers."""
    if key in _ARTEFACT_KEYS or key.startswith(_ARTEFACT_PREFIXES):
        return True
    return any(pattern.search(key) for pattern in _ARTEFACT_PATTERNS)


def _is_repetition_loop(tokens: list[str]) -> bool:
    """True when the segment is one token, repeated, and nothing else."""
    return len(tokens) >= _REPETITION_MIN_TOKENS and len(set(tokens)) == 1


def _repeated_units(tokens: list[str]) -> list[str]:
    """Every phrase *tokens* is a whole number of repetitions of.

    ``["the", "miller", "the", "miller"]`` yields ``"the miller"`` and ``"the
    miller the miller"`` — the unit and the whole. Derived from the segment rather
    than by scanning the vocabulary for each candidate, so the cost does not grow
    with the term list, and so "The Miller, The Miller" is recognised as the same
    echo as "The Miller".
    """
    total = len(tokens)
    units = []
    for size in range(1, total + 1):
        if total % size:
            continue
        if tokens == tokens[:size] * (total // size):
            units.append(" ".join(tokens[:size]))
    return units


#: Longest piece of a term that still reads as an echo rather than as speech.
#: Two, because "Prophetic Fulfillment" alone is not something anybody says and
#: a three-word run is most of a short term anyway — the whole-term rule has it.
_ECHO_FRAGMENT_MAX_TOKENS = 2

#: How much of a word has to be there before a fragment counts. A long word is
#: distinctive on its own; a short one has to have been capitalised in the term
#: to qualify, which is what separates "Office" from "of".
_ECHO_FRAGMENT_MIN_LETTERS = 5
_ECHO_FRAGMENT_MIN_CAPITALISED = 4


def _echo_fragments(terms: Iterable[str]) -> set[str]:
    """One- and two-word pieces of *terms* distinctive enough to be an echo (#576).

    The whole-term rule missed most of what the prompt actually gives back.
    Whisper regurgitates a *piece*: on the session that motivated this, the
    survivors were "Fulfillment" (the last word of *Office of Prophetic
    Fulfillment*), "Mimic" and "Mimic's" (the head of *Mimic's Slime*) — each
    alone on a line, several times, across different speakers, on near-silent
    audio.

    A token qualifies on length, or on having been capitalised in the term if it
    is at least ``_ECHO_FRAGMENT_MIN_CAPITALISED`` long. Both bars exist to keep
    the function words out: "of" is neither, so no fragment containing it is
    ever built, and "s" — what normalisation leaves of a possessive — is short
    enough to fail even though *Mimic's* is capitalised.

    **The accepted cost.** A fragment that is also an ordinary word ("Office")
    is dropped when it is the entire segment, so a player who says just that
    loses a one-word line. That is the module's standing trade, stated at the
    top of this section: a false positive costs one contentless line, which is
    what lets the rules be exact instead of clever. Keeping it would mean
    shipping a dictionary to ask whether a word is ordinary, and being wrong
    about that in a way nobody could review.
    """
    fragments: set[str] = set()
    for term in terms:
        marked: list[tuple[str, bool]] = []
        for raw_word in term.split():
            capitalised = raw_word[:1].isupper()
            for token in _drop_tokens(raw_word):
                significant = len(token) >= _ECHO_FRAGMENT_MIN_LETTERS or (
                    capitalised and len(token) >= _ECHO_FRAGMENT_MIN_CAPITALISED
                )
                marked.append((token, significant))

        for start in range(len(marked)):
            run: list[str] = []
            for token, significant in marked[start : start + _ECHO_FRAGMENT_MAX_TOKENS]:
                if not significant:
                    break
                run.append(token)
                fragments.add(" ".join(run))
    return fragments


def _echo_core(tokens: list[str]) -> list[str]:
    """*tokens* without the single-letter remnants normalisation leaves behind.

    "Mimic's" arrives as ``["mimic", "s"]``; the "s" is punctuation's ghost, not
    a word, and matching would fail on it. Dropping single-letter tokens is
    safe here because the result is only ever compared against a fragment set.
    """
    return [token for token in tokens if len(token) > 1]


def _is_echo_fragment(tokens: list[str], fragments: set[str]) -> bool:
    """True when the whole segment is a distinctive piece of a vocabulary term."""
    core = _echo_core(tokens)
    if not core or len(core) > _ECHO_FRAGMENT_MAX_TOKENS:
        return False
    return " ".join(core) in fragments


#: Words that end a list item but never a name: "Office of" is not a term.
_LIST_STOPWORDS = frozenset(
    {"of", "the", "a", "an", "and", "to", "in", "on", "at", "for", "s"}
)

_LIST_SPLIT_RE = re.compile(r"[,;]|&|\band\b", re.IGNORECASE)


def _term_index(terms: Iterable[str]) -> dict[tuple, list[str]]:
    """Terms by (word count, every word but the last) -> their last words.

    So a list item can match a term whose last word it bends ("Camp
    Timberwolves" for *Camp Timberwolf*, "Skraggs" for *Skragg*) without the
    cost growing with the term list.
    """
    index: dict[tuple, list[str]] = {}
    for term in terms:
        tokens = _echo_core(_drop_tokens(term))
        if tokens:
            index.setdefault((len(tokens), tuple(tokens[:-1])), []).append(tokens[-1])
    return index


def _matches_term(tokens: list[str], index: dict[tuple, list[str]]) -> bool:
    """True when *tokens* are a term, allowing the last word a plural ending."""
    for last in index.get((len(tokens), tuple(tokens[:-1])), ()):
        word = tokens[-1]
        shared = 0
        for a, b in zip(word, last):
            if a != b:
                break
            shared += 1
        if word == last or (shared >= 4 and shared >= len(last) - 1):
            return True
    return False


def _term_prefixes(terms: Iterable[str]) -> set[str]:
    """Leading runs of two or more words of each term, ending on a real word.

    The echo cut off mid-term: "Office of Prophetic" for *Office of Prophetic
    Fulfillment*, "Dying Tree" for *Charcoal Drawing of a Dying Tree*'s
    neighbour *Dying tree symbol*. "Office of" is not one: a run ending on a
    function word is not a name.
    """
    prefixes: set[str] = set()
    for term in terms:
        tokens = _echo_core(_drop_tokens(term))
        for end in range(2, len(tokens)):
            if tokens[end - 1] not in _LIST_STOPWORDS:
                prefixes.add(" ".join(tokens[:end]))
    return prefixes


def _is_list_echo(
    text: str,
    all_terms: dict[tuple, list[str]],
    non_person_terms: dict[tuple, list[str]],
    term_prefixes: set[str],
    fragments: set[str],
) -> bool:
    """True when the segment is nothing but campaign terms, listed (#1383).

    The prompt comes back as a *list*: "Dying tree symbol, Camp Timberwolves,"
    or "The Miller, Skragg." or "and Coming of Page, Office of Prophetic" —
    several different terms, or pieces of them, joined by commas or "and", on
    a second or two of crosstalk. Every rule above judges one term at a time,
    so none fired; the owner found nine such lines in one session (2026-11-11).

    The segment is cut on commas, semicolons, "&" and the word "and". It is an
    echo when every piece is a term (any term, a person's name included, with
    a plural allowed on its last word), a leading run of two or more words of
    a non-person term, or one of the fragments above, *and* it reads as a
    list: two or more pieces, or a dangling "and" or comma, or a single piece
    of two or more words that is a non-person term or its leading run ("Dying
    Tree."). A person's name alone is still speech, as the allow-list says;
    two names and nothing else is the prompt.
    """
    raw_pieces = _LIST_SPLIT_RE.split(text)
    pieces = [core for raw in raw_pieces if (core := _echo_core(_drop_tokens(raw)))]
    if not pieces:
        return False
    stripped = text.strip()
    dangling = bool(re.match(r"(?i)and\b", stripped)) or stripped.endswith(",")
    for core in pieces:
        key = " ".join(core)
        if not (
            _matches_term(core, all_terms) or key in term_prefixes or key in fragments
        ):
            return False
    if len(pieces) >= 2 or dangling:
        return True
    only = pieces[0]
    if len(only) < 2:
        return False
    # Alone, only a non-person term (or its leading run) is the prompt: "The
    # Miller." by itself is a name somebody can say.
    return " ".join(only) in term_prefixes or _matches_term(only, non_person_terms)


def _is_repeated_person(tokens: list[str], people_keys: set[str]) -> bool:
    """True when the segment is one person's name, said twice or more, alone (#576).

    A person's name alone is plausible speech, which is the whole point of the
    allow-list — but "The Miller, The Miller" is the prompt talking. A real
    speaker repeating a name is possible and rare; the doubled form with nothing
    else around it is the echo's signature, so the repeat is what is judged and
    the single form is left alone.
    """
    if not people_keys:
        return False
    for unit in _repeated_units(tokens):
        if len(unit.split()) < len(tokens) and unit in people_keys:
            return True
    return False


def _latin_letter_share(text: str) -> float | None:
    """Fraction of *text*'s letters written in Latin script, or None if it has none.

    None is "this segment has no letters", which is not "its letters are foreign"
    — a segment of digits or punctuation is judged by the other rules. The test is
    the character's Unicode name rather than a codepoint range, so every
    Latin-extended letter counts as Latin: Icelandic "á", "é" and "þ" are the same
    script as "a", and a rule that read them as foreign would delete somebody's
    language.
    """
    letters = [ch for ch in text if ch.isalpha()]
    if not letters:
        return None
    latin = sum(1 for ch in letters if unicodedata.name(ch, "").startswith("LATIN "))
    return latin / len(letters)


def _confidence_says_silence(segment: dict, tokens: list[str]) -> bool:
    """True when the provider's own scores say this short segment is silence.

    Abstains unless both scores are present, both are past their threshold, and
    the segment is short. Corroboration for the shapes above, never the sole
    reason a line is removed.
    """
    prob = segment.get("no_speech_prob")
    logprob = segment.get("avg_logprob")
    if prob is None or logprob is None:
        return False
    if len(tokens) > _NO_SPEECH_MAX_TOKENS:
        return False
    return float(prob) >= _NO_SPEECH_PROB_MIN and float(logprob) <= _AVG_LOGPROB_MAX


def drop_hallucinations(
    segments: list[dict],
    *,
    language: str | None = None,
    vocabulary: Sequence[str] = (),
    people: Collection[str] = (),
) -> tuple[list[dict], list[DroppedSegment]]:
    """Split *segments* into the ones that are speech and the ones that are not.

    Pure: no model, no network, no database, no clock, and *segments* is not
    mutated — both returned lists hold the dicts that came in. Applied to the flat
    segment list after transcription and before the duration guard and the merge,
    so everything downstream (the merged transcript, the stored segment rows, beat
    evidence, highlights) sees one filtered set rather than each deciding for
    itself.

    Segment dicts are the shape :func:`merge_attributed_transcript` documents:
    ``start``, ``end``, ``text``, ``speaker``, optionally ``track_owner_id`` and
    ``words``, and optionally a provider's ``no_speech_prob`` / ``avg_logprob``.

    *language* is the campaign's pinned transcription language (#419), never a
    detected one. The script rule needs a language somebody *asserted*: guessing
    from the audio is what produced "Icelandic" from three seconds of English
    (#347), and acting on that guess here would delete the session.

    *vocabulary* is the exact term list this run sent to the ASR (#355), and
    *people* the character and NPC names among the campaign's nouns. A term is
    only read as a prompt echo when it is not a person's name; pass an empty
    *vocabulary* to disable that rule, which is what a caller that cannot resolve
    *people* should do.

    Returns ``(kept, dropped)``, each in the order it arrived. ``dropped`` carries
    the rule that fired, for the counts on the run record — see
    :func:`hallucination_drop_counts`.
    """
    latin_expected = (language or "").strip().lower() in _LATIN_SCRIPT_LANGUAGES
    people_keys = {" ".join(_drop_tokens(name)) for name in people}
    people_keys.discard("")
    non_person_terms = [
        term
        for term in vocabulary
        if (key := " ".join(_drop_tokens(term))) and key not in people_keys
    ]
    echoes = {" ".join(_drop_tokens(term)) for term in non_person_terms}
    # Pieces of those same terms (#576). Built from the non-person list for the
    # same reason the whole-term set is: a fragment of a person's name ("Viq")
    # is plausible speech, and the allow-list is what says so.
    fragments = _echo_fragments(non_person_terms) if echoes else set()
    # Every term, a person's name included, for the list rule (#1383): two
    # names and nothing else is the prompt even though one name alone is not.
    all_terms = _term_index(vocabulary) if vocabulary else {}
    term_prefixes = _term_prefixes(non_person_terms) if echoes else set()
    non_person_index = _term_index(non_person_terms) if echoes else {}

    kept: list[dict] = []
    dropped: list[DroppedSegment] = []
    for segment in segments:
        text = str(segment.get("text") or "")
        key = _drop_key(text)
        tokens = _drop_tokens(text)

        reason = None
        if not key:
            # Nothing but punctuation or whitespace: the lone "." case, and the
            # empty segment a provider can emit for a span of pure silence.
            reason = DROP_ARTEFACT
        elif _is_known_artefact(key):
            reason = DROP_ARTEFACT
        elif _is_repetition_loop(tokens):
            reason = DROP_REPETITION
        elif echoes and any(unit in echoes for unit in _repeated_units(tokens)):
            reason = DROP_PROMPT_ECHO
        elif fragments and _is_echo_fragment(tokens, fragments):
            reason = DROP_PROMPT_ECHO
        elif _is_repeated_person(tokens, people_keys):
            reason = DROP_PROMPT_ECHO
        elif all_terms and _is_list_echo(
            text, all_terms, non_person_index, term_prefixes, fragments
        ):
            reason = DROP_PROMPT_ECHO
        elif latin_expected:
            share = _latin_letter_share(text)
            if share is not None and share < _MIN_LATIN_LETTER_SHARE:
                reason = DROP_SCRIPT_MISMATCH
        if reason is None and _confidence_says_silence(segment, tokens):
            reason = DROP_NO_SPEECH

        if reason is None:
            kept.append(segment)
        else:
            dropped.append(DroppedSegment(segment=segment, reason=reason))
    return kept, dropped


def hallucination_drop_counts(dropped: list[DroppedSegment]) -> dict[str, int]:
    """``{reason: count}`` for *dropped* — what is stored on the run.

    A rule that dropped nothing is absent rather than zero, so the stored dict
    says which rules actually fired. An empty dict is the meaningful claim that
    the filter ran and removed nothing, which is not the ``NULL`` carried by a run
    made before the filter existed.
    """
    counts: dict[str, int] = {}
    for drop in dropped:
        counts[drop.reason] = counts.get(drop.reason, 0) + 1
    return counts


def hallucination_drops_by_speaker(dropped: list[DroppedSegment]) -> dict[str, int]:
    """``{speaker label: count}`` for *dropped* — what is logged.

    Per track as well as in total because the two answer different questions: a
    handful spread evenly is Whisper on room tone, while forty on one track is a
    microphone or a client that wants looking at.
    """
    counts: dict[str, int] = {}
    for drop in dropped:
        label = str(drop.segment.get("speaker") or "?")
        counts[label] = counts.get(label, 0) + 1
    return counts


# ── Names the transcriber gets wrong (#579) ───────────────────────────────────
#
# A GM lists what a character's name is heard as, and whole-word matches are
# snapped to the real name. Deterministic and stated by a person, because the
# alternative was tried: the campaign's vocabulary went to Whisper as an
# initial_prompt *and* as hotwords (#355, #577) and "Viq" still came back as
# Vic/Vick/Nick in all 22 mentions of one session. A decoder will not overturn a
# common English word the audio genuinely matches, and no amount of biasing asks
# it to.
#
# It matters twice over. The transcript reads wrong — and
# ``beat_service.validate_beats`` checks a beat's actor against the speaker
# labels and character names, so a line that says "Vic" cannot support a beat
# about Viq, and the beat is discarded as unsupported.


def snap_names(
    segments: list[dict],
    aliases: dict[str, str],
) -> tuple[list[dict], dict[str, int]]:
    """Rewrite *segments* so misheard names read as the real ones.

    *aliases* maps one misspelling to the canonical name it stands for —
    ``{"Vic": "Viq", "Vick": "Viq", "Adani": "Idani"}``. Built by
    ``vocabulary_service.build_alias_map`` from the campaign's characters, which
    is also where an alias that would collide with a real name is thrown out.

    Pure: no model, no network, no database, no clock, and *segments* is not
    mutated — every returned dict is a new one, in the order it arrived. Applied
    to the flat segment list after the hallucination filter and before the
    merge, so the transcript, the stored segment rows, beat evidence and
    highlights all see one corrected set. Deliberately *after* the filter: a
    snapped name can be a term this run sent to the ASR, and the filter's
    prompt-echo rule would then read a corrected one-word line as an echo of its
    own prompt and delete it.

    Every track is rewritten, not only the speaker's own: players say each
    other's characters' names constantly, and the mention that matters most for
    a beat is usually somebody else's.

    Matching is by whole word and ignores case. The word boundaries are
    ``(?<!\\w)`` / ``(?!\\w)`` rather than ``\\b`` so that they behave the same
    for an alias with punctuation in it, and so the possessive falls out for
    free: "Vic's" snaps to "Viq's" because an apostrophe is not a word
    character, while "Victor" is untouched because "t" is. Longer aliases are
    tried first, so an alias that contains another wins. Everything around the
    match — punctuation, spacing, the rest of the sentence — is preserved, and
    the replacement is the canonical spelling exactly, because a name has one
    correct spelling and inferring a different capitalisation from the position
    in the sentence is how "Viq" became "Vic" in the first place.

    ``words`` entries are rewritten too when a provider returned them, text
    only: their ``start``/``end`` are measured or estimated timings and a
    spelling correction says nothing about either. A multi-word alias will not
    match a single-word entry, which is accepted — the word list anchors
    highlights, and the segment text is what is read.

    Returns ``(snapped, counts)`` where *counts* is ``{canonical name: how many
    mentions were corrected}``, keyed by name because the question a reader has
    is "how wrong was this session about Viq". A name that needed no correction
    is absent rather than zero, and only a match that actually changed the text
    is counted, so the number never claims work that was not done. Words are not
    counted: they carry the same mentions as the segment text and would double
    every figure.
    """
    if not aliases or not segments:
        return [dict(segment) for segment in segments], {}

    # Longest first so "Vic Toria" wins over "Vic": Python's alternation takes
    # the first branch that matches at a position, not the longest, so the order
    # of this list *is* the rule. Ties broken by casefold for a stable pattern.
    ordered = sorted(aliases, key=lambda alias: (-len(alias), alias.casefold()))
    canonical = [aliases[alias] for alias in ordered]
    pattern = re.compile(
        r"(?<!\w)(?:"
        + "|".join(f"({re.escape(alias)})" for alias in ordered)
        + r")(?!\w)",
        re.IGNORECASE,
    )

    counts: dict[str, int] = {}

    def _replacement(match: re.Match, *, counted: bool) -> str:
        # Which alternative matched, rather than a lookup keyed on the matched
        # text: case-insensitive matching and casefold() do not agree for every
        # alphabet, and a name is not the place to find that out.
        name = canonical[(match.lastindex or 1) - 1]
        if match.group(0) == name:
            return name
        if counted:
            counts[name] = counts.get(name, 0) + 1
        return name

    def _snap(text: str, *, counted: bool) -> str:
        return pattern.sub(lambda m: _replacement(m, counted=counted), text)

    snapped: list[dict] = []
    for segment in segments:
        new = dict(segment)
        text = new.get("text")
        if isinstance(text, str) and text:
            new["text"] = _snap(text, counted=True)
        words = new.get("words")
        if isinstance(words, list) and words:
            new["words"] = [
                dict(word, text=_snap(word["text"], counted=False))
                if isinstance(word, dict) and isinstance(word.get("text"), str)
                else word
                for word in words
            ]
        snapped.append(new)
    return snapped, counts
