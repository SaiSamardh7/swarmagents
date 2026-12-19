"""Tests for tools/replay_run.py, search_runs.py and run_metrics.py (ideas 29, 31, 81, 82, 83, 95)."""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
from _helpers import FIXTURES, ROOT, TOOLS, by_check, run_check  # noqa: E402
import run_metrics  # noqa: E402

REPLAY, SEARCH, METRICS = TOOLS / "replay_run.py", TOOLS / "search_runs.py", TOOLS / "run_metrics.py"
HIST = FIXTURES / "run-history"
BROKEN = HIST / "broken" / ".swarmagents" / "runs" / "run-01"
LOGGED = HIST / "logged" / ".swarmagents" / "runs" / "run-01"
TRACES = HIST / "traces"
MALFORMED_GRAPH = """run_id: run-01
blueprint: a graph with malformed entries
items:
  - {id: M-01, title: has an id and a status, status: ready, wave: 1, depends_on: [], writes: [a.txt]}
  - {title: notes only, no id, status: done}
  - {id: M-03, title: no status here, wave: 1, depends_on: [M-01]}
"""


def replay(run_dir, *extra):
    proc, results, _ = run_check(REPLAY, run_dir, "--quiet", *extra)
    assert results, proc.stdout + proc.stderr
    return proc, results


def py(script, *args):
    return subprocess.run([sys.executable, str(script), *map(str, args)], capture_output=True, text=True, timeout=120)


class ReplayResumePlan(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.proc, cls.results = replay(BROKEN)

    def test_missing_artifact_is_a_failure(self):
        f = by_check(self.results, "fail")["artifact-missing"]
        self.assertEqual(len(f), 1)
        self.assertIn("A-02", f[0]["message"])

    def test_hash_mismatch_is_a_failure(self):
        f = by_check(self.results, "fail")["hash-mismatch"]
        self.assertEqual(len(f), 1)
        self.assertIn("A-03", f[0]["message"])

    def test_stalled_item_is_a_warning_and_the_reporting_worker_is_not(self):
        f = by_check(self.results, "warn")["stalled-item"]
        self.assertEqual(len(f), 1)
        self.assertIn("A-04", f[0]["message"])

    def test_verified_work_is_clean(self):
        about = [f for f in self.results["findings"] if f["check"] != "resume-plan"]
        self.assertNotIn("A-01", json.dumps(about))  # no finding is about the verified item
        self.assertIn("A-01     verified-done  sha256 match", self.proc.stdout)

    def test_resume_plan_lists_exact_dispatch_and_never_redo(self):
        plan = by_check(self.results, "pass")["resume-plan"][0]
        self.assertEqual(plan["message"], "a resumed run would dispatch: A-02, A-03, A-04, A-06, A-08")
        self.assertEqual(plan["evidence"], "never redo: A-01, A-05")
        self.assertEqual(plan["idea"], 29)

    def test_states_and_blockers(self):
        out = self.proc.stdout
        for line in ("A-05     in-review      a result is on file",
                     "A-07     blocked        waiting on A-02",
                     "A-08     ready          dependencies verified-done",
                     "A-09     blocked        waiting on A-04"):
            self.assertIn(line, out)

    def test_strict_exits_1_on_failures_and_default_exits_0(self):
        self.assertEqual(self.proc.returncode, 0)
        strict, _, _ = run_check(REPLAY, BROKEN, "--strict", "--quiet")
        self.assertEqual(strict.returncode, 1)

    def test_no_workgraph_cannot_run(self):
        with tempfile.TemporaryDirectory() as tmp:
            proc, _, _ = run_check(REPLAY, tmp)
        self.assertEqual(proc.returncode, 2)

    def test_unknown_until_item_cannot_run(self):
        proc, _, _ = run_check(REPLAY, BROKEN, "--until", "NOPE-99")
        self.assertEqual(proc.returncode, 2)


class MalformedGraph(unittest.TestCase):
    """R25: an item with no id, and one with no status, never crash the run-history tools."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.run = self.root / ".swarmagents" / "runs" / "run-01"
        self.run.mkdir(parents=True)
        (self.run / "workgraph.yml").write_text(MALFORMED_GRAPH, encoding="utf-8")

    def test_replay_skips_an_item_without_an_id_and_names_its_position(self):
        proc, results = replay(self.run)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertNotIn("Traceback", proc.stderr)
        f = by_check(results, "skip")["item-without-id"]
        self.assertEqual(len(f), 1)
        self.assertIn("entry 2", f[0]["message"])

    def test_replay_still_plans_the_other_items(self):
        proc, results = replay(self.run)
        self.assertRegex(proc.stdout, r"M-01\s+ready")
        self.assertRegex(proc.stdout, r"M-03\s+blocked\s+waiting on M-01")  # no status reads as ready
        self.assertIn("would dispatch: M-01", by_check(results, "pass")["resume-plan"][0]["message"])

    def test_replay_with_until_and_html_on_the_same_graph(self):
        proc, _ = replay(self.run, "--until", "M-03", "--html", self.root / "r.html")
        self.assertEqual(proc.returncode, 0, proc.stderr)

    def test_search_and_metrics_do_not_crash_on_it(self):
        for args in ((SEARCH, "--root", self.root, "--list"), (SEARCH, "--root", self.root, "M-03"),
                     (METRICS, TRACES)):
            proc = py(*args)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertNotIn("Traceback", proc.stderr)


class ReplayTimeline(unittest.TestCase):
    def test_decision_log_orders_by_seq_and_skips_bad_lines(self):
        proc, _ = replay(LOGGED)
        self.assertIn("Ordering source: decisions.jsonl (6 events, 1 unreadable line(s) skipped)", proc.stdout)
        order = [int(m) for m in re.findall(r"^\s*(\d+)\. 2026", proc.stdout, re.M)]
        self.assertEqual(order, [1, 2, 3, 4, 5, 6])
        times = re.findall(r"2026-12-18T(\d\d:\d\d)", proc.stdout.split("== Resume plan")[0])
        self.assertEqual(times, sorted(times))

    def test_until_stops_at_first_event_about_the_item_and_prints_every_state(self):
        proc, _ = replay(LOGGED, "--until", "B-02")
        self.assertIn("Timeline (stopped at B-02)", proc.stdout)
        timeline = proc.stdout.split("== Timeline")[1].split("== State")[0]
        self.assertEqual(len(re.findall(r"^\s*\d+\. ", timeline, re.M)), 3)
        self.assertRegex(proc.stdout, r"B-01\s+dispatched\s+\(recorded now: done\)")
        self.assertRegex(proc.stdout, r"B-02\s+dispatched\s+\(recorded now: active\)")
        self.assertRegex(proc.stdout, r"B-03\s+not-started\s+\(recorded now: blocked\)")
        self.assertNotIn("approximate", proc.stdout)

    def test_state_follows_gate_verdicts(self):
        proc, _ = replay(LOGGED, "--until", "B-01")
        self.assertRegex(proc.stdout, r"B-01\s+dispatched")  # stops at the first B-01 event
        events, _ = __import__("replay_run").decision_events(LOGGED / "decisions.jsonl")
        state = __import__("replay_run").state_at(events, [{"id": "B-01"}, {"id": "B-02"}])
        self.assertEqual(state, {"B-01": "done", "B-02": "failed"})

    def test_without_a_log_wave_order_then_mtime_and_says_so(self):
        with tempfile.TemporaryDirectory() as tmp:
            shutil.copytree(HIST / "broken", Path(tmp) / "p", symlinks=True)
            run = Path(tmp) / "p" / ".swarmagents" / "runs" / "run-01"
            os.utime(run / "recovery-REC-01.md", (1_000, 1_000))
            os.utime(run / "results" / "A-05.md", (2_000, 2_000))
            os.utime(run / "wave-1-manifest.md", (3_000, 3_000))
            proc, _ = replay(run)
            out = proc.stdout
            self.assertIn("Ordering source: no decisions.jsonl; dispatch in wave order", out)
            kinds = re.findall(r"^\s*\d+\. (?:\S+ \S+  )?(\w+)\s", out.split("== Resume plan")[0], re.M)
            self.assertEqual(kinds, ["dispatch"] * 5 + ["recovery", "result", "manifest"])
            until, _ = replay(run, "--until", "A-03")
            self.assertIn("approximate: from files only", until.stdout)
            self.assertRegex(until.stdout, r"A-03\s+dispatched")
            self.assertRegex(until.stdout, r"A-06\s+not-started")

    def test_html_output(self):
        with tempfile.TemporaryDirectory() as tmp:
            page = Path(tmp) / "replay.html"
            replay(BROKEN, "--html", page)
            text = page.read_text(encoding="utf-8")
        self.assertIn("<h2>Resume plan</h2>", text)
        self.assertIn("A-02, A-03, A-04, A-06, A-08", text)

    def test_live_repo_run_directory_if_present(self):
        live = ROOT / ".swarmagents" / "runs" / "run-01"
        if not (live / "workgraph.yml").is_file():
            self.skipTest("no live run directory in this checkout")
        proc, results = replay(live)
        self.assertEqual(proc.returncode, 0)
        self.assertEqual(len(by_check(results, "pass")["resume-plan"]), 1)


class Search(unittest.TestCase):
    def test_finds_text_across_artifacts_with_file_and_line(self):
        r = py(SEARCH, "built the thing", "--root", HIST)
        self.assertEqual(r.returncode, 0)
        self.assertRegex(r.stdout, r"run-01  results/A-05\.md:3: built the thing")
        self.assertIn("1 match(es) in 1 run(s)", r.stdout)

    def test_no_match_exits_1(self):
        self.assertEqual(py(SEARCH, "zzz-not-there", "--root", HIST).returncode, 1)

    def test_regex_and_case_insensitive(self):
        r = py(SEARCH, r"RETRY\s+of", "--regex", "--root", HIST)
        self.assertIn("recovery-REC-01.md:3: retry of A-02", r.stdout)
        self.assertEqual(py(SEARCH, "RETRY (", "--regex", "--root", HIST).returncode, 1)  # bad regex is an error, not a crash

    def test_item_filter_keeps_only_lines_that_mention_the_item(self):
        r = py(SEARCH, "-", "--item", "A-05", "--root", HIST)
        lines = [l for l in r.stdout.splitlines() if "run-01  " in l]
        self.assertTrue(lines)
        self.assertTrue(all("A-05" in l or "results/A-05.md" in l for l in lines), r.stdout)

    def test_status_filter(self):
        blocked = py(SEARCH, "A-0", "--status", "blocked", "--root", HIST)
        self.assertIn("A-07", blocked.stdout)
        self.assertIn("A-08", blocked.stdout)
        self.assertNotIn("A-03, title", blocked.stdout)
        none = py(SEARCH, "A-0", "--status", "review", "--root", HIST / "broken")
        self.assertEqual(none.returncode, 1)

    def test_list_summary_line(self):
        r = py(SEARCH, "--list", "--root", HIST)
        self.assertEqual(r.returncode, 0)
        self.assertRegex(r.stdout, r"broken/\.swarmagents/runs/run-01  \| fixture with a missing artifact.*"
                                   r"2 active, 2 blocked, 3 done, 2 ready \| modified \d{4}-\d\d-\d\d")
        self.assertIn("2 run(s)", r.stdout)

    def test_json_output(self):
        data = json.loads(py(SEARCH, "dispatch", "--json", "--root", HIST / "logged").stdout)
        self.assertEqual(data[0]["run"], "run-01")
        self.assertTrue(any(m["file"] == "decisions.jsonl" for m in data[0]["matches"]))
        listing = json.loads(py(SEARCH, "--list", "--json", "--root", HIST).stdout)
        self.assertEqual(sorted(x["n_items"] for x in listing), [3, 9])

    def test_skips_git_and_node_modules(self):
        with tempfile.TemporaryDirectory() as tmp:
            for skipped in (".git", "node_modules"):
                d = Path(tmp) / skipped / ".swarmagents" / "runs" / "run-x"
                d.mkdir(parents=True)
                (d / "notes.md").write_text("needle\n")
            real = Path(tmp) / "app" / ".swarmagents" / "runs" / "run-y"
            real.mkdir(parents=True)
            (real / "notes.md").write_text("needle\n")
            r = py(SEARCH, "needle", "--root", tmp)
        self.assertIn("1 match(es) in 1 run(s)", r.stdout)
        self.assertIn("run-y", r.stdout)


class Metrics(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.stats, cls.runs = run_metrics.collect(TRACES)

    def test_parser_handles_flow_block_quotes_and_comments(self):
        r = {x["file"]: x for x in self.runs}
        block = r["c1/full/t1/trace/run.yml"]
        self.assertEqual([(a["model"], a["tokens"]) for a in block["agents"]],
                         [("claude-sonnet-5-5", 300), ("claude-sonnet-5-5", 500), ("claude-fable-5", None)])
        self.assertEqual(block["recoveries"][0]["evidence"], "review high - overlap on mobile, no focus ring; fixed")
        self.assertEqual(block["defects"], 0)  # "0 (post-repair)"
        self.assertEqual(r["c1/adaptive/t1/trace/run.yml"]["verification"], "all checks pass # a hash inside quotes is not a comment")
        self.assertEqual(r["c1/adaptive/t1/trace/run.yml"]["tokens"], 1000)

    def test_zero_tokens_is_not_recorded_never_zero(self):
        direct = {x["file"]: x for x in self.runs}["c1/adaptive/t2/trace/run.yml"]
        self.assertIsNone(direct["tokens"])
        text = py(METRICS, TRACES).stdout
        self.assertIn("not recorded", text)
        row = [o for o in self.stats["overall"] if o["arm"] == "adaptive"][0]
        self.assertEqual((row["runs"], row["launches"], row["tokens"], row["tokens_runs"]), (2, 1, 1000, 1))

    def test_overall_table_exact(self):
        full = [o for o in self.stats["overall"] if o["arm"] == "full"][0]
        self.assertEqual((full["campaign"], full["runs"], full["launches"], full["tokens"]), ("c1", 2, 5, 2000))
        self.assertEqual((full["gates_passed"], full["gates_recorded"]), (2, 2))

    def test_models_by_task(self):
        rows = {(m["task"], m["model"]): m for m in self.stats["models_by_task"]}
        s = rows[("t1-landing-page", "claude-sonnet-5-5")]
        self.assertEqual((s["agents"], s["median_tokens"], s["total_tokens"], s["runs"]), (4, 450, 1800, 2))
        self.assertEqual(s["gate_outcomes"], {"passed": 1, "passed after repair": 1})
        fable = rows[("t1-landing-page", "claude-fable-5")]
        self.assertEqual((fable["agents"], fable["median_tokens"], fable["total_tokens"]), (1, None, None))

    def test_repairs_report_sample_sizes_and_the_run_with_both(self):
        rp = self.stats["repairs"]
        self.assertEqual(rp["groups"]["with a repair"], {"runs": 2, "with_later_defect": 1})
        self.assertEqual(rp["groups"]["no repair"], {"runs": 2, "with_later_defect": 0})
        self.assertEqual([b["run"] for b in rp["both"]], ["c1/full/t2/trace/run.yml"])
        text = py(METRICS, TRACES).stdout
        self.assertIn("association in a small sample, not proof of cause", text)

    def test_catches_are_stage_level_and_say_so(self):
        c = self.stats["catches"]
        self.assertEqual(c["gate_catches_by_stage"], {"review": 1})
        self.assertEqual((c["recovery_rounds_total"], c["recovery_records"]), (2, 1))
        self.assertEqual(c["recovery_evidence_free_text"], {"review": 1})
        self.assertEqual((c["runs_with_defect_after_completion"], c["defects_after_completion"]), (1, 1))
        self.assertFalse(c["structured_check_field"])
        self.assertEqual(c["verifier_named_in_text"], [])
        self.assertIn("do not record which check caught a defect in a structured field", py(METRICS, TRACES).stdout)

    def test_markdown_and_json_modes(self):
        md = py(METRICS, TRACES, "--markdown").stdout
        self.assertIn("| campaign | arm | runs |", md)
        self.assertEqual(json.loads(py(METRICS, TRACES, "--json").stdout)["runs"], 4)

    def test_committed_benchmark_token_total_matches_an_independent_sum(self):
        traces = ROOT / "evals" / "benchmark-runs"
        files = sorted(traces.glob("**/trace/run.yml"))
        self.assertTrue(files)
        expected = fallback = reporting = 0
        for f in files:  # independent of the tool's parser: regexes over the raw text
            text = f.read_text(encoding="utf-8")
            m = re.search(r"(?m)^tokens_total_measured:\s*(\d+)", text)
            if m and int(m.group(1)) > 0:
                expected += int(m.group(1))
                reporting += 1
            else:  # no measured total (absent or 0): the per-agent counts, if any
                per_agent = sum(int(n) for n in re.findall(r"tokens_total:\s*(\d+)", text))
                expected += per_agent
                fallback += bool(per_agent)
                reporting += bool(per_agent)
        stats = json.loads(py(METRICS, traces, "--json").stdout)
        self.assertEqual(stats["runs"], len(files))
        self.assertEqual(sum(o["tokens"] or 0 for o in stats["overall"]), expected)
        self.assertGreater(fallback, 0)  # the committed traces do exercise the per-agent fallback
        self.assertEqual(sum(o["tokens_runs"] for o in stats["overall"]), reporting)


if __name__ == "__main__":
    unittest.main()
