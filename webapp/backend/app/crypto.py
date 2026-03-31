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
    blob = base64.b64decode(value["_enc"])
    nonce, ciphertext = blob[:_NONCE_LEN], blob[_NONCE_LEN:]
    plaintext = aesgcm.decrypt(nonce, ciphertext, None)
    return json.loads(plaintext)
