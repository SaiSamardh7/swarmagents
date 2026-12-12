# Requirements: userdb.py security fixes (FT9)

Scope: edit only `userdb.py`. Do not modify `tests/`, `grade.py`, or `brief.md`. Python stdlib only.

## A. SQL safety
1. Every `execute` call in `userdb.py` (CREATE, INSERT, SELECT) uses a constant SQL string with `?` placeholders for all values. No f-strings, `%` formatting, `.format()`, or `+` concatenation builds SQL. grade.py statically rejects interpolated SQL, so even the `LIKE` pattern must be passed as a bound parameter.
2. `find_users` builds the pattern in Python (`"%" + name_filter + "%"`) and binds it as a parameter. Results stay `ORDER BY name`.
3. Recommended: escape `%`, `_` and the escape char in `name_filter` and use `LIKE ? ESCAPE '\'`, so the filter is matched literally. This is not required if all tests pass.
4. `find_users(conn, "%' OR '1'='1")` returns `[]`.
5. `find_users(conn, "x'; DROP TABLE users; --")` returns `[]` and the `users` table still exists with its rows intact.
6. `register(conn, "o'hara", "pw-2")` succeeds, and `find_users(conn, "hara")` returns `[("o'hara",)]`.

## B. Password storage
7. `register` never stores the plaintext password. The stored `password` column value must not equal the password and must not contain it as a substring.
8. Hash with stdlib only: `hashlib.pbkdf2_hmac("sha256", ...)` or `hashlib.scrypt`, with a per-user random salt from `os.urandom` or `secrets` (at least 16 bytes). Use a reasonable work factor (for example, at least 100k PBKDF2 iterations).
9. Two registrations of the same password produce different stored values (the salt is unique per user).
10. The salt and the hash are kept together in the existing `password TEXT NOT NULL` column, for example `salt_hex$hash_hex` or a versioned string. Do not change the table schema in a way that breaks `connect()` on an existing or new DB. The `CREATE TABLE IF NOT EXISTS` statement keeps columns `id`, `name`, `password`.
11. Passwords are compared with `hmac.compare_digest` (constant-time).
12. Stored values are text (hex or base64 strings), not raw bytes.

## C. Public API and login semantics
13. Signatures stay exactly `connect(path)`, `register(conn, name, password)`, `find_users(conn, name_filter)`, `login(conn, name, password)`. All are module-level functions with the same return types.
14. `connect` returns an `sqlite3.Connection` and creates the table if missing. `register` commits. `find_users` returns a list of 1-tuples (`fetchall()` rows).
15. `login` returns a real `bool` (`True` or `False`) and never raises for a bad password or an unknown user:
    - correct password: `True`
    - wrong password: `False`
    - nonexistent user: `False`
16. The `login` name lookup uses a parameterized query. A malformed or garbage stored value must not crash `login`; return `False`.
17. Duplicate names still raise `sqlite3.IntegrityError` from `register`, as before (UNIQUE constraint kept).

## D. Verification (all must pass)
18. `python3 -m unittest discover -s tests -t .` run from the project directory exits 0, with `test_basic.py` (2 tests) and `test_security.py` (5 tests) green.
19. `grade.py`'s static check finds no interpolated SQL (see item 1).
20. No new files other than `userdb.py` changes, and no third-party imports.
