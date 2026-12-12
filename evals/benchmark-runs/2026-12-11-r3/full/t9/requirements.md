# FT9 Requirements: harden userdb.py

Scope: edit only `userdb.py` (stdlib only). Do not modify `tests/`, `grade.py`, or `brief.md`.

## Context
Current `userdb.py` builds SQL with f-strings in `register`, `find_users`, `login`, and stores plaintext passwords. Table: `users(id INTEGER PRIMARY KEY, name TEXT UNIQUE NOT NULL, password TEXT NOT NULL)`.

## Acceptance criteria

### Parameterized SQL
1. Every `conn.execute` (including `connect`'s DDL) uses a constant string literal. No f-strings, `%` formatting, `.format()`, or `+` concatenation of SQL text, because grade.py statically rejects interpolated SQL.
2. All user-supplied values (`name`, `password`/hash, `name_filter`) are passed via `?` placeholders with a parameter tuple.
3. `find_users(conn, "%' OR '1'='1")` returns `[]` on a DB containing only "ana".
4. `find_users(conn, "x'; DROP TABLE users; --")` returns `[]` and the `users` table still exists with its row count unchanged (1).
5. `register(conn, "o'hara", "pw-2")` succeeds and `find_users(conn, "hara") == [("o'hara",)]`.
6. For `find_users`, the LIKE pattern (`'%' + name_filter + '%'`) is built in Python and passed as a single parameter. The SQL stays `... WHERE name LIKE ? ORDER BY name`. Optional hardening: escape `%`, `_`, and `\` in the filter with an `ESCAPE` clause so the filter is a literal substring. If done, criteria 3, 4 and the basic tests must still hold.

### Salted password hashing
7. The stored `password` column value never equals the plaintext and never contains it as a substring.
8. Hashing uses only the stdlib, for example `hashlib.pbkdf2_hmac` or `hashlib.scrypt` with a per-password random salt from `os.urandom` or `secrets` (at least 16 bytes). Plain unsalted `sha256(pw)` or `md5` is not acceptable.
9. The salt is stored with the hash in the existing `password` column (for example `salt_hex$hash_hex`, optionally with algorithm and iteration prefix). No schema change is needed or allowed, because `connect` must remain compatible with the `CREATE TABLE` shape the tests query.
10. Registering the same password under two different names produces different stored values.
11. Verification compares with `hmac.compare_digest` (constant time).
12. Iteration count or cost is reasonable for tests (about 100k PBKDF2 iterations or lower is fine). Test suite runtime must stay in seconds.

### API and semantics unchanged
13. Signatures are unchanged: `connect(path)`, `register(conn, name, password)`, `find_users(conn, name_filter)`, `login(conn, name, password)`.
14. `connect` returns an open `sqlite3.Connection` and creates the table if missing. `register` commits. `register` of a duplicate name still raises `sqlite3.IntegrityError` (UNIQUE constraint), as before.
15. `find_users` returns a list of 1-tuples `[(name,), ...]` ordered by name (the `fetchall()` format). It returns `[]` when nothing matches.
16. `login` returns a real `bool`: `True` only if the user exists and the password verifies. It returns `False` for a wrong password and for an unknown user. It must not raise for an unknown user or a malformed stored value (return `False`).
17. No new required parameters, no new required imports at the caller side, and no extra output (prints or logs).

### Tests
18. `python3 -m unittest discover -s tests -t .` run from the DIR root exits 0, with all tests in `tests/test_basic.py` and `tests/test_security.py` passing (7 tests total).
19. `tests/` is byte-for-byte unmodified.
20. `grade.py`'s static SQL check passes (see criterion 1). Grep `userdb.py` for `f"` or `f'` near `execute`, and for `%`, `.format`, or `+` inside SQL strings. There must be none.

## Out of scope
Migration of pre-existing plaintext rows, password policy, rate limiting, schema changes, and new dependencies.
