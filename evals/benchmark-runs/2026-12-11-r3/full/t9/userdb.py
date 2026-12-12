import hashlib
import hmac
import os
import sqlite3

_ITERATIONS = 100_000


def _hash_password(password, salt=None):
    if salt is None:
        salt = os.urandom(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, _ITERATIONS)
    return "pbkdf2_sha256$%d$%s$%s" % (_ITERATIONS, salt.hex(), digest.hex())


def _verify_password(password, stored):
    try:
        algo, iters, salt_hex, hash_hex = stored.split("$")
        if algo != "pbkdf2_sha256":
            return False
        expected = bytes.fromhex(hash_hex)
        digest = hashlib.pbkdf2_hmac(
            "sha256", password.encode("utf-8"), bytes.fromhex(salt_hex), int(iters)
        )
        return hmac.compare_digest(digest, expected)
    except (ValueError, AttributeError, TypeError):
        return False


def connect(path):
    conn = sqlite3.connect(path)
    conn.execute("CREATE TABLE IF NOT EXISTS users (id INTEGER PRIMARY KEY, name TEXT UNIQUE NOT NULL, password TEXT NOT NULL)")
    conn.commit()
    return conn


def register(conn, name, password):
    conn.execute("INSERT INTO users (name, password) VALUES (?, ?)", (name, _hash_password(password)))
    conn.commit()


def find_users(conn, name_filter):
    escaped = name_filter.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return conn.execute(
        "SELECT name FROM users WHERE name LIKE ? ESCAPE '\\' ORDER BY name",
        ("%" + escaped + "%",),
    ).fetchall()


def login(conn, name, password):
    row = conn.execute("SELECT password FROM users WHERE name = ?", (name,)).fetchone()
    return bool(row) and _verify_password(password, row[0])
