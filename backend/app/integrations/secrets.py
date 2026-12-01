"""Encryption of integration credentials (tokens, passwords, API keys).

Credentials are stored encrypted with Fernet (AES-128-CBC + HMAC) under a key
derived from INTEGRATION_SECRET_KEY. Anyone with a database dump but not the
key cannot read them. They are decrypted only in the backend, at the moment
a connection needs them, and are never returned by the API or shown to the
model.
"""

import base64
import hashlib
import json
from typing import Any

from cryptography.fernet import Fernet, InvalidToken

from app.core.config import Settings
from app.core.errors import AppError


class SecretKeyMissingError(AppError):
    status_code = 503
    code = "integration_secret_key_missing"


class SecretUnreadableError(AppError):
    status_code = 409
    code = "integration_secret_unreadable"


MISSING_KEY = (
    "INTEGRATION_SECRET_KEY is not set. Add a long random string to .env "
    "(see the README, 'Integrations') and restart the backend and worker."
)


def _fernet(settings: Settings) -> Fernet:
    key = settings.integration_secret_key
    if not key:
        raise SecretKeyMissingError(MISSING_KEY)
    # Any passphrase works: derive a 32-byte Fernet key from it.
    digest = hashlib.sha256(("opsys-integrations:" + key).encode()).digest()
    return Fernet(base64.urlsafe_b64encode(digest))


def encrypt(settings: Settings, data: dict[str, Any]) -> str:
    return _fernet(settings).encrypt(json.dumps(data).encode()).decode()


def decrypt(settings: Settings, token: str | None) -> dict[str, Any]:
    if not token:
        return {}
    try:
        return json.loads(_fernet(settings).decrypt(token.encode()))
    except InvalidToken as exc:
        raise SecretUnreadableError(
            "Stored credentials cannot be decrypted: INTEGRATION_SECRET_KEY changed. "
            "Connect this integration again."
        ) from exc
