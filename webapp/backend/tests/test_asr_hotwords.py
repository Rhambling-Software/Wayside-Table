"""The campaign's names can ride in on ``hotwords`` instead (#577).

The bundled WhisperX server accepts the same list of proper nouns two ways.
``initial_prompt`` is a sentence the decoder is told it has just transcribed;
``hotwords`` is faster-whisper's dedicated bias for exactly this job. They are
alternatives rather than layers — both occupy the same slot in the prompt, and a
request carrying both is served as though only the initial prompt were there
(measured against the live server while this was written) — so the thing that
has to hold is that **exactly one** field is ever set, and that it is the one
the operator asked for.

Which of the two is better is an empirical question about one deployment's
audio, its model and its campaign's names. Nothing in the codebase can answer
it, so this is a switch plus a record of which arm each run was on, and what
these tests pin is the three things that make such a comparison trustworthy:

1. **The default is a decision, and it is pinned.** Since 4.7.0 unset means
   ``hotwords`` where the server declares it (the owner's call on #506's
   measurement, Q203), and the prompt where it does not, quietly. A default
   that moved again without a test failing would invalidate every comparison
   read back off ``summarisation_runs.vocabulary_style``.
2. **A fallback is loud.** Asking for hotwords from a server that does not
   declare them is a comparison that never ran, and it warns rather than
   silently transcribing on the other arm.
3. **The run says which arm it was on.** Attribution after the fact, from the
   database, rather than from someone's memory of when they changed the setting.
"""

from __future__ import annotations

import logging
import uuid
from pathlib import Path

import httpx
import pytest

from app.config import ASR_VOCABULARY_STYLES, Settings
from app.models.campaign import Campaign
from app.models.session import SchedulingMode, Session, SessionStatus
from app.models.user import User
from app.providers.asr import (
    LocalWhisperProvider,
    VocabularyStyle,
    configured_vocabulary_style,
    probe_local_whisper_capabilities,
)
from app.services import session_beat_service
from app.services.audio_service import SummarisationRecord

pytestmark = pytest.mark.real_asr_probe

ENDPOINT = "http://whisper.hotwords.invalid:9000"

#: The live bundled server's answer, field for field
#: (``curl -s http://<asr-host>:8091/health``, 2026-09-09).
V2_HEALTH = {
    "status": "ok",
    "device": "cuda",
    "model": "large-v3-turbo",
    "model_loaded": True,
    "api_version": 2,
    "capabilities": {
        "word_timestamps": True,
        "initial_prompt": True,
        "hotwords": True,
        "vad": True,
        "alignment": True,
        "concurrency_limit": 1,
    },
}

#: The image that shipped before the server grew hotwords. It still declares
#: ``initial_prompt``, which is what makes the fallback a real one rather than a
#: theoretical branch.
V2_HEALTH_NO_HOTWORDS = {
    **V2_HEALTH,
    "capabilities": {
        k: v for k, v in V2_HEALTH["capabilities"].items() if k != "hotwords"
    },
}

VOCABULARY = ("Kira Ashvale", "Greymarch", "The Ashen Covenant")
JOINED = "Kira Ashvale, Greymarch, The Ashen Covenant"


@pytest.fixture
def style(monkeypatch):
    """Set ``QB_ASR_VOCABULARY_STYLE`` for one test.

    The knob is read through the ``app.config`` singleton rather than from the
    environment at each use, so this patches the singleton — which is also what
    proves the adapter reads it late rather than freezing it at import.
    """
    from app.config import settings

    def _set(value: str) -> None:
        monkeypatch.setattr(settings, "asr_vocabulary_style", value)
        # As compose would: the adapter tells a chosen style from the default
        # by the environment variable being there.
        monkeypatch.setenv("QB_ASR_VOCABULARY_STYLE", value)

    return _set


def _install(monkeypatch, body):
    """Answer ``/health`` in-process with *body*."""

    class _Mocked(httpx.AsyncClient):
        def __init__(self, *args, **kwargs):
            kwargs["transport"] = httpx.MockTransport(
                lambda request: httpx.Response(200, json=body)
            )
            super().__init__(*args, **kwargs)

    monkeypatch.setattr(httpx, "AsyncClient", _Mocked)


# ── 1. What the switch resolves to, against what the server declares ──────────


async def test_the_default_is_hotwords_when_the_server_offers_them(monkeypatch):
    """Unset, a server that declares both gets hotwords (#506, Q203).

    The live server declares *both* mechanisms, so nothing about the server
    decides this — only the default does. If this ever fails, every deployment
    that has not opted in has silently changed arms.
    """
    _install(monkeypatch, V2_HEALTH)

    caps = await probe_local_whisper_capabilities(ENDPOINT)

    assert caps.vocabulary is VocabularyStyle.HOTWORDS
    assert caps.max_vocabulary_terms == 100


async def test_the_default_falls_back_to_the_prompt_quietly(monkeypatch, caplog):
    """An older server without hotwords gets the prompt, as every earlier
    release sent it, and no warning: nobody asked for hotwords on purpose."""
    _install(monkeypatch, V2_HEALTH_NO_HOTWORDS)

    with caplog.at_level(logging.WARNING, logger="app.providers.asr"):
        caps = await probe_local_whisper_capabilities(ENDPOINT)

    assert caps.vocabulary is VocabularyStyle.INITIAL_PROMPT
    assert not [r for r in caplog.records if r.levelno >= logging.WARNING], caplog.text


async def test_asking_for_hotwords_gets_hotwords_when_the_server_declares_them(
    monkeypatch, style
):
    style("hotwords")
    _install(monkeypatch, V2_HEALTH)

    caps = await probe_local_whisper_capabilities(ENDPOINT)

    assert caps.vocabulary is VocabularyStyle.HOTWORDS
    # The same cap: hotwords ride in the same 224-token slot the prompt does, so
    # the reason for the number does not change with the field it is spelled in.
    assert caps.max_vocabulary_terms == 100


async def test_hotwords_fall_back_to_the_prompt_and_say_so(monkeypatch, style, caplog):
    """The failure this switch is most likely to hit in the wild.

    A self-hoster upgrades Quest Board and not the ASR image, sets the flag, and
    would otherwise run their whole comparison on the arm they were trying to
    move off — with every session looking exactly as it did before and nothing
    naming the reason.
    """
    style("hotwords")
    _install(monkeypatch, V2_HEALTH_NO_HOTWORDS)

    with caplog.at_level(logging.WARNING, logger="app.providers.asr"):
        caps = await probe_local_whisper_capabilities(ENDPOINT)

    assert caps.vocabulary is VocabularyStyle.INITIAL_PROMPT
    assert any(
        "does not declare hotwords" in record.message for record in caplog.records
    ), caplog.text


async def test_none_declares_no_vocabulary_at_all(monkeypatch, style):
    """The control arm, and it has to be genuinely free.

    ``NONE`` is what ``resolve_asr_vocabulary`` reads to decide whether to query
    the wiki at all, so this is not merely "do not send the field" — it is "do
    not assemble the list".
    """
    style("none")
    _install(monkeypatch, V2_HEALTH)

    caps = await probe_local_whisper_capabilities(ENDPOINT)

    assert caps.vocabulary is VocabularyStyle.NONE
    assert caps.max_vocabulary_terms is None


async def test_a_v1_server_is_still_mute_whatever_the_switch_says(monkeypatch, style):
    """The switch cannot conjure a capability. A pre-#352 server accepts either
    field and ignores both, and #352's pessimism outranks a preference."""
    style("hotwords")
    _install(monkeypatch, {"status": "ok", "model_loaded": True})

    caps = await probe_local_whisper_capabilities(ENDPOINT)

    assert caps.vocabulary is VocabularyStyle.NONE


def test_an_unreadable_setting_falls_back_rather_than_raising(monkeypatch):
    """A provenance switch must not be able to fail a recording.

    ``Settings`` validates the knob at boot, so this is unreachable through the
    supported path — which is precisely why the fallback needs a test: nothing
    else would notice it rotting.
    """
    from app.config import settings

    monkeypatch.setattr(settings, "asr_vocabulary_style", "keyterms-please")

    assert configured_vocabulary_style() is VocabularyStyle.HOTWORDS


# ── 2. The switch is validated at boot ────────────────────────────────────────


def test_a_typo_in_the_switch_refuses_to_boot():
    """Silent in every other way: the pipeline keeps working, and every run of
    the operator's comparison is on the default arm."""
    with pytest.raises(ValueError, match="QB_ASR_VOCABULARY_STYLE"):
        Settings(
            secret_key="x" * 32,
            database_url="postgresql+asyncpg://u:p@h/d",
            database_migrate_url="postgresql+asyncpg://u:p@h/d",
            oidc_discovery_url="http://x/.well-known/openid-configuration",
            oidc_client_id="id",
            oidc_client_secret="secret",
            oidc_redirect_uri="http://x/callback",
            asr_vocabulary_style="hotword",
        )


def test_every_documented_style_is_one_the_provider_layer_knows():
    """The knob and the enum are two spellings of one set, in two modules.

    A value ``Settings`` accepts and ``VocabularyStyle`` has never heard of
    would pass boot validation and then fall back at request time — the exact
    silent-default failure the validator exists to prevent.
    """
    assert {VocabularyStyle(v) for v in ASR_VOCABULARY_STYLES} == {
        VocabularyStyle.INITIAL_PROMPT,
        VocabularyStyle.HOTWORDS,
        VocabularyStyle.NONE,
    }


# ── 3. Which field actually goes on the wire ──────────────────────────────────
#
# The constructor is replaced rather than the method, so the assertion is on the
# multipart form the server would have seen, not on a call to a mock. Both
# halves of every assertion matter: the two fields share Whisper's previous-text
# slot, and a request carrying both is served as though only the initial prompt
# were there — so "the right one is present" without "the other is absent" would
# pass while the comparison silently never ran.


class _FakeResponse:
    status_code = 200

    def __init__(self, payload):
        self._payload = payload
        self.text = str(payload)

    def json(self):
        return self._payload


class _RecordingClient:
    """Records every request the adapter makes, and answers ``/health``."""

    requests: list = []
    probes: list = []
    health: dict = V2_HEALTH

    def __init__(self, *args, **kwargs):
        pass

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    async def get(self, url, **kwargs):
        _RecordingClient.probes.append(url)
        return _FakeResponse(dict(type(self).health))

    async def post(self, url, **kwargs):
        _RecordingClient.requests.append(dict(kwargs.get("data") or {}))
        return _FakeResponse(
            {
                "segments": [{"start": 0.0, "end": 1.0, "text": "we ride for it"}],
                "language": "en",
            }
        )


@pytest.fixture
def recorded(monkeypatch):
    import app.providers.asr as asr_mod

    _RecordingClient.requests = []
    _RecordingClient.probes = []
    _RecordingClient.health = V2_HEALTH
    monkeypatch.setattr(asr_mod.httpx, "AsyncClient", _RecordingClient)
    return _RecordingClient


async def _submit(tmp_path: Path):
    audio = tmp_path / "111.wav"
    audio.write_bytes(b"RIFF....WAVEfmt ")
    await LocalWhisperProvider(ENDPOINT).submit(
        track_id="111", audio_path=audio, language="en", vocabulary=VOCABULARY
    )


async def test_the_default_sends_hotwords_and_not_the_prompt(tmp_path, recorded):
    await _submit(tmp_path)

    (form,) = recorded.requests
    assert form["hotwords"] == JOINED
    assert "initial_prompt" not in form


async def test_the_prompt_mode_sends_the_prompt_and_not_hotwords(
    tmp_path, recorded, style
):
    style("initial_prompt")

    await _submit(tmp_path)

    (form,) = recorded.requests
    assert form["initial_prompt"] == JOINED
    assert "hotwords" not in form


async def test_hotwords_mode_sends_hotwords_and_not_the_prompt(
    tmp_path, recorded, style
):
    style("hotwords")

    await _submit(tmp_path)

    (form,) = recorded.requests
    assert form["hotwords"] == JOINED
    assert "initial_prompt" not in form


async def test_none_sends_neither_field(tmp_path, recorded, style):
    style("none")

    await _submit(tmp_path)

    (form,) = recorded.requests
    assert "hotwords" not in form
    assert "initial_prompt" not in form


async def test_the_terms_are_joined_the_same_way_in_both_fields(
    tmp_path, recorded, style
):
    """One string, comma-joined, whichever field carries it.

    The server takes a single string either way, and the comma-joined list is
    what #355 measured its ten-to-twenty-five points of proper-noun recall
    against — so changing the join for one arm would make the comparison a test
    of the separator as much as of the mechanism.
    """
    from app.providers.asr import reset_capability_cache

    style("initial_prompt")
    await _submit(tmp_path)
    default_form = recorded.requests[-1]

    style("hotwords")
    # The switch is resolved at probe time and cached per endpoint, so a test
    # that moves it mid-run has to invalidate what the first half discovered —
    # which is the same reason an operator restarts the worker.
    reset_capability_cache()
    await _submit(tmp_path)

    assert default_form["initial_prompt"] == recorded.requests[-1]["hotwords"]


# ── 4. The task skips the wiki entirely on the control arm ────────────────────


async def test_the_control_arm_does_not_even_query_the_wiki(
    db, campaign: Campaign, monkeypatch, recorded, style
):
    """``none`` costs nothing, which is what makes it usable as a control.

    Sending an empty list would be the same *transcription* and a different
    amount of work; this asserts the second half.
    """
    from app.services import vocabulary_service
    from app.services.settings_service import WhisperConfig
    from app.tasks.reminder_tasks import resolve_asr_vocabulary

    style("none")

    async def _explode(*args, **kwargs):
        raise AssertionError("the wiki must not be queried on the control arm")

    monkeypatch.setattr(vocabulary_service, "campaign_vocabulary", _explode)

    cfg = WhisperConfig(endpoint_url=ENDPOINT, api_key="")
    assert await resolve_asr_vocabulary(db, campaign.id, cfg) == ()


async def test_the_log_line_names_the_arm_that_ran(
    db, campaign: Campaign, caplog, recorded, style
):
    """#577's switch is only auditable if the worker log agrees with the
    database about which arm a session was on."""
    from app.services.settings_service import WhisperConfig
    from app.tasks.reminder_tasks import resolve_asr_vocabulary

    style("hotwords")
    cfg = WhisperConfig(endpoint_url=ENDPOINT, api_key="")

    with caplog.at_level(logging.INFO, logger="app.tasks.reminder_tasks"):
        await resolve_asr_vocabulary(db, campaign.id, cfg)

    assert any(
        "style=hotwords" in record.getMessage() for record in caplog.records
    ), caplog.text


# ── 5. The run records which arm it was on ────────────────────────────────────


async def _session_row(db):
    suffix = uuid.uuid4()
    gm = User(
        oidc_sub=f"hotwords-gm-{suffix}",
        oidc_issuer="http://test-issuer",
        display_name="GM",
        email=f"hotwords-{suffix}@test.example",
    )
    db.add(gm)
    await db.flush()
    campaign = Campaign(name=f"Hotwords Campaign {suffix}", owner_id=gm.id)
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


async def test_the_run_records_the_style_and_the_response_carries_it(db):
    from app.tasks.reminder_tasks import _persist_summarisation_run

    session = await _session_row(db)

    await _persist_summarisation_run(
        db,
        session,
        record=SummarisationRecord(vocabulary_style="hotwords"),
        identities=[],
        model="qwen3.5",
    )

    run = await session_beat_service.latest_run(db, session.id)
    assert run.vocabulary_style == "hotwords"
    assert session_beat_service.to_response(run, transcript="").vocabulary_style == (
        "hotwords"
    )


async def test_a_run_that_did_not_transcribe_records_nothing_rather_than_none(db):
    """NULL is "not recorded"; ``"none"`` is "transcribed with no bias".

    A re-summarisation reads a transcript somebody else's ASR produced, so
    stamping it with today's setting would attribute that transcript to an arm
    it was never on — which is worse than saying nothing, because a comparison
    would count it.
    """
    from app.tasks.reminder_tasks import _persist_summarisation_run

    session = await _session_row(db)

    await _persist_summarisation_run(
        db, session, record=SummarisationRecord(), identities=[], model="qwen3.5"
    )

    run = await session_beat_service.latest_run(db, session.id)
    assert run.vocabulary_style is None
    assert session_beat_service.to_response(run, transcript="").vocabulary_style is None


def test_the_style_resolver_reads_the_probe_rather_than_repeating_it(
    monkeypatch, recorded, style
):
    """It runs on the pipeline's hot path after ``resolve_asr_vocabulary`` has
    probed, so it must be a cache read — a second ``/health`` per session would
    be a request made only to fill in a provenance column."""
    from app.services.settings_service import WhisperConfig
    from app.tasks.reminder_tasks import resolve_asr_vocabulary_style

    style("hotwords")
    cfg = WhisperConfig(endpoint_url=ENDPOINT, api_key="")

    # Nothing has probed: the pessimistic answer, and not a byte on the wire.
    assert resolve_asr_vocabulary_style(cfg) == "none"
    assert recorded.probes == []
    assert recorded.requests == []


async def test_the_style_resolver_reports_the_arm_once_discovery_has_run(
    db, campaign: Campaign, recorded, style
):
    from app.services.settings_service import WhisperConfig
    from app.tasks.reminder_tasks import (
        resolve_asr_vocabulary,
        resolve_asr_vocabulary_style,
    )

    style("hotwords")
    cfg = WhisperConfig(endpoint_url=ENDPOINT, api_key="")

    await resolve_asr_vocabulary(db, campaign.id, cfg)

    assert resolve_asr_vocabulary_style(cfg) == "hotwords"


def test_no_endpoint_means_unknown_rather_than_a_guess():
    from app.tasks.reminder_tasks import resolve_asr_vocabulary_style

    assert resolve_asr_vocabulary_style(None) is None


# ── 6. The migration ──────────────────────────────────────────────────────────


def _scripts():
    from alembic.config import Config
    from alembic.script import ScriptDirectory

    backend_root = Path(__file__).resolve().parent.parent
    config = Config(str(backend_root / "alembic.ini"))
    config.set_main_option("script_location", str(backend_root / "alembic"))
    return ScriptDirectory.from_config(config)


def test_this_migration_is_on_the_one_chain():
    """It was the head; #579 chained ``6b7c8d9e0f1a`` onto it.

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
    assert "4f5a6b7c8d9e" in chain
    assert scripts.get_revision("4f5a6b7c8d9e").down_revision == "3e4f5a6b7c8d"


def test_the_migration_adds_the_column_as_raw_ddl_and_leaves_old_rows_null():
    source = (
        Path(__file__).resolve().parent.parent
        / "alembic"
        / "versions"
        / "4f5a6b7c8d9e_asr_vocabulary_style.py"
    ).read_text(encoding="utf-8")

    assert "ALTER TABLE summarisation_runs ADD COLUMN vocabulary_style TEXT" in source
    # NULL means "nothing recorded a style on this run", which is what an
    # existing row must say — a DEFAULT would put every historic run on an arm.
    assert "DEFAULT" not in source
    # The style set belongs to the provider layer and is expected to grow, so
    # nothing constrains the column: a database enum or a CHECK would make every
    # future style a migration for a value nothing joins on. (And CLAUDE.md
    # forbids sa.Enum in DDL besides.)
    assert "sa.Enum(" not in source
    assert "ADD CONSTRAINT" not in source
