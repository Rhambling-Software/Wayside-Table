"""Whisper's inventions about silence do not reach the transcript (#569).

Three layers, for three separate claims:

1. **The rules** — ``drop_hallucinations`` is pure, so every rule is asserted
   directly on segment lists rather than inferred from a pipeline run. The
   fixtures are Whisper *artefacts* (the exact strings a real session stored) and
   invented table talk; no line here is anybody's speech.
2. **The allow-list** — which of the campaign's own nouns name a person, against
   a real campaign. This is what stops the prompt-echo rule eating "Wilhelmina?",
   and it is the one rule in the filter that could remove real speech.
3. **The seam** — one run through ``process_audio``, showing the junk is gone
   from the merged transcript and that the count reached the run record.

The keeps matter more than the drops. A filter that deletes an artefact is
useful; one that deletes "Yes." has broken the product, and short lines are
exactly what a table says.
"""

import json
import types
import uuid

import pytest

from app.models.campaign import Campaign
from app.models.campaign_character import CampaignCharacter
from app.models.lore_entry import LoreEntry, LoreEntryAlias, LoreType
from app.models.npc import NPC
from app.models.session import (
    AudioProcessingStatus,
    SchedulingMode,
    Session,
    SessionStatus,
)
from app.models.user import User
from app.services import session_beat_service
from app.services.summary_writer import SummarisationRecord
from app.services.transcript_assembly import merge_attributed_transcript
from app.services.transcript_filter import (
    DROP_ARTEFACT,
    DROP_NO_SPEECH,
    DROP_PROMPT_ECHO,
    DROP_REPETITION,
    DROP_SCRIPT_MISMATCH,
    drop_hallucinations,
    hallucination_drop_counts,
    hallucination_drops_by_speaker,
)
from app.services.speaker_service import GM_LABEL, SpeakerIdentity
from app.tasks.recording_tasks import _persist_summarisation_run, resolve_person_names
from tests.fake_redis import install_fake_redis


def _seg(text, *, start=10.0, speaker="Kira", owner="222", **extra):
    """One segment in the shape ``merge_attributed_transcript`` documents."""
    return {
        "start": start,
        "end": start + 2.0,
        "text": text,
        "speaker": speaker,
        "track_owner_id": owner,
        **extra,
    }


def _texts(segments):
    return [s["text"] for s in segments]


def _reasons(dropped):
    return [d.reason for d in dropped]


# ── 1. The rules ──────────────────────────────────────────────────────────────

#: Verbatim from the session that motivated #569 — 41 caption credits across six
#: speakers, produced by large-v3-turbo on stretches with no speech in them.
CAPTION_CREDITS = [
    "Sous-titrage ST' 501",
    "Sous-titrage: ST' 501",
    "Sous-titrage Société Radio-Canada",
    "Société Radio-Canada",
    "Closed Captioning by Red Bee Media",
    "Closed Captions by ...",
    "Subtitles by the Amara.org community",
    "Red Bee Media",
    "S.T.",
    "S.T.T.",
    "Outro",
    "Thanks for watching!",
    # No pinned language needed for this one: it is the most reported Whisper
    # hallucination there is, it lands on English audio, and most campaigns leave
    # the language unset so the script rule cannot be the thing that catches it.
    "ご視聴ありがとうございました",
]


@pytest.mark.parametrize("text", CAPTION_CREDITS)
def test_a_caption_credit_is_dropped(text):
    """The training set showing through, matched as the whole segment."""
    kept, dropped = drop_hallucinations([_seg(text)])

    assert kept == []
    assert _reasons(dropped) == [DROP_ARTEFACT]


@pytest.mark.parametrize(
    "text",
    [
        "Thank you.",
        "Thank you. Thank you.",
        "Thank you. Thank you. Thank you.",
        "thank you",
        "Thanks.",
        "Thank you very much.",
    ],
)
def test_a_bare_thank_you_is_dropped(text):
    """78 of 1,778 segments in one session.

    A person could have said any of these, which is why the rule is
    whole-segment: what is lost is a line carrying no session information, and
    the alternative is a summariser writing about how polite everyone was.
    """
    kept, dropped = drop_hallucinations([_seg(text)])

    assert kept == []
    assert _reasons(dropped) == [DROP_ARTEFACT]


@pytest.mark.parametrize("text", [".", "...", "…", " . . . ", "-", "—", "", "   "])
def test_a_segment_with_no_letters_or_digits_at_all_is_dropped(text):
    """24 lone dots in one session, plus the empty segment some providers emit."""
    kept, dropped = drop_hallucinations([_seg(text)])

    assert kept == []
    assert _reasons(dropped) == [DROP_ARTEFACT]


@pytest.mark.parametrize(
    "text",
    [
        "Yes.",
        "Okay.",
        "Bark, bark, bark.",
        "Mmmmm.",
        "No — wait.",
        "Thank you, Kira, that was genuinely heroic.",
        "I said thank you and I meant it.",
        "Roll it. 17.",
        "42",
    ],
)
def test_an_ordinary_short_line_survives(text):
    """The half of this that matters.

    Every one of these is a whole utterance at a table, several of them are one
    word, and one of them is the GM voicing a dog. A filter that took any of them
    would be worse than no filter: the artefacts cost tokens, and this costs the
    session.
    """
    kept, dropped = drop_hallucinations([_seg(text)])

    assert _texts(kept) == [text]
    assert dropped == []


def test_an_icelandic_line_survives_a_latin_campaign():
    """Latin-extended is Latin.

    The script rule tests the Unicode *name* of each letter rather than a
    codepoint range precisely so this holds: "á", "é" and "þ" are the same script
    as "a", and a rule that read them as foreign would delete somebody's
    language rather than a hallucination.
    """
    line = "Hann sagði að þetta væri áhugavert og ég hló."
    kept, dropped = drop_hallucinations([_seg(line)], language="is")

    assert _texts(kept) == [line]
    assert dropped == []


@pytest.mark.parametrize(
    "text",
    [
        "Okay. Okay. Okay. Okay. Okay. Okay.",
        "no no no no no no no",
        "Hey, hey, hey, hey, hey, hey!",
    ],
)
def test_a_repetition_loop_is_dropped(text):
    kept, dropped = drop_hallucinations([_seg(text)])

    assert kept == []
    assert _reasons(dropped) == [DROP_REPETITION]


def test_five_repeats_are_still_speech():
    """The boundary, asserted from the safe side.

    Six is the threshold because a person can say a word five times and mean it;
    a decoder that has lost the plot does not stop at six.
    """
    text = "Go, go, go, go, go!"
    kept, dropped = drop_hallucinations([_seg(text)])

    assert _texts(kept) == [text]
    assert dropped == []


def test_a_repeated_phrase_of_two_words_is_not_a_loop_on_its_own():
    """Rule 2 is about one token, deliberately.

    "It knows. It knows." is a real thing to say twice, and phrase repetition is
    only treated as a hallucination when the phrase is also a term the model was
    handed in its prompt — which is the echo rule, and which needs the
    vocabulary to fire.
    """
    text = "It knows. It knows."
    kept, dropped = drop_hallucinations([_seg(text)])

    assert _texts(kept) == [text]
    assert dropped == []


@pytest.mark.parametrize(
    "text",
    [
        "Спасибо за просмотр",
        "字幕",
        "شكرا للمشاهدة",
        "여기서 뭐 하는 거야",
    ],
)
def test_a_foreign_script_segment_is_dropped_when_the_campaign_pinned_latin(text):
    kept, dropped = drop_hallucinations([_seg(text)], language="en")

    assert kept == []
    assert _reasons(dropped) == [DROP_SCRIPT_MISMATCH]


def test_the_script_rule_is_off_when_no_language_was_pinned():
    """Unset means "detect", and a detected language is not evidence (#347).

    Acting on a guess here would not degrade a transcript, it would delete one:
    three seconds of English were once detected as Icelandic, and the same class
    of guess applied to this rule takes out every segment of the session.

    A named artefact is still named — "ご視聴ありがとうございました" goes whatever
    the language is — but *unrecognised* foreign text survives, because with no
    pinned language there is nothing to call it foreign to.
    """
    text = "これは日本語の文です"
    kept, dropped = drop_hallucinations([_seg(text)], language=None)

    assert _texts(kept) == [text]
    assert dropped == []


def test_a_campaign_that_speaks_a_non_latin_language_keeps_its_own_script():
    text = "ありがとう、それで先に進みましょう"
    kept, dropped = drop_hallucinations([_seg(text)], language="ja")

    assert _texts(kept) == [text]
    assert dropped == []


def test_a_latin_line_quoting_a_foreign_word_keeps_its_majority():
    text = "The inscription reads 字幕, whatever that means."
    kept, dropped = drop_hallucinations([_seg(text)], language="en")

    assert _texts(kept) == [text]
    assert dropped == []


# ── The prompt echo (#569 amendment) ──────────────────────────────────────────
#
# Three of the artefacts in the original issue text — "Fulfillment", "Mimic",
# "The Miller" — turned out not to be generic Whisper junk at all. They are terms
# from the campaign's own ASR vocabulary (#355), handed to the model as an
# initial_prompt and handed straight back out on near-silent audio. So they are
# not in the phrase list: a phrase list containing one campaign's wiki titles
# would be wrong for every other campaign, and right for this one only until the
# wiki changed.

VOCABULARY = (
    "Office of Prophetic Fulfillment",
    "Mimic's Slime",
    "The Miller",
    "Wilhelmina",
    "Halloway",
)
PEOPLE = ("Wilhelmina", "Kira Ashvale")


@pytest.mark.parametrize(
    "text",
    [
        "Office of Prophetic Fulfillment",
        "office of prophetic fulfillment.",
        "The Miller",
        "The Miller, The Miller",  # the shape the real transcript carried
        "Mimic's Slime. Mimic's Slime. Mimic's Slime.",
        "Halloway.",
    ],
)
def test_a_segment_that_is_nothing_but_a_vocabulary_term_is_an_echo(text):
    kept, dropped = drop_hallucinations(
        [_seg(text)], vocabulary=VOCABULARY, people=PEOPLE
    )

    assert kept == []
    assert _reasons(dropped) == [DROP_PROMPT_ECHO]


# ── Fragments of a term, and doubled names (#576) ─────────────────────────────
#
# The whole-term rule caught one segment on the session that motivated it; nine
# echoes survived because Whisper gives back a *piece* of a term rather than the
# term. Each was alone on a line, several times, across different speakers.


@pytest.mark.parametrize(
    "text",
    [
        "Fulfillment",  # last word of "Office of Prophetic Fulfillment"
        "Fulfillment.",
        "Mimic",  # head of "Mimic's Slime"
        "Mimic's",
        "Prophetic Fulfillment",  # two words of one term, contiguous
    ],
)
def test_a_distinctive_piece_of_a_term_is_an_echo(text):
    kept, dropped = drop_hallucinations(
        [_seg(text)], vocabulary=VOCABULARY, people=PEOPLE
    )

    assert kept == []
    assert _reasons(dropped) == [DROP_PROMPT_ECHO]


@pytest.mark.parametrize("text", ["of", "Of."])
def test_a_function_word_from_a_term_is_not_a_fragment(text):
    """ "of" is short and lowercase in the term, so no fragment is built from it."""
    kept, dropped = drop_hallucinations(
        [_seg(text)], vocabulary=VOCABULARY, people=PEOPLE
    )

    assert _texts(kept) == [text]
    assert dropped == []


def test_a_fragment_inside_a_sentence_is_speech():
    """The rule stays whole-segment, like every other rule here."""
    text = "The office was empty when we got there, and the slime had gone."
    kept, dropped = drop_hallucinations(
        [_seg(text)], vocabulary=VOCABULARY, people=PEOPLE
    )

    assert _texts(kept) == [text]
    assert dropped == []


def test_a_fragment_of_a_persons_name_is_still_plausible_speech():
    """The allow-list covers the pieces too — "Wilhelmina" is nobody's fragment
    to drop, and a person's name is why the allow-list exists at all."""
    kept, dropped = drop_hallucinations(
        [_seg("Wilhelmina")], vocabulary=VOCABULARY, people=PEOPLE
    )

    assert _texts(kept) == ["Wilhelmina"]
    assert dropped == []


def test_a_persons_name_said_twice_with_nothing_else_is_an_echo():
    """A real speaker repeating a name is possible and rare; this is the shape
    the prompt gives back."""
    kept, dropped = drop_hallucinations(
        [_seg("Wilhelmina, Wilhelmina")], vocabulary=VOCABULARY, people=PEOPLE
    )

    assert kept == []
    assert _reasons(dropped) == [DROP_PROMPT_ECHO]


def test_the_single_form_of_that_same_name_still_stays():
    """The repeat is what is judged, not the name."""
    kept, dropped = drop_hallucinations(
        [_seg("Wilhelmina!")], vocabulary=VOCABULARY, people=PEOPLE
    )

    assert _texts(kept) == ["Wilhelmina!"]
    assert dropped == []


def test_a_doubled_name_inside_a_sentence_is_speech():
    text = "Wilhelmina, Wilhelmina, are you even listening to me?"
    kept, dropped = drop_hallucinations(
        [_seg(text)], vocabulary=VOCABULARY, people=PEOPLE
    )

    assert _texts(kept) == [text]
    assert dropped == []


def test_a_persons_name_alone_is_plausible_speech_and_stays():
    """The whole reason the allow-list exists.

    "Wilhelmina?" is a complete utterance; "Office of Prophetic Fulfillment" is
    not. Both are wiki titles and both come back out of the prompt, so the
    difference cannot be found in the term — only in what kind of thing it names.
    """
    kept, dropped = drop_hallucinations(
        [_seg("Wilhelmina?"), _seg("Kira Ashvale!")],
        vocabulary=VOCABULARY,
        people=PEOPLE,
    )

    assert _texts(kept) == ["Wilhelmina?", "Kira Ashvale!"]
    assert dropped == []


def test_a_term_inside_a_sentence_is_speech():
    text = "We should ask the Office of Prophetic Fulfillment about the ledger."
    kept, dropped = drop_hallucinations(
        [_seg(text)], vocabulary=VOCABULARY, people=PEOPLE
    )

    assert _texts(kept) == [text]
    assert dropped == []


def test_no_vocabulary_means_no_echo_rule():
    """What a caller that could not resolve the allow-list passes.

    Running the rule with an empty ``people`` set instead would drop exactly the
    names it exists to protect, so the caller disables it rather than running it
    blind — see ``resolve_person_names``.
    """
    kept, dropped = drop_hallucinations(
        [_seg("The Miller"), _seg("Wilhelmina?")], vocabulary=(), people=()
    )

    assert _texts(kept) == ["The Miller", "Wilhelmina?"]
    assert dropped == []


# ── The optional confidence signal ────────────────────────────────────────────


def test_confidence_can_drop_a_short_segment_it_scored_as_silence():
    kept, dropped = drop_hallucinations(
        [_seg("Fulfillment", no_speech_prob=0.97, avg_logprob=-1.4)]
    )

    assert kept == []
    assert _reasons(dropped) == [DROP_NO_SPEECH]


@pytest.mark.parametrize(
    "extra",
    [
        {},  # no adapter populates these today
        {"no_speech_prob": 0.97},  # one score is not two
        {"avg_logprob": -1.4},
        {"no_speech_prob": 0.4, "avg_logprob": -1.4},  # not confident enough
        {"no_speech_prob": 0.97, "avg_logprob": -0.3},
    ],
)
def test_confidence_is_never_required(extra):
    kept, dropped = drop_hallucinations([_seg("Fulfillment", **extra)])

    assert _texts(kept) == ["Fulfillment"]
    assert dropped == []


def test_a_long_segment_is_not_dropped_on_scores_alone():
    """A quiet player scores badly too, and must not be the cost of this (#343)."""
    text = "I move around the back of the mill and try the shutter, quietly."
    kept, dropped = drop_hallucinations(
        [_seg(text, no_speech_prob=0.99, avg_logprob=-2.0)]
    )

    assert _texts(kept) == [text]
    assert dropped == []


# ── Shape, order and counting ─────────────────────────────────────────────────


def test_the_filter_keeps_order_and_does_not_touch_what_it_was_given():
    """Pure, and the kept list holds the *same* dicts.

    Everything downstream reads these — the merge, the stored rows, highlight
    anchoring — so a filter that copied or reordered segments would be a second
    place the transcript's shape is decided.
    """
    speech = [_seg("Yes.", start=1.0), _seg("It knows we are here.", start=5.0)]
    junk = [_seg("Thank you.", start=3.0), _seg(".", start=4.0)]
    segments = [speech[0], junk[0], junk[1], speech[1]]
    snapshot = [dict(s) for s in segments]

    kept, dropped = drop_hallucinations(segments)

    assert [id(s) for s in kept] == [id(speech[0]), id(speech[1])]
    assert [id(d.segment) for d in dropped] == [id(junk[0]), id(junk[1])]
    assert segments == snapshot  # nothing mutated, nothing removed in place


def test_the_counts_are_by_rule_and_by_speaker():
    """Both, because they answer different questions.

    A handful spread evenly is Whisper on room tone; forty on one track is a
    microphone that wants looking at. Neither number may carry the text.
    """
    segments = [
        _seg("Thank you.", speaker="Kira"),
        _seg("Red Bee Media", speaker="Kira"),
        _seg("okay okay okay okay okay okay", speaker="GM"),
        _seg("Yes.", speaker="GM"),
    ]

    kept, dropped = drop_hallucinations(segments)

    assert _texts(kept) == ["Yes."]
    assert hallucination_drop_counts(dropped) == {DROP_ARTEFACT: 2, DROP_REPETITION: 1}
    assert hallucination_drops_by_speaker(dropped) == {"Kira": 2, "GM": 1}
    assert hallucination_drop_counts([]) == {}


def test_the_merged_transcript_no_longer_carries_the_junk():
    """What the summariser and the beat extractor actually read."""
    segments = [
        _seg("Yes, but the ledger is in Halloway.", start=1.0),
        _seg("Thank you.", start=3.0, speaker="GM", owner="111"),
        _seg("Sous-titrage ST' 501", start=4.0),
        _seg("Then we ride at first light.", start=9.0, speaker="GM", owner="111"),
    ]

    kept, _dropped = drop_hallucinations(segments)
    transcript = merge_attributed_transcript(kept)

    assert transcript.splitlines() == [
        "[00:00:01] Kira: Yes, but the ledger is in Halloway.",
        "[00:00:09] GM: Then we ride at first light.",
    ]


# ── 2. The person-name allow-list, against a real campaign ────────────────────


async def test_person_names_are_sourced_from_characters_npcs_and_the_wiki(
    db, campaign: Campaign, gm_user: User
):
    """Every kind of name a bare utterance could plausibly be.

    Wider than the session's own speakers on purpose: a character belonging to
    somebody who missed tonight is still a name the table says, and resolving
    this from the tracks would make that character's name the one the filter eats.
    """
    db.add_all(
        [
            CampaignCharacter(
                campaign_id=campaign.id,
                user_id=gm_user.id,
                name="Kira Ashvale",
                is_active=True,
                position=0,
            ),
            NPC(campaign_id=campaign.id, name="Quillfeather"),
        ]
    )
    npc_entry = LoreEntry(
        campaign_id=campaign.id,
        entry_type=LoreType.npc,
        title="Wilhelmina",
        body="…",
    )
    place = LoreEntry(
        campaign_id=campaign.id,
        entry_type=LoreType.settlement,
        title="Halloway",
        body="…",
    )
    db.add_all([npc_entry, place])
    await db.flush()
    db.add(LoreEntryAlias(lore_entry_id=npc_entry.id, alias="Wil"))
    await db.flush()

    identities = [
        SpeakerIdentity(owner_id="1", label=GM_LABEL, role="gm", display_name="Ryan"),
        SpeakerIdentity(
            owner_id="2",
            label="ash",
            role="player",
            display_name="ash",
            characters=("Bryn Coldhearth",),
        ),
    ]

    names = await resolve_person_names(db, campaign.id, identities)

    assert {"Kira Ashvale", "Quillfeather", "Wilhelmina", "Wil"} <= names
    # From the tracks, not the wiki: tonight's resolved character is exempt too.
    assert "Bryn Coldhearth" in names
    # A place is not a person, which is the distinction the rule turns on.
    assert "Halloway" not in names


async def test_an_unreadable_allow_list_disables_the_rule_rather_than_the_run():
    """None, not an empty set — and the difference is the point.

    An empty allow-list would leave the echo rule running with no exceptions,
    which is precisely how it would delete a character's name. The caller reads
    None as "do not run this rule", so a failed query costs a few surviving
    hallucinations instead of somebody's line.
    """

    class Broken:
        async def execute(self, *a, **k):
            raise RuntimeError("the wiki query failed")

    assert await resolve_person_names(Broken(), uuid.uuid4(), []) is None


# ── The record ────────────────────────────────────────────────────────────────


async def _session_row(db):
    suffix = uuid.uuid4()
    gm = User(
        oidc_sub=f"halluc-gm-{suffix}",
        oidc_issuer="http://test-issuer",
        display_name="GM",
        email=f"halluc-{suffix}@test.example",
    )
    db.add(gm)
    await db.flush()
    campaign = Campaign(name=f"Halluc Campaign {suffix}", owner_id=gm.id)
    db.add(campaign)
    await db.flush()
    session = Session(
        campaign_id=campaign.id,
        title="Recorded",
        scheduling_mode=SchedulingMode.direct,
        status=SessionStatus.completed,
        created_by=gm.id,
    )
    db.add(session)
    await db.flush()
    return session


async def test_the_run_records_what_was_dropped_and_totals_it(db):
    session = await _session_row(db)
    record = SummarisationRecord(
        hallucination_drops={DROP_ARTEFACT: 119, DROP_PROMPT_ECHO: 24},
    )

    await _persist_summarisation_run(
        db, session, record=record, identities=[], model="qwen3.5"
    )

    # Through the read side, which eager-loads the beats a response renders.
    run = await session_beat_service.latest_run(db, session.id)
    assert run.hallucination_drops == {DROP_ARTEFACT: 119, DROP_PROMPT_ECHO: 24}
    # Derived, so the total cannot disagree with the split it is a sum of.
    assert run.hallucinations_dropped == 143

    response = session_beat_service.to_response(run, transcript="")
    assert response.hallucinations_dropped == 143
    assert response.hallucination_drops == {DROP_ARTEFACT: 119, DROP_PROMPT_ECHO: 24}


async def test_a_run_that_did_not_transcribe_records_nothing_rather_than_zero(db):
    """NULL is "not measured"; ``{}`` is "measured, nothing found".

    A re-summarisation reads a transcript that was already filtered on the run
    that produced it, so writing 0 for it would claim a measurement nobody made.
    """
    session = await _session_row(db)

    await _persist_summarisation_run(
        db, session, record=SummarisationRecord(), identities=[], model="qwen3.5"
    )

    run = await session_beat_service.latest_run(db, session.id)
    assert run.hallucination_drops is None
    assert run.hallucinations_dropped == 0
    assert (
        session_beat_service.to_response(run, transcript="").hallucinations_dropped == 0
    )


# ── 3. Through process_audio's seam ───────────────────────────────────────────
#
# The harness is the one in ``test_provider_concurrency.py``: a fake session row,
# every provider stubbed, and the task's own ``run`` invoked. Copied rather than
# shared because that file's fixtures stop the pipeline *before* transcription,
# and this test's entire subject is what happens after it.

_FAKE_ROWS: dict[str, types.SimpleNamespace] = {}

#: What the fake transcriber returns: two real lines, and the five shapes #569 is
#: about — a caption credit, a bare thank-you, a lone dot, a decoder loop, and a
#: term echoed back out of the vocabulary prompt.
FAKE_SEGMENTS = [
    {"start": 1.0, "end": 4.0, "text": "The ledger was in Halloway all along."},
    {"start": 6.0, "end": 6.5, "text": "Sous-titrage ST' 501"},
    {"start": 9.0, "end": 9.4, "text": "Thank you."},
    {"start": 12.0, "end": 12.2, "text": "."},
    {"start": 15.0, "end": 16.0, "text": "okay okay okay okay okay okay"},
    {"start": 18.0, "end": 18.5, "text": "Office of Prophetic Fulfillment"},
    {"start": 21.0, "end": 24.0, "text": "Then we ride at first light."},
]


@pytest.fixture
def seam(monkeypatch, tmp_path):
    """``process_audio`` with everything except the filter stubbed out."""
    return build_seam(monkeypatch, tmp_path)


def build_seam(monkeypatch, tmp_path) -> dict:
    """The body of :func:`seam`, callable from another module's fixture.

    ``tests/test_retention_anchor.py`` drives the same success path to prove
    what it stamps (#791); importing a fixture by name would trip ruff's
    redefinition check, so the harness is shared as a plain function.

    Returns the captured artifacts: the transcript ``summarise`` was handed, and
    the record ``_persist_summarisation_run`` was asked to store.
    """
    from app.providers.llm import LLMConfig
    from app.services import (
        audio_path_service,
        audio_service,
        campaign_service,
        game_system_service,
        highlight_finder,
        post_session_tasks,
        recorded_tracks,
        settings_service,
        speaker_service,
        summary_events,
        summary_writer,
        transcript_assembly,
        usage_service,
    )
    from app.services.settings_service import WhisperConfig
    from app.tasks import recording_tasks

    install_fake_redis(monkeypatch)

    session_dir = tmp_path / "session"
    session_dir.mkdir()
    (session_dir / "222.wav").write_bytes(b"RIFF")
    (session_dir / "speakers.json").write_text(json.dumps({"222": "Kira"}))

    monkeypatch.setattr(
        audio_path_service, "validate_audio_path", lambda *a, **k: session_dir
    )
    monkeypatch.setattr(
        transcript_assembly, "check_tracks_cover_session", lambda *a, **k: None
    )
    monkeypatch.setattr(
        recorded_tracks, "drop_silent_tracks", lambda tracks: (tracks, [])
    )

    async def _no_campaign(*a, **k):
        return None

    monkeypatch.setattr(campaign_service, "get_campaign_even_in_trash", _no_campaign)
    monkeypatch.setattr(
        game_system_service, "resolve_system_prompt_context", _no_campaign
    )

    identity = SpeakerIdentity(
        owner_id="222", label="Kira", role="player", display_name="ash"
    )

    async def _identities(*a, **k):
        return [identity]

    monkeypatch.setattr(speaker_service, "resolve_speakers", _identities)
    monkeypatch.setattr(speaker_service, "format_legend", lambda ids: "Kira = Kira")

    async def _whisper(*a, **k):
        return WhisperConfig(
            endpoint_url="http://asr:9000", api_key="", provider="local_whisper"
        )

    async def _llm(*a, **k):
        return LLMConfig(
            endpoint_url="http://gpu:8080", api_key="", model="m", provider="llamacpp"
        )

    async def _vad(*a, **k):
        return None

    async def _beats_mode(*a, **k):
        return settings_service.SUMMARISATION_MODE_BEATS

    monkeypatch.setattr(settings_service, "get_whisper_config", _whisper)
    monkeypatch.setattr(settings_service, "get_llm_config", _llm)
    monkeypatch.setattr(settings_service, "get_vad_config", _vad)
    monkeypatch.setattr(settings_service, "get_summarisation_mode", _beats_mode)

    # The vocabulary this run sent to the ASR, and the names among it that belong
    # to people. Both real inputs to the filter; both stubbed here because the
    # queries behind them are tested above against a real campaign.
    async def _vocabulary(*a, **k):
        return ("Office of Prophetic Fulfillment", "Halloway", "Wilhelmina")

    async def _people(*a, **k):
        return frozenset({"Wilhelmina"})

    monkeypatch.setattr(recording_tasks, "resolve_asr_vocabulary", _vocabulary)
    monkeypatch.setattr(recording_tasks, "resolve_person_names", _people)

    async def _transcribe(tracks, *a, **k):
        return (
            [
                dict(seg, speaker=tracks[0].label, track_owner_id=tracks[0].owner_id)
                for seg in FAKE_SEGMENTS
            ],
            None,
            None,
        )

    monkeypatch.setattr(audio_service, "transcribe_with_optional_vad", _transcribe)

    captured: dict = {}

    async def _summarise(transcript, *a, **k):
        captured["transcript"] = transcript
        return "They rode at first light."

    async def _persist(db, session, *, record, identities, model):
        captured["record"] = record

    async def _highlights(*a, **k):
        return []

    monkeypatch.setattr(summary_writer, "summarise", _summarise)
    monkeypatch.setattr(highlight_finder, "extract_highlights", _highlights)
    monkeypatch.setattr(recording_tasks, "_persist_summarisation_run", _persist)
    monkeypatch.setattr(
        recording_tasks, "apply_post_processing_audio_retention", _no_campaign
    )
    monkeypatch.setattr(
        summary_events, "on_session_summary_available", lambda *a, **k: []
    )

    async def _fanout(*a, **k):
        return None

    monkeypatch.setattr(post_session_tasks, "record_fanout", _fanout)
    monkeypatch.setattr(recording_tasks, "_notify_gms_processing_failed", _fanout)

    async def _usage(db, *, status, **kwargs):
        captured.setdefault("usage", []).append(status)
        return None

    monkeypatch.setattr(usage_service, "record_session_usage", _usage)

    # The session row, and a database that accepts writes without having one.
    session_id = uuid.uuid4()
    row = types.SimpleNamespace(
        id=session_id,
        campaign_id=uuid.uuid4(),
        transcript_updated_at=None,
        audio_processed_at=None,
        canonical_names=[],
        audio_processing_status=AudioProcessingStatus.processing,
        audio_processing_started_at=None,
        audio_processing_error=None,
        title=None,
        confirmed_time=None,
    )
    _FAKE_ROWS[str(session_id)] = row
    captured["session"] = row

    from contextlib import asynccontextmanager

    class _Db:
        async def get(self, model, pk):
            return row

        async def scalar(self, *a, **k):
            return None

        async def execute(self, *a, **k):
            # A DELETE's answer (the transcript versions' prune, #1491).
            return types.SimpleNamespace(rowcount=0)

        def add(self, obj):
            pass

        async def flush(self):
            pass

        async def commit(self):
            pass

        async def refresh(self, *a, **k):
            pass

        async def rollback(self):
            pass

        @asynccontextmanager
        async def begin_nested(self):
            yield

    @asynccontextmanager
    async def _session():
        yield _Db()

    monkeypatch.setattr("app.database.task_session", _session)
    captured["session_id"] = str(session_id)
    return captured


def test_process_audio_filters_before_it_merges_and_records_the_count(seam):
    """End to end: the junk is out of the transcript, and the count is on the run.

    Both halves are needed. Dropping the lines without recording it would make
    the pipeline quietly lossy — a GM comparing a summary against their memory
    of the session has no way to know 143 lines were removed — and recording a
    count without dropping the lines would be provenance for nothing.
    """
    from app.tasks.recording_tasks import process_audio

    process_audio.run(seam["session_id"], "/audio/session", "", "", 300)

    transcript = seam["transcript"]
    assert transcript.splitlines() == [
        "[00:00:01] Kira: The ledger was in Halloway all along.",
        "[00:00:21] Kira: Then we ride at first light.",
    ]
    # And the session got that transcript, not the unfiltered one.
    assert seam["session"].transcript == transcript
    assert seam["session"].audio_processing_status == AudioProcessingStatus.ready

    assert seam["record"].hallucination_drops == {
        DROP_ARTEFACT: 3,
        DROP_REPETITION: 1,
        DROP_PROMPT_ECHO: 1,
    }
    # The #577 stamp travels the same path, and this is the only place the whole
    # path runs. "none" because the seam's ASR is never probed, so the adapter's
    # pessimistic answer stands — what is being pinned is that the value reached
    # the record at all, not which one it was.
    assert seam["record"].vocabulary_style == "none"
    assert seam["usage"] == ["succeeded"]


def test_a_recording_that_transcribed_to_nothing_but_artefacts_says_so(
    seam, monkeypatch
):
    """A distinct failure from "the model returned nothing", and worth its own words.

    Both end the run, and both leave the audio on disk for a GM to retry — but one
    means the recording has no speech in it and the other means transcription
    broke, and an operator reading the session's error should not have to guess
    which.
    """
    from app.services import audio_service
    from app.tasks.recording_tasks import process_audio

    async def _only_junk(tracks, *a, **k):
        return (
            [
                {"start": 1.0, "end": 1.4, "text": "Thank you.", "speaker": "Kira"},
                {"start": 8.0, "end": 8.3, "text": ".", "speaker": "Kira"},
            ],
            None,
            None,
        )

    monkeypatch.setattr(audio_service, "transcribe_with_optional_vad", _only_junk)

    with pytest.raises(RuntimeError, match="hallucination on silence"):
        process_audio.run(seam["session_id"], "/audio/session", "", "", 300)

    assert seam["session"].audio_processing_status == AudioProcessingStatus.failed
    assert "hallucination on silence" in seam["session"].audio_processing_error
    # The run still cost the GPU time it spent transcribing (#357).
    assert seam["usage"] == ["failed"]


def test_the_coverage_guard_runs_before_the_filter_not_after():
    """The order matters, and only one of the two orderings is recoverable.

    ``check_transcript_covers_session`` asks whether transcription came back
    covering all of the audio it was sent, and it **raises** — it destroys a
    transcript that has already been paid for (#431). A hallucinated segment at
    03:12:00 is real evidence the transcriber processed the span at 03:12:00, so
    measuring coverage after the filter would fail a session whose last forty
    minutes are open mics and no speech. Asserted on the source because the two
    orderings differ by one line and produce identical results on every
    transcript except that one.
    """
    import ast
    import inspect

    from app.tasks import recording_tasks

    tree = ast.parse(inspect.getsource(recording_tasks.process_audio))
    calls = [
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id in {"check_transcript_covers_session", "drop_hallucinations"}
    ]
    order = [node.func.id for node in sorted(calls, key=lambda n: n.lineno)]
    assert order == ["check_transcript_covers_session", "drop_hallucinations"]


# ── The migration ─────────────────────────────────────────────────────────────


def _scripts():
    from pathlib import Path

    from alembic.config import Config
    from alembic.script import ScriptDirectory

    backend_root = Path(__file__).resolve().parent.parent
    config = Config(str(backend_root / "alembic.ini"))
    config.set_main_option("script_location", str(backend_root / "alembic"))
    return ScriptDirectory.from_config(config)


def test_this_migration_is_on_the_one_chain():
    """It was the head; #577 chained ``4f5a6b7c8d9e`` onto it.

    So what this asserts is what stays true as migrations land: there is exactly
    one head, and this migration is still on the way to it. The current tip is
    pinned by ``tests/test_name_snapping.py``.

    ``tests/test_content_pack_migration.py`` asserts the property that outlives
    any particular tip — that there is exactly one of it.
    """
    scripts = _scripts()
    heads = list(scripts.get_heads())
    assert len(heads) == 1, heads
    chain = {rev.revision for rev in scripts.iterate_revisions(heads[0], "base")}
    assert "3e4f5a6b7c8d" in chain
    assert scripts.get_revision("3e4f5a6b7c8d").down_revision == "2d3e4f5a6b7c"


def test_the_migration_adds_the_column_as_raw_ddl_and_leaves_old_rows_null():
    from pathlib import Path

    source = (
        Path(__file__).resolve().parent.parent
        / "alembic"
        / "versions"
        / "3e4f5a6b7c8d_hallucination_drops.py"
    ).read_text(encoding="utf-8")

    assert "ALTER TABLE summarisation_runs ADD COLUMN hallucination_drops JSONB" in (
        source
    )
    # NULL means "no filter ran on that run", which is what an existing row must
    # say — a DEFAULT would make every historic run claim it was measured.
    assert "DEFAULT" not in source
    assert "sa.Enum(" not in source


# ── Lists of terms (#1383) ────────────────────────────────────────────────────
#
# The owner's session of 2026-11-11 carried nineteen lines that were the
# hotword list coming back as a *list*: several different terms, or pieces of
# them, joined by commas or "and", on a second of crosstalk. Every rule above
# judges one term at a time, so none fired. These are those lines (the campaign
# terms are its own; the people are its NPCs and characters).

LIST_VOCABULARY = (
    "Dying tree symbol",
    "Camp Timberwolf",
    "Amphora of Greater Alchemist's Fire",
    "Coming of Page",
    "Office of Prophetic Fulfillment",
    "Shifting Caverns",
    "Aramore",
    "The Miller",
    "Skragg",
    "Harrowhark",
)
LIST_PEOPLE = ("The Miller", "Skragg", "Harrowhark")


@pytest.mark.parametrize(
    "text",
    [
        "Dying tree symbol, Camp Timberwolves,",  # a plural on the last word
        "Dying tree symbol, Camp Timberwolf,",
        "Dying tree symbol, Amphora of Greater Alchemist's Fire",
        "and Coming of Page, Office of Prophetic",  # cut off mid-term
        "and Coming of Page,",  # a dangling "and" and comma
        "The Miller, Skragg.",  # two people and nothing else
        "Shifting Caverns, Shifting Caverns, Shifting",
        "Dying Tree.",  # the leading run of a term, alone
        "and Aramore.",
    ],
)
def test_a_list_of_campaign_terms_is_an_echo(text):
    kept, dropped = drop_hallucinations(
        [_seg(text)], vocabulary=LIST_VOCABULARY, people=LIST_PEOPLE
    )

    assert kept == []
    assert _reasons(dropped) == [DROP_PROMPT_ECHO]


@pytest.mark.parametrize(
    "text",
    [
        # The GM's real line from the same session: a term inside a sentence.
        "Yeah, and I think that there was that book on prophecy from back in "
        "Aramore from the bookstore there, Coming of Page.",
        "Skragg.",  # one person's name alone is plausible speech
        "The Miller?",
        "Skragg and the Miller went down to the mill.",  # names in a sentence
        "Dying, tree, everything.",  # ordinary words, not terms
        "Office of",  # a run that ends on a function word is not a name
    ],
)
def test_a_sentence_or_a_lone_name_is_still_speech(text):
    kept, dropped = drop_hallucinations(
        [_seg(text)], vocabulary=LIST_VOCABULARY, people=LIST_PEOPLE
    )

    assert _texts(kept) == [text]
    assert dropped == []
