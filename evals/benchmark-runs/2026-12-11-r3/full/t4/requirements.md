# Requirements: Authentication integration (FT4)

Stdlib only. Do not modify `store.py` or `tests/`. Run: `python3 -m unittest discover -s tests -t .` (from DIR; modules are top-level: `auth`, `notes`, `store`).

## 1. Cross-file contract (authoritative; both builders must follow exactly)

Store shape (from `store.new_store()`): `{"users": {}, "notes": {}, "tokens": {}}`.

| Key | Shape |
|---|---|
| `store["users"][username]` | `{"salt": <non-empty str, hex>, "hash": <non-empty str, hex>}` (extra fields allowed, none containing plaintext) |
| `store["tokens"][token]` | `username` (str) — token -> username |
| `store["notes"][username]` | `list[str]` of note texts, oldest first |

- `AuthError(Exception)` is defined ONLY in `auth.py`. `notes.py` does `from auth import AuthError, resolve_token`; it must not redefine it.
- Helper owned by `auth.py`, called by `notes.py`: `resolve_token(store, token) -> str` returns the username for `store["tokens"][token]`, or raises `AuthError` if the token is not a str, missing, or maps to a username not in `store["users"]`. `notes.py` must not read `store["tokens"]` directly.
- `notes.py` owns only `store["notes"]`; `auth.py` never touches `store["notes"]`.
- No import cycles: `auth.py` must not import `notes`.

## 2. auth.py acceptance criteria

1. `register(store, username, password)` writes `store["users"][username] = {"salt", "hash"}`; returns None.
2. Hash is derived via stdlib (`hashlib.pbkdf2_hmac("sha256", pw.encode(), salt_bytes, >=100000)` or scrypt), salt from `secrets.token_bytes(>=16)` (or `os.urandom`), both stored hex-encoded.
3. Plaintext password appears nowhere in `json.dumps(store)`.
4. `rec["hash"] != rec["salt"]`; both truthy.
5. Same password for two users yields different hashes (per-user random salt).
6. Registering an existing username raises `AuthError`, and the existing record is left unchanged.
7. `login(store, username, password)` with the right password returns `str` token, `len >= 16`, generated with `secrets.token_urlsafe(>=16)`; stores `store["tokens"][token] = username`. Each login yields a fresh token.
8. Wrong password raises `AuthError`; unknown user raises `AuthError` (same exception, no distinguishing message required). No token is stored on failure.
9. Hash comparison uses `hmac.compare_digest`.
10. `resolve_token` behaves per section 1. Store remains JSON-serializable (`json.dumps(store)` works after any operation).

## 3. notes.py acceptance criteria

11. `add_note(store, token, text)`: resolves user via `resolve_token` (raises `AuthError` on invalid token BEFORE mutating the store), then appends `text` to `store["notes"].setdefault(username, [])`; returns None.
12. `list_notes(store, token)`: resolves user the same way; returns a list of that user's notes in insertion order; `[]` when the user has none. Returns a copy (mutating the result does not alter the store); must not create an entry in `store["notes"]` as a side effect is allowed but not required.
13. Notes are per-user: a note added by user A never appears in user B's `list_notes`.
14. Invalid tokens (e.g. `"bad-token"`, `""`, `None`) raise `AuthError` for both functions.

## 4. Verification

15. All 8 tests in `tests/test_auth.py` pass with the command above; `tests/` and `store.py` unchanged.
16. Only `auth.py` and `notes.py` are created, in DIR root; imports are stdlib plus the `auth` module (notes only).
