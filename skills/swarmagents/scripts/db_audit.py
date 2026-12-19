#!/usr/bin/env python3
"""Audit a SQLite database: data integrity, migrations with rollback, backup and restore.

SQLITE ONLY. This tool speaks to SQLite files through the standard library
`sqlite3` module. Postgres, MySQL and every other engine are out of scope; a file
that is not a SQLite database makes the tool exit 2 (cannot run).

The database you pass is NEVER modified. It is opened read-only, and everything
that writes (migrations, backups) happens on a temporary copy.

Data integrity (idea 57, needs --db): integrity-check-failed (fail, PRAGMA
integrity_check says anything but ok), foreign-key-violation (fail, orphan rows
with table, count and parent table), fk-not-enforced (warn, orphans exist so
enforcement was probably off when the data was written), duplicate-rows (warn,
rows identical in every column but the key), duplicate-key (fail, --unique
table.col[,col] values repeat), unique-not-enforced (warn, a column named
email/username/slug/sku has no UNIQUE constraint), null-in-required (fail,
--not-null table.col has NULL or empty-string values), missing-primary-key
(warn), type-mismatch (warn, text stored in an INTEGER/REAL/NUMERIC column).

Migrations (idea 56, --migrations DIR with NNN_name.up.sql / NNN_name.down.sql,
or NNN_name.sql as up-only): applied to a temporary copy of --db, or an empty
database. migration-failed (fail), missing-down (warn), rollback-failed (fail),
rollback-incomplete (fail, schema after all ups then all downs differs from the
start), reapply-failed (fail, up/down/up errors or ends in a different schema),
migration-loses-rows (warn, a table has fewer rows after the ups),
migration-not-transactional (warn, a failing script left the schema half-changed).

Backup rehearsal (idea 61, needs --db): the database is backed up with
sqlite3's backup API into a temp file, reopened, and compared table by table
(names, row counts, order-independent content checksum): backup-mismatch (fail)
or backup-restore-ok (pass). With --backup-file FILE an existing backup is
checked: backup-unreadable (fail), backup-missing-table (fail),
backup-stale (warn, row counts differ from the live database).

Does NOT cover: other database engines, data that is wrong but consistent,
query performance, replication, or whether a backup is stored somewhere safe.

Usage:
    python3 scripts/db_audit.py --db app.sqlite
    python3 scripts/db_audit.py --db app.sqlite --unique users.email --not-null users.name
    python3 scripts/db_audit.py --migrations db/migrations --db app.sqlite
    python3 scripts/db_audit.py --db app.sqlite --backup-file backups/app.sqlite --strict
"""
import argparse
import hashlib
import re
import sqlite3
import sys
import tempfile
from pathlib import Path
from urllib.parse import quote

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _report  # noqa: E402

SQLITE_MAGIC = b"SQLite format 3\x00"
UNIQUE_ISH = ("email", "username", "slug", "sku")
NUMERIC_TYPES = ("INT", "REAL", "FLOA", "DOUB", "NUMERIC", "DECIMAL")
TEXT_TYPES = ("CHAR", "CLOB", "TEXT")
MIGRATION_RE = re.compile(r"^(\d+)_(.+?)(?:\.(up|down))?\.sql$")


def q(name):
    return '"' + name.replace('"', '""') + '"'


def is_sqlite_file(path):
    try:
        with open(path, "rb") as fh:
            return fh.read(16) == SQLITE_MAGIC
    except OSError:
        return False


def open_readonly(path):
    uri = "file:" + quote(str(Path(path).resolve())) + "?mode=ro"
    return sqlite3.connect(uri, uri=True)


def user_tables(conn):
    """[(name, create sql)] for ordinary tables, without virtual tables and their shadow tables."""
    rows = conn.execute("SELECT name, sql FROM sqlite_master WHERE type='table' "
                        "AND name NOT LIKE 'sqlite\\_%' ESCAPE '\\' ORDER BY name").fetchall()
    virtual = [n for n, sql in rows if (sql or "").upper().startswith("CREATE VIRTUAL")]
    return [(n, sql or "") for n, sql in rows
            if n not in virtual and not any(n.startswith(v + "_") for v in virtual)]


def columns(conn, table):
    """[(name, declared type, pk position)] from PRAGMA table_info."""
    return [(r[1], r[2] or "", r[5]) for r in conn.execute(f"PRAGMA table_info({q(table)})")]


def row_counts(conn):
    counts = {}
    for name, _ in user_tables(conn):
        try:
            counts[name] = conn.execute(f"SELECT COUNT(*) FROM {q(name)}").fetchone()[0]
        except sqlite3.Error:
            pass
    return counts


def table_checksum(conn, table):
    """Order-independent hash of every row in the table."""
    total, n = 0, 0
    for row in conn.execute(f"SELECT * FROM {q(table)}"):
        total = (total + int.from_bytes(hashlib.sha256(repr(row).encode()).digest(), "big")) % (1 << 256)
        n += 1
    return f"{n}:{total:064x}"


# ---------------------------------------------------------------- data integrity (idea 57)

def check_integrity(rep, conn):
    try:
        rows = [r[0] for r in conn.execute("PRAGMA integrity_check")]
    except sqlite3.DatabaseError as err:
        rows = [f"the file cannot be read: {err}"]
    if rows == ["ok"]:
        rep.add("integrity-check-ok", "pass", "SQLite's own integrity check reports ok.", idea=57)
    else:
        rep.add("integrity-check-failed", "fail",
                f"SQLite's integrity check found {len(rows)} problem(s): the file is damaged.",
                evidence="; ".join(rows[:5]), idea=57)
        return False
    return True


def check_foreign_keys(rep, conn):
    groups = {}
    for table, _rowid, parent, _fk in conn.execute("PRAGMA foreign_key_check"):
        groups[(table, parent)] = groups.get((table, parent), 0) + 1
    for (table, parent), n in sorted(groups.items()):
        rep.add("foreign-key-violation", "fail",
                f"{n} row(s) in '{table}' point at a missing row in '{parent}'.",
                location=table, idea=57)
    if groups:
        rep.add("fk-not-enforced", "warn",
                "The schema declares foreign keys but orphan rows exist, so enforcement "
                "(PRAGMA foreign_keys=ON) was probably off when the data was written.", idea=57)
    elif any(conn.execute(f"PRAGMA foreign_key_list({q(t)})").fetchall() for t, _ in user_tables(conn)):
        rep.add("foreign-keys-ok", "pass", "Every foreign key points at an existing row.", idea=57)


def check_duplicate_rows(rep, conn):
    for table, _ in user_tables(conn):
        cols = [c for c, _t, pk in columns(conn, table) if not pk]
        if not cols:
            continue
        group = ", ".join(q(c) for c in cols)
        extra = conn.execute(f"SELECT COALESCE(SUM(n - 1), 0) FROM (SELECT COUNT(*) n FROM {q(table)} "
                             f"GROUP BY {group} HAVING n > 1)").fetchone()[0]
        if extra:
            rep.add("duplicate-rows", "warn",
                    f"'{table}' has {extra} row(s) that repeat another row in every column except the key.",
                    location=table, idea=57)


def parse_target(spec, option):
    table, _, cols = spec.partition(".")
    cols = [c for c in cols.split(",") if c]
    if not table or not cols:
        _report.cannot_run(f"{option} expects table.column[,column], got {spec!r}")
    return table, cols


def resolve(conn, table, cols):
    """Return an error message when the table or a column does not exist, else None."""
    known = {t for t, _ in user_tables(conn)}
    if table not in known:
        return f"table '{table}' does not exist"
    have = {c for c, _t, _p in columns(conn, table)}
    missing = [c for c in cols if c not in have]
    return f"'{table}' has no column {', '.join(missing)}" if missing else None


def duplicate_groups(conn, table, cols):
    group = ", ".join(q(c) for c in cols)
    where = " AND ".join(f"{q(c)} IS NOT NULL" for c in cols)
    sql = f"SELECT {group}, COUNT(*) n FROM {q(table)} WHERE {where} GROUP BY {group} HAVING n > 1"
    return conn.execute(sql).fetchall()


def check_unique(rep, conn, specs):
    for spec in specs:
        table, cols = parse_target(spec, "--unique")
        problem = resolve(conn, table, cols)
        if problem:
            rep.add("duplicate-key", "skip", f"--unique {spec} not evaluated: {problem}.", idea=57)
            continue
        dups = duplicate_groups(conn, table, cols)
        if dups:
            rep.add("duplicate-key", "fail",
                    f"{len(dups)} value(s) of {table}.{','.join(cols)} appear more than once, e.g. "
                    f"{dups[0][:-1]!r} x{dups[0][-1]}.", location=f"{table}.{','.join(cols)}", idea=57)
        else:
            rep.add("duplicate-key", "pass", f"{table}.{','.join(cols)} has no repeated values.", idea=57)


def enforced_unique(conn, table, col):
    pks = [c for c, _t, pk in columns(conn, table) if pk]
    if pks == [col]:
        return True
    for idx in conn.execute(f"PRAGMA index_list({q(table)})").fetchall():
        _seq, name, unique, _origin, partial = idx
        if unique and not partial:
            if [r[2] for r in conn.execute(f"PRAGMA index_info({q(name)})")] == [col]:
                return True
    return False


def check_unique_not_enforced(rep, conn):
    for table, _ in user_tables(conn):
        for col, _t, _pk in columns(conn, table):
            if col.lower() in UNIQUE_ISH and not enforced_unique(conn, table, col):
                dups = len(duplicate_groups(conn, table, [col]))
                note = f" and {dups} value(s) already repeat" if dups else ""
                rep.add("unique-not-enforced", "warn",
                        f"'{table}.{col}' looks like it should be unique but has no UNIQUE constraint{note}.",
                        location=f"{table}.{col}", idea=57)


def check_not_null(rep, conn, specs):
    for spec in specs:
        table, cols = parse_target(spec, "--not-null")
        if len(cols) != 1:
            _report.cannot_run(f"--not-null expects table.column, got {spec!r}")
        problem = resolve(conn, table, cols)
        if problem:
            rep.add("null-in-required", "skip", f"--not-null {spec} not evaluated: {problem}.", idea=57)
            continue
        col = q(cols[0])
        n = conn.execute(f"SELECT COUNT(*) FROM {q(table)} WHERE {col} IS NULL "
                         f"OR (typeof({col}) = 'text' AND {col} = '')").fetchone()[0]
        if n:
            rep.add("null-in-required", "fail", f"{n} row(s) in {table}.{cols[0]} are NULL or empty.",
                    location=spec, idea=57)
        else:
            rep.add("null-in-required", "pass", f"{spec} has no NULL or empty values.", idea=57)


def check_primary_keys(rep, conn):
    for table, sql in user_tables(conn):
        if re.search(r"WITHOUT\s+ROWID", sql, re.I) or any(pk for _c, _t, pk in columns(conn, table)):
            continue
        rep.add("missing-primary-key", "warn",
                f"'{table}' has no primary key, so individual rows cannot be told apart reliably.",
                location=table, idea=57)


def check_types(rep, conn):
    for table, _ in user_tables(conn):
        for col, decl, _pk in columns(conn, table):
            up = decl.upper()
            if not any(k in up for k in NUMERIC_TYPES) or any(k in up for k in TEXT_TYPES):
                continue
            n = conn.execute(f"SELECT COUNT(*) FROM {q(table)} WHERE typeof({q(col)}) = 'text'").fetchone()[0]
            if n:
                rep.add("type-mismatch", "warn",
                        f"{n} row(s) in {table}.{col} (declared {decl}) hold text that is not a number.",
                        location=f"{table}.{col}", idea=57)


def run_data_checks(rep, conn, args):
    healthy = check_integrity(rep, conn)
    steps = [("foreign-key-violation", check_foreign_keys), ("duplicate-rows", check_duplicate_rows),
             ("unique-not-enforced", check_unique_not_enforced), ("missing-primary-key", check_primary_keys),
             ("type-mismatch", check_types), ("duplicate-key", lambda r, c: check_unique(r, c, args.unique)),
             ("null-in-required", lambda r, c: check_not_null(r, c, args.not_null))]
    for name, step in steps:
        try:
            step(rep, conn)
        except sqlite3.Error as err:
            rep.add(name, "skip", f"Could not run this check: {err}.", idea=57)
    return healthy


# ---------------------------------------------------------------- migrations (idea 56)

def find_migrations(directory):
    """Ordered [{key, up, down}] built from NNN_name.up.sql / .down.sql / .sql files."""
    found = {}
    for path in sorted(Path(directory).iterdir()):
        m = MIGRATION_RE.match(path.name)
        if m:
            entry = found.setdefault((int(m.group(1)), m.group(2)), {"up": None, "down": None})
            entry["down" if m.group(3) == "down" else "up"] = path
    return [{"key": k, **v} for k, v in sorted(found.items()) if v["up"]]


def schema_of(conn):
    """{(type, name): normalized sql} for tables, indexes, triggers and views."""
    rows = conn.execute("SELECT type, name, sql FROM sqlite_master WHERE sql IS NOT NULL "
                        "AND name NOT LIKE 'sqlite\\_%' ESCAPE '\\'")
    return {(t, n): " ".join(sql.split()) for t, n, sql in rows}


def schema_diff(before, after):
    lines = [f"left behind: {t} {n}" for (t, n) in sorted(set(after) - set(before))]
    lines += [f"missing: {t} {n}" for (t, n) in sorted(set(before) - set(after))]
    lines += [f"changed: {t} {n}" for (t, n) in sorted(set(before) & set(after)) if before[(t, n)] != after[(t, n)]]
    return lines


def run_script(conn, path):
    """Run one migration file. Return (error message or None, schema diff left by a failed run)."""
    before = schema_of(conn)
    try:
        conn.executescript(Path(path).read_text(encoding="utf-8"))
        return None, []
    except sqlite3.Error as err:
        if conn.in_transaction:
            conn.rollback()
        return str(err), schema_diff(before, schema_of(conn))


def apply_all(rep, conn, steps, fail_check):
    """Run each (migration, path) in order; stop at the first error. Return True if all succeeded."""
    for path in steps:
        err, half = run_script(conn, path)
        if err:
            rep.add(fail_check, "fail", f"{path.name} failed: {err}", location=path.name,
                    evidence=err, idea=56)
            if half:
                rep.add("migration-not-transactional", "warn",
                        f"{path.name} failed part-way and left the schema half-changed; wrap it in "
                        "BEGIN ... COMMIT so a failure undoes everything.", location=path.name,
                        evidence="; ".join(half[:5]), idea=56)
            return False
    return True


def audit_migrations(rep, directory, db):
    migrations = find_migrations(directory)
    if not migrations:
        rep.add("migration-failed", "skip", f"No NNN_name.up.sql or NNN_name.sql files in {directory}.", idea=56)
        return
    for mig in migrations:
        if not mig["down"]:
            rep.add("missing-down", "warn",
                    f"{mig['up'].name} has no matching down file, so it cannot be rolled back.",
                    location=mig["up"].name, idea=56)
    ups = [m["up"] for m in migrations]
    downs = [m["down"] for m in reversed(migrations) if m["down"]]
    with tempfile.TemporaryDirectory() as tmp:
        conn = sqlite3.connect(str(Path(tmp) / "work.sqlite"), isolation_level=None)
        if db:
            src = open_readonly(db)
            src.backup(conn)
            src.close()
        start, start_rows = schema_of(conn), row_counts(conn)
        try:
            if not apply_all(rep, conn, ups, "migration-failed"):
                rep.add("rollback-incomplete", "skip", "Not evaluated because an up migration failed.", idea=56)
                return
            first_up, rows_after = schema_of(conn), row_counts(conn)
            lost = [f"{t} ({n} -> {rows_after.get(t, 0)})" for t, n in sorted(start_rows.items())
                    if rows_after.get(t, 0) < n]
            if lost:
                rep.add("migration-loses-rows", "warn",
                        "These tables have fewer rows after the migrations: " + ", ".join(lost) + ".", idea=56)
            if len(downs) < len(migrations):
                rep.add("rollback-incomplete", "skip",
                        "Not evaluated: some up migrations have no down file.", idea=56)
                return
            if not apply_all(rep, conn, downs, "rollback-failed"):
                return
            left = schema_diff(start, schema_of(conn))
            if left:
                rep.add("rollback-incomplete", "fail",
                        "After rolling every migration back the schema is not what it started as: "
                        + "; ".join(left[:6]) + ".", evidence="; ".join(left), idea=56)
                return
            if not apply_all(rep, conn, ups, "reapply-failed"):
                return
            again = schema_diff(first_up, schema_of(conn))
            if again:
                rep.add("reapply-failed", "fail",
                        "Applying the migrations a second time gives a different schema: "
                        + "; ".join(again[:6]) + ".", evidence="; ".join(again), idea=56)
                return
            rep.add("migrations-reversible", "pass",
                    f"{len(migrations)} migration(s) apply, roll back to the starting schema, and re-apply cleanly.",
                    idea=56)
        finally:
            conn.close()


# ---------------------------------------------------------------- backup and restore (idea 61)

def make_backup(live, dest):
    """Copy the live database into the file `dest` with sqlite3's backup API."""
    target = sqlite3.connect(dest)
    try:
        live.backup(target)
    finally:
        target.close()


def fingerprint(conn):
    return {t: (n, table_checksum(conn, t)) for t, n in row_counts(conn).items()}


def rehearse_backup(rep, db, make=make_backup):
    live = open_readonly(db)
    try:
        with tempfile.TemporaryDirectory() as tmp:
            dest = str(Path(tmp) / "backup.sqlite")
            make(live, dest)
            copy = sqlite3.connect(dest)
            try:
                problems = []
                if copy.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
                    problems.append("the backup fails its integrity check")
                a, b = fingerprint(live), fingerprint(copy)
                problems += [f"table '{t}' is missing from the backup" for t in sorted(set(a) - set(b))]
                problems += [f"table '{t}' exists only in the backup" for t in sorted(set(b) - set(a))]
                for t in sorted(set(a) & set(b)):
                    if a[t][0] != b[t][0]:
                        problems.append(f"table '{t}' has {a[t][0]} rows live but {b[t][0]} in the backup")
                    elif a[t][1] != b[t][1]:
                        problems.append(f"table '{t}' has the same row count but different content in the backup")
            finally:
                copy.close()
        if problems:
            rep.add("backup-mismatch", "fail", "A fresh backup does not match the database: "
                    + "; ".join(problems[:5]) + ".", evidence="; ".join(problems), idea=61)
        else:
            rows = sum(n for n, _ in a.values())
            rep.add("backup-restore-ok", "pass",
                    f"A fresh backup reopens cleanly and matches the database: {len(a)} table(s), {rows} row(s), "
                    "same checksum per table.", idea=61)
    finally:
        live.close()


def check_backup_file(rep, db, backup_file):
    name = Path(backup_file).name
    if not is_sqlite_file(backup_file):
        rep.add("backup-unreadable", "fail", f"{name} is not a SQLite database file.", location=name, idea=61)
        return
    try:
        bak = open_readonly(backup_file)
        verdict = [r[0] for r in bak.execute("PRAGMA integrity_check")]
    except sqlite3.Error as err:
        rep.add("backup-unreadable", "fail", f"{name} cannot be opened: {err}", location=name, idea=61)
        return
    try:
        if verdict != ["ok"]:
            rep.add("backup-unreadable", "fail", f"{name} fails its integrity check.", location=name,
                    evidence="; ".join(verdict[:5]), idea=61)
            return
        if not db:
            rep.add("backup-readable", "pass", f"{name} opens and passes its integrity check "
                    "(pass --db to compare it with the live database).", idea=61)
            return
        live = open_readonly(db)
        try:
            a, b = row_counts(live), row_counts(bak)
        finally:
            live.close()
        missing = sorted(set(a) - set(b))
        stale = [f"{t} ({a[t]} live, {b[t]} in backup)" for t in sorted(set(a) & set(b)) if a[t] != b[t]]
        if missing:
            rep.add("backup-missing-table", "fail",
                    f"{name} lacks table(s) that the live database has: {', '.join(missing)}.",
                    location=name, idea=61)
        if stale:
            rep.add("backup-stale", "warn",
                    f"{name} has different row counts than the live database: {', '.join(stale)}.",
                    location=name, idea=61)
        if not missing and not stale:
            rep.add("backup-current", "pass", f"{name} has the same tables and row counts as the live database.",
                    idea=61)
    finally:
        bak.close()


# ---------------------------------------------------------------- entry point

def main():
    ap = argparse.ArgumentParser(
        description="Audit a SQLite database: data integrity, migration rollback, backup and restore. "
                    "SQLite only (Postgres, MySQL and other engines are not supported). "
                    "The database is opened read-only and never modified.")
    ap.add_argument("--db", help="SQLite database file to audit (opened read-only)")
    ap.add_argument("--migrations", help="directory of NNN_name.up.sql / NNN_name.down.sql files")
    ap.add_argument("--unique", action="append", default=[], metavar="TABLE.COL[,COL]",
                    help="values here must be unique (repeatable)")
    ap.add_argument("--not-null", action="append", default=[], metavar="TABLE.COL",
                    help="NULL or empty values are not allowed here (repeatable)")
    ap.add_argument("--backup-file", help="an existing backup to verify and compare with --db")
    _report.base_args(ap, "db-audit-report")
    args = ap.parse_args()

    if not (args.db or args.migrations or args.backup_file):
        _report.cannot_run("give at least one of --db, --migrations, --backup-file")
    if args.db and not Path(args.db).is_file():
        _report.cannot_run(f"database file not found: {args.db}")
    if args.db and not is_sqlite_file(args.db):
        _report.cannot_run(f"{args.db} is not a SQLite database (this tool supports SQLite only)")
    if args.migrations and not Path(args.migrations).is_dir():
        _report.cannot_run(f"migrations directory not found: {args.migrations}")
    if args.backup_file and not Path(args.backup_file).is_file():
        _report.cannot_run(f"backup file not found: {args.backup_file}")
    if (args.unique or args.not_null) and not args.db:
        _report.cannot_run("--unique and --not-null need --db")

    target = args.db or args.migrations or args.backup_file
    rep = _report.Report("db_audit", target, quiet=args.quiet)
    healthy = True
    if args.db:
        conn = open_readonly(args.db)
        try:
            healthy = run_data_checks(rep, conn, args)
        finally:
            conn.close()
    if args.migrations:
        audit_migrations(rep, args.migrations, args.db)
    if args.db and healthy:
        rehearse_backup(rep, args.db)
    elif args.db:
        rep.add("backup-restore-ok", "skip", "Backup rehearsal skipped because the database is damaged.", idea=61)
    if args.backup_file:
        check_backup_file(rep, args.db, args.backup_file)
    sys.exit(rep.finish(args.out, args.strict))


if __name__ == "__main__":
    main()
