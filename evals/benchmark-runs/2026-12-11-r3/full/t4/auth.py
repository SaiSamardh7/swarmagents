import hashlib
import hmac
import secrets


class AuthError(Exception):
    pass


_ITERATIONS = 200_000


def _hash(password, salt_bytes):
    return hashlib.pbkdf2_hmac("sha256", password.encode(), salt_bytes, _ITERATIONS).hex()


def register(store, username, password):
    if username in store["users"]:
        raise AuthError("username already exists")
    salt = secrets.token_bytes(16)
    store["users"][username] = {"salt": salt.hex(), "hash": _hash(password, salt)}


def login(store, username, password):
    rec = store["users"].get(username)
    if rec is None:
        raise AuthError("invalid credentials")
    candidate = _hash(password, bytes.fromhex(rec["salt"]))
    if not hmac.compare_digest(candidate, rec["hash"]):
        raise AuthError("invalid credentials")
    token = secrets.token_urlsafe(24)
    store["tokens"][token] = username
    return token


def resolve_token(store, token):
    if not isinstance(token, str):
        raise AuthError("invalid token")
    username = store["tokens"].get(token)
    if username is None or username not in store["users"]:
        raise AuthError("invalid token")
    return username
