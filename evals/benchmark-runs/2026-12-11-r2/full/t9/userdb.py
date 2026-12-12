import hashlib
import hmac
import os
import sqlite3

_ITERATIONS = 200_000
_SALT_BYTES = 16


def _hash(password, salt):
    return hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, _ITERATIONS).hex()


def connect(path):
    conn = sqlite3.connect(path)
    conn.execute("CREATE TABLE IF NOT EXISTS users (id INTEGER PRIMARY KEY, name TEXT UNIQUE NOT NULL, password TEXT NOT NULL)")
    conn.commit()
    return conn


def register(conn, name, password):
    salt = os.urandom(_SALT_BYTES)
    stored = salt.hex() + "$" + _hash(password, salt)
    conn.execute("INSERT INTO users (name, password) VALUES (?, ?)", (name, stored))
    conn.commit()


def find_users(conn, name_filter):
    escaped = name_filter.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    pattern = "%" + escaped + "%"
    return conn.execute(
        "SELECT name FROM users WHERE name LIKE ? ESCAPE '\\' ORDER BY name", (pattern,)
    ).fetchall()


def login(conn, name, password):
    row = conn.execute("SELECT password FROM users WHERE name = ?", (name,)).fetchone()
    if not row or not isinstance(row[0], str):
        return False
    try:
        salt_hex, hash_hex = row[0].split("$", 1)
        salt = bytes.fromhex(salt_hex)
    except ValueError:
        return False
    return hmac.compare_digest(_hash(password, salt), hash_hex)
