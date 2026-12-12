import hashlib, hmac, secrets


class AuthError(Exception):
    pass


def _hash(password, salt):
    return hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, 200_000).hex()


def _tok(token):
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def register(store, username, password):
    if username in store["users"]:
        raise AuthError("username already exists")
    salt = secrets.token_bytes(16)
    store["users"][username] = {"salt": salt.hex(), "hash": _hash(password, salt)}


def login(store, username, password):
    rec = store["users"].get(username)
    if rec is None or not hmac.compare_digest(
        _hash(password, bytes.fromhex(rec["salt"])), rec["hash"]
    ):
        raise AuthError("invalid credentials")
    token = secrets.token_urlsafe(32)
    store["tokens"][_tok(token)] = username
    return token


def user_for_token(store, token):
    user = store["tokens"].get(_tok(token)) if isinstance(token, str) else None
    if user is None:
        raise AuthError("invalid token")
    return user
