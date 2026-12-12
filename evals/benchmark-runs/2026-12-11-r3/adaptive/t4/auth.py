import hashlib, hmac, secrets


class AuthError(Exception):
    pass


def _hash(password, salt):
    return hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), bytes.fromhex(salt), 100_000).hex()


def register(store, username, password):
    if username in store["users"]:
        raise AuthError("username already exists")
    salt = secrets.token_hex(16)
    store["users"][username] = {"salt": salt, "hash": _hash(password, salt)}


def login(store, username, password):
    rec = store["users"].get(username)
    if rec is None or not hmac.compare_digest(rec["hash"], _hash(password, rec["salt"])):
        raise AuthError("invalid credentials")
    token = secrets.token_urlsafe(32)
    store["tokens"][token] = username
    return token
