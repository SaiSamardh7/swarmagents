import hashlib, hmac, secrets

class AuthError(Exception):
    pass

_ITER = 200_000

def _hash(password, salt):
    return hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), bytes.fromhex(salt), _ITER).hex()

def _tok_key(token):
    return hashlib.sha256(token.encode("utf-8")).hexdigest()

def register(store, username, password):
    if username in store["users"]:
        raise AuthError("username taken")
    salt = secrets.token_hex(16)
    store["users"][username] = {"salt": salt, "hash": _hash(password, salt)}

def login(store, username, password):
    rec = store["users"].get(username)
    if rec is None or not hmac.compare_digest(rec["hash"], _hash(password, rec["salt"])):
        raise AuthError("invalid credentials")
    token = secrets.token_urlsafe(32)
    store["tokens"][_tok_key(token)] = username  # only token digest is stored
    return token

def user_for_token(store, token):
    user = store["tokens"].get(_tok_key(token)) if isinstance(token, str) else None
    if user is None:
        raise AuthError("invalid token")
    return user
