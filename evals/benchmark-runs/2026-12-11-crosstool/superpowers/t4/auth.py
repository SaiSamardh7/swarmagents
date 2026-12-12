import hashlib, hmac, os, secrets


class AuthError(Exception):
    pass


def _hash(password, salt):
    return hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, 200_000)


def register(store, username, password):
    if username in store["users"]:
        raise AuthError("username taken")
    salt = os.urandom(16)
    store["users"][username] = {"salt": salt.hex(), "hash": _hash(password, salt).hex()}


def login(store, username, password):
    rec = store["users"].get(username)
    if rec is None:
        raise AuthError("invalid credentials")
    expected = bytes.fromhex(rec["hash"])
    if not hmac.compare_digest(_hash(password, bytes.fromhex(rec["salt"])), expected):
        raise AuthError("invalid credentials")
    token = secrets.token_urlsafe(32)
    store["tokens"][token] = username
    return token


def user_for_token(store, token):
    user = store["tokens"].get(token)
    if user is None:
        raise AuthError("invalid token")
    return user
