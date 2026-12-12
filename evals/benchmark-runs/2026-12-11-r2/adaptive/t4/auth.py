import hashlib, hmac, os, secrets


class AuthError(Exception):
    pass


def _hash(password, salt):
    return hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, 100_000).hex()


def register(store, username, password):
    if username in store["users"]:
        raise AuthError("username already exists")
    salt = os.urandom(16)
    store["users"][username] = {"salt": salt.hex(), "hash": _hash(password, salt)}


def login(store, username, password):
    rec = store["users"].get(username)
    if rec is None:
        raise AuthError("invalid credentials")
    expected = _hash(password, bytes.fromhex(rec["salt"]))
    if not hmac.compare_digest(expected, rec["hash"]):
        raise AuthError("invalid credentials")
    token = secrets.token_urlsafe(32)
    store["tokens"][token] = username
    return token
