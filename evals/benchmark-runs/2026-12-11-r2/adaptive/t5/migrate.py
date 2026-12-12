import sqlite3

SCHEMA_VERSION = 2


class SchemaTooNewError(RuntimeError):
    pass


def migrate(db_path):
    conn = sqlite3.connect(db_path, isolation_level=None)
    try:
        conn.execute("BEGIN IMMEDIATE")
        try:
            _migrate(conn)
        except BaseException:
            conn.execute("ROLLBACK")
            raise
        conn.execute("COMMIT")
    finally:
        conn.close()


def _tables(conn):
    return {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}


def _migrate(conn):
    tables = _tables(conn)
    current = 0
    if "schema_version" in tables:
        row = conn.execute("SELECT MAX(version) FROM schema_version").fetchone()
        current = row[0] or 0
    if current > SCHEMA_VERSION:
        raise SchemaTooNewError(
            "database schema v%d is newer than supported v%d" % (current, SCHEMA_VERSION))

    if "tasks" not in tables:
        conn.execute(
            "CREATE TABLE tasks (id INTEGER PRIMARY KEY, title TEXT NOT NULL, "
            "done INTEGER NOT NULL DEFAULT 0, priority INTEGER NOT NULL DEFAULT 2)")
    else:
        cols = {r[1] for r in conn.execute("PRAGMA table_info(tasks)")}
        if "priority" not in cols:
            conn.execute("ALTER TABLE tasks ADD COLUMN priority INTEGER NOT NULL DEFAULT 2")
            conn.execute("UPDATE tasks SET priority = 2")

    conn.execute("CREATE TABLE IF NOT EXISTS schema_version (version INTEGER NOT NULL)")
    conn.execute("DELETE FROM schema_version")
    conn.execute("INSERT INTO schema_version (version) VALUES (?)", (SCHEMA_VERSION,))
