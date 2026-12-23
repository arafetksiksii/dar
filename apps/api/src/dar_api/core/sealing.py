"""Seals credentials at rest so a database dump alone never yields a working token."""

from cryptography.fernet import Fernet

from dar_api.core.config import get_settings


def _fernet() -> Fernet:
    key = get_settings().sealing_key
    if not key:
        raise RuntimeError("SEALING_KEY is not set, so credentials cannot be stored.")
    return Fernet(key)


def seal(secret: str) -> str:
    return _fernet().encrypt(secret.encode()).decode()


def unseal(sealed: str) -> str:
    return _fernet().decrypt(sealed.encode()).decode()
