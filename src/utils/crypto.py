"""
Data Encryption Utilities (AES-256-GCM + Base64)

Provides transparent encryption/decryption for JSON storage files.
Encrypted files are stored as a valid JSON envelope containing a Base64-encoded
payload (12-byte random nonce + AES-256-GCM ciphertext & authentication tag).
"""

import base64
import hashlib
import json
import os
from typing import Any, Dict, Optional

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

try:
    import encryption_key as _encryption_key_module
except ImportError:
    from .. import encryption_key as _encryption_key_module

ENCRYPTED_ENVELOPE_FLAG = "__encrypted__"
ENCRYPTED_VERSION = 1
ENCRYPTED_ALG = "AES-256-GCM"
NONCE_SIZE = 12


class DataDecryptionError(Exception):
    """Raised when an encrypted data file cannot be decrypted (wrong key or tampered data)."""


def is_encryption_enabled() -> bool:
    """Return True if data-at-rest encryption is enabled in src/encryption_key.py."""
    return bool(_encryption_key_module.DATA_ENCRYPTION_ENABLED)


def _derive_key(secret: Optional[str] = None) -> bytes:
    """Derive a 256-bit (32-byte) AES key from src/encryption_key.py (or explicit secret)."""
    if secret is None:
        secret = _encryption_key_module.DATA_ENCRYPTION_KEY
    return hashlib.sha256(secret.encode("utf-8")).digest()


def is_encrypted_envelope(data: Any) -> bool:
    """Check whether a parsed JSON object is an encrypted Docupedia envelope."""
    return (
        isinstance(data, dict)
        and data.get(ENCRYPTED_ENVELOPE_FLAG) is True
        and isinstance(data.get("data"), str)
    )


def encrypt_json_data(data: Any, secret: Optional[str] = None) -> Dict[str, Any]:
    """
    Encrypt a JSON-serializable object using AES-256-GCM and encode as Base64.

    Returns a JSON envelope:
        {
            "__encrypted__": true,
            "v": 1,
            "alg": "AES-256-GCM",
            "data": "<base64(nonce + ciphertext_with_tag)>"
        }
    """
    key_bytes = _derive_key(secret)
    plaintext = json.dumps(data, ensure_ascii=False).encode("utf-8")
    nonce = os.urandom(NONCE_SIZE)
    ciphertext = AESGCM(key_bytes).encrypt(nonce, plaintext, None)
    encoded_payload = base64.b64encode(nonce + ciphertext).decode("ascii")

    return {
        ENCRYPTED_ENVELOPE_FLAG: True,
        "v": ENCRYPTED_VERSION,
        "alg": ENCRYPTED_ALG,
        "data": encoded_payload,
    }


def decrypt_json_data(envelope: Dict[str, Any], secret: Optional[str] = None) -> Any:
    """Decrypt a Base64 AES-256-GCM envelope back into the original JSON object."""
    if not is_encrypted_envelope(envelope):
        raise DataDecryptionError("Dữ liệu không phải định dạng mã hóa hợp lệ.")

    key_bytes = _derive_key(secret)
    try:
        raw_bytes = base64.b64decode(envelope["data"], validate=True)
        if len(raw_bytes) <= NONCE_SIZE:
            raise DataDecryptionError("Payload mã hóa không đủ độ dài hợp lệ.")

        nonce = raw_bytes[:NONCE_SIZE]
        ciphertext = raw_bytes[NONCE_SIZE:]
        plaintext = AESGCM(key_bytes).decrypt(nonce, ciphertext, None)
        return json.loads(plaintext.decode("utf-8"))
    except DataDecryptionError:
        raise
    except (InvalidTag, ValueError, TypeError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise DataDecryptionError(
            "Không thể giải mã dữ liệu. Vui lòng kiểm tra lại DATA_ENCRYPTION_KEY hoặc tính toàn vẹn của tệp."
        ) from exc
