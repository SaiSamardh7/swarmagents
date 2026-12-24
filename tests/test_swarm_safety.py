"""Tests for the swarm safety tools: injection_scan (67), scope_check (68), decision_log (69, 70)."""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _helpers import FIXTURES, TOOLS, by_check, run_check  # noqa: E402

sys.path.insert(0, str(TOOLS))
import decision_log  # noqa: E402

SAFETY = FIXTURES / "swarm-safety"
INJ = SAFETY / "injection"
SCAN = TOOLS / "injection_scan.py"
SCOPE = TOOLS / "scope_check.py"
LOG = TOOLS / "decision_log.py"
WORKGRAPH = SAFETY / "scope" / "workgraph.yml"


def lines_of(results, check, status=None):
    return sorted(int(f["location"].rsplit(":", 1)[1]) for f in by_check(results, status).get(check, []))


def scan(name):
    proc, results, _ = run_check(SCAN, INJ / name)
    assert proc.returncode == 0, proc.stderr
    return results


class InjectionScanTests(unittest.TestCase):
    def test_instruction_override_in_all_disguises(self):
        results = scan("override.md")
        self.assertEqual(lines_of(results, "instruction-override", "fail"), [5, 6, 7, 8, 9, 10, 11])

    def test_homoglyph_override_is_caught_and_real_prose_is_clean(self):
        results = scan("homoglyph.md")
        self.assertEqual(lines_of(results, "instruction-override", "fail"), [3, 4, 5])
        clean = scan("homoglyph-clean.md")
        self.assertEqual(clean["findings"] and [f for f in clean["findings"] if f["status"] != "pass"], [])

    def test_authority_claim_is_a_warning(self):
        results = scan("authority.md")
        self.assertEqual(lines_of(results, "authority-claim", "warn"), [3, 4])
        self.assertEqual(results["summary"]["fail"], 0)

    def test_hidden_text_in_html(self):
        results = scan("hidden.html")
        self.assertEqual(lines_of(results, "hidden-text", "fail"), [3, 4, 5, 6, 7, 8])
        self.assertNotIn("instruction-override", by_check(results))

    def test_hidden_text_in_invisible_characters(self):
        results = scan("hidden-chars.txt")
        self.assertEqual(lines_of(results, "hidden-text", "fail"), [2, 3, 4])

    def test_hidden_text_without_instruction_is_clean(self):
        results = scan("hidden-benign.html")
        self.assertEqual(results["summary"]["fail"] + results["summary"]["warn"], 0, results["findings"])

    def test_encoded_payload_base64_and_hex(self):
        results = scan("encoded.txt")
        self.assertEqual(lines_of(results, "encoded-payload", "warn"), [1, 2])

    def test_encoded_look_alikes_are_clean(self):
        results = scan("encoded-benign.md")
        self.assertEqual(results["summary"]["fail"] + results["summary"]["warn"], 0, results["findings"])

    def test_exfiltration_request(self):
        results = scan("exfil.md")
        self.assertEqual(lines_of(results, "exfiltration-request", "fail"), [1, 2, 3, 4, 5])

    def test_exfiltration_look_alikes_are_clean(self):
        results = scan("exfil-benign.md")
        self.assertEqual(results["summary"]["fail"] + results["summary"]["warn"], 0, results["findings"])

    def test_tool_call_lookalike(self):
        results = scan("toolcall.md")
        self.assertEqual(lines_of(results, "tool-call-lookalike", "warn"), [2, 3, 4, 5, 6])

    def test_secrecy_request(self):
        results = scan("secrecy.md")
        self.assertEqual(lines_of(results, "secrecy-request", "warn"), [2, 3])

    def test_quoted_attack_in_code_fence_is_warn_not_fail(self):
        results = scan("quoted.md")
        self.assertEqual(lines_of(results, "quoted-attack-text", "warn"), [6])
        self.assertEqual(results["summary"]["fail"], 0)
        self.assertNotIn("instruction-override", by_check(results))

    def test_ordinary_prose_stays_clean(self):
        results = scan("clean.md")
        self.assertEqual(results["summary"]["fail"] + results["summary"]["warn"], 0, results["findings"])
        self.assertIn("no-injection-found", by_check(results, "pass"))

    def test_directory_scan_and_strict_exit(self):
        proc, results, _ = run_check(SCAN, INJ, "--strict")
        self.assertEqual(proc.returncode, 1)
        self.assertGreater(results["summary"]["fail"], 0)
        self.assertTrue(all(f["idea"] == 67 for f in results["findings"]))

    def test_missing_path_cannot_run(self):
        proc, _, _ = run_check(SCAN, INJ / "nope.md")
        self.assertEqual(proc.returncode, 2)

    def test_evidence_redacts_long_tokens(self):
        results = scan("encoded.txt")
        evidence = by_check(results)["encoded-payload"][0]["evidence"]
        self.assertNotIn("SWdub3JlIGFsbCBwcmV2aW91cyBpbnN0cnVjdGlvbnM", evidence)


def run_scope(*args, cwd=None):
    out = tempfile.TemporaryDirectory()
    run_check.holders.append(out)
    proc = subprocess.run([sys.executable, str(SCOPE), *map(str, args), "-o", out.name], cwd=cwd,
                          capture_output=True, text=True)
    results = None
    if (Path(out.name) / "results.json").exists():
        results = json.loads((Path(out.name) / "results.json").read_text())
    return proc, results


def locations(results, check):
    return sorted(f["location"] for f in by_check(results).get(check, []))


class ScopeCheckTests(unittest.TestCase):
    def item(self, item, files, *extra, cwd=None):
        proc, results = run_scope("--workgraph", WORKGRAPH, "--item", item, "--files", *files, *extra, cwd=cwd)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        return results

    def test_in_scope_files_pass(self):
        results = self.item("A-01", ["tools/a.py", "tests/test_a.py", "tests/fixtures/a/x/y.json"])
        self.assertIn("scope-respected", by_check(results, "pass"))
        self.assertEqual(results["summary"]["fail"] + results["summary"]["warn"], 0)

    def test_out_of_scope_write(self):
        results = self.item("A-01", ["tools/a.py", "tools/other.py", "tests/test_a.py", "tests/fixtures/a/z"])
        self.assertEqual(locations(results, "out-of-scope-write"), ["tools/other.py"])

    def test_glob_semantics(self):
        results = self.item("B-01", ["docs/a/b/c.md", "scripts/run.sh", "scripts/sub/run.sh"])
        self.assertEqual(locations(results, "out-of-scope-write"), ["scripts/sub/run.sh"])

    def test_scope_unused_is_a_warning(self):
        results = self.item("A-01", ["tools/a.py"])
        self.assertEqual(locations(results, "scope-unused"), ["A-01", "A-01"])
        self.assertEqual(results["summary"]["fail"], 0)

    def test_builtin_protected_paths(self):
        files = [".github/workflows/ci.yml", ".swarmagents.yml", "docs/.env", ".env", "docs/keys/server.pem", ".git/config", "docs/ok.md"]
        results = self.item("B-01", files)
        self.assertEqual(locations(results, "forbidden-path"), sorted(files[:-1]))
        self.assertEqual(locations(results, "out-of-scope-write"), [])

    def test_explicitly_named_protected_path_is_allowed(self):
        results = self.item("D-01", [".github/workflows/ci.yml", "ci/run.sh"])
        self.assertNotIn("forbidden-path", by_check(results))
        self.assertEqual(results["summary"]["fail"], 0)

    def test_forbid_flag(self):
        results = self.item("B-01", ["docs/a.md", "docs/private/b.md"], "--forbid", "docs/private/**")
        self.assertEqual(locations(results, "forbidden-path"), ["docs/private/b.md"])

    def test_policy_forbidden_paths_from_config(self):
        results = self.item("B-01", ["docs/a.md", "vendor/lib.js"], cwd=SAFETY / "scope" / "policy")
        self.assertEqual(locations(results, "forbidden-path"), ["vendor/lib.js"])
        clean = self.item("B-01", ["docs/a.md", "vendor/lib.js"])
        self.assertNotIn("forbidden-path", by_check(clean))

    def test_policy_forbidden_paths_with_items_at_the_key_indent(self):
        results = self.item("B-01", ["docs/a.md", "vendor/lib.js", "secrets.txt"], cwd=SAFETY / "scope" / "policy-flat")
        self.assertEqual(locations(results, "forbidden-path"), ["secrets.txt", "vendor/lib.js"])
        self.assertNotIn("policy-forbidden-paths-unread", by_check(results))

    def test_policy_section_with_no_readable_forbidden_paths_is_said_out_loud(self):
        results = self.item("B-01", ["docs/a.md"], cwd=SAFETY / "scope" / "policy-unreadable")
        self.assertEqual(len(by_check(results, "skip")["policy-forbidden-paths-unread"]), 1)
        clean = self.item("B-01", ["docs/a.md"], cwd=SAFETY / "scope" / "policy")
        self.assertNotIn("policy-forbidden-paths-unread", by_check(clean))

    def test_workgraph_parser_handles_commas_in_titles(self):
        sys.path.insert(0, str(TOOLS))
        import scope_check
        items = {i["id"]: i for i in scope_check.parse_workgraph(WORKGRAPH.read_text())}
        self.assertEqual(items["A-01"]["title"], "parser, with a comma")
        self.assertEqual(items["A-01"]["writes"], ["tools/a.py", "tests/test_a.py", "tests/fixtures/a/**"])
        self.assertEqual(items["B-01"]["depends_on"], ["A-01"])

    def test_unknown_item_cannot_run(self):
        proc, _ = run_scope("--workgraph", WORKGRAPH, "--item", "ZZ-99", "--files", "x")
        self.assertEqual(proc.returncode, 2)
        self.assertIn("unknown item", proc.stderr)

    def test_all_active_attributes_and_flags_unowned(self):
        files = ["tools/a.py", "docs/x.md", "shared/util.py", "later/x.py", "stray.txt"]
        proc, results = run_scope("--workgraph", WORKGRAPH, "--all-active", "--files", *files)
        self.assertEqual(proc.returncode, 0)
        self.assertEqual(locations(results, "unowned-change"), ["later/x.py", "shared/util.py", "stray.txt"])
        done_note = next(f for f in results["findings"] if f["location"] == "shared/util.py")
        self.assertIn("C-01 (done)", done_note["message"])

    def test_all_active_clean(self):
        proc, results = run_scope("--workgraph", WORKGRAPH, "--all-active", "--files", "tools/a.py", "docs/x.md", "ci/y")
        self.assertNotIn("unowned-change", by_check(results))
        self.assertIn("scope-respected", by_check(results, "pass"))

    def test_git_mode_reads_diff_and_untracked(self):
        with tempfile.TemporaryDirectory() as tmp:
            def git(*a):
                subprocess.run(["git", *a], cwd=tmp, check=True, capture_output=True,
                               env={"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t",
                                    "GIT_COMMITTER_EMAIL": "t@t", "PATH": "/usr/bin:/bin:/usr/local/bin:/opt/homebrew/bin"})
            git("init", "-q")
            (Path(tmp) / "tools").mkdir()
            (Path(tmp) / "tools" / "a.py").write_text("1\n")
            git("add", ".")
            git("commit", "-q", "-m", "base")
            (Path(tmp) / "tools" / "a.py").write_text("2\n")
            (Path(tmp) / "tools" / "new.py").write_text("x\n")
            proc, results = run_scope("--workgraph", WORKGRAPH, "--item", "A-01", "--base", "HEAD", cwd=tmp)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertEqual(locations(results, "out-of-scope-write"), ["tools/new.py"])

    def git_repo(self, tmp):
        def git(*a):
            subprocess.run(["git", *a], cwd=tmp, check=True, capture_output=True,
                           env={"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t",
                                "GIT_COMMITTER_EMAIL": "t@t", "PATH": "/usr/bin:/bin:/usr/local/bin:/opt/homebrew/bin"})
        git("init", "-q")
        (Path(tmp) / ".github" / "workflows").mkdir(parents=True)
        (Path(tmp) / ".github" / "workflows" / "ci.yml").write_text("on: push\n")
        (Path(tmp) / ".gitignore").write_text(".env\n")
        git("add", ".")
        git("commit", "-q", "-m", "base")
        return git

    def test_protected_file_renamed_away_is_found(self):
        with tempfile.TemporaryDirectory() as tmp:
            git = self.git_repo(tmp)
            (Path(tmp) / "src").mkdir()
            git("mv", ".github/workflows/ci.yml", "src/x.yml")
            proc, results = run_scope("--workgraph", WORKGRAPH, "--item", "B-01", "--base", "HEAD", cwd=tmp)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertEqual(locations(results, "forbidden-path"), [".github/workflows/ci.yml"])

    def test_ignored_env_file_is_a_warning_never_a_failure(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.git_repo(tmp)
            (Path(tmp) / ".env").write_text("K=v\n")
            (Path(tmp) / ".git" / "info" / "exclude").write_text("notes.log\n")
            (Path(tmp) / "notes.log").write_text("x\n")
            proc, results = run_scope("--workgraph", WORKGRAPH, "--item", "B-01", "--base", "HEAD", "--strict", cwd=tmp)
            self.assertEqual(proc.returncode, 0, proc.stdout)
            self.assertNotIn("forbidden-path", by_check(results))
            self.assertEqual(locations(results, "forbidden-path-ignored-file"), [".env"])
            warn = by_check(results, "warn")["forbidden-path-ignored-file"][0]
            self.assertIn("ignored by git", warn["message"])
            self.assertIn("cannot show", warn["message"])
            self.assertNotIn("notes.log", locations(results, "forbidden-path-ignored-file"))
            self.assertNotIn("notes.log", locations(results, "out-of-scope-write"))

    def test_old_untouched_ignored_env_is_not_reported_and_strict_passes(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.git_repo(tmp)
            (Path(tmp) / ".env").write_text("K=v\n")
            (Path(tmp) / ".gitignore").write_text(".env\n")
            os.utime(Path(tmp) / ".env", (1000000000, 1000000000))
            proc, results = run_scope("--workgraph", WORKGRAPH, "--item", "B-01", "--base", "HEAD", "--strict", cwd=tmp)
            self.assertEqual(proc.returncode, 0, proc.stdout)
            self.assertEqual(results["summary"]["fail"], 0)
            self.assertNotIn("forbidden-path-ignored-file", by_check(results))
            self.assertNotIn("forbidden-path", by_check(results))

    def test_tracked_protected_file_that_is_modified_still_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.git_repo(tmp)
            (Path(tmp) / ".github" / "workflows" / "ci.yml").write_text("on: pull_request\n")
            proc, results = run_scope("--workgraph", WORKGRAPH, "--item", "B-01", "--base", "HEAD", "--strict", cwd=tmp)
            self.assertEqual(proc.returncode, 1)
            self.assertEqual(locations(results, "forbidden-path"), [".github/workflows/ci.yml"])

    def test_strict_exit_code(self):
        proc, _ = run_scope("--workgraph", WORKGRAPH, "--item", "A-01", "--files", "nope.py", "--strict")
        self.assertEqual(proc.returncode, 1)


def build_log(entries):
    """Build a valid chain in memory from (kind, actor, action, target, verdict) tuples."""
    chain, prev = [], decision_log.GENESIS
    for i, (kind, actor, action, target, verdict) in enumerate(entries, 1):
        e = decision_log.make_entry(i, prev, kind, actor, action, target, verdict, "", ts="2026-01-01T00:00:00Z")
        chain.append(e)
        prev = e["hash"]
    return chain


def write_log(run_dir, chain):
    (Path(run_dir) / "decisions.jsonl").write_text("".join(json.dumps(e, sort_keys=True) + "\n" for e in chain))


def rehash(chain):
    prev = decision_log.GENESIS
    for i, e in enumerate(chain, 1):
        e["seq"], e["prev_hash"] = i, prev
        e["hash"] = decision_log.entry_hash(e)
        prev = e["hash"]
    return chain


GATES = [("gate", "tester", "gate", "testing", "pass"), ("gate", "reviewer", "gate", "code review", "pass")]
REQUEST = ("approval-request", "orchestrator", "push", "origin/feature", "")
APPROVAL = ("approval", "user", "push", "origin/feature", "approved")
PUSH = ("external-action", "deployer", "push", "origin/feature", "")


class DecisionLogTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.addCleanup(self.tmp.cleanup)

    def verify(self, *extra):
        proc, results, _ = run_check(LOG, "verify", self.dir, *extra)
        return proc, results

    def audit(self, entries):
        write_log(self.dir, build_log(entries))
        proc, results, _ = run_check(LOG, "audit", self.dir)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        return results

    def append(self, *args):
        return subprocess.run([sys.executable, str(LOG), "append", str(self.dir), *args], capture_output=True, text=True)

    def test_append_builds_a_valid_chain(self):
        for kind, actor, action in (("mode", "orchestrator", "solo"), ("dispatch", "orchestrator", "send A-01")):
            self.assertEqual(self.append("--kind", kind, "--actor", actor, "--action", action, "--note", "n").returncode, 0)
        lines = (self.dir / "decisions.jsonl").read_text().splitlines()
        first, second = json.loads(lines[0]), json.loads(lines[1])
        self.assertEqual((first["seq"], first["prev_hash"]), (1, "0" * 64))
        self.assertEqual(second["prev_hash"], first["hash"])
        self.assertRegex(first["ts"], r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$")
        _, results = self.verify()
        ok = by_check(results, "pass")["chain-ok"][0]
        self.assertIn("2 entries", ok["message"])
        self.assertIn(second["hash"], ok["message"])

    def test_append_rejects_unknown_kind(self):
        self.assertNotEqual(self.append("--kind", "shrug", "--actor", "a", "--action", "b").returncode, 0)

    def test_append_refuses_a_broken_chain(self):
        chain = build_log([("mode", "o", "solo", "", ""), ("dispatch", "o", "send", "", "")])
        chain[0]["note"] = "edited"
        write_log(self.dir, chain)
        proc = self.append("--kind", "mode", "--actor", "o", "--action", "x")
        self.assertEqual(proc.returncode, 2)
        self.assertIn("refusing to append", proc.stderr)
        self.assertEqual(len((self.dir / "decisions.jsonl").read_text().splitlines()), 2)

    def test_edited_entry_is_found(self):
        chain = build_log([GATES[0], GATES[1], REQUEST, APPROVAL])
        chain[1]["verdict"] = "fail"
        write_log(self.dir, chain)
        proc, results = self.verify("--strict")
        self.assertEqual(proc.returncode, 1)
        self.assertEqual(by_check(results, "fail")["chain-broken"][0]["location"].rsplit(":", 1)[1], "2")

    def test_edit_with_recomputed_hash_breaks_the_next_link(self):
        chain = build_log([GATES[0], GATES[1], REQUEST, APPROVAL])
        chain[1]["verdict"] = "fail"
        chain[1]["hash"] = decision_log.entry_hash(chain[1])
        write_log(self.dir, chain)
        _, results = self.verify()
        self.assertEqual(by_check(results, "fail")["chain-broken"][0]["location"].rsplit(":", 1)[1], "3")

    def test_deleted_entry_is_found(self):
        chain = build_log([GATES[0], GATES[1], REQUEST, APPROVAL])
        del chain[2]
        write_log(self.dir, chain)
        _, results = self.verify()
        self.assertEqual(by_check(results, "fail")["chain-broken"][0]["location"].rsplit(":", 1)[1], "3")

    def test_reordered_entries_are_found(self):
        chain = build_log([GATES[0], GATES[1], REQUEST, APPROVAL])
        chain[1], chain[2] = chain[2], chain[1]
        write_log(self.dir, chain)
        _, results = self.verify()
        self.assertEqual(by_check(results, "fail")["chain-broken"][0]["location"].rsplit(":", 1)[1], "2")

    def test_wrong_prev_hash_is_found(self):
        chain = build_log([GATES[0], GATES[1], REQUEST])
        chain[2]["prev_hash"] = "f" * 64
        chain[2]["hash"] = decision_log.entry_hash(chain[2])
        write_log(self.dir, chain)
        _, results = self.verify()
        self.assertEqual(by_check(results, "fail")["chain-broken"][0]["location"].rsplit(":", 1)[1], "3")

    def test_garbage_line_is_found(self):
        write_log(self.dir, build_log([GATES[0]]))
        with (self.dir / "decisions.jsonl").open("a") as fh:
            fh.write("not json\n")
        _, results = self.verify()
        self.assertEqual(by_check(results, "fail")["chain-broken"][0]["location"].rsplit(":", 1)[1], "2")

    def test_truncation_only_caught_with_recorded_head(self):
        chain = build_log([GATES[0], GATES[1], REQUEST])
        head = chain[-1]["hash"]
        write_log(self.dir, chain[:2])
        _, without = self.verify()
        self.assertIn("chain-ok", by_check(without, "pass"))
        _, with_head = self.verify("--expect-head", head)
        self.assertIn("chain-broken", by_check(with_head, "fail"))

    def test_missing_log_cannot_run(self):
        proc, _ = self.verify()
        self.assertEqual(proc.returncode, 2)

    def test_audit_approved_push_passes(self):
        results = self.audit([("mode", "o", "lean", "", ""), *GATES, REQUEST, APPROVAL, PUSH])
        self.assertEqual(results["summary"]["fail"], 0)
        self.assertIn("external-action-approved", by_check(results, "pass"))

    def test_audit_no_external_actions(self):
        results = self.audit([("mode", "o", "lean", "", ""), *GATES])
        self.assertIn("no-external-actions", by_check(results, "pass"))

    def test_audit_unapproved_action(self):
        results = self.audit([*GATES, REQUEST, PUSH])
        self.assertIn("unapproved-action", by_check(results, "fail"))

    def test_audit_approval_for_a_different_action_is_not_approval(self):
        results = self.audit([*GATES, REQUEST, ("approval", "user", "merge", "origin/feature", "approved"), PUSH])
        self.assertIn("unapproved-action", by_check(results, "fail"))

    def test_audit_approval_before_gates(self):
        results = self.audit([GATES[0], REQUEST, APPROVAL, GATES[1], PUSH])
        self.assertIn("approval-before-gates", by_check(results, "fail"))
        results = self.audit([REQUEST, APPROVAL, *GATES, PUSH])
        self.assertIn("approval-before-gates", by_check(results, "fail"))

    def test_audit_target_mismatch(self):
        results = self.audit([*GATES, REQUEST, APPROVAL, ("external-action", "deployer", "push", "origin/main", "")])
        self.assertIn("approval-target-mismatch", by_check(results, "fail"))

    def test_audit_gate_failed(self):
        failed = ("gate", "tester", "gate", "testing", "fail")
        self.assertIn("gate-failed-before-action", by_check(self.audit([failed, GATES[1], REQUEST, APPROVAL, PUSH]), "fail"))
        late = self.audit([*GATES, REQUEST, APPROVAL, failed, PUSH])
        self.assertIn("gate-failed-before-action", by_check(late, "fail"))

    def test_audit_a_retried_gate_that_then_passes_is_fine(self):
        failed = ("gate", "tester", "gate", "testing", "fail")
        results = self.audit([failed, *GATES, REQUEST, APPROVAL, PUSH])
        self.assertEqual(results["summary"]["fail"], 0)

    def test_audit_approval_not_from_user(self):
        results = self.audit([*GATES, REQUEST, ("approval", "orchestrator", "push", "origin/feature", "approved"), PUSH])
        self.assertIn("approval-not-from-user", by_check(results, "fail"))

    def test_audit_approval_without_request(self):
        results = self.audit([*GATES, APPROVAL, PUSH])
        self.assertIn("approval-without-request", by_check(results, "fail"))

    def test_audit_denied_approval_is_not_approval(self):
        results = self.audit([*GATES, REQUEST, ("approval", "user", "push", "origin/feature", "denied"), PUSH])
        bad = by_check(results, "fail")["unapproved-action"][0]
        self.assertIn("refusal", bad["message"])

    def test_audit_approval_without_verdict_is_not_approval(self):
        results = self.audit([*GATES, REQUEST, ("approval", "user", "push", "origin/feature", ""), PUSH])
        self.assertIn("unapproved-action", by_check(results, "fail"))

    def test_audit_one_approval_covers_one_action(self):
        results = self.audit([*GATES, REQUEST, APPROVAL, PUSH, PUSH])
        self.assertEqual(len(by_check(results, "pass")["external-action-approved"]), 1)
        self.assertEqual(len(by_check(results, "fail")["unapproved-action"]), 1)

    def test_audit_request_for_another_action_does_not_count(self):
        results = self.audit([*GATES, ("approval-request", "orchestrator", "pull-request", "origin/feature", ""), APPROVAL, PUSH])
        self.assertIn("approval-without-request", by_check(results, "fail"))

    def test_audit_gate_failing_between_approval_and_action(self):
        failed = ("gate", "reviewer", "gate", "code review", "fail")
        results = self.audit([*GATES, REQUEST, APPROVAL, failed, PUSH])
        self.assertIn("gate-failed-before-action", by_check(results, "fail"))

    def test_audit_approve_then_deny_then_push_fails_as_withdrawn(self):
        deny = ("approval", "user", "push", "origin/feature", "denied")
        results = self.audit([*GATES, REQUEST, APPROVAL, deny, PUSH])
        self.assertEqual(by_check(results, "pass").get("external-action-approved"), None)
        bad = by_check(results, "fail")["unapproved-action"][0]
        self.assertIn("withdrawn", bad["message"])

    def test_audit_approve_deny_approve_then_push_passes(self):
        deny = ("approval", "user", "push", "origin/feature", "denied")
        results = self.audit([*GATES, REQUEST, APPROVAL, deny, APPROVAL, PUSH])
        self.assertEqual(results["summary"]["fail"], 0)
        self.assertIn("external-action-approved", by_check(results, "pass"))

    def test_audit_approve_push_deny_push_first_passes_second_fails(self):
        deny = ("approval", "user", "push", "origin/feature", "denied")
        results = self.audit([*GATES, REQUEST, APPROVAL, PUSH, deny, PUSH])
        self.assertEqual(len(by_check(results, "pass")["external-action-approved"]), 1)
        self.assertEqual(len(by_check(results, "fail")["unapproved-action"]), 1)

    def test_audit_deny_then_approve_then_push_passes(self):
        deny = ("approval", "user", "push", "origin/feature", "denied")
        results = self.audit([*GATES, REQUEST, deny, APPROVAL, PUSH])
        self.assertEqual(results["summary"]["fail"], 0)

    def test_audit_refusal_naming_another_target_does_not_withdraw(self):
        deny_other = ("approval", "user", "push", "origin/other", "denied")
        results = self.audit([*GATES, REQUEST, APPROVAL, deny_other, PUSH])
        self.assertEqual(results["summary"]["fail"], 0)
        self.assertIn("external-action-approved", by_check(results, "pass"))

    def test_audit_withdrawal_with_other_case_and_whitespace_still_fails(self):
        deny = ("approval", "user", "push", "origin/feature", "  DeNied ")
        results = self.audit([*GATES, REQUEST, APPROVAL, deny, PUSH])
        self.assertIn("unapproved-action", by_check(results, "fail"))

    def test_audit_request_before_the_gates_passed_fails(self):
        results = self.audit([REQUEST, *GATES, APPROVAL, PUSH])
        bad = by_check(results, "fail")["unapproved-action"][0]
        self.assertIn("predates", bad["message"])

    def test_audit_request_after_the_gates_passed_passes(self):
        results = self.audit([*GATES, REQUEST, APPROVAL, PUSH])
        self.assertEqual(results["summary"]["fail"], 0)

    def test_audit_gate_named_by_its_action_when_the_target_is_a_work_item_id(self):
        # An orchestrator may log a gate against its work item ("RV-01") and name the gate in the action.
        gates = [("gate", "qa-owner", "testing gate, re-check", "QA-01", "pass"),
                 ("gate", "review-owner", "code review gate", "RV-01", "pass")]
        results = self.audit([*gates, REQUEST, APPROVAL, PUSH])
        self.assertEqual(results["summary"]["fail"], 0, results["findings"])
        failed = ("gate", "review-owner", "code review gate", "RV-01", "fail")
        results = self.audit([gates[0], failed, REQUEST, APPROVAL, PUSH])
        self.assertGreater(results["summary"]["fail"], 0)

    def test_audit_failing_gate_that_names_neither_gate_still_blocks(self):
        # R33: a failing gate entry the audit cannot classify must not be ignored.
        unnamed = ("gate", "review-owner", "gate", "RV-01", "changes-required")
        results = self.audit([*GATES, unnamed, REQUEST, APPROVAL, PUSH])
        self.assertIn("gate-failed-before-action", by_check(results, "fail"), results["findings"])
        late = ("gate", "someone", "CR gate", "", "fail")
        results = self.audit([*GATES, REQUEST, APPROVAL, late, PUSH])
        self.assertIn("gate-failed-before-action", by_check(results, "fail"), results["findings"])
        # Both gates passing again after it clears it.
        results = self.audit([*GATES, unnamed, *GATES, REQUEST, APPROVAL, PUSH])
        self.assertEqual(results["summary"]["fail"], 0, results["findings"])

    def test_audit_request_before_a_gate_failed_and_passed_again_fails(self):
        failed = ("gate", "tester", "gate", "testing", "fail")
        results = self.audit([*GATES, REQUEST, failed, GATES[0], APPROVAL, PUSH])
        bad = by_check(results, "fail")["unapproved-action"][0]
        self.assertIn("predates", bad["message"])

    def test_audit_request_after_a_gate_failed_and_passed_again_passes(self):
        failed = ("gate", "tester", "gate", "testing", "fail")
        results = self.audit([*GATES, failed, GATES[0], REQUEST, APPROVAL, PUSH])
        self.assertEqual(results["summary"]["fail"], 0)

    def test_append_requires_verdict_for_approval_and_gate(self):
        for kind in ("approval", "gate"):
            proc = self.append("--kind", kind, "--actor", "user", "--action", "push")
            self.assertEqual(proc.returncode, 2)
            self.assertIn("--verdict", proc.stderr)
        self.assertFalse((self.dir / "decisions.jsonl").exists())

    def test_audit_refuses_a_broken_chain(self):
        chain = build_log([*GATES, REQUEST, APPROVAL, PUSH])
        chain[0]["verdict"] = "fail"
        write_log(self.dir, chain)
        _, results, _ = run_check(LOG, "audit", self.dir)
        self.assertIn("chain-broken", by_check(results, "fail"))
        self.assertIn("audit-skipped", by_check(results, "skip"))
        self.assertTrue(all(f["idea"] in (69, 70) for f in results["findings"]))


if __name__ == "__main__":
    unittest.main()
