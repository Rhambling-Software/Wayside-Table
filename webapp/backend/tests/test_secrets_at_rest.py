"""Secrets at rest: encryption, key mismatch, and the plaintext legacy (#428, #430).

There were no tests here at all before, which is most of the explanation for
both defects. #428 sat undetected because nothing asserted that a key in
``_ENCRYPTED_KEYS`` is actually stored encrypted — encryption happens on write,
and ``decrypt_setting`` passes legacy plaintext rows through, so a row written
before encryption existed stays readable forever and looks fine. #430 sat
undetected because nothing ever read a row back under a *different*
``SECRET_KEY``, which is precisely the situation a restore creates.

The key-mismatch tests work by swapping ``SECRET_KEY`` in the environment
between the write and the read: ``crypto._derive_key`` resolves it per call, so
that is a faithful stand-in for "this database came from another host".
"""

import os

import pytest
from sqlalchemy import select

from app.crypto import (
    UndecryptableSettingError,
    decrypt_setting,
    encrypt_setting,
    is_encrypted,
)
from app.models.app_setting import AppSetting
from app.services import settings_service
from app.services.settings_service import (
    _ENCRYPTED_KEYS,
    audit_encrypted_settings,
    get_setting,
    set_setting,
)

OTHER_KEY = "ffffffffffffffffffffffffffffffff"


async def _stored_value(db, key: str):
    """The value as it sits in the row, bypassing get_setting's decryption.

    Reading through get_setting would prove nothing about what is on disk — it
    decrypts, and it passes plaintext through. Asserting encryption at rest
    requires looking at the stored JSONB itself.
    """
    row = await db.scalar(select(AppSetting).where(AppSetting.key == key))
    return None if row is None else row.value


@pytest.fixture
def other_secret_key(monkeypatch):
    """Pretend the database arrived from a host with a different SECRET_KEY."""
    monkeypatch.setenv("SECRET_KEY", OTHER_KEY)
    return OTHER_KEY


@pytest.fixture(autouse=True)
def _reset_warning_dedupe():
    """The one-time warning set is module state; keep tests independent."""
    settings_service._undecryptable_warned.clear()
    yield
    settings_service._undecryptable_warned.clear()


# ── The round trip, and what it stores ────────────────────────────────────────


def test_encrypt_setting_produces_the_opaque_form():
    stored = encrypt_setting({"api_key": "s3cr3t"})
    assert set(stored) == {"_enc"}
    assert "s3cr3t" not in stored["_enc"]
    assert is_encrypted(stored)
    assert decrypt_setting(stored) == {"api_key": "s3cr3t"}


def test_two_encryptions_of_the_same_value_differ():
    """A fresh nonce per write, so equal secrets are not equal ciphertext."""
    a = encrypt_setting({"api_key": "same"})
    b = encrypt_setting({"api_key": "same"})
    assert a != b
    assert decrypt_setting(a) == decrypt_setting(b) == {"api_key": "same"}


def test_plaintext_is_recognised_as_such():
    assert not is_encrypted({"key": "raw-value"})
    assert not is_encrypted(None)
    # ...and still readable, which is the backwards compatibility that let a
    # plaintext row survive unnoticed (#428).
    assert decrypt_setting({"key": "raw-value"}) == {"key": "raw-value"}


# ── #430: a different SECRET_KEY must degrade, not raise ──────────────────────


def test_decrypt_under_a_different_key_raises_a_typed_error(other_secret_key):
    """Not InvalidTag. Callers need a condition, not a primitive failure."""
    monkey = os.environ["SECRET_KEY"]
    assert monkey == OTHER_KEY

    # Encrypt under a key that is NOT the current one by swapping back briefly.
    os.environ["SECRET_KEY"] = "0123456789abcdef0123456789abcdef"
    stored = encrypt_setting({"api_key": "s3cr3t"})
    os.environ["SECRET_KEY"] = OTHER_KEY

    with pytest.raises(UndecryptableSettingError):
        decrypt_setting(stored)


def test_a_truncated_row_raises_the_same_typed_error():
    """A hand-edited or corrupted row means the same thing to a caller."""
    with pytest.raises(UndecryptableSettingError):
        decrypt_setting({"_enc": "not-valid-base64!!"})
    with pytest.raises(UndecryptableSettingError):
        decrypt_setting({"_enc": ""})


async def test_get_setting_returns_none_for_an_undecryptable_row(db, monkeypatch):
    """The restore scenario, end to end.

    Write a setting on this host, then read it back as if the database had been
    restored somewhere else. It must take the existing "not configured" path
    rather than raising out of get_setting — which is what made every
    LLM-touching endpoint fail with an opaque cryptography error after a
    restore.
    """
    key = settings_service.KEY_LLM
    await set_setting(db, key, {"endpoint_url": "http://llm.test", "api_key": "abc"})

    assert await get_setting(db, key) == {
        "endpoint_url": "http://llm.test",
        "api_key": "abc",
    }

    monkeypatch.setenv("SECRET_KEY", OTHER_KEY)
    assert await get_setting(db, key) is None


async def test_get_llm_config_degrades_rather_than_raising(db, monkeypatch):
    """The policy the module docstring promises actually applies."""
    await set_setting(
        db,
        settings_service.KEY_LLM,
        {"endpoint_url": "http://llm.test", "api_key": "abc", "model": "m"},
    )
    assert await settings_service.get_llm_config(db) is not None

    monkeypatch.setenv("SECRET_KEY", OTHER_KEY)
    assert await settings_service.get_llm_config(db) is None


async def test_the_undecryptable_warning_is_logged_once_per_key(
    db, monkeypatch, caplog
):
    """Settings are read on nearly every request; one line per key, not per read."""
    key = settings_service.KEY_WHISPER
    await set_setting(db, key, {"endpoint_url": "http://w.test", "api_key": "x"})
    monkeypatch.setenv("SECRET_KEY", OTHER_KEY)

    with caplog.at_level("ERROR"):
        for _ in range(5):
            assert await get_setting(db, key) is None

    matching = [r for r in caplog.records if "could not be decrypted" in r.message]
    assert len(matching) == 1


# ── #428: plaintext at rest is upgraded, and reported ─────────────────────────


async def test_every_encrypted_key_is_written_in_the_encrypted_form(db):
    """The assertion whose absence let the bot API key sit in clear text."""
    for key in sorted(_ENCRYPTED_KEYS):
        await set_setting(db, key, {"value": f"secret-for-{key}"})

    for key in sorted(_ENCRYPTED_KEYS):
        raw = await _stored_value(db, key)
        assert is_encrypted(raw), f"{key} was not stored encrypted"
        assert f"secret-for-{key}" not in str(raw)


async def test_audit_reencrypts_a_legacy_plaintext_row(db):
    """The exact shape found on production: {"key": "<the credential>"}."""
    key = settings_service.KEY_BOT_API_KEY
    db.add(AppSetting(key=key, value={"key": "plaintext-bot-key"}))
    await db.flush()

    audit = await audit_encrypted_settings(db)

    assert key in audit.reencrypted
    assert key not in audit.undecryptable

    raw = await _stored_value(db, key)
    assert is_encrypted(raw), "the plaintext row was not upgraded"
    assert "plaintext-bot-key" not in str(raw)
    # ...and the value still reads back correctly through the normal path.
    assert await get_setting(db, key) == {"key": "plaintext-bot-key"}


async def test_audit_can_report_without_writing(db):
    """reencrypt=False is a pure read — the Admin endpoint must not mutate."""
    key = settings_service.KEY_BOT_API_KEY
    db.add(AppSetting(key=key, value={"key": "plaintext-bot-key"}))
    await db.flush()

    audit = await audit_encrypted_settings(db, reencrypt=False)
    assert key in audit.reencrypted  # reported...

    raw = await _stored_value(db, key)
    assert not is_encrypted(raw)  # ...but not changed


async def test_audit_reports_undecryptable_rows(db, monkeypatch):
    await set_setting(db, settings_service.KEY_LLM, {"api_key": "a"})
    await set_setting(db, settings_service.KEY_WHISPER, {"api_key": "b"})

    monkeypatch.setenv("SECRET_KEY", OTHER_KEY)
    audit = await audit_encrypted_settings(db, reencrypt=False)

    assert settings_service.KEY_LLM in audit.undecryptable
    assert settings_service.KEY_WHISPER in audit.undecryptable
    assert audit.needs_attention is True


async def test_audit_is_clean_on_a_healthy_install(db):
    await set_setting(db, settings_service.KEY_LLM, {"api_key": "a"})
    audit = await audit_encrypted_settings(db)

    assert settings_service.KEY_LLM in audit.encrypted
    assert audit.undecryptable == []
    assert audit.needs_attention is False


# ── #879 item 2: campaigns' own keys join the audit ────────────────────────────


async def test_audit_counts_campaign_owned_keys(db, campaign):
    """Both `llm_api_key` and `asr_api_key`, across campaigns, are one count —
    Instance health's "Campaigns' own keys (N)" line."""
    from app.crypto import encrypt_secret
    from app.models.campaign_ai_settings import CampaignAiSettings

    db.add(
        CampaignAiSettings(
            campaign_id=campaign.id,
            llm_api_key=encrypt_secret("sk-llm-secret"),
            asr_api_key=encrypt_secret("sk-asr-secret"),
        )
    )
    await db.flush()

    audit = await audit_encrypted_settings(db, reencrypt=False)

    assert audit.campaign_keys_total == 2
    assert audit.campaign_keys_undecryptable == 0
    assert audit.needs_attention is False


async def test_audit_reports_an_undecryptable_campaign_key(db, campaign, monkeypatch):
    """A campaign's own key, unreadable after a restore onto a new
    SECRET_KEY, must not silently read as zero — that is the whole point of
    the count existing."""
    from app.crypto import encrypt_secret
    from app.models.campaign_ai_settings import CampaignAiSettings

    db.add(
        CampaignAiSettings(
            campaign_id=campaign.id,
            llm_api_key=encrypt_secret("sk-llm-secret"),
        )
    )
    await db.flush()

    monkeypatch.setenv("SECRET_KEY", OTHER_KEY)
    audit = await audit_encrypted_settings(db, reencrypt=False)

    assert audit.campaign_keys_total == 1
    assert audit.campaign_keys_undecryptable == 1
    assert audit.needs_attention is True


async def test_audit_never_counts_a_campaign_with_no_keys_set(db, campaign):
    """A campaign row can exist for a URL override alone — no key, nothing to
    count, and it must not inflate the total."""
    from app.models.campaign_ai_settings import CampaignAiSettings

    db.add(
        CampaignAiSettings(
            campaign_id=campaign.id, llm_endpoint_url="https://llm.example.com"
        )
    )
    await db.flush()

    audit = await audit_encrypted_settings(db, reencrypt=False)

    assert audit.campaign_keys_total == 0
    assert audit.campaign_keys_undecryptable == 0


async def test_read_audit_is_a_pure_read_and_upgrade_is_idempotent(db):
    """#1178: the Admin GET calls the read; only the startup upgrade writes."""
    from app.services.settings_service import (
        read_encrypted_settings_audit,
        upgrade_plaintext_settings,
    )

    key = settings_service.KEY_BOT_API_KEY
    db.add(AppSetting(key=key, value={"key": "plaintext-bot-key"}))
    await db.flush()

    audit = await read_encrypted_settings_audit(db)
    assert key in audit.reencrypted
    assert not is_encrypted(await _stored_value(db, key))

    assert await upgrade_plaintext_settings(db) == [key]
    assert is_encrypted(await _stored_value(db, key))
    assert await upgrade_plaintext_settings(db) == []


@pytest.mark.parametrize(
    "remote, rotate",
    [(":s3,secret_access_key=K:bucket", True), ("nas:bucket", False), ("", False)],
)
async def test_backup_settings_are_encrypted_and_rotation_is_only_asked_when_true(
    db, caplog, remote, rotate
):
    """#1604: an old plaintext row is upgraded, and only one with keys in its
    destination asks for them to be replaced."""
    key = settings_service.KEY_BACKUP_CONFIG
    value = {"enabled": True, "destination_path": ".", "remote": remote}
    db.add(AppSetting(key=key, value=value))
    await db.flush()

    with caplog.at_level("INFO"):
        assert await settings_service.upgrade_plaintext_settings(db) == [key]

    assert is_encrypted(await _stored_value(db, key))
    assert (await settings_service.get_backup_config(db)).remote == remote
    asked = [r for r in caplog.records if "rotate this credential" in r.message]
    assert bool(asked) is rotate
    assert "secret_access_key" not in caplog.text
