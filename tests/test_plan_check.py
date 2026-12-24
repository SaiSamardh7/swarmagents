"""Tests for tools/plan_check.py and the dashboard dependency graph (ideas 19, 21, 22, 24, 90, 91, 93)."""
import re
import statistics
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _helpers import FIXTURES, ROOT, TOOLS, by_check, run_check  # noqa: E402

PLAN_CHECK = TOOLS / "plan_check.py"
DASHBOARD = TOOLS / "render_run_dashboard.py"
PLANS = FIXTURES / "plan-check"
TRACES = ROOT / "evals" / "benchmark-runs"


def check(name_or_path, *extra):
    path = PLANS / name_or_path if isinstance(name_or_path, str) else name_or_path
    proc, results, out = run_check(PLAN_CHECK, path, "--traces", TRACES, "--quiet", *extra)
    assert results, proc.stdout + proc.stderr
    return proc, results


def problems(results):
    """Sorted (check, status) pairs of every warn and fail."""
    return sorted((f["check"], f["status"]) for f in results["findings"] if f["status"] in ("warn", "fail"))


def graph_file(tmp, n, mode=None):
    lines = ["run_id: generated"] + ([f"mode: {mode}"] if mode else []) + ["items:"]
    lines += [f"  - {{id: B-{i:02d}, title: part {i}, status: ready, wave: 1, depends_on: [], "
              f"writes: [src/part{i}.py]}}" for i in range(1, n + 1)]
    path = Path(tmp) / "workgraph.yml"
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


class TestPlantedDefects(unittest.TestCase):
    def test_overlap_names_both_items_and_the_path(self):
        _, res = check("overlap.yml")
        self.assertEqual(problems(res), [("write-scope-overlap", "fail")])
        f = by_check(res)["write-scope-overlap"][0]
        for needle in ("A-01", "B-01", "src/util/helpers.py"):
            self.assertIn(needle, f["message"])

    def test_shared_file(self):
        _, res = check("shared-file.yml")
        self.assertEqual(problems(res), [("shared-file-unowned", "warn")])
        self.assertIn("README.md", by_check(res)["shared-file-unowned"][0]["message"])

    def test_scope_warnings_and_exempt_gate(self):
        _, res = check("scopes.yml")
        self.assertEqual(problems(res), [("broad-write-scope", "warn"), ("missing-write-scope", "warn")])
        self.assertEqual(by_check(res)["missing-write-scope"][0]["location"], "A-01")  # not QA-01

    def test_duplicate_id(self):
        _, res = check("duplicate-id.yml")
        self.assertEqual(problems(res), [("duplicate-id", "fail")])

    def test_unknown_dependency(self):
        _, res = check("unknown-dependency.yml")
        self.assertEqual(problems(res), [("unknown-dependency", "fail")])

    def test_cycle(self):
        _, res = check("cycle.yml")
        self.assertEqual(problems(res), [("dependency-cycle", "fail")])

    def test_wave_order(self):
        _, res = check("wave-order.yml")
        self.assertEqual(problems(res), [("wave-order", "fail")])

    def test_strict_exit_codes(self):
        proc, _ = check("overlap.yml", "--strict")
        self.assertEqual(proc.returncode, 1)
        proc, _ = check("clean.yml", "--strict")
        self.assertEqual(proc.returncode, 0)
        proc, results, _ = run_check(PLAN_CHECK, PLANS / "nope.yml")
        self.assertEqual((proc.returncode, results), (2, None))


class TestLookAlikesStayClean(unittest.TestCase):
    def test_clean_graph_has_no_warnings(self):
        """Sibling files, a later item rewriting a file it depends on, and a broad glob
        owned by the only item in its wave must all pass."""
        _, res = check("clean.yml")
        self.assertEqual(problems(res), [])
        self.assertEqual(sorted(by_check(res)), ["recommended-mode", "run-estimate"])


class TestModeRecommendation(unittest.TestCase):
    def recommended(self, n):
        with tempfile.TemporaryDirectory() as tmp:
            _, res = check(graph_file(tmp, n))
        return re.match(r"Recommended mode: (\w+)", by_check(res)["recommended-mode"][0]["message"]).group(1)

    def test_one_three_and_nine_items(self):
        self.assertEqual(self.recommended(1), "solo")
        self.assertEqual(self.recommended(3), "lean")
        self.assertEqual(self.recommended(9), "full")

    def test_declared_mode_mismatch(self):
        _, res = check("mode-oversized.yml")
        self.assertEqual(problems(res), [("mode-oversized", "warn")])
        _, res = check("mode-undersized.yml")
        self.assertEqual(problems(res), [("mode-undersized", "warn")])
        self.assertIn("full", by_check(res)["recommended-mode"][0]["message"])

    def test_matching_declared_mode_is_quiet(self):
        with tempfile.TemporaryDirectory() as tmp:
            _, res = check(graph_file(tmp, 3, mode="lean"))
        self.assertEqual(problems(res), [])


STARTER_PLANS = ROOT / "skills" / "swarmagents" / "references" / "starter-plans.md"


def starter_plans():
    """[(title, documented mode, yaml graph text)] read from starter-plans.md."""
    text = STARTER_PLANS.read_text(encoding="utf-8")
    plans = []
    for title, body in re.findall(r"^## (.+?)\n(.*?)(?=^## |\Z)", text, re.S | re.M):
        mode = re.search(r"\*\*Mode:\*\*\s*(\w+)", body)
        graph = re.search(r"```yaml\n(.*?)```", body, re.S)
        if mode and graph:
            plans.append((title, mode.group(1).lower(), graph.group(1)))
    return plans


class TestStarterPlansAgree(unittest.TestCase):
    """R21: the mode advice and starter-plans.md must say the same thing."""

    def test_five_plans_found(self):
        self.assertEqual(len(starter_plans()), 5)

    def test_advised_mode_equals_documented_mode(self):
        for title, documented, graph in starter_plans():
            with tempfile.TemporaryDirectory() as tmp:
                path = Path(tmp) / "workgraph.yml"
                path.write_text(graph, encoding="utf-8")
                _, res = check(path)
            advised = re.match(r"Recommended mode: (\w+)", by_check(res)["recommended-mode"][0]["message"]).group(1)
            self.assertEqual(advised, documented, title)
            self.assertEqual(problems(res), [], title)

    def test_verification_items_do_not_count_as_builders(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "workgraph.yml"
            path.write_text("items:\n"
                            "  - {id: X-01, title: build it, status: ready, wave: 1, depends_on: [], writes: [a/x.py]}\n"
                            "  - {id: X-02, title: verification and review, status: blocked, wave: 2, "
                            "depends_on: [X-01], writes: [v.yml]}\n", encoding="utf-8")
            _, res = check(path)
        self.assertIn("1 builder item", by_check(res)["recommended-mode"][0]["message"])


class TestDoneItems(unittest.TestCase):
    """R23: a finished item cannot collide with a new one."""

    def overlap(self, first_status, second_status):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "workgraph.yml"
            path.write_text(
                "items:\n"
                f"  - {{id: A-01, title: old, status: {first_status}, wave: 1, depends_on: [], writes: [src/shared.py]}}\n"
                f"  - {{id: B-01, title: repair, status: {second_status}, wave: 2, depends_on: [], writes: [src/shared.py]}}\n",
                encoding="utf-8")
            _, res = check(path)
        return problems(res)

    def test_done_plus_pending_is_clean(self):
        self.assertEqual(self.overlap("done", "ready"), [])
        self.assertEqual(self.overlap("ready", "done"), [])

    def test_two_pending_still_fail(self):
        self.assertEqual(self.overlap("ready", "ready"), [("write-scope-overlap", "fail")])


class TestEstimate(unittest.TestCase):
    def test_estimate_comes_from_committed_traces(self):
        values = []
        for run in TRACES.glob("*/*/*/trace/run.yml"):
            values += [int(v) for v in re.findall(r"tokens_total:\s*(\d+)", run.read_text(encoding="utf-8"))]
        self.assertGreater(len(values), 10, "committed traces should provide measured agents")
        q1, _, q3 = statistics.quantiles(values, n=4, method="inclusive")
        _, res = check("clean.yml")
        est = res["estimate"]
        self.assertEqual(est["workers"], 5)  # four unfinished items plus one verifier
        self.assertEqual((est["tokens_low"], est["tokens_high"]), (round(5 * q1), round(5 * q3)))
        self.assertIn(str(len(values)), est["basis"])
        message = by_check(res)["run-estimate"][0]["message"]
        self.assertIn("not a quote", message)
        self.assertIn("No time estimate", message)

    def test_no_traces_gives_no_token_figure(self):
        with tempfile.TemporaryDirectory() as empty:
            proc, res, _ = run_check(PLAN_CHECK, PLANS / "clean.yml", "--traces", empty, "--quiet")
        est = res["estimate"]
        self.assertEqual((est["tokens_low"], est["tokens_high"]), (None, None))
        self.assertEqual(est["basis"], "no measured traces found")
        self.assertIn("no measured traces found", by_check(res)["run-estimate"][0]["message"])


class TestDashboardGraph(unittest.TestCase):
    def render(self, workgraph_text):
        import subprocess
        with tempfile.TemporaryDirectory() as tmp:
            run_dir = Path(tmp) / ".swarmagents" / "runs" / "run-x"
            run_dir.mkdir(parents=True)
            (run_dir / "workgraph.yml").write_text(workgraph_text, encoding="utf-8")
            proc = subprocess.run([sys.executable, "-I", str(DASHBOARD), str(run_dir)],
                                  capture_output=True, text=True, timeout=60)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        return proc.stdout

    def test_one_node_per_item_and_one_edge_per_dependency(self):
        page = self.render((PLANS / "clean.yml").read_text(encoding="utf-8"))
        self.assertIn("<svg", page)
        self.assertEqual(page.count('class="node '), 4)
        self.assertEqual(page.count('class="edge"'), 3)  # C-01<-A-01, D-01<-B-01, D-01<-C-01
        self.assertIn("wave 3", page)
        self.assertNotIn("<script", page.lower())
        self.assertNotIn("http://", page.replace("http://www.w3.org/2000/svg", ""))

    def test_old_graph_without_waves_or_dependencies(self):
        old = "items:\n  - {id: BLD-01, title: storage, status: done}\n  - {id: BLD-02, title: cli, status: ready}\n"
        page = self.render(old)
        self.assertEqual(page.count('class="node '), 2)
        self.assertEqual(page.count('class="edge"'), 0)
        self.assertIn("records no dependencies", page)
        self.assertIn("no wave", page)


if __name__ == "__main__":
    unittest.main()
