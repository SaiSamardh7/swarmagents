import hashlib, hmac, secrets

_ITER = 200_000


class AuthError(Exception):
    pass


def _hash(password, salt):
    return hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, _ITER).hex()


def register(store, username, password):
    users = store.setdefault("users", {})
    if username in users:
        raise AuthError("username already registered")
    salt = secrets.token_bytes(16)
    users[username] = {"salt": salt.hex(), "hash": _hash(password, salt)}


def login(store, username, password):
    rec = store.get("users", {}).get(username)
    if rec is None:
        # dummy work so unknown users are not distinguishable by timing
        _hash(password, b"\0" * 16)
        raise AuthError("invalid credentials")
    expected = _hash(password, bytes.fromhex(rec["salt"]))
    if not hmac.compare_digest(expected, rec["hash"]):
        raise AuthError("invalid credentials")
    token = secrets.token_urlsafe(32)
    store.setdefault("sessions", {})[token] = username
    return token


def user_for_token(store, token):
    if not isinstance(token, str) or not token:
        raise AuthError("invalid token")
    username = store.get("sessions", {}).get(token)
    if username is None:
        raise AuthError("invalid token")
    return username
