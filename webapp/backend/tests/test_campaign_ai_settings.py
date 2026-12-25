"""Per-campaign AI providers: resolution, secrecy, and who may change them (#128).

Three things here are worth more than the rest, because getting any of them
wrong is not a bug you notice:

**Precedence.** One instance, several groups, two independent sides. A test that
only checks "the override wins" would pass on an implementation that also makes
the ASR side follow the LLM side, or that keeps honouring an override after an
admin has switched the feature off.

**Secrecy.** A key that reaches the response, or the row in plaintext, is not a
failing feature — it is a leak that works perfectly. Both are asserted against
the raw storage and the raw response body rather than through a helper that
would be just as capable of hiding the problem.

**Authorisation.** A GM of *another* campaign is the interesting negative case,
not an anonymous request: the routes are campaign-scoped, and "logged in and a
GM somewhere" is the shape of the mistake that actually gets made.
"""

import uuid

import pytest
from sqlalchemy import select

from app.config import settings
from app.models.campaign import Campaign, CampaignMember, MemberRole
from app.models.campaign_ai_settings import CampaignAiSettings
from app.services import campaign_ai_service, settings_service

INSTANCE_LLM_URL = "https://llm.instance.example/v1"
INSTANCE_ASR_URL = "https://asr.instance.example"
CAMPAIGN_LLM_URL = "https://llm.thegroup.example/v1"
CAMPAIGN_ASR_URL = "https://api.groq.com/openai/v1"

CAMPAIGN_LLM_KEY = "sk-campaign-llm-do-not-leak"
CAMPAIGN_ASR_KEY = "sk-campaign-asr-do-not-leak"


@pytest.fixture(autouse=True)
def _reset_undecryptable_dedupe():
    """Module-level warn-once state; keep tests independent."""
    campaign_ai_service._undecryptable_warned.clear()


async def _set_instance_defaults(db):
    await settings_service.set_setting(
        db,
        settings_service.KEY_LLM,
        {"endpoint_url": INSTANCE_LLM_URL, "api_key": "instance-llm-key"},
    )
    await settings_service.set_setting(
        db,
        settings_service.KEY_WHISPER,
        {"endpoint_url": INSTANCE_ASR_URL, "api_key": "instance-asr-key"},
    )


async def _enable_overrides(db, enabled=True):
    await settings_service.set_setting(
        db,
        settings_service.KEY_ALLOW_CAMPAIGN_AI_OVERRIDES,
        {"enabled": enabled},
    )


async def _write_override(db, campaign_id, **columns):
    return await campaign_ai_service.upsert_row(
        db, campaign_id, updated_by_id=None, values=columns
    )


# ── Resolution precedence ─────────────────────────────────────────────────────


async def test_no_campaign_in_scope_resolves_the_instance_default(db, campaign):
    """The whole existing product passes nothing, and must not change."""
    await _set_instance_defaults(db)
    await _enable_overrides(db)
    await _write_override(
        db,
        campaign.id,
        llm_endpoint_url=CAMPAIGN_LLM_URL,
        asr_endpoint_url=CAMPAIGN_ASR_URL,
    )

    llm = await settings_service.get_llm_config(db)
    asr = await settings_service.get_whisper_config(db)

    assert llm.endpoint_url == INSTANCE_LLM_URL
    assert asr.endpoint_url == INSTANCE_ASR_URL


async def test_toggle_off_makes_an_existing_override_inert(db, campaign):
    """One admin switch, every override, nothing deleted.

    The row is written *and* asserted to still exist afterwards: "off" has to
    mean inert rather than destroyed, or an admin investigating an unexpected
    outbound endpoint can never turn it back on for the group that needs it.
    """
    await _set_instance_defaults(db)
    await _enable_overrides(db, enabled=False)
    await _write_override(db, campaign.id, llm_endpoint_url=CAMPAIGN_LLM_URL)

    llm = await settings_service.get_llm_config(db, campaign_id=campaign.id)

    assert llm.endpoint_url == INSTANCE_LLM_URL
    row = await campaign_ai_service.get_row(db, campaign.id)
    assert row is not None and row.llm_endpoint_url == CAMPAIGN_LLM_URL


async def test_the_two_sides_resolve_independently(db, campaign):
    """ "My own LLM, the instance's Whisper" is an ordinary configuration."""
    await _set_instance_defaults(db)
    await _enable_overrides(db)
    await _write_override(
        db,
        campaign.id,
        llm_endpoint_url=CAMPAIGN_LLM_URL,
        llm_model="gpt-4o",
        # ASR deliberately left unset.
        asr_endpoint_url=None,
    )

    llm = await settings_service.get_llm_config(db, campaign_id=campaign.id)
    asr = await settings_service.get_whisper_config(db, campaign_id=campaign.id)

    assert llm.endpoint_url == CAMPAIGN_LLM_URL
    assert llm.model == "gpt-4o"
    assert asr.endpoint_url == INSTANCE_ASR_URL


async def test_one_campaigns_address_is_never_anothers(db, campaign):
    """An override belongs to its campaign: another one gets the instance's."""
    other = Campaign(
        name="Other Table", game_system="D&D 5e", owner_id=campaign.owner_id
    )
    db.add(other)
    await db.flush()
    await _set_instance_defaults(db)
    await _enable_overrides(db)
    await _write_override(
        db,
        campaign.id,
        llm_endpoint_url=CAMPAIGN_LLM_URL,
        asr_endpoint_url=CAMPAIGN_ASR_URL,
    )

    own_llm = await settings_service.get_llm_config(db, campaign_id=campaign.id)
    own_asr = await settings_service.get_whisper_config(db, campaign_id=campaign.id)
    assert (own_llm.endpoint_url, own_llm.campaign_address) == (CAMPAIGN_LLM_URL, True)
    assert (own_asr.endpoint_url, own_asr.campaign_address) == (CAMPAIGN_ASR_URL, True)

    llm = await settings_service.get_llm_config(db, campaign_id=other.id)
    asr = await settings_service.get_whisper_config(db, campaign_id=other.id)
    assert (llm.endpoint_url, llm.campaign_address) == (INSTANCE_LLM_URL, False)
    assert (asr.endpoint_url, asr.campaign_address) == (INSTANCE_ASR_URL, False)


async def test_a_blank_endpoint_is_not_an_override(db, campaign):
    """A row full of whitespace must resolve as "nothing set", not as a broken
    endpoint. A GM who clears the field is asking for the instance default."""
    await _set_instance_defaults(db)
    await _enable_overrides(db)
    await _write_override(db, campaign.id, llm_endpoint_url="   ", llm_model="local")

    llm = await settings_service.get_llm_config(db, campaign_id=campaign.id)

    assert llm.endpoint_url == INSTANCE_LLM_URL


async def test_the_campaigns_key_and_provider_travel_with_its_endpoint(db, campaign):
    await _set_instance_defaults(db)
    await _enable_overrides(db)
    await _write_override(
        db,
        campaign.id,
        llm_endpoint_url=CAMPAIGN_LLM_URL,
        llm_api_key=campaign_ai_service.encode_api_key(CAMPAIGN_LLM_KEY),
        llm_provider="anthropic",
        llm_model="claude-haiku-4-5",
    )

    llm = await settings_service.get_llm_config(db, campaign_id=campaign.id)

    assert llm.api_key == CAMPAIGN_LLM_KEY
    assert llm.provider == "anthropic"
    # Resolved through the same known-model table the instance config uses,
    # rather than silently defaulting the window down (#331, #336).
    assert llm.context_tokens == 200_000


async def test_an_explicit_window_beats_the_known_model_table(db, campaign):
    """The case a self-hosted llama.cpp needs: nothing outside the server can
    infer --ctx-size divided by --parallel."""
    await _set_instance_defaults(db)
    await _enable_overrides(db)
    await _write_override(
        db,
        campaign.id,
        llm_endpoint_url=CAMPAIGN_LLM_URL,
        llm_model="claude-haiku-4-5",
        llm_context_tokens=65_536,
    )

    llm = await settings_service.get_llm_config(db, campaign_id=campaign.id)

    assert llm.context_tokens == 65_536


async def test_the_asr_side_carries_its_own_provider_and_model(db, campaign):
    await _set_instance_defaults(db)
    await _enable_overrides(db)
    await _write_override(
        db,
        campaign.id,
        asr_endpoint_url=CAMPAIGN_ASR_URL,
        asr_api_key=campaign_ai_service.encode_api_key(CAMPAIGN_ASR_KEY),
        asr_provider="openai",
        asr_model="whisper-large-v3-turbo",
    )

    asr = await settings_service.get_whisper_config(db, campaign_id=campaign.id)

    assert asr.endpoint_url.startswith("https://api.groq.com")
    assert asr.api_key == CAMPAIGN_ASR_KEY
    assert asr.provider == "openai"
    assert asr.model == "whisper-large-v3-turbo"


async def test_an_override_in_effect_never_falls_back_to_the_instance(db, campaign):
    """A rejected campaign endpoint resolves to "not configured", not to the
    admin's endpoint.

    Falling back would take a group that deliberately chose their own provider
    and quietly send their session audio to the instance's instead — a privacy
    decision made silently on someone else's behalf. A visible failure is the
    better half of that trade, so this asserts ``None`` rather than a URL.
    """
    await _set_instance_defaults(db)
    await _enable_overrides(db)
    await _write_override(
        db,
        campaign.id,
        llm_endpoint_url="http://169.254.169.254/latest/meta-data/",
        asr_endpoint_url="http://10.0.0.5:9000",
    )

    assert await settings_service.get_llm_config(db, campaign_id=campaign.id) is None
    assert (
        await settings_service.get_whisper_config(db, campaign_id=campaign.id) is None
    )


async def test_require_llm_config_blames_the_campaign_when_the_campaign_is_wrong(
    db, campaign
):
    """ "Set it in Admin" is advice a GM cannot act on."""
    await _set_instance_defaults(db)
    await _enable_overrides(db)
    await _write_override(db, campaign.id, llm_endpoint_url="http://127.0.0.1:8080")

    with pytest.raises(settings_service.LlmNotConfiguredError) as exc:
        await settings_service.require_llm_config(db, campaign_id=campaign.id)

    assert "campaign" in str(exc.value).lower()
    assert "Admin" not in str(exc.value)


# ── The SSRF guard, unchanged for a non-admin ─────────────────────────────────


@pytest.mark.parametrize(
    "blocked",
    [
        "http://127.0.0.1:11434",
        "http://10.1.1.7:8080/v1",
        "http://169.254.169.254/latest/meta-data/",
        "http://192.168.0.10/v1",
        "http://localhost.:11434",
        "http://127.1:11434",
        "http://0x7f.0.0.1:11434",
        "http://169.254.43518/latest/meta-data/",
        "http://[::ffff:10.1.1.7]:8080/v1",
        "http://[fd00:ec2::254]/latest/meta-data/",
    ],
)
async def test_a_private_range_endpoint_is_refused(db, campaign, gm_client, blocked):
    """The guard is the reason this form can be handed to a non-admin at all."""
    await _enable_overrides(db)

    resp = await gm_client.put(
        f"/api/campaigns/{campaign.id}/ai-settings",
        json={"llm_endpoint_url": blocked},
    )

    assert resp.status_code == 400, resp.text
    assert await campaign_ai_service.get_row(db, campaign.id) is None


async def test_the_bundled_internal_hosts_are_still_reachable(db, campaign, gm_client):
    """A self-hoster pointing at the compose-network ``ollama``/``whisper``
    services must keep working — the same allowance the instance settings get."""
    await _enable_overrides(db)

    resp = await gm_client.put(
        f"/api/campaigns/{campaign.id}/ai-settings",
        json={
            "llm_endpoint_url": "http://ollama:11434",
            "asr_endpoint_url": "http://whisper:9000",
        },
    )

    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["llm_endpoint_url"].startswith("http://ollama:11434")
    assert body["asr_endpoint_url"].startswith("http://whisper:9000")


# ── Secrecy ───────────────────────────────────────────────────────────────────


async def test_the_key_is_ciphertext_in_the_row(db, campaign, gm_client):
    """Read the column itself, not through the decrypting accessor.

    Going through ``decode_api_key`` would prove nothing about what is on disk,
    in the ``pg_dump``, or in the off-host archive — which is the whole claim.
    """
    await _enable_overrides(db)

    resp = await gm_client.put(
        f"/api/campaigns/{campaign.id}/ai-settings",
        json={
            "llm_endpoint_url": CAMPAIGN_LLM_URL,
            "llm_api_key": CAMPAIGN_LLM_KEY,
            "asr_endpoint_url": CAMPAIGN_ASR_URL,
            "asr_api_key": CAMPAIGN_ASR_KEY,
            "asr_provider": "openai",
            "asr_model": "whisper-large-v3-turbo",
        },
    )
    assert resp.status_code == 200, resp.text

    stored = await db.scalar(
        select(CampaignAiSettings).where(CampaignAiSettings.campaign_id == campaign.id)
    )
    assert CAMPAIGN_LLM_KEY not in (stored.llm_api_key or "")
    assert CAMPAIGN_ASR_KEY not in (stored.asr_api_key or "")
    assert stored.llm_api_key and stored.asr_api_key
    # And it is genuinely reversible, not merely mangled.
    assert campaign_ai_service.decode_api_key(stored, "llm_api_key") == CAMPAIGN_LLM_KEY
    assert campaign_ai_service.decode_api_key(stored, "asr_api_key") == CAMPAIGN_ASR_KEY


async def test_no_response_ever_carries_the_key(db, campaign, gm_client):
    """Asserted against the whole raw body, so a new field cannot reintroduce it."""
    await _enable_overrides(db)
    await gm_client.put(
        f"/api/campaigns/{campaign.id}/ai-settings",
        json={
            "llm_endpoint_url": CAMPAIGN_LLM_URL,
            "llm_api_key": CAMPAIGN_LLM_KEY,
        },
    )

    resp = await gm_client.get(f"/api/campaigns/{campaign.id}/ai-settings")

    assert resp.status_code == 200, resp.text
    assert CAMPAIGN_LLM_KEY not in resp.text
    body = resp.json()
    assert body["llm_api_key_set"] is True
    assert body["asr_api_key_set"] is False
    assert "llm_api_key" not in body


async def test_a_blank_key_preserves_and_the_clear_flag_deletes(
    db, campaign, gm_client
):
    """A form that cannot show you your key cannot ask you to retype it."""
    await _enable_overrides(db)
    await gm_client.put(
        f"/api/campaigns/{campaign.id}/ai-settings",
        json={"llm_endpoint_url": CAMPAIGN_LLM_URL, "llm_api_key": CAMPAIGN_LLM_KEY},
    )

    kept = await gm_client.put(
        f"/api/campaigns/{campaign.id}/ai-settings",
        json={"llm_endpoint_url": CAMPAIGN_LLM_URL, "llm_model": "gpt-4o"},
    )
    assert kept.json()["llm_api_key_set"] is True
    assert kept.json()["llm_model"] == "gpt-4o"

    cleared = await gm_client.put(
        f"/api/campaigns/{campaign.id}/ai-settings",
        json={"llm_endpoint_url": CAMPAIGN_LLM_URL, "clear_llm_key": True},
    )
    assert cleared.json()["llm_api_key_set"] is False


async def test_an_undecryptable_key_does_not_borrow_the_instances(
    db, campaign, monkeypatch
):
    """A database restored without its .env must not silently reroute a group's
    audio to the admin's provider."""
    await _set_instance_defaults(db)
    await _enable_overrides(db)
    await _write_override(
        db,
        campaign.id,
        llm_endpoint_url=CAMPAIGN_LLM_URL,
        llm_api_key=campaign_ai_service.encode_api_key(CAMPAIGN_LLM_KEY),
    )

    monkeypatch.setattr(settings, "secret_key", "f" * 32)
    llm = await settings_service.get_llm_config(db, campaign_id=campaign.id)

    assert llm is not None
    assert llm.endpoint_url == CAMPAIGN_LLM_URL  # still the campaign's own
    assert llm.api_key == ""  # but with no credential, which fails visibly


# ── Authorisation ─────────────────────────────────────────────────────────────


async def test_the_read_survives_the_instance_toggle_but_the_write_does_not(
    db, campaign, gm_client
):
    """#777: a GM may read their own campaign's AI settings while the instance
    switch is off. Writes stay refused — this is the test that protects that
    half of the decision, so it must not be skipped."""
    await _enable_overrides(db, enabled=False)

    read = await gm_client.get(f"/api/campaigns/{campaign.id}/ai-settings")
    assert read.status_code == 200, read.text
    assert read.json()["overrides_allowed"] is False

    write = await gm_client.put(
        f"/api/campaigns/{campaign.id}/ai-settings",
        json={"llm_endpoint_url": CAMPAIGN_LLM_URL},
    )
    assert write.status_code == 403
    # The detail has to name who can fix it; a GM cannot.
    assert "admin" in write.json()["detail"].lower()


async def test_reading_stored_overrides_while_switched_off(db, campaign, gm_client):
    """The case #777 is for: set up while on, then an admin switches it off.
    The GM must still see what is stored, distinguishable from "never set up"
    only by ``overrides_allowed`` — the fields alone look the same as a
    campaign that never had overrides, so both are asserted here."""
    await _enable_overrides(db, enabled=True)
    await _write_override(
        db,
        campaign.id,
        llm_endpoint_url=CAMPAIGN_LLM_URL,
        llm_api_key=campaign_ai_service.encode_api_key(CAMPAIGN_LLM_KEY),
        llm_model="gpt-4o",
    )
    await _enable_overrides(db, enabled=False)

    resp = await gm_client.get(f"/api/campaigns/{campaign.id}/ai-settings")

    assert resp.status_code == 200, resp.text
    assert CAMPAIGN_LLM_KEY not in resp.text
    body = resp.json()
    assert body["overrides_allowed"] is False
    assert body["llm_endpoint_url"] == CAMPAIGN_LLM_URL
    assert body["llm_model"] == "gpt-4o"
    assert body["llm_api_key_set"] is True
    assert "llm_api_key" not in body


async def test_overrides_allowed_is_true_when_the_switch_is_on(db, campaign, gm_client):
    await _enable_overrides(db, enabled=True)

    resp = await gm_client.get(f"/api/campaigns/{campaign.id}/ai-settings")

    assert resp.status_code == 200, resp.text
    assert resp.json()["overrides_allowed"] is True


async def test_a_player_may_not_read_the_settings(
    db, campaign_with_player, player_client
):
    await _enable_overrides(db)

    resp = await player_client.get(
        f"/api/campaigns/{campaign_with_player.id}/ai-settings"
    )

    assert resp.status_code == 403


async def test_a_player_may_not_read_the_settings_even_while_the_switch_is_off(
    db, campaign_with_player, player_client
):
    """The read relaxation in #777 is for the GM only — ``require_gm`` still
    gates a player out regardless of the instance switch."""
    await _enable_overrides(db, enabled=False)

    resp = await player_client.get(
        f"/api/campaigns/{campaign_with_player.id}/ai-settings"
    )

    assert resp.status_code == 403


async def test_a_gm_of_another_campaign_is_refused(
    db, campaign, gm_client, player_user
):
    """The interesting negative case: authenticated, and a GM — elsewhere.

    One authenticated client per test (the GM's), with the *other* campaign
    being the one the GM has no role in, rather than a second client.
    """
    other = Campaign(name="Someone else's game", owner_id=player_user.id)
    db.add(other)
    await db.flush()
    db.add(
        CampaignMember(campaign_id=other.id, user_id=player_user.id, role=MemberRole.gm)
    )
    await db.flush()
    await _enable_overrides(db)

    resp = await gm_client.get(f"/api/campaigns/{other.id}/ai-settings")

    assert resp.status_code == 403


async def test_an_unknown_provider_is_rejected_at_save_time(db, campaign, gm_client):
    """A typo here would otherwise become every summary failing hours later."""
    await _enable_overrides(db)

    resp = await gm_client.put(
        f"/api/campaigns/{campaign.id}/ai-settings",
        json={"llm_endpoint_url": CAMPAIGN_LLM_URL, "llm_provider": "anthropc"},
    )

    assert resp.status_code == 400
    assert "anthropc" in resp.json()["detail"]


# ── Round trip and removal ────────────────────────────────────────────────────


async def test_a_campaign_with_nothing_set_reads_as_instance_defaults(
    db, campaign, gm_client
):
    """ "No overrides" is a state, not a missing resource — the form renders
    either way, so this is 200 rather than 404."""
    await _enable_overrides(db)

    resp = await gm_client.get(f"/api/campaigns/{campaign.id}/ai-settings")

    assert resp.status_code == 200
    body = resp.json()
    assert body["llm_using_instance_default"] is True
    assert body["asr_using_instance_default"] is True
    assert body["llm_endpoint_url"] == ""
    # The registry is the source of truth for what exists, not the front end.
    assert "anthropic" in body["llm_provider_choices"]
    assert "local_whisper" in body["asr_provider_choices"]


async def test_clearing_one_side_returns_only_that_side_to_the_default(
    db, campaign, gm_client
):
    await _set_instance_defaults(db)
    await _enable_overrides(db)
    await gm_client.put(
        f"/api/campaigns/{campaign.id}/ai-settings",
        json={
            "llm_endpoint_url": CAMPAIGN_LLM_URL,
            "asr_endpoint_url": CAMPAIGN_ASR_URL,
            "asr_provider": "openai",
            "asr_model": "whisper-large-v3-turbo",
        },
    )

    resp = await gm_client.put(
        f"/api/campaigns/{campaign.id}/ai-settings",
        json={
            "llm_endpoint_url": "",
            "asr_endpoint_url": CAMPAIGN_ASR_URL,
            "asr_provider": "openai",
            "asr_model": "whisper-large-v3-turbo",
        },
    )

    assert resp.status_code == 200, resp.text
    assert resp.json()["llm_using_instance_default"] is True
    assert resp.json()["asr_using_instance_default"] is False
    llm = await settings_service.get_llm_config(db, campaign_id=campaign.id)
    asr = await settings_service.get_whisper_config(db, campaign_id=campaign.id)
    assert llm.endpoint_url == INSTANCE_LLM_URL
    assert asr.endpoint_url.startswith("https://api.groq.com")


async def test_delete_removes_the_row_and_is_idempotent(db, campaign, gm_client):
    await _enable_overrides(db)
    await gm_client.put(
        f"/api/campaigns/{campaign.id}/ai-settings",
        json={"llm_endpoint_url": CAMPAIGN_LLM_URL, "llm_api_key": CAMPAIGN_LLM_KEY},
    )

    first = await gm_client.delete(f"/api/campaigns/{campaign.id}/ai-settings")
    second = await gm_client.delete(f"/api/campaigns/{campaign.id}/ai-settings")

    assert first.status_code == 204
    assert second.status_code == 204
    assert await campaign_ai_service.get_row(db, campaign.id) is None


async def test_the_test_buttons_refuse_to_probe_the_instances_endpoint(
    db, campaign, gm_client
):
    """The button probes the campaign's own endpoint or nothing.

    Falling through to the instance's would put its latency and — via a
    transport error string — its URL in front of a non-admin, and would make
    one button mean two different things depending on state.
    """
    await _set_instance_defaults(db)
    await _enable_overrides(db)

    llm = await gm_client.post(f"/api/campaigns/{campaign.id}/ai-settings/test-llm")
    asr = await gm_client.post(f"/api/campaigns/{campaign.id}/ai-settings/test-asr")

    assert llm.status_code == 400
    assert asr.status_code == 400
    assert "instance default" in llm.json()["detail"]


async def test_the_llm_test_probes_the_campaigns_own_target(
    db, campaign, gm_client, monkeypatch
):
    """Asserted on the config handed to the probe, not on the response text.

    The failure this guards against is the probe reporting on a *different*
    endpoint than the one being configured, which a success/failure assertion
    cannot see (#488).
    """
    await _set_instance_defaults(db)
    await _enable_overrides(db)
    await gm_client.put(
        f"/api/campaigns/{campaign.id}/ai-settings",
        json={"llm_endpoint_url": CAMPAIGN_LLM_URL, "llm_api_key": CAMPAIGN_LLM_KEY},
    )

    seen = {}

    async def _fake_test_llm(target):
        seen["endpoint_url"] = target.endpoint_url
        seen["api_key"] = target.api_key
        return "OK"

    monkeypatch.setattr("app.services.audio_service.test_llm", _fake_test_llm)

    resp = await gm_client.post(f"/api/campaigns/{campaign.id}/ai-settings/test-llm")

    assert resp.status_code == 200, resp.text
    assert resp.json()["ok"] is True
    assert seen["endpoint_url"] == CAMPAIGN_LLM_URL
    assert seen["api_key"] == CAMPAIGN_LLM_KEY
    assert CAMPAIGN_LLM_KEY not in resp.text


# ── The instance switch, through the admin endpoint ───────────────────────────


async def test_the_admin_endpoint_round_trips_the_switch(db, admin_client):
    before = await admin_client.get("/api/admin/settings/bot")
    assert before.json()["allow_campaign_ai_overrides"] is False

    saved = await admin_client.put(
        "/api/admin/settings/bot", json={"allow_campaign_ai_overrides": True}
    )

    assert saved.status_code == 200, saved.text
    assert saved.json()["allow_campaign_ai_overrides"] is True
    assert await settings_service.get_allow_campaign_ai_overrides(db) is True


async def test_omitting_the_switch_does_not_turn_it_off(db, admin_client):
    """An older client that has never heard of the field must not disable the
    feature for every campaign by saving an unrelated setting."""
    await _enable_overrides(db)

    resp = await admin_client.put(
        "/api/admin/settings/bot", json={"llm_model": "gpt-4o"}
    )

    assert resp.status_code == 200, resp.text
    assert resp.json()["allow_campaign_ai_overrides"] is True


async def test_a_gm_can_read_the_switch_without_being_an_admin(db, gm_client):
    """The campaign settings page has to know whether to render the form, and a
    403 from the ai-settings route is an answer to a request, not a UI state."""
    await _enable_overrides(db)

    resp = await gm_client.get("/api/settings/instance")

    assert resp.status_code == 200
    assert resp.json() == {"allow_campaign_ai_overrides": True}


# ── The resolver used the way process_audio uses it ───────────────────────────


async def test_process_audios_resolution_pair_picks_up_the_override(db, campaign):
    """The exact two calls ``process_audio`` makes, in the same order.

    The task itself needs a whole recording to run; what is asserted here is
    the seam it depends on — that resolving both sides against
    ``session.campaign_id`` yields the campaign's providers, which is what then
    flows into the provider slots, the capability gaps and the usage row
    unchanged.
    """
    await _set_instance_defaults(db)
    await _enable_overrides(db)
    await _write_override(
        db,
        campaign.id,
        llm_endpoint_url=CAMPAIGN_LLM_URL,
        llm_api_key=campaign_ai_service.encode_api_key(CAMPAIGN_LLM_KEY),
        asr_endpoint_url=CAMPAIGN_ASR_URL,
        asr_api_key=campaign_ai_service.encode_api_key(CAMPAIGN_ASR_KEY),
        asr_provider="openai",
        asr_model="whisper-large-v3-turbo",
    )

    whisper_cfg = await settings_service.get_whisper_config(db, campaign_id=campaign.id)
    llm_cfg = await settings_service.get_llm_config(db, campaign_id=campaign.id)

    assert whisper_cfg.api_key == CAMPAIGN_ASR_KEY
    assert llm_cfg.api_key == CAMPAIGN_LLM_KEY

    # And the gap derivation #358 seeds the usage row from still works on them.
    # Awaited, not called: it became a coroutine function in #352 when the ASR
    # side started being *discovered* rather than declared, and an un-awaited
    # coroutine is never None — the assertion would pass on any implementation
    # at all, including one that raised the moment it ran.
    from app.tasks.recording_tasks import _resolve_capability_gaps

    assert await _resolve_capability_gaps(whisper_cfg, llm_cfg) is not None


async def test_a_campaign_that_does_not_exist_resolves_the_instance_default(db):
    """A stale task id must not raise out of the resolver."""
    await _set_instance_defaults(db)
    await _enable_overrides(db)

    llm = await settings_service.get_llm_config(db, campaign_id=uuid.uuid4())

    assert llm.endpoint_url == INSTANCE_LLM_URL
