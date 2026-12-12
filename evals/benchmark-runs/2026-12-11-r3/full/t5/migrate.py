import sqlite3

SCHEMA_VERSION = 2


def migrate(db_path):
    conn = sqlite3.connect(db_path)
    conn.isolation_level = None  # explicit transaction control
    try:
        conn.execute("BEGIN IMMEDIATE")
        try:
            has_ver = conn.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='schema_version'"
            ).fetchone()
            if has_ver:
                row = conn.execute("SELECT MAX(version) FROM schema_version").fetchone()
                current = row[0] if row and row[0] is not None else 0
                if current > SCHEMA_VERSION:
                    raise RuntimeError(
                        "database schema_version %d is newer than supported %d"
                        % (current, SCHEMA_VERSION)
                    )
            cols = [r[1] for r in conn.execute("PRAGMA table_info(tasks)")]
            if not cols:
                conn.execute(
                    "CREATE TABLE tasks (id INTEGER PRIMARY KEY, title TEXT NOT NULL, "
                    "done INTEGER NOT NULL DEFAULT 0, priority INTEGER NOT NULL DEFAULT 2)"
                )
            elif "priority" not in cols:
                conn.execute("ALTER TABLE tasks ADD COLUMN priority INTEGER NOT NULL DEFAULT 2")
            conn.execute("CREATE TABLE IF NOT EXISTS schema_version (version INTEGER NOT NULL)")
            conn.execute("DELETE FROM schema_version")
            conn.execute("INSERT INTO schema_version (version) VALUES (?)", (SCHEMA_VERSION,))
            conn.execute("COMMIT")
        except BaseException:
            if conn.in_transaction:
                conn.execute("ROLLBACK")
            raise
    finally:
        conn.close()
