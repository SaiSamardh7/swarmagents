#!/usr/bin/env python3
"""Check a swarmagents work graph before any worker is launched.

Reads `workgraph.yml` (inline-map items with `wave`, `depends_on`, `writes`)
and reports, in the check-results v1 format:

  File collisions (ideas 24, 93)
    write-scope-overlap   fail  two items that can run at the same time write the same path
    shared-file-unowned   warn  an item writes a classic merge-conflict file (README, lock file,
                                package.json, index/route/registry file, CI workflow, central
                                config) while other items share its wave
  Task boundaries (idea 22)
    missing-write-scope   warn  a builder item lists no `writes` (gate and orchestrator items exempt)
    broad-write-scope     warn  `**`, `src/**` or a whole top-level directory, with other items in the wave
    unknown-dependency    fail  `depends_on` names an id that is not in the graph
    dependency-cycle      fail  items depend on each other in a loop
    wave-order            fail  an item sits in an earlier or equal wave than something it depends on
    duplicate-id          fail  two items share an id
  Mode (ideas 21, 91)
    recommended-mode      pass  the mode SKILL.md's table implies, with the evidence. Only builder
                                items count: an item is not a builder when its id starts with QA, RV,
                                REV, GATE, ORCH, VER, TEST or INT, or its title has the word gate,
                                orchestrator, verification, verify, qa, review, "integration test",
                                "integration check", "integrate and" or "test gate". The mode follows
                                the widest wave of builder items (how many can run at once) and the
                                number of builder items; path names count as layers only when three or
                                more builders can run at once.
    mode-oversized        warn  the declared `mode:` is larger than the recommendation
    mode-undersized       warn  the declared `mode:` is smaller than the recommendation
  Dry-run estimate (idea 90)
    run-estimate          pass  worker launches and a token range; also in results.json as `estimate`

Items whose `status` is `done` cannot collide with anything: pairs where either
item is done are skipped by the overlap check.

The estimate is an estimate, never a quote. Tokens per worker come from the low
and high quartiles of per-agent `tokens_total` in the measured traces
(`<traces>/*/*/*/trace/run.yml`); with no traces it says "no measured traces
found" and gives no token figure. There is no time estimate: the traces record
no wall-clock time, so any minutes figure would be invented.

Does NOT cover: whether the work itself is well specified, whether `writes`
lists are complete (an item can touch files it never declared; see scope_check),
or anything outside the inline-map format. Glob overlap is a conservative
segment-by-segment test, so unusual patterns may be reported as overlapping
when they are not. Two items in different waves that do not depend on each
other are reported as concurrent, since nothing orders them.

Usage:
  python3 tools/plan_check.py .swarmagents/runs/run-01
  python3 tools/plan_check.py path/to/workgraph.yml --traces evals/benchmark-runs --strict
  Flags: -o/--out DIR (default plan-check-report), --strict, --quiet, --traces DIR.
"""
import argparse
import fnmatch
import re
import statistics
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "skills" / "swarmagents" / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import _report  # noqa: E402
from export_run_report import parse_items  # noqa: E402

MODES = ("direct", "solo", "lean", "full", "persistent")
MODE_RANK = {"direct": 0, "solo": 1, "lean": 2, "full": 3, "persistent": 3}
RISK_WORDS = ("migration", "auth", "payment", "integration", "webhook", "oauth", "billing", "irreversible")
LAYER_WORDS = {
    "frontend": ("frontend", "web", "ui", "components", "pages", "static", "public", "css", "client", "views"),
    "backend": ("backend", "api", "server", "routes", "services", "handlers", "controllers"),
    "data": ("db", "database", "migrations", "schema", "models", "sql", "prisma"),
    "integration": ("integrations", "webhooks", "connectors"),
}
CONFLICT_NAMES = (
    "README*", "CHANGELOG*", "package.json", "package-lock.json", "yarn.lock", "pnpm-lock.yaml",
    "poetry.lock", "uv.lock", "Pipfile.lock", "Cargo.lock", "Cargo.toml", "Gemfile.lock", "go.sum",
    "go.mod", "composer.lock", "requirements*.txt", "pyproject.toml", "index.[jt]s", "index.[jt]sx",
    "index.mjs", "__init__.py", "routes.*", "router.*", "urls.py", "registry.*", "settings.py",
    "config.*", "tsconfig.json", "docker-compose*.yml",
)
CONFLICT_DIRS = ("*.github/workflows/*",)
EXEMPT_ID = re.compile(r"^(QA|RV|REV|GATE|ORCH)\b", re.I)
NON_BUILDER_ID = re.compile(r"^(QA|RV|REV|GATE|ORCH|VER|VERIF|TEST|INT)\b", re.I)
NON_BUILDER_TITLE = re.compile(
    r"\b(gate|orchestrator|verification|verify|qa|review|test gate|integration tests?|integration checks?"
    r"|integrate and)\b", re.I)


# ---------- work graph helpers ----------

def is_exempt(item):
    """Gate and orchestrator items write nothing by design."""
    text = item.get("title", "").lower()
    return bool(EXEMPT_ID.match(item.get("id", ""))) or "gate" in text or "orchestrator" in text


def is_builder(item):
    """Verification, QA, test-gate, review and integration items do not count toward the mode."""
    return not (NON_BUILDER_ID.match(item.get("id", "")) or NON_BUILDER_TITLE.search(item.get("title", "")))


def load_graph(target):
    """Return (workgraph path, run dir or None, text), or cannot_run."""
    target = Path(target)
    path = target / "workgraph.yml" if target.is_dir() else target
    if not path.is_file():
        _report.cannot_run(f"no work graph at {path}")
    return path, (target if target.is_dir() else path.parent), path.read_text(encoding="utf-8")


def declared_mode(text, run_dir):
    """Mode named by a `mode:` line in the work graph or the run's blueprint, else None."""
    pattern = re.compile(r"(?mi)^[\s*_-]*(?:execution[ _])?mode\b[\s*.:_-]*(" + "|".join(MODES) + r")\b")
    for source in (text, _read(run_dir / "blueprint.md")):
        m = pattern.search(source)
        if m:
            return m.group(1).lower()
    return None


def _read(path):
    return path.read_text(encoding="utf-8", errors="replace") if path.is_file() else ""


def ancestors(items):
    """{id: set of ids it depends on, directly or transitively}; safe on cycles."""
    deps = {i["id"]: i.get("depends_on", []) for i in items}
    out = {}
    for start in deps:
        seen, stack = set(), list(deps[start])
        while stack:
            cur = stack.pop()
            if cur in seen or cur not in deps:
                continue
            seen.add(cur)
            stack.extend(deps[cur])
        out[start] = seen
    return out


def find_cycle(items):
    """Return one dependency loop as a list of ids, or None."""
    deps = {i["id"]: i.get("depends_on", []) for i in items}
    state, trail = {}, []

    def visit(node):
        state[node] = 1
        trail.append(node)
        for nxt in deps.get(node, []):
            if nxt not in deps:
                continue
            if state.get(nxt) == 1:
                return trail[trail.index(nxt):] + [nxt]
            if nxt not in state:
                found = visit(nxt)
                if found:
                    return found
        trail.pop()
        state[node] = 2
        return None

    for node in deps:
        if node not in state:
            found = visit(node)
            if found:
                return found
    return None


# ---------- glob overlap ----------

def _segment(path):
    path = path.strip().lstrip("./")
    if path.endswith("/"):
        path += "**"
    return path.split("/")


def _has_wild(seg):
    return any(c in seg for c in "*?[")


def _seg_overlap(a, b):
    if not _has_wild(a) and not _has_wild(b):
        return a == b
    if not _has_wild(a):
        return fnmatch.fnmatchcase(a, b)
    if not _has_wild(b):
        return fnmatch.fnmatchcase(b, a)
    pre_a, suf_a = re.split(r"[*?\[]", a)[0], re.split(r"[*?\]]", a)[-1]
    pre_b, suf_b = re.split(r"[*?\[]", b)[0], re.split(r"[*?\]]", b)[-1]
    return ((pre_a.startswith(pre_b) or pre_b.startswith(pre_a))
            and (suf_a.endswith(suf_b) or suf_b.endswith(suf_a)))


def paths_overlap(a, b):
    """True when two write paths or globs can match the same file."""
    sa, sb = _segment(a), _segment(b)

    def go(i, j):
        if i == len(sa) and j == len(sb):
            return True
        if i < len(sa) and sa[i] == "**":
            return go(i + 1, j) or (j < len(sb) and go(i, j + 1))
        if j < len(sb) and sb[j] == "**":
            return go(i, j + 1) or (i < len(sa) and go(i + 1, j))
        if i == len(sa) or j == len(sb):
            return False
        return _seg_overlap(sa[i], sb[j]) and go(i + 1, j + 1)

    return go(0, 0)


def is_broad(path):
    segs = _segment(path)
    return segs in (["**"], ["*"], ["."], [""]) or (
        len(segs) == 2 and segs[1] in ("**", "*") and not _has_wild(segs[0]))


def is_conflict_file(path):
    if _has_wild(path):
        return False
    name = path.rsplit("/", 1)[-1]
    return (any(fnmatch.fnmatchcase(name, p) for p in CONFLICT_NAMES)
            or any(fnmatch.fnmatchcase("*" + path, p) for p in CONFLICT_DIRS))


# ---------- the checks ----------

def check_structure(rep, items):
    ids = [i["id"] for i in items]
    for dup in sorted({i for i in ids if ids.count(i) > 1}):
        rep.add("duplicate-id", "fail", f"Two items are both called {dup}; ids must be unique so "
                "dependencies point at one task.", dup, idea=22)
    known = set(ids)
    by_id = {i["id"]: i for i in reversed(items)}
    for item in items:
        for dep in item.get("depends_on", []):
            if dep not in known:
                rep.add("unknown-dependency", "fail", f"{item['id']} depends on {dep}, which is not in the "
                        "work graph. Fix the id or add the task.", item["id"], f"depends_on: {dep}", idea=22)
            elif "wave" in item and "wave" in by_id[dep] and item["wave"] <= by_id[dep]["wave"]:
                rep.add("wave-order", "fail", f"{item['id']} is in wave {item['wave']} but depends on {dep} in "
                        f"wave {by_id[dep]['wave']}. Move it to a later wave.", item["id"], idea=22)
    cycle = find_cycle(items)
    if cycle:
        rep.add("dependency-cycle", "fail", "These tasks wait on each other and can never start: "
                + " -> ".join(cycle) + ".", cycle[0], idea=22)


def check_scopes(rep, items):
    for item in items:
        writes = item.get("writes", [])
        mates = [o for o in items if o is not item and o.get("wave") == item.get("wave")]
        if not writes and not is_exempt(item):
            rep.add("missing-write-scope", "warn", f"{item['id']} lists no files it may write, so nothing "
                    "stops it colliding with other workers. Add a `writes` list.", item["id"], idea=22)
        for path in writes:
            if is_broad(path) and mates:
                rep.add("broad-write-scope", "warn", f"{item['id']} may write {path}, which is most of a "
                        "directory, while other tasks share its wave. Narrow it to the files it owns.",
                        item["id"], f"writes: {path}", idea=22)
            if is_conflict_file(path) and mates:
                rep.add("shared-file-unowned", "warn", f"{item['id']} edits {path}, a file parallel tasks "
                        "often conflict on, and no single task owns it. Give it to one task or serialise "
                        "the work.", item["id"], f"writes: {path}", idea=93)


def check_overlaps(rep, items):
    anc = ancestors(items)
    for n, a in enumerate(items):
        for b in items[n + 1:]:
            if a.get("status") == "done" or b.get("status") == "done":
                continue  # a finished item cannot collide with anything
            if a["id"] == b["id"] or a["id"] in anc[b["id"]] or b["id"] in anc[a["id"]]:
                continue  # ordered by a dependency, so they never run at once
            hit = next(((p, q) for p in a.get("writes", []) for q in b.get("writes", [])
                        if paths_overlap(p, q)), None)
            if hit:
                shared = hit[0] if hit[0] == hit[1] or not _has_wild(hit[0]) else hit[1]
                rep.add("write-scope-overlap", "fail", f"{a['id']} and {b['id']} can run at the same time "
                        f"and both write {shared}. Make one depend on the other or split the files.",
                        f"{a['id']},{b['id']}", f"{hit[0]}  <->  {hit[1]}", idea=24)


def levels(items):
    """{id: depth} by longest dependency chain; unknown ids and cycles count as depth 0."""
    deps = {i["id"]: [d for d in i.get("depends_on", [])] for i in items}
    memo, busy = {}, set()

    def depth(node):
        if node in memo:
            return memo[node]
        if node in busy or node not in deps:
            return 0
        busy.add(node)
        memo[node] = 1 + max((depth(d) for d in deps[node] if d in deps), default=-1)
        busy.discard(node)
        return memo[node]

    return {node: depth(node) for node in deps}


def layers_touched(builders):
    found = set()
    for item in builders:
        for path in item.get("writes", []):
            parts = {s.lower() for s in _segment(path)[:-1]} | {Path(path).stem.lower()}
            found.update(name for name, words in LAYER_WORDS.items() if parts & set(words))
    return found


def recommend_mode(items):
    """Return (mode, evidence sentence) following SKILL.md's Execution Mode table."""
    builders = [i for i in items if is_builder(i)]
    if not builders:
        return "direct", "no builder items: nothing to orchestrate"
    depth = levels(builders)
    width = Counter(depth.values()).most_common(1)[0][1]
    layers = layers_touched(builders)
    risks = sorted({w for i in builders for w in RISK_WORDS if w in i.get("title", "").lower()})
    facts = (f"{len(builders)} builder item(s), up to {width} independent at once, "
             f"{len(layers)} product layer(s) ({', '.join(sorted(layers)) or 'none identified'}), "
             f"risk words: {', '.join(risks) or 'none'}")
    if width >= 5 or len(builders) >= 5 and width >= 2 or (len(layers) >= 3 or risks) and width >= 3:
        return "full", facts
    if width >= 2 or risks or len(builders) > 1 and len(layers) >= 2:
        return "lean", facts
    return "solo", facts


def check_mode(rep, items, text, run_dir):
    mode, facts = recommend_mode(items)
    rep.add("recommended-mode", "pass", f"Recommended mode: {mode}. Evidence: {facts}.", idea=21)
    declared = declared_mode(text, run_dir)
    if declared and MODE_RANK[declared] > MODE_RANK[mode]:
        rep.add("mode-oversized", "warn", f"The plan declares {declared} mode but the graph only supports "
                f"{mode}. A smaller mode costs less. Evidence: {facts}.", idea=91)
    elif declared and MODE_RANK[declared] < MODE_RANK[mode]:
        rep.add("mode-undersized", "warn", f"The plan declares {declared} mode but the graph needs {mode}. "
                f"Evidence: {facts}.", idea=91)
    return mode


def trace_tokens(traces):
    """Every per-agent `tokens_total` figure under <traces>/*/*/*/trace/run.yml."""
    values = []
    for run in sorted(Path(traces).glob("*/*/*/trace/run.yml")):
        values += [int(v) for v in re.findall(r"tokens_total:\s*(\d+)", run.read_text(encoding="utf-8"))]
    return values


def check_estimate(rep, items, traces):
    remaining = [i for i in items if i.get("status") != "done"]
    workers = len(remaining) + (0 if any(is_exempt(i) for i in remaining) else min(1, len(remaining)))
    estimate = {"workers": workers, "tokens_low": None, "tokens_high": None}
    values = trace_tokens(traces)
    if not values:
        estimate["basis"] = "no measured traces found"
        rep.add("run-estimate", "pass", f"ESTIMATE, not a quote: about {workers} worker launch(es); no "
                f"measured traces found under {traces}, so no token range is given.", idea=90)
        return estimate
    q1, _, q3 = (statistics.quantiles(values, n=4, method="inclusive") if len(values) > 1
                 else (values[0],) * 3)
    estimate.update(tokens_low=round(workers * q1), tokens_high=round(workers * q3),
                    basis=f"{len(values)} measured agents in {traces}: tokens_total quartiles "
                          f"{round(q1)} to {round(q3)} per worker")
    rep.add("run-estimate", "pass", f"ESTIMATE, not a quote: about {workers} worker launch(es), "
            f"{estimate['tokens_low']:,} to {estimate['tokens_high']:,} tokens. Basis: "
            f"{estimate['basis']}. No time estimate: traces record no wall-clock time.", idea=90)
    return estimate


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("target", help="run directory or workgraph.yml")
    ap.add_argument("--traces", default="evals/benchmark-runs", help="measured traces for the token estimate")
    _report.base_args(ap, "plan-check-report")
    args = ap.parse_args()
    path, run_dir, text = load_graph(args.target)
    items = [i for i in parse_items(text) if i.get("id")]
    if not items:
        _report.cannot_run(f"{path} has no `- {{id: ...}}` items to check")
    rep = _report.Report("plan_check", path, quiet=args.quiet)
    check_structure(rep, items)
    check_scopes(rep, items)
    check_overlaps(rep, items)
    check_mode(rep, items, text, run_dir)
    estimate = check_estimate(rep, items, args.traces)
    if not args.quiet:
        print(f"   estimate (not a quote): {estimate['workers']} workers, "
              + (f"{estimate['tokens_low']:,} to {estimate['tokens_high']:,} tokens"
                 if estimate["tokens_low"] is not None else "no measured traces found"))
    plain = rep.data
    rep.data = lambda: {**plain(), "estimate": estimate}  # extra top-level key in results.json
    sys.exit(rep.finish(args.out, args.strict))


if __name__ == "__main__":
    main()
