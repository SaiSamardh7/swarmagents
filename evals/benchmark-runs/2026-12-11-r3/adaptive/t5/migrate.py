import sqlite3

SCHEMA_VERSION = 2


def migrate(db_path):
    conn = sqlite3.connect(db_path, isolation_level=None)  # manual transactions
    try:
        conn.execute("BEGIN IMMEDIATE")
        try:
            _apply(conn)
        except BaseException:
            conn.execute("ROLLBACK")
            raise
        conn.execute("COMMIT")
    finally:
        conn.close()


def _apply(conn):
    has_ver = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='schema_version'"
    ).fetchone()
    current = None
    if has_ver:
        row = conn.execute("SELECT MAX(version) FROM schema_version").fetchone()
        current = row[0]
    if current is not None and current > SCHEMA_VERSION:
        raise RuntimeError(
            "database schema version %d is newer than supported %d"
            % (current, SCHEMA_VERSION)
        )
    if current == SCHEMA_VERSION:
        return

    has_tasks = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='tasks'"
    ).fetchone()
    if not has_tasks:
        conn.execute(
            "CREATE TABLE tasks (id INTEGER PRIMARY KEY, title TEXT NOT NULL, "
            "done INTEGER NOT NULL DEFAULT 0, "
            "priority INTEGER NOT NULL DEFAULT 2)"
        )
    else:
        cols = [r[1] for r in conn.execute("PRAGMA table_info(tasks)")]
        if "priority" not in cols:
            conn.execute(
                "ALTER TABLE tasks ADD COLUMN priority INTEGER NOT NULL DEFAULT 2"
            )
            conn.execute("UPDATE tasks SET priority = 2")

    conn.execute("CREATE TABLE IF NOT EXISTS schema_version (version INTEGER NOT NULL)")
    conn.execute("DELETE FROM schema_version")
    conn.execute("INSERT INTO schema_version (version) VALUES (?)", (SCHEMA_VERSION,))
