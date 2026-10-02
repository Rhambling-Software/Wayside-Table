"""Tests for campaign proper nouns as ASR vocabulary bias (#355).

Three layers, because three separate things have to hold:

1. **The selection policy** — ``select_terms`` / ``clean_term``. Pure, so it is
   tested directly rather than inferred from a transcription run. This is where
   truncation is decided, and truncation is what makes the ordering matter.
2. **The sourcing** — ``campaign_vocabulary`` against a real campaign, with the
   things that must be excluded (a trashed entry, an unapproved bot proposal, a
   free-form entry type) present in the database rather than merely absent.
3. **The transport** — that the terms reach the *request body* the ASR server
   sees, on both the plain and the VAD path, and on **every** span rather than
   the first. A vocabulary that stops at the service boundary looks identical to
   a working one from the outside, which is exactly the class of silent failure
   this pipeline keeps being bitten by.
"""

from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.campaign import Campaign
from app.models.campaign_character import CampaignCharacter
from app.models.lore_entry import (
    LoreEntry,
    LoreEntryAlias,
    LoreSessionAppearance,
    LoreType,
)
from app.models.npc import NPC
from app.models.session import SchedulingMode, Session, SessionStatus
from app.models.user import User
from app.services import audio_service
from app.services.audio_service import Track, transcribe_with_optional_vad
from app.services.vocabulary_service import (
    TIER_ALIAS,
    TIER_CHARACTER,
    TIER_TITLE,
    VocabularyCandidate,
    campaign_vocabulary,
    clean_term,
    select_terms,
)

NOW = datetime(2026, 9, 4, 12, 0, tzinfo=timezone.utc)


def _c(term, tier=TIER_TITLE, mentions=0, recency=None):
    return VocabularyCandidate(term=term, tier=tier, mentions=mentions, recency=recency)


# ── 1. The selection policy (pure) ────────────────────────────────────────────


def test_character_names_survive_truncation_before_anything_else():
    """The property a GM should be able to rely on without reading the code.

    Whatever else a campaign's wiki contains, the party's own names are what get
    said every few seconds, so a tier boundary — not a score — decides this. A
    ranking that merely weighted characters higher would let a wiki with 400
    heavily-referenced places push a player character off the end of the list.
    """
    candidates = [
        _c(f"Place {i}", tier=TIER_TITLE, mentions=99, recency=NOW) for i in range(20)
    ]
    candidates.append(_c("Kira Ashvale", tier=TIER_CHARACTER))

    assert select_terms(candidates, limit=3)[0] == "Kira Ashvale"


def test_the_most_spoken_of_entries_outrank_the_merely_recent():
    """Session appearances are the closest thing to "how often is this said"."""
    candidates = [
        _c("Greymarch", mentions=9, recency=NOW - timedelta(days=200)),
        _c("Rethin Hollow", mentions=0, recency=NOW),
    ]

    assert select_terms(candidates, limit=2) == ["Greymarch", "Rethin Hollow"]


def test_recency_breaks_a_tie_on_prominence():
    candidates = [
        _c("Old Vault", mentions=2, recency=NOW - timedelta(days=90)),
        _c("New Vault", mentions=2, recency=NOW),
    ]

    assert select_terms(candidates, limit=2) == ["New Vault", "Old Vault"]


def test_titles_come_before_aliases_of_the_same_entry():
    candidates = [
        _c("The Ashen Covenant", tier=TIER_ALIAS, mentions=9, recency=NOW),
        _c("Blackwater Company", tier=TIER_TITLE, mentions=0, recency=NOW),
    ]

    assert select_terms(candidates, limit=2) == [
        "Blackwater Company",
        "The Ashen Covenant",
    ]


def test_duplicates_are_dropped_case_insensitively_keeping_the_better_source():
    """The same name reaches the list from a character row and a wiki title.

    Sending it twice would spend the prompt budget twice for one name. The
    spelling kept is the higher-ranked one, which is a consequence of ranking
    before deduping rather than a separate rule.
    """
    candidates = [
        _c("kira ashvale", tier=TIER_TITLE, mentions=99, recency=NOW),
        _c("Kira Ashvale", tier=TIER_CHARACTER),
    ]

    assert select_terms(candidates, limit=10) == ["Kira Ashvale"]


@pytest.mark.parametrize("term", ["the", "sword", "tavern", "a"])
def test_a_bare_dictionary_word_is_not_a_proper_noun(term):
    """A proper noun list containing "the" teaches the model nothing.

    Whisper reads the prompt as style as well as vocabulary, so junk in it
    degrades the transcript rather than merely wasting room.
    """
    assert clean_term(term) is None


@pytest.mark.parametrize(
    "term",
    [
        "Bramblewick",
        "Kira Ashvale",
        "The Ashen Covenant",
        "d'Artagnan",
        "Ka-Tet",
        "IRONHOLD",
    ],
)
def test_a_name_is_kept_whole(term):
    assert clean_term(term) == term


def test_an_uncased_script_is_not_mistaken_for_a_dictionary_word():
    """ "No capital letter" says nothing about a language that has no capitals.

    Quest Board transcribes whatever the table speaks (#419/#347), so the
    lowercase rule has to be scoped to scripts where case exists at all.
    """
    assert clean_term("東京") == "東京"
    assert clean_term("שלום") == "שלום"


def test_surrounding_punctuation_is_stripped_and_the_inside_is_left_alone():
    assert clean_term('  "Greymarch",  ') == "Greymarch"
    assert clean_term("‘The Ashen Covenant’") == "The Ashen Covenant"
    assert clean_term("Ka-Tet") == "Ka-Tet"


def test_a_closing_bracket_whose_opener_is_inside_the_term_survives():
    """The campaign's own name, sent whole (#574).

    Stripping it sent Whisper "Viquilonto (Viq" — an unbalanced bracket in the
    initial_prompt, which is one more shape for the decoder to echo back (#569).
    """
    assert clean_term("Viquilonto (Viq)") == "Viquilonto (Viq)"


def test_a_stray_closing_bracket_is_still_stripped():
    """Nothing opened it, so it is a typo rather than part of the name."""
    assert clean_term("Aramore)") == "Aramore"


def test_a_trailing_period_that_ends_an_abbreviation_survives():
    assert (
        clean_term("Whispering Lantern Supply Co.") == "Whispering Lantern Supply Co."
    )
    assert clean_term("Mt. Caradhras") == "Mt. Caradhras"


def test_an_ordinary_trailing_period_is_still_stripped():
    """The rule is for abbreviations, not for every full stop a GM types."""
    assert clean_term("Aramore.") == "Aramore"


def test_the_kept_edges_do_not_rescue_the_rest_of_the_punctuation():
    """A term wearing both still loses the parts that are not its own."""
    assert clean_term('"Viquilonto (Viq)",') == "Viquilonto (Viq)"


@pytest.mark.parametrize("term", ["", "   ", None, "X", "-", '"'])
def test_empty_and_single_character_terms_are_dropped(term):
    assert clean_term(term) is None


def test_a_phrase_too_long_to_be_a_name_is_dropped():
    """A wiki title can be a sentence. Nobody says it that way, and it would
    cost a dozen tokens of a budget measured in low hundreds."""
    assert clean_term("The Siege of the Ashen Gate and What Came After") is None
    assert clean_term("The Battle of the Broken Bridge") is not None


def test_the_list_is_truncated_to_the_limit():
    candidates = [_c(f"Name{i}", recency=NOW) for i in range(50)]

    assert len(select_terms(candidates, limit=7)) == 7
    assert select_terms(candidates, limit=0) == []
    assert select_terms([], limit=10) == []


def test_rejected_terms_do_not_consume_a_slot():
    """Cleaning runs before the count, so a wiki full of junk titles cannot
    silently shrink the list a provider was willing to accept."""
    candidates = [_c("the"), _c("a"), _c("Greymarch"), _c("Ironhold")]

    assert select_terms(candidates, limit=2) == ["Greymarch", "Ironhold"]


# ── 2. Sourcing it from a campaign ────────────────────────────────────────────


async def _seed_wiki(db: AsyncSession, campaign: Campaign, gm_user: User) -> None:
    """A campaign with one of everything the sourcing rules have to decide on."""
    # Two characters for one member: the one being played, and a retired one.
    db.add_all(
        [
            CampaignCharacter(
                campaign_id=campaign.id,
                user_id=gm_user.id,
                name="Kira Ashvale",
                is_active=True,
                position=0,
                created_at=NOW,
            ),
            CampaignCharacter(
                campaign_id=campaign.id,
                user_id=gm_user.id,
                name="Bryn Coldhearth",
                is_active=False,
                position=1,
                created_at=NOW - timedelta(days=100),
            ),
        ]
    )

    session = Session(
        campaign_id=campaign.id,
        title="Session One",
        scheduling_mode=SchedulingMode.direct,
        status=SessionStatus.completed,
        created_by=gm_user.id,
    )
    db.add(session)
    await db.flush()

    def entry(title, entry_type, **kw):
        return LoreEntry(
            campaign_id=campaign.id,
            entry_type=entry_type,
            title=title,
            body="…",
            updated_at=kw.pop("updated_at", NOW),
            **kw,
        )

    greymarch = entry("Greymarch", LoreType.settlement)
    covenant = entry(
        "The Ashen Covenant",
        LoreType.organization,
        updated_at=NOW - timedelta(days=30),
    )
    trashed = entry(
        "Deleted Keep", LoreType.settlement, deleted_at=NOW - timedelta(days=1)
    )
    proposal = entry("Guessed Name", LoreType.npc, proposed_by_bot=True)
    concept = entry("blood magic", LoreType.concept)
    event = entry("The Sundering", LoreType.historical_event)
    db.add_all([greymarch, covenant, trashed, proposal, concept, event])
    await db.flush()

    # Greymarch has been in a session; nothing else has.
    db.add(LoreSessionAppearance(lore_entry_id=greymarch.id, session_id=session.id))
    db.add(LoreEntryAlias(lore_entry_id=covenant.id, alias="The Cinderhands"))
    db.add(NPC(campaign_id=campaign.id, name="Quillfeather", updated_at=NOW))
    await db.flush()


async def test_campaign_vocabulary_sources_names_and_leaves_out_the_rest(
    db: AsyncSession, campaign: Campaign, gm_user: User
):
    await _seed_wiki(db, campaign, gm_user)

    terms = await campaign_vocabulary(db, campaign.id, limit=50)

    # Characters first, active before retired.
    assert terms[:2] == ["Kira Ashvale", "Bryn Coldhearth"]
    # Then wiki titles, the one that has actually appeared in a session first,
    # then the NPC card and the never-mentioned organisation by recency.
    assert terms[2] == "Greymarch"
    assert set(terms[3:5]) == {"Quillfeather", "The Ashen Covenant"}
    # Aliases last, behind every title.
    assert terms[-1] == "The Cinderhands"

    # A trashed entry, an unapproved bot proposal, a free-form concept and an
    # event title are all absent — the first two because the GM has not said
    # they are real, the last two because they are not names anybody says.
    assert "Deleted Keep" not in terms
    assert "Guessed Name" not in terms
    assert "blood magic" not in terms
    assert "The Sundering" not in terms


async def test_the_party_survives_a_limit_that_cuts_the_wiki_off(
    db: AsyncSession, campaign: Campaign, gm_user: User
):
    """A provider with a tight cap still hears the names said most often."""
    await _seed_wiki(db, campaign, gm_user)

    terms = await campaign_vocabulary(db, campaign.id, limit=2)

    assert terms == ["Kira Ashvale", "Bryn Coldhearth"]


async def test_an_empty_campaign_yields_an_empty_list(
    db: AsyncSession, campaign: Campaign
):
    """A brand-new campaign has no wiki, and that is not an error — the caller
    simply sends no bias at all."""
    assert await campaign_vocabulary(db, campaign.id, limit=50) == []
    assert await campaign_vocabulary(db, campaign.id, limit=0) == []


# ── 3. Reaching the ASR request body ──────────────────────────────────────────
#
# The constructor is replaced rather than the method, so only clients the
# adapter builds are affected and each request is captured whole — the assertion
# is on the multipart form fields actually sent, not on a call to a mock.


class _FakeResponse:
    status_code = 200

    def __init__(self, payload):
        self._payload = payload
        self.text = str(payload)

    def json(self):
        return self._payload


#: What a current bundled server answers ``GET /health`` with (#352). Vocabulary
#: bias only exists on this one — the pre-#352 build accepts ``initial_prompt``
#: and ignores it, so the adapter declares it cannot take vocabulary at all and
#: nothing below would be sent.
V2_HEALTH = {
    "status": "ok",
    "model_loaded": True,
    "api_version": 2,
    "capabilities": {
        "word_timestamps": True,
        "initial_prompt": True,
        "vad": True,
        "alignment": True,
        "concurrency_limit": 1,
    },
}

V1_HEALTH = {"status": "ok", "model_loaded": True}


class _RecordingClient:
    """Records every POST the ASR adapter makes, in order."""

    requests: list = []
    health: dict = V2_HEALTH

    def __init__(self, *args, **kwargs):
        pass

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    async def get(self, url, **kwargs):
        return _FakeResponse(dict(type(self).health))

    async def post(self, url, **kwargs):
        files = kwargs.get("files") or {}
        entry = files.get("audio") if isinstance(files, dict) else None
        _RecordingClient.requests.append(
            {
                "url": url,
                "name": entry[0] if entry else "",
                "data": dict(kwargs.get("data") or {}),
            }
        )
        return _FakeResponse(
            {
                "segments": [{"start": 0.0, "end": 1.0, "text": "we ride for it"}],
                "language": "en",
            }
        )


class _RecordingV1Client(_RecordingClient):
    """The pre-#352 server: no ``api_version``, and no vocabulary bias."""

    health: dict = V1_HEALTH


@pytest.fixture
def recorded_asr(monkeypatch):
    import app.providers.asr as asr_mod

    _RecordingClient.requests = []
    monkeypatch.setattr(asr_mod.httpx, "AsyncClient", _RecordingClient)
    return _RecordingClient


@pytest.fixture
def recorded_asr_v1(monkeypatch):
    import app.providers.asr as asr_mod

    _RecordingClient.requests = []
    monkeypatch.setattr(asr_mod.httpx, "AsyncClient", _RecordingV1Client)
    return _RecordingV1Client


def _track(tmp_path: Path, owner_id: str, label: str) -> Track:
    path = tmp_path / f"{owner_id}.wav"
    path.write_bytes(b"RIFF....WAVEfmt ")
    return Track(path=path, label=label, owner_id=owner_id)


VOCABULARY = ("Kira Ashvale", "Greymarch", "The Ashen Covenant")


@pytest.mark.real_asr_probe
async def test_vocabulary_reaches_every_request_on_the_plain_path(
    tmp_path, recorded_asr
):
    tracks = [_track(tmp_path, "111", "Kira"), _track(tmp_path, "222", "Bryn")]

    await transcribe_with_optional_vad(
        tracks,
        "http://asr.lan:9000",
        "",
        None,
        vocabulary=VOCABULARY,
    )

    assert len(recorded_asr.requests) == 2
    for request in recorded_asr.requests:
        assert (
            request["data"]["initial_prompt"]
            == "Kira Ashvale, Greymarch, The Ashen Covenant"
        )


@pytest.mark.real_asr_probe
async def test_no_vocabulary_means_no_prompt_field_at_all(tmp_path, recorded_asr):
    """A campaign with nothing to say sends nothing, rather than an empty
    prompt the server would have to interpret."""
    await transcribe_with_optional_vad(
        [_track(tmp_path, "111", "Kira")], "http://asr.lan:9000", "", None
    )

    assert "initial_prompt" not in recorded_asr.requests[0]["data"]


@pytest.mark.real_asr_probe
async def test_vocabulary_reaches_every_span_on_the_vad_path(
    tmp_path, monkeypatch, recorded_asr
):
    """Every span, not just the first.

    A VAD-trimmed track is dozens to hundreds of separate requests and the
    provider holds no state between them, so a vocabulary attached once would
    bias one clip and leave the rest of the session exactly as it was — a
    difference nothing downstream could see.
    """
    spans = [(0.0, 30.0), (40.0, 55.0), (60.0, 62.0), (70.0, 71.0)]
    monkeypatch.setattr(audio_service, "_wav_duration_seconds", lambda p: 120.0)
    monkeypatch.setattr(audio_service, "_run_silencedetect", lambda *a, **k: "")
    monkeypatch.setattr(audio_service, "parse_silencedetect", lambda *a, **k: [])
    monkeypatch.setattr(audio_service, "compute_speech_spans", lambda *a, **k: spans)
    monkeypatch.setattr(
        audio_service,
        "_cut_segment",
        lambda src, start, end, dst: Path(dst).write_bytes(b"RIFF....WAVEfmt "),
    )
    # Spans past the probe's are cut a batch at a time (#684).
    monkeypatch.setattr(
        audio_service,
        "_cut_segments_batch",
        lambda src, batch: [d.write_bytes(b"RIFF....WAVEfmt ") for _a, _b, d in batch],
    )

    await transcribe_with_optional_vad(
        [_track(tmp_path, "111", "Kira")],
        "http://asr.lan:9000",
        "",
        SimpleNamespace(enabled=True, min_silence_ms=800, noise_floor_db=-35),
        vocabulary=VOCABULARY,
    )

    # One request per span, plus the language probe on the longest one — whose
    # transcript is kept and reused, which is why it must carry the vocabulary
    # too.
    assert len(recorded_asr.requests) == len(spans)
    assert all(
        r["data"]["initial_prompt"] == "Kira Ashvale, Greymarch, The Ashen Covenant"
        for r in recorded_asr.requests
    )


# ── 4. The task decides whether to build a list at all ────────────────────────


@pytest.mark.real_asr_probe
async def test_the_task_sends_the_campaign_list_to_a_provider_that_takes_one(
    db: AsyncSession, campaign: Campaign, gm_user: User, recorded_asr
):
    """The limit comes from the adapter that will actually run, not a constant.

    The bundled Whisper server declares 100 terms because that is what fits its
    prompt window; a managed provider will declare its own, and this is the seam
    that has to read it rather than assume.

    ``recorded_asr`` is here for its ``/health``: since #352 the bundled
    adapter's vocabulary style is discovered from the endpoint, so the limit
    this reads only exists once the server has said it honours prompts.
    """
    from app.services.settings_service import WhisperConfig
    from app.tasks.reminder_tasks import resolve_asr_vocabulary

    await _seed_wiki(db, campaign, gm_user)
    cfg = WhisperConfig(endpoint_url="http://asr.lan:9000", api_key="")

    vocabulary = await resolve_asr_vocabulary(db, campaign.id, cfg)

    assert isinstance(vocabulary, tuple)
    assert vocabulary[0] == "Kira Ashvale"
    assert "Greymarch" in vocabulary


@pytest.mark.real_asr_probe
async def test_a_provider_that_declares_no_vocabulary_support_gets_nothing(
    db: AsyncSession, campaign: Campaign, gm_user: User, monkeypatch, recorded_asr_v1
):
    """And the wiki is not queried at all — there is no point assembling a list
    nothing will read.

    The pre-#352 bundled server *is* that provider, which is what makes this
    worth testing against the real adapter rather than a stand-in: it accepts
    ``initial_prompt`` and ignores it, the adapter discovers that from
    ``/health`` and declares ``VocabularyStyle.NONE``, and a self-hoster who has
    not updated their image pays nothing for a bias nothing would apply.
    """
    from app.services import vocabulary_service
    from app.services.settings_service import WhisperConfig
    from app.tasks.reminder_tasks import resolve_asr_vocabulary

    await _seed_wiki(db, campaign, gm_user)

    async def _explode(*args, **kwargs):
        raise AssertionError("the wiki should not be queried for a mute provider")

    monkeypatch.setattr(vocabulary_service, "campaign_vocabulary", _explode)

    cfg = WhisperConfig(endpoint_url="http://asr.lan:9000", api_key="")
    assert await resolve_asr_vocabulary(db, campaign.id, cfg) == ()
