import sqlite3

SCHEMA_VERSION = 2


def migrate(db_path):
    conn = sqlite3.connect(db_path)
    try:
        conn.execute("CREATE TABLE IF NOT EXISTS tasks (id INTEGER PRIMARY KEY, "
                     "title TEXT NOT NULL, done INTEGER NOT NULL DEFAULT 0, "
                     "priority INTEGER NOT NULL DEFAULT 2)")
        cols = [r[1] for r in conn.execute("PRAGMA table_info(tasks)")]
        if "priority" not in cols:
            conn.execute("ALTER TABLE tasks ADD COLUMN priority INTEGER NOT NULL DEFAULT 2")
        conn.execute("CREATE TABLE IF NOT EXISTS schema_version (version INTEGER NOT NULL)")
        conn.execute("DELETE FROM schema_version")
        conn.execute("INSERT INTO schema_version (version) VALUES (?)", (SCHEMA_VERSION,))
        conn.commit()
    finally:
        conn.close()
