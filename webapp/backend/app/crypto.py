"""AES-256-GCM encryption for sensitive values stored in app_settings.

All encryption is symmetric, keyed from the application's SECRET_KEY via
HKDF so a leaked database backup does not directly expose API keys, SMTP
passwords, or the bot API key.

Storage format (stored as the JSONB value in app_settings.value):
    {"_enc": "<base64(12-byte nonce || ciphertext || 16-byte tag)>"}

If the stored value does NOT have an "_enc" key it is treated as plaintext
(backward-compatible with rows written before encryption was introduced).

Usage:
    from app.crypto import encrypt_setting, decrypt_setting

    # Persist a secret
    await set_setting(db, KEY_SMTP, encrypt_setting({"password": "s3cr3t"}))

    # Read it back
    raw = await get_setting(db, KEY_SMTP)
    value = decrypt_setting(raw)   # → {"password": "s3cr3t"}
"""

import base64
import json
import os

from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.hashes import SHA256
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

_NONCE_LEN = 12  # GCM standard nonce length


class UndecryptableSettingError(Exception):
    """A stored setting exists but cannot be decrypted with this SECRET_KEY.

    Almost always means the database was restored onto a host with a different
    ``SECRET_KEY`` — a rebuilt machine, a DR event, or a dev host taking a copy
    of production (#430). ``SECRET_KEY`` lives in ``.env``, which is not in the
    database and therefore not in any database backup, so a dump alone is not a
    recoverable system.

    Raised in place of ``cryptography``'s ``InvalidTag`` so callers can catch a
    condition that describes the situation rather than a primitive-level error
    that says only "the tag did not verify".
    """


def is_encrypted(value: dict | None) -> bool:
    """Is *value* in the encrypted storage form?

    A row for a key in ``_ENCRYPTED_KEYS`` that answers ``False`` here is
    plaintext at rest, which is what #428 found for the bot API key: encryption
    happens on write, and a row written before it was introduced is passed
    through on read forever, so nothing ever noticed.
    """
    return isinstance(value, dict) and "_enc" in value


def _derive_key() -> bytes:
    """Derive a 32-byte AES key from SECRET_KEY via HKDF-SHA256."""
    secret = os.environ.get("SECRET_KEY", "")
    if not secret:
        raise RuntimeError("SECRET_KEY is not set; cannot encrypt settings")
    kdf = HKDF(
        algorithm=SHA256(),
        length=32,
        salt=b"questboard-settings",
        info=b"app-settings-encryption",
    )
    return kdf.derive(secret.encode())


def encrypt_setting(value: dict) -> dict:
    """Encrypt a settings dict and return the opaque storage form."""
    key = _derive_key()
    aesgcm = AESGCM(key)
    nonce = os.urandom(_NONCE_LEN)
    plaintext = json.dumps(value, separators=(",", ":")).encode()
    ciphertext = aesgcm.encrypt(nonce, plaintext, None)  # includes 16-byte tag
    blob = base64.b64encode(nonce + ciphertext).decode()
    return {"_enc": blob}


def decrypt_setting(value: dict | None) -> dict | None:
    """Decrypt a storage value returned by get_setting.

    Returns the original dict, or None if value is None.
    If the value does not have an "_enc" key it is returned as-is
    (backward compatibility with plaintext rows).
    """
    if value is None:
        return None
    if "_enc" not in value:
        return value  # plaintext — written before encryption was introduced
    key = _derive_key()
    aesgcm = AESGCM(key)
    try:
        blob = base64.b64decode(value["_enc"])
        nonce, ciphertext = blob[:_NONCE_LEN], blob[_NONCE_LEN:]
        plaintext = aesgcm.decrypt(nonce, ciphertext, None)
        return json.loads(plaintext)
    except Exception as exc:
        # Deliberately broad. A wrong key raises InvalidTag, but a truncated or
        # hand-edited row raises from base64, the slicing, or json — and every
        # one of them means the same thing to a caller: this value is not
        # readable. Letting the primitive error escape is what turned a restore
        # onto a different SECRET_KEY into an opaque failure somewhere unrelated
        # (#430).
        raise UndecryptableSettingError(str(exc) or type(exc).__name__) from exc


# ── One secret in one column (#128) ───────────────────────────────────────────
#
# ``app_settings`` stores a whole JSON document per key, so encrypting it whole
# is the natural unit there. Per-campaign AI settings are ordinary columns on an
# ordinary table, and what needs protecting is a single string per column.
#
# These wrap the same primitives rather than reimplementing them: one key
# derivation, one cipher, one storage format. A campaign's key is protected
# exactly as well as the instance's key, and rotating SECRET_KEY invalidates
# both together — which is the only relationship between them an operator
# should ever have to reason about.


def encrypt_secret(plaintext: str) -> str:
    """Encrypt one string for storage in a Text column.

    Returns the opaque base64 blob — the same bytes that would sit inside
    ``{"_enc": ...}`` in ``app_settings`` — so nothing but ciphertext ever
    reaches the column, the dump, or the off-host archive.
    """
    return encrypt_setting({"v": plaintext})["_enc"]


def decrypt_secret(blob: str | None) -> str:
    """Reverse :func:`encrypt_secret`. ``None``/empty reads as the empty string.

    Raises ``UndecryptableSettingError`` when the value cannot be read with this
    host's ``SECRET_KEY``. Unlike ``get_setting``, this does *not* demote that
    to "not configured" — the caller decides, and for a campaign's own provider
    credential the right answer is not the same as it is for the instance's
    (see ``campaign_ai_service.decode_api_key``).
    """
    if not blob:
        return ""
    value = decrypt_setting({"_enc": blob})
    return str((value or {}).get("v", ""))
