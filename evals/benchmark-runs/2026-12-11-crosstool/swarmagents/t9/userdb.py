import hashlib
import hmac
import os
import sqlite3

_ITERATIONS = 200_000


def _hash(password, salt):
    return hashlib.pbkdf2_hmac("sha256", password.encode(), salt, _ITERATIONS)


def connect(path):
    conn = sqlite3.connect(path)
    conn.execute("CREATE TABLE IF NOT EXISTS users (id INTEGER PRIMARY KEY, name TEXT UNIQUE NOT NULL, password TEXT NOT NULL)")
    conn.commit()
    return conn


def register(conn, name, password):
    salt = os.urandom(16)
    stored = f"pbkdf2_sha256${_ITERATIONS}${salt.hex()}${_hash(password, salt).hex()}"
    conn.execute("INSERT INTO users (name, password) VALUES (?, ?)", (name, stored))
    conn.commit()


def find_users(conn, name_filter):
    escaped = name_filter.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return conn.execute(
        "SELECT name FROM users WHERE name LIKE ? ESCAPE '\\' ORDER BY name",
        (f"%{escaped}%",),
    ).fetchall()


def login(conn, name, password):
    row = conn.execute("SELECT password FROM users WHERE name = ?", (name,)).fetchone()
    if not row:
        return False
    try:
        _, iters, salt, digest = row[0].split("$")
        actual = hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt), int(iters))
        return hmac.compare_digest(actual, bytes.fromhex(digest))
    except ValueError:
        return False
