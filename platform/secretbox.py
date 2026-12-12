"""Encryption for secrets stored in the database (today: Gmail refresh tokens).

Set TOKEN_KEY to a Fernet key to turn it on. Make one with:
  python3 -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
Keep the key in your host's secrets, never in the repository or the database. To rotate, put the new key first and
the old one after it, comma-separated (TOKEN_KEY=new,old), restart, then drop the old one once the server has
re-encrypted everything on start-up.

Needs the `cryptography` package only when TOKEN_KEY is set. Without a key, values are stored as they are, which is
for running on your own machine; the server refuses Gmail on a public site without a key.
"""
import os

PREFIX = "fernet:"


def _keys():
    return [k.strip() for k in os.environ.get("TOKEN_KEY", "").split(",") if k.strip()]


def enabled():
    return bool(_keys())


def _box():
    from cryptography.fernet import Fernet, MultiFernet  # only needed when a key is set
    return MultiFernet([Fernet(k.encode()) for k in _keys()])


def check():
    """Fail at start-up, not at first use, if the key is unusable."""
    if enabled():
        _box()


def seal(value):
    if not value or not enabled():
        return value or ""
    return PREFIX + _box().encrypt(value.encode()).decode()


def unseal(value):
    """Plain text for a sealed value. Raises ValueError if it can't be opened (no key, wrong key, or tampered)."""
    if not value or not value.startswith(PREFIX):
        return value or ""
    if not enabled():
        raise ValueError("this value is encrypted but TOKEN_KEY isn't set")
    from cryptography.fernet import InvalidToken
    try:
        return _box().decrypt(value[len(PREFIX):].encode()).decode()
    except InvalidToken:
        raise ValueError("TOKEN_KEY doesn't open this value") from None


def needs_resealing(value):
    """True for a stored value to (re-)encrypt on start-up: plain text, or anything while an old key is still listed."""
    if not value or not enabled():
        return False
    return not value.startswith(PREFIX) or len(_keys()) > 1


def reseal(value):
    return seal(unseal(value))
