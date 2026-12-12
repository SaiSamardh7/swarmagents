import sqlite3

SCHEMA_VERSION = 2


def migrate(db_path):
    conn = sqlite3.connect(db_path)
    try:
        cols = [r[1] for r in conn.execute("PRAGMA table_info(tasks)")]
        if not cols:
            conn.execute(
                "CREATE TABLE tasks (id INTEGER PRIMARY KEY, title TEXT NOT NULL, "
                "done INTEGER NOT NULL DEFAULT 0, priority INTEGER NOT NULL DEFAULT 2)"
            )
        elif "priority" not in cols:
            conn.execute("ALTER TABLE tasks ADD COLUMN priority INTEGER NOT NULL DEFAULT 2")
        conn.execute("CREATE TABLE IF NOT EXISTS schema_version (version INTEGER NOT NULL)")
        has = conn.execute(
            "SELECT 1 FROM schema_version WHERE version = ?", (SCHEMA_VERSION,)
        ).fetchone()
        if not has:
            conn.execute("INSERT INTO schema_version (version) VALUES (?)", (SCHEMA_VERSION,))
        conn.commit()
    finally:
        conn.close()
