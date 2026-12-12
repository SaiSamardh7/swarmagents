# Requirements: Authentication integration (FT4-REQ)

Scope: stdlib-only Python. Files: `auth.py`, `notes.py` (builders), `store.py` (existing, shared), `tests/` (read-only, must not be modified).
Done = `python3 -m unittest discover -s tests -t .` passes.

## 0. Shared-store contract (binding on both files)

Builders must first read `store.py` and `tests/test_auth.py` to learn the store's real API (dict-like vs methods). The contract below is stated in terms of logical namespaces; map them onto whatever the store exposes, and use the SAME keys in both files.

- C1. Users namespace `users`: `username (str) -> record`. record = dict with `salt` and `hash` (hex or base64 strings, never the plaintext). Written only by `auth.register`.
- C2. Sessions namespace `sessions`: `token (str) -> username (str)`. Written only by `auth.login`. A token maps directly to the username string.
- C3. Notes namespace `notes`: `username (str) -> list[str]` of note texts in insertion order. Written only by `notes.add_note`.
- C4. `auth.py` MUST expose a helper `user_for_token(store, token) -> str` that returns the username for a valid token, else raises `AuthError`. `notes.py` MUST resolve tokens only via this helper (imported from `auth`), never by reading `sessions` directly. This keeps the token-to-user mapping defined in one place.
- C5. Namespaces must be created lazily (absent = empty); neither file may assume the store is pre-seeded, and neither may overwrite another namespace.
- C6. Tokens are keyed in the store by the exact string returned from `login`.
- C7. `AuthError` is defined once, in `auth.py`; `notes.py` imports it (`from auth import AuthError`, or the package-relative equivalent the tests use). Do not define a second class.

## 1. auth.py

1. `class AuthError(Exception)` exists and is importable from `auth`.
2. `register(store, username, password)` stores a record under `users[username]` with a per-user random salt (`os.urandom` / `secrets`, at least 16 bytes) and a hash derived via stdlib KDF (`hashlib.pbkdf2_hmac` or `scrypt`).
3. The plaintext password does not appear anywhere in the store (checked by scanning the stringified store contents).
4. Two users with the same password get different salts and different hashes.
5. `register` with an already registered username raises `AuthError` and leaves the original record unchanged.
6. `login` with correct credentials returns a `str` token of length >= 16, generated with `secrets` (e.g. `token_urlsafe(32)`), and stores `sessions[token] = username`.
7. Two logins yield distinct tokens; both stay valid.
8. `login` with a wrong password raises `AuthError` and creates no session.
9. `login` for an unknown username raises `AuthError` (same exception type; do not leak which part was wrong).
10. Password comparison uses `hmac.compare_digest`.
11. `user_for_token` returns the username for a valid token; raises `AuthError` for unknown, empty, or non-string (e.g. `None`) tokens.

## 2. notes.py

12. `add_note(store, token, text)` resolves the token via `auth.user_for_token` and appends `text` to `notes[username]`.
13. `list_notes(store, token)` returns the list of that user's notes in insertion order, as a new list (mutating it does not alter the store). A user with no notes gets `[]`.
14. Notes are per-user: after alice and bob each add notes, each list contains only their own.
15. An invalid token passed to `add_note` or `list_notes` raises `AuthError`, and `add_note` stores nothing in that case.
16. A user logged in twice (two tokens) sees the same notes via either token.
17. `notes.py` never touches `users` and never reads `sessions` directly (C4).

## 3. Cross-cutting

18. Python stdlib only; no third-party imports.
19. `tests/` and `store.py` are unmodified unless the tests demand a store change; if `store.py` must change, keep the change minimal and backward compatible, and report it.
20. Full suite passes: `python3 -m unittest discover -s tests -t .`. If a test's expectation conflicts with this document, the test wins, and the builders must report the conflict.
