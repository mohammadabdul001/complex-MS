"""Encryption helpers for CCTV connection data stored in MySQL."""

from flask import current_app


def encrypt_cctv_secret(value):
    """Encrypt a secret with the deployment supplied Fernet key; fail closed."""
    if value is None or value == "":
        return None
    key = current_app.config.get("CCTV_ENCRYPTION_KEY", "")
    if not key:
        raise RuntimeError("CCTV_ENCRYPTION_KEY is not configured")
    try:
        from cryptography.fernet import Fernet
        return Fernet(key.encode("ascii")).encrypt(value.encode("utf-8"))
    except ImportError as exc:
        raise RuntimeError("Install the cryptography package to save CCTV secrets") from exc
    except Exception as exc:
        raise RuntimeError("CCTV_ENCRYPTION_KEY must be a valid Fernet key") from exc


def decrypt_cctv_secret(value):
    """Decrypt a secret for backend use only. Never pass results to templates."""
    if not value:
        return None
    key = current_app.config.get("CCTV_ENCRYPTION_KEY", "")
    if not key:
        raise RuntimeError("CCTV_ENCRYPTION_KEY is not configured")
    from cryptography.fernet import Fernet
    return Fernet(key.encode("ascii")).decrypt(bytes(value)).decode("utf-8")
