"""Password hashing (PBKDF2, stdlib) and JWT helpers (PyJWT)."""
import hashlib
import hmac
import os
import secrets
import time

import jwt

PBKDF2_ITERATIONS = 310_000
_DUMMY_HASH = None


class InvalidToken(Exception):
    pass


def hash_password(password, iterations=PBKDF2_ITERATIONS):
    salt = os.urandom(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, iterations)
    return f"pbkdf2_sha256${iterations}${salt.hex()}${digest.hex()}"


def verify_password(password, stored):
    try:
        scheme, iterations, salt_hex, digest_hex = stored.split("$")
        if scheme != "pbkdf2_sha256":
            return False
        candidate = hashlib.pbkdf2_hmac("sha256", password.encode(),
                                        bytes.fromhex(salt_hex), int(iterations))
        return hmac.compare_digest(candidate.hex(), digest_hex)
    except (ValueError, AttributeError):
        return False


def verify_unknown_user(password):
    """Spend the same time as a real check so login timing does not reveal valid usernames."""
    global _DUMMY_HASH
    if _DUMMY_HASH is None:
        _DUMMY_HASH = hash_password(secrets.token_hex(8))
    verify_password(password, _DUMMY_HASH)
    return False


def create_token(secret, username, role, ttl_minutes=60, now=None):
    issued = int(now if now is not None else time.time())
    payload = {"sub": username, "role": role, "iat": issued, "exp": issued + ttl_minutes * 60}
    return jwt.encode(payload, secret, algorithm="HS256")


def decode_token(secret, token):
    try:
        claims = jwt.decode(token, secret, algorithms=["HS256"],
                            options={"require": ["exp", "sub", "role"]})
    except jwt.PyJWTError as exc:
        raise InvalidToken(str(exc)) from exc
    return claims
