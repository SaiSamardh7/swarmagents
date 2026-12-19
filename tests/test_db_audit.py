"""db_audit: every planted defect is caught, every look-alike stays clean, and the
database under audit is never modified (its bytes are hashed before and after every run).
Databases are built at test time with sqlite3 from the .sql files in fixtures/db-audit."""
import hashlib
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

from tests._helpers import FIXTURES, SCRIPTS, by_check, run_check

sys.path.insert(0, str(SCRIPTS))
import _report  # noqa: E402
import db_audit  # noqa: E402

AUDIT = SCRIPTS / "db_audit.py"
FX = FIXTURES / "db-audit"


def build(path, schema):
    conn = sqlite3.connect(str(path))
    conn.executescript((FX / "schemas" / f"{schema}.sql").read_text())
    conn.commit()
    conn.close()
    return path


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def audit(self, *args, db=None, expect_exit=0):
        """Run the tool; assert the db file is byte-for-byte unchanged afterwards."""
        before = digest(db) if db else None
        proc, results, _ = run_check(AUDIT, *args)
        self.assertEqual(proc.returncode, expect_exit, proc.stderr + proc.stdout)
        if db:
            self.assertEqual(before, digest(db), "the audited database was modified")
        return proc, results

    def ids(self, results, status=None):
        return set(by_check(results, status))

    def mig(self, name):
        return FX / "migrations" / name


class TestDataIntegrity(Base):
    def test_clean_database_has_no_warnings_or_failures(self):
        db = build(self.dir / "clean.sqlite", "clean")
        _, r = self.audit("--db", db, "--unique", "users.email", "--not-null", "users.email", db=db)
        self.assertEqual(r["summary"]["fail"] + r["summary"]["warn"], 0, r["findings"])
        self.assertIn("integrity-check-ok", self.ids(r, "pass"))
        self.assertIn("backup-restore-ok", self.ids(r, "pass"))

    def test_planted_defects(self):
        db = build(self.dir / "bad.sqlite", "defective")
        _, r = self.audit("--db", db, "--unique", "members.email", "--not-null", "members.name", db=db)
        self.assertEqual(self.ids(r, "fail"), {"foreign-key-violation", "duplicate-key", "null-in-required"})
        self.assertEqual(self.ids(r, "warn"), {"fk-not-enforced", "duplicate-rows", "unique-not-enforced",
                                               "missing-primary-key", "type-mismatch"})
        fk = by_check(r)["foreign-key-violation"][0]
        self.assertIn("2 row(s) in 'children'", fk["message"])
        self.assertIn("'parents'", fk["message"])
        self.assertIn("1 value(s)", by_check(r)["duplicate-key"][0]["message"])
        self.assertIn("2 row(s)", by_check(r)["null-in-required"][0]["message"])  # NULL and ''
        self.assertEqual(by_check(r)["type-mismatch"][0]["location"], "members.qty")
        self.assertEqual(by_check(r)["missing-primary-key"][0]["location"], "tags")
        self.assertEqual(by_check(r)["unique-not-enforced"][0]["location"], "members.email")
        self.assertIn("1 row(s) that repeat", by_check(r)["duplicate-rows"][0]["message"])

    def test_options_off_means_no_key_or_null_findings(self):
        db = build(self.dir / "bad.sqlite", "defective")
        _, r = self.audit("--db", db, db=db)
        self.assertFalse(self.ids(r) & {"duplicate-key", "null-in-required"})

    def test_nullable_column_and_timestamp_only_rows_stay_clean(self):
        db = build(self.dir / "clean.sqlite", "clean")
        _, r = self.audit("--db", db, "--not-null", "users.email", db=db)
        self.assertFalse((self.ids(r, "warn") | self.ids(r, "fail")) & {"null-in-required", "duplicate-rows", "missing-primary-key"})
        _, r = self.audit("--db", db, "--not-null", "users.nickname", db=db)
        self.assertIn("null-in-required", self.ids(r, "fail"))  # asking for it makes the NULL a defect

    def test_unknown_table_is_skipped_not_passed(self):
        db = build(self.dir / "clean.sqlite", "clean")
        _, r = self.audit("--db", db, "--unique", "ghosts.name", db=db)
        self.assertEqual(self.ids(r, "skip"), {"duplicate-key"})

    def test_corrupt_database_fails_integrity(self):
        db = self.dir / "corrupt.sqlite"
        conn = sqlite3.connect(str(db))
        conn.execute("CREATE TABLE t (a TEXT)")
        conn.execute("CREATE INDEX t_a ON t (a)")
        conn.executemany("INSERT INTO t VALUES (?)", [(f"value-{i:04d}",) for i in range(40)])
        conn.commit()
        root = conn.execute("SELECT rootpage FROM sqlite_master WHERE name='t_a'").fetchone()[0]
        size = conn.execute("PRAGMA page_size").fetchone()[0]
        conn.close()
        data = bytearray(db.read_bytes())
        start = (root - 1) * size
        data[start + 8:start + 60] = b"\xff" * 52  # trash the index page's cell pointers
        db.write_bytes(bytes(data))
        _, r = self.audit("--db", db, db=db)
        self.assertIn("integrity-check-failed", self.ids(r, "fail"))
        self.assertEqual(self.ids(r, "skip") & {"backup-restore-ok"}, {"backup-restore-ok"})

    def test_not_a_sqlite_file_cannot_run(self):
        junk = self.dir / "notes.txt"
        junk.write_text("this is not a database, it is plain text padded out " * 5)
        proc, results = self.audit("--db", junk, db=junk, expect_exit=2)
        self.assertIsNone(results)
        self.assertIn("SQLite", proc.stderr)

    def test_help_says_sqlite_only(self):
        import subprocess
        out = subprocess.run([sys.executable, str(AUDIT), "--help"], capture_output=True, text=True).stdout
        self.assertIn("SQLite only", " ".join(out.split()))

    def test_strict_exit_code(self):
        db = build(self.dir / "bad.sqlite", "defective")
        self.audit("--db", db, "--strict", db=db, expect_exit=1)


class TestMigrations(Base):
    def run_migrations(self, name, db=None):
        args = ["--migrations", self.mig(name)] + (["--db", db] if db else [])
        return self.audit(*args, db=db)[1]

    def test_complete_reversible_set_is_clean_with_and_without_db(self):
        r = self.run_migrations("good")
        self.assertEqual(r["summary"]["fail"] + r["summary"]["warn"], 0, r["findings"])
        self.assertIn("migrations-reversible", self.ids(r, "pass"))
        db = build(self.dir / "clean.sqlite", "clean")
        r = self.run_migrations("good", db)
        self.assertEqual(r["summary"]["fail"] + r["summary"]["warn"], 0, r["findings"])

    def test_failing_up_reports_file_message_and_half_change(self):
        r = self.run_migrations("failing")
        f = by_check(r, "fail")["migration-failed"][0]
        self.assertIn("002_broken.up.sql", f["message"])
        self.assertIn("no_such_table", f["message"])
        self.assertEqual(self.ids(r, "warn"), {"migration-not-transactional"})
        self.assertEqual(self.ids(r, "skip"), {"rollback-incomplete"})

    def test_transactional_failure_leaves_no_half_change(self):
        r = self.run_migrations("failing_transactional")
        self.assertEqual(self.ids(r, "fail"), {"migration-failed"})
        self.assertNotIn("migration-not-transactional", self.ids(r))

    def test_missing_down_for_up_only_file(self):
        r = self.run_migrations("missing_down")
        self.assertEqual(self.ids(r, "warn"), {"missing-down"})
        self.assertIn("002_extra.sql", by_check(r)["missing-down"][0]["message"])
        self.assertFalse(self.ids(r, "fail"))
        self.assertEqual(self.ids(r, "skip"), {"rollback-incomplete"})

    def test_incomplete_rollback_names_what_is_left(self):
        r = self.run_migrations("incomplete")
        f = by_check(r, "fail")["rollback-incomplete"][0]
        self.assertIn("left behind: table pair_b", f["message"])
        self.assertEqual(self.ids(r, "fail"), {"rollback-incomplete"})

    def test_rollback_failure(self):
        r = self.run_migrations("rollback_fails")
        f = by_check(r, "fail")["rollback-failed"][0]
        self.assertIn("001_x.down.sql", f["message"])
        self.assertNotIn("rollback-incomplete", self.ids(r))

    def test_reapply_failure(self):
        db = build(self.dir / "clean.sqlite", "clean")
        r = self.run_migrations("reapply_fails", db)
        self.assertEqual(self.ids(r, "fail"), {"reapply-failed"})
        self.assertIn("001_seed.up.sql", by_check(r)["reapply-failed"][0]["message"])

    def test_migration_that_deletes_rows_warns_only_with_db(self):
        db = build(self.dir / "clean.sqlite", "clean")
        r = self.run_migrations("loses_rows", db)
        self.assertEqual(self.ids(r, "warn"), {"migration-loses-rows"})
        self.assertIn("posts (2 -> 1)", by_check(r)["migration-loses-rows"][0]["message"])
        self.assertFalse(self.ids(r, "fail"))
        self.assertNotIn("migration-loses-rows", self.ids(self.run_migrations("good", db)))


class TestBackup(Base):
    def test_backup_of_same_data_is_ok(self):
        db = build(self.dir / "clean.sqlite", "clean")
        _, r = self.audit("--db", db, db=db)
        ok = by_check(r, "pass")["backup-restore-ok"][0]
        self.assertIn("5 table(s), 8 row(s)", ok["message"])

    def test_rehearsal_catches_lost_rows_and_changed_content(self):
        db = build(self.dir / "clean.sqlite", "clean")

        def lossy(live, dest):
            db_audit.make_backup(live, dest)
            c = sqlite3.connect(dest)
            c.execute("DELETE FROM posts WHERE id = 2")
            c.execute("UPDATE users SET email = 'changed@x.test' WHERE id = 1")
            c.commit()
            c.close()

        rep = _report.Report("db_audit", str(db), quiet=True)
        db_audit.rehearse_backup(rep, db, make=lossy)
        f = [x for x in rep.findings if x["check"] == "backup-mismatch"]
        self.assertEqual([x["status"] for x in f], ["fail"])
        self.assertIn("posts", f[0]["evidence"])
        self.assertIn("different content", f[0]["evidence"])
        self.assertFalse([x for x in rep.findings if x["check"] == "backup-restore-ok"])

    def backup_of(self, db):
        bak = self.dir / "backup.sqlite"
        src, dst = sqlite3.connect(str(db)), sqlite3.connect(str(bak))
        src.backup(dst)
        src.close()
        dst.close()
        return bak

    def test_current_backup_file_is_clean(self):
        db = build(self.dir / "clean.sqlite", "clean")
        bak = self.backup_of(db)
        _, r = self.audit("--db", db, "--backup-file", bak, db=db)
        self.assertIn("backup-current", self.ids(r, "pass"))
        self.assertEqual(r["summary"]["fail"] + r["summary"]["warn"], 0)

    def test_stale_backup_lists_tables(self):
        db = build(self.dir / "clean.sqlite", "clean")
        bak = self.backup_of(db)
        c = sqlite3.connect(str(db))
        c.execute("INSERT INTO posts VALUES (3, 1, 'New', '2024-02-01')")
        c.commit()
        c.close()
        _, r = self.audit("--db", db, "--backup-file", bak, db=db)
        self.assertEqual(self.ids(r, "warn"), {"backup-stale"})
        self.assertIn("posts (3 live, 2 in backup)", by_check(r)["backup-stale"][0]["message"])
        self.assertFalse(self.ids(r, "fail"))

    def test_backup_missing_a_table_fails(self):
        db = build(self.dir / "clean.sqlite", "clean")
        bak = self.backup_of(db)
        c = sqlite3.connect(str(db))
        c.execute("CREATE TABLE later (id INTEGER PRIMARY KEY)")
        c.commit()
        c.close()
        _, r = self.audit("--db", db, "--backup-file", bak, db=db)
        self.assertEqual(self.ids(r, "fail"), {"backup-missing-table"})
        self.assertIn("later", by_check(r)["backup-missing-table"][0]["message"])

    def test_unreadable_backup_fails(self):
        db = build(self.dir / "clean.sqlite", "clean")
        junk = self.dir / "junk.bak"
        junk.write_bytes(b"not a database at all " * 20)
        _, r = self.audit("--db", db, "--backup-file", junk, db=db)
        self.assertEqual(self.ids(r, "fail"), {"backup-unreadable"})

    def test_backup_file_alone_checks_readability(self):
        bak = self.backup_of(build(self.dir / "clean.sqlite", "clean"))
        _, r = self.audit("--backup-file", bak, db=bak)
        self.assertIn("backup-readable", self.ids(r, "pass"))


class TestArguments(Base):
    def test_nothing_to_audit_cannot_run(self):
        self.audit(expect_exit=2)

    def test_missing_db_cannot_run(self):
        self.audit("--db", self.dir / "nope.sqlite", expect_exit=2)


if __name__ == "__main__":
    unittest.main()
