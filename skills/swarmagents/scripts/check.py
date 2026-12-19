"""One command for every swarmagents check (backlog ideas 43, 44, 45, 47, 48, 52).

`check.py` runs the check scripts that sit next to it, merges their verdicts
into one check-results v1 report, and can turn a finished run into a pull
request comment or a PDF. It is also the interface other tools call: a
program runs `check.py run ... -o OUT --quiet`, reads `OUT/results.json`,
and uses the exit code (0 finished, 1 `--strict` and a failure, 2 nothing
could run).

    check.py list [--json]
    check.py run --site http://localhost:3000 --docs report.md --project . -o out --strict
    check.py run --docs report.md --config checks.json --only doc_audit,api_audit
    check.py run --site ./dist --pdf -o out
    check.py comment out --artifact-url https://example.com/run/123
    check.py pdf out/index.html -o out/report.pdf

What `run` runs
  --site URL|DIR|FILE  click, a11y, layout, launch, form and perf audits (need Playwright).
                       click_audit and form_audit really click and submit: point
                       them only at a local or staging site, never production.
  --docs FILE...       doc_audit, and cite_audit with --offline (add --online to let
                       it fetch the cited pages).
  --project DIR        secret_scan and dep_audit.
  Checks that need arguments check.py cannot guess (api_audit, db_audit,
  cli_audit, deploy_verify, visual_diff, session_audit, office_audit) run only
  when --config supplies them; otherwise they appear in the report as
  `not-configured` (skip), never silently omitted.

--config FILE is JSON, not YAML, because the standard library has no YAML parser:

    {"checks": {"api_audit": {"args": ["--spec", "openapi.json", "--base-url", "http://localhost:8000"]},
                "click_audit": {"args": ["--max-pages", "5"], "enabled": true},
                "perf_audit": {"enabled": false}}}

`args` go to the check script before its target. For cli_audit give the whole
command line, including `--` and the audited command. The project's
`.swarmagents.yml` may list `policy.required_checks` (only that key is read,
inline `[a, b]` or `- item` form); a required check that did not run or could
not run fails the run with `required-check-missing`.

Report layout: each check writes its own report to OUT/<check>/. check.py adds
OUT/results.json (tool "check"; every finding has a `tool` field naming its
check and a `shot` path relative to OUT; a top-level `checks` list gives each
check's status, exit code, summary, seconds and report path) and OUT/index.html.
Every synthetic finding (not-configured, check-could-not-run, check-crashed,
required-check-missing) is counted in the summary of the check it concerns, so
the combined summary is always the sum of the per-check summaries.

Parallelism: browser checks share one pool of --jobs workers (default 1, so
timing checks stay honest); checks that need no browser run alongside them.

`comment` output is GitHub-flavoured markdown for a pull-request comment. A
comment cannot embed screenshots from local files, so they are named by file
name and, with --artifact-url, the uploaded report is linked. The comment starts
with a hidden marker so a later run can find and update its own comment.

Not covered: the GitHub Action wrapper in .github/actions/swarmagents-check is
verified only by structure tests, because nothing here can run a real Action.
Standard library only; Playwright is needed just for browser checks and PDF.
"""
import argparse
import concurrent.futures
import html
import json
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _report  # noqa: E402

SCRIPTS_DIR = Path(__file__).resolve().parent
MARKER = "<!-- swarmagents-check -->"


def _c(name, kind, browser, ideas, auto=None, quiet=True):
    # quiet: whether the script accepts --quiet (every registered script does today).
    return {"name": name, "script": f"{name}.py", "kind": kind, "browser": browser,
            "ideas": ideas, "auto": auto, "quiet": quiet}


# The one registry. A test asserts every *_audit/_scan/_diff/_verify script is listed.
# auto: which run target makes the check runnable with no extra arguments.
REGISTRY = [
    _c("click_audit", "web", True, [2, 3, 4, 5, 11, 12], "site"),
    _c("a11y_audit", "web", True, [7, 8, 9], "site"),
    _c("layout_audit", "web", True, [1, 12, 73], "site"),
    _c("launch_audit", "web", True, [13, 14, 15, 16, 65, 74], "site"),
    _c("form_audit", "web", True, [6], "site"),
    _c("perf_audit", "web", True, [71, 72], "site"),
    _c("visual_diff", "web", True, [10]),
    _c("session_audit", "web", True, [17, 18]),
    _c("doc_audit", "docs", False, [35, 36, 37, 42], "docs"),
    _c("cite_audit", "docs", False, [33, 34, 41], "docs"),
    _c("office_audit", "docs", False, [38, 39, 40]),
    _c("api_audit", "api", False, [53, 54, 55, 58, 60]),
    _c("cli_audit", "api", False, [62]),
    _c("db_audit", "data", False, [56, 57, 61]),
    _c("deploy_verify", "api", False, [76, 77, 78]),
    _c("secret_scan", "security", False, [63, 66], "project"),
    _c("dep_audit", "security", False, [64], "project"),
]
CHECK_KEYS = ("pass", "warn", "fail", "skip")


def _zero():
    return {k: 0 for k in CHECK_KEYS}


# ---------- planning ----------

def read_required(project_dir):
    """policy.required_checks from <project>/.swarmagents.yml (only that key is parsed)."""
    path = Path(project_dir) / ".swarmagents.yml"
    if not path.is_file():
        return []
    in_policy = collecting = False
    names = []
    for raw in path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = raw.split("#", 1)[0].rstrip()
        if not line.strip():
            continue
        s = line.strip()
        if not line[0].isspace():
            in_policy, collecting = s == "policy:", False
        elif in_policy and collecting and s.startswith("- "):
            names.append(s[2:].strip().strip("'\""))
        elif in_policy and s.startswith("required_checks:"):
            value = s.split(":", 1)[1].strip()
            names = [x.strip().strip("'\"") for x in value.strip("[]").split(",") if x.strip()] \
                if value.startswith("[") else []
            collecting = not value
        elif in_policy:
            collecting = False
    return names


def _names(text, registry, flag):
    names = [n.strip() for n in (text or "").split(",") if n.strip()]
    known = {c["name"] for c in registry}
    bad = [n for n in names if n not in known]
    if bad:
        _report.cannot_run(f"{flag}: unknown check {', '.join(bad)} (see: check.py list)")
    return set(names)


def _load_config(path, registry):
    if not path:
        return {}
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        checks = data.get("checks", {})
        assert isinstance(checks, dict) and all(isinstance(v, dict) for v in checks.values())
    except (OSError, ValueError, AssertionError, AttributeError) as err:
        _report.cannot_run(f"--config {path}: expected JSON like {{\"checks\": {{\"name\": {{\"args\": [...]}}}}}} ({err})")
    known = {c["name"] for c in registry}
    for name, entry in checks.items():
        if name not in known:
            _report.cannot_run(f"--config: unknown check {name!r} (see: check.py list)")
        args = entry.get("args", [])
        if not isinstance(args, list) or not all(isinstance(a, str) for a in args):
            _report.cannot_run(f"--config: {name}.args must be a list of strings")
    return checks


def build_plan(args, registry):
    """One entry per check that applies: status 'pending' (will run) or a reason it will not."""
    only, skip = _names(args.only, registry, "--only"), _names(args.skip, registry, "--skip")
    config = _load_config(args.config, registry)
    targets = {"site": [args.site] if args.site else [], "docs": list(args.docs or []),
               "project": [args.project] if args.project else []}
    plan = []
    for c in registry:
        entry = {"name": c["name"], "browser": c["browser"], "quiet": c.get("quiet", True), "status": "pending", "args": None,
                 "exit_code": None, "summary": _zero(), "seconds": 0.0, "report": None, "findings": []}
        if (only and c["name"] not in only) or c["name"] in skip:
            entry["status"] = "excluded"
        else:
            cfg = config.get(c["name"], {})
            extra = cfg.get("args", [])
            auto = targets.get(c["auto"], [])
            if cfg.get("enabled", True) is False:
                entry["status"] = "disabled"
                _synthetic(entry, "check-disabled", "skip", "Turned off in the config file.")
            elif c["auto"] and auto:
                entry["args"] = extra + (["--offline"] if c["name"] == "cite_audit" and not args.online else []) + auto
            elif extra:
                entry["args"] = extra
            else:
                entry["status"] = "not-configured"
                why = (f"needs --{c['auto']}" if c["auto"] else "needs arguments from a --config file")
                _synthetic(entry, "not-configured", "skip", f"Not run: {c['name']} {why}.")
        plan.append(entry)
    return plan


def _synthetic(entry, check, status, message, evidence=""):
    entry["findings"].append({"check": check, "status": status, "message": message, "location": "",
                              "evidence": evidence[:300], "idea": None, "shot": None})
    entry["summary"][status] += 1


# ---------- running ----------

def _with_flags(argv, flags):
    """Insert shared flags before a `--` separator (cli_audit), otherwise append."""
    if "--" in argv:
        i = argv.index("--")
        return argv[:i] + flags + argv[i:]
    return argv + flags


def run_one(entry, scripts_dir, out_dir, timeout):
    """Launch one check as a subprocess and record its outcome on the plan entry."""
    name, report = entry["name"], Path(out_dir) / entry["name"]
    entry["report"] = f"{name}/index.html"
    script = Path(scripts_dir) / f"{name}.py"
    cmd = [sys.executable, str(script)] + _with_flags(entry["args"], ["-o", str(report)] + (["--quiet"] if entry["quiet"] else []))
    for stale in ("results.json", "index.html"):  # never trust a report an earlier run left behind; delete nothing else
        (report / stale).unlink(missing_ok=True)
    t0 = time.time()
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        entry["status"] = "crashed"
        _synthetic(entry, "check-crashed", "fail", f"{name} did not finish within {timeout} seconds.")
        return _done(entry, t0)
    entry["exit_code"] = proc.returncode
    tail = (proc.stderr or proc.stdout or "").strip()
    results = report / "results.json"
    if proc.returncode == 2:
        entry["status"] = "could-not-run"
        message = tail.replace("cannot run: ", "", 1) or "exited with code 2"
        _synthetic(entry, "check-could-not-run", "skip", f"{name} could not run: {message}")
    elif proc.returncode in (0, 1) and results.is_file():
        try:
            data = json.loads(results.read_text(encoding="utf-8"))
            if data.get("tool") != name:
                raise ValueError("results.json belongs to another tool")
            entry["findings"] = data["findings"]
            entry["summary"] = {k: data["summary"].get(k, 0) for k in CHECK_KEYS}
            entry["status"] = "ran"
        except (ValueError, KeyError, AttributeError):
            entry["status"] = "crashed"
            _synthetic(entry, "check-crashed", "fail", f"{name} wrote an unreadable or foreign results.json.")
    else:
        entry["status"] = "crashed"
        why = f"exited with code {proc.returncode}" if proc.returncode not in (0, 1) else "wrote no results.json"
        _synthetic(entry, "check-crashed", "fail", f"{name} {why}.", tail[-300:])
    return _done(entry, t0)


def _done(entry, t0):
    entry["seconds"] = round(time.time() - t0, 1)
    return entry


def run_plan(plan, scripts_dir, out_dir, jobs, timeout, quiet):
    todo = [e for e in plan if e["status"] == "pending"]
    browser, other = [e for e in todo if e["browser"]], [e for e in todo if not e["browser"]]
    with concurrent.futures.ThreadPoolExecutor(max(jobs, 1)) as bpool, \
            concurrent.futures.ThreadPoolExecutor(max(jobs, 2)) as opool:
        futures = [(pool.submit(run_one, e, scripts_dir, out_dir, timeout), e)
                   for pool, group in ((bpool, browser), (opool, other)) for e in group]
        for fut, e in futures:
            fut.result()
            if not quiet:
                s = e["summary"]
                print(f"  {e['name']:<14} {e['status']:<14} {s['fail']} fail, {s['warn']} warn, "
                      f"{s['pass']} pass, {s['skip']} skip ({e['seconds']}s)", flush=True)


def apply_required(plan, registry, required):
    """A required check that did not run (or could not) fails the run."""
    by_name = {e["name"]: e for e in plan}
    known = {c["name"] for c in registry}
    for name in required:
        entry = by_name.get(name)
        if entry is None:
            entry = by_name[name] = {"name": name, "browser": False, "quiet": True, "status": "missing", "args": None,
                                     "exit_code": None, "summary": _zero(), "seconds": 0.0,
                                     "report": None, "findings": []}
            plan.append(entry)
        if entry["status"] == "excluded":
            entry["status"] = "excluded-required"
        if entry["status"] == "ran":
            continue
        for f in entry["findings"]:
            if f["check"] == "check-could-not-run":  # a missing required check is a failure, not a skip
                f["status"] = "fail"
                entry["summary"]["skip"] -= 1
                entry["summary"]["fail"] += 1
        reason = {"missing": "is not a known check" if name not in known else "was not planned",
                  "excluded-required": "was excluded with --only/--skip",
                  "disabled": "is disabled in the config file",
                  "not-configured": "has no target or arguments",
                  "could-not-run": "could not run", "crashed": "crashed"}.get(entry["status"], "did not run")
        _synthetic(entry, "required-check-missing", "fail",
                   f"{name} is required by policy.required_checks in .swarmagents.yml but {reason}.")


# ---------- combined report ----------

def combine(plan, target):
    findings, checks, summary = [], [], _zero()
    for e in plan:
        if e["status"] == "excluded":
            continue
        base = e["name"] if e["status"] == "ran" else None
        for f in e["findings"]:
            f = dict(f, tool=e["name"])
            if f.get("shot") and base:
                f["shot"] = f"{e['name']}/{f['shot']}"
            findings.append(f)
        for k in CHECK_KEYS:
            summary[k] += e["summary"][k]
        checks.append({"name": e["name"], "status": e["status"], "exit_code": e["exit_code"],
                       "summary": e["summary"], "seconds": e["seconds"],
                       "report": e["report"] if e["status"] in ("ran", "could-not-run", "crashed") else None})
    seconds = round(sum(c["seconds"] for c in checks), 1)
    return {"schema": _report.SCHEMA, "tool": "check", "target": target, "seconds": seconds,
            "summary": summary, "findings": findings, "checks": checks}


def render_index(data):
    e = html.escape
    rows = "".join(
        f"<tr><td><b>{e(c['name'])}</b></td><td>{e(c['status'])}</td>"
        f"<td>{c['summary']['fail']} fail, {c['summary']['warn']} warn, {c['summary']['pass']} pass, "
        f"{c['summary']['skip']} skip</td><td>{c['seconds']}s</td><td>"
        + (f'<a href="{e(c["report"])}">report</a>' if c["report"] and c["status"] == "ran" else "")
        + "</td></tr>" for c in data["checks"])
    table = ('<h2>Checks</h2><table><tr><td><b>check</b></td><td><b>status</b></td><td><b>result</b></td>'
             f'<td><b>time</b></td><td></td></tr>{rows}</table><h2>Findings</h2>')
    shown = dict(data, findings=[dict(f, check=f"{f['tool']}: {f['check']}") for f in data["findings"]])
    return _report.render_html(shown, table).replace("<title>check report", "<title>swarmagents check report")


def cmd_run(args, registry, scripts_dir):
    if not (args.site or args.docs or args.project or args.config):
        _report.cannot_run("give at least one of --site, --docs, --project or --config")
    out = Path(args.out)
    plan = build_plan(args, registry)
    required = read_required(args.project or ".")
    if not args.quiet:
        print(f"check: running into {out}", flush=True)
    run_plan(plan, scripts_dir, out, args.jobs, args.timeout, args.quiet)
    apply_required(plan, registry, required)
    target = ", ".join(x for x in (args.site, *(args.docs or []), args.project) if x)
    data = combine(plan, target)
    out.mkdir(parents=True, exist_ok=True)
    (out / "results.json").write_text(json.dumps(data, indent=2), encoding="utf-8")
    (out / "index.html").write_text(render_index(data), encoding="utf-8")
    s = data["summary"]
    print(f"check: {s['fail']} fail, {s['warn']} warn, {s['pass']} pass, {s['skip']} skip "
          f"across {sum(c['status'] == 'ran' for c in data['checks'])} checks that ran")
    print(f"report: {(out / 'index.html').resolve()}")
    code = None
    if args.pdf:
        try:
            html_to_pdf(out / "index.html", out / "report.pdf")
            print(f"pdf: {(out / 'report.pdf').resolve()}")
        except SystemExit:
            print("pdf: not written (see message above)", file=sys.stderr)
    if not any(c["status"] in ("ran", "crashed") for c in data["checks"]):
        print("cannot run: no check could run; see the skip and fail findings in results.json", file=sys.stderr)
        code = _report.EXIT_CANNOT_RUN
    elif args.strict and s["fail"]:
        code = _report.EXIT_FAIL
    return code or 0


# ---------- pdf ----------

def html_to_pdf(src, dest):
    """Print an HTML file to PDF with Chromium (exit 2 with install help when Playwright is missing)."""
    src = Path(src)
    if not src.is_file():
        _report.cannot_run(f"not a file: {src}")
    sync_api = _report.require_playwright()
    with sync_api.sync_playwright() as pw:
        browser = _report.launch(pw)
        try:
            page = browser.new_page()
            page.goto(src.resolve().as_uri())
            page.pdf(path=str(dest), format="A4", print_background=True)
        finally:
            browser.close()


def cmd_pdf(args):
    dest = Path(args.out) if args.out else Path(args.report).with_suffix(".pdf")
    html_to_pdf(args.report, dest)
    print(f"pdf: {dest.resolve()}")
    return 0


# ---------- comment ----------

def _md(text):
    """Make a message safe inside a markdown line: no HTML, no pings, no line breaks."""
    return html.escape(" ".join(str(text).split()), quote=False).replace("@", "@​").replace("|", "\\|")


def render_comment(data, max_findings=20, artifact_url=None):
    s, checks = data["summary"], data.get("checks", [])
    ran = [c for c in checks if c["status"] == "ran"]
    if s["fail"]:
        verdict = f"**swarmagents check: {s['fail']} failing** ({s['warn']} warnings) across {len(ran)} checks"
    else:
        not_run = sum(c["status"] in ("could-not-run", "crashed") for c in checks)
        not_conf = sum(c["status"] == "not-configured" for c in checks)
        word = f"no failures; {not_run} checks did not run" if not_run else "passed"
        extra = f"; {not_conf} not configured" if not_conf else ""
        verdict = f"**swarmagents check: {word}** ({s['warn']} warnings) across {len(ran)} checks{extra}"
    lines = [MARKER, verdict, ""]
    if artifact_url:
        lines += [f"[Full report with screenshots]({artifact_url})", ""]
    lines += ["| Check | Status | Fail | Warn | Pass | Skip |", "| --- | --- | ---: | ---: | ---: | ---: |"]
    for c in checks:
        cs = c["summary"]
        lines.append(f"| {_md(c['name'])} | {_md(c['status'])} | {cs['fail']} | {cs['warn']} | {cs['pass']} | {cs['skip']} |")

    def block(status, limit):
        found = [f for f in data["findings"] if f["status"] == status]
        out, shown = [], found[:limit]
        for tool in dict.fromkeys(f["tool"] for f in shown):
            out += ["", f"**{_md(tool)}**"]
            for f in (f for f in shown if f["tool"] == tool):
                where = f" (`{f['location'].replace('`', chr(39))}`)" if f["location"] else ""
                shot = f" Screenshot: `{f['shot']}`." if f.get("shot") else ""
                out.append(f"- `{f['check']}`: {_md(f['message'])}{where}{shot}")
        if len(found) > limit:
            out += ["", f"...and {len(found) - limit} more in the full report."]
        return found, out

    fails, fail_lines = block("fail", max_findings)
    if fails:
        lines += ["", f"### Failing findings ({len(fails)})"] + fail_lines
    warns, warn_lines = block("warn", max_findings)
    if warns:
        lines += ["", f"<details><summary>{len(warns)} warnings</summary>"] + warn_lines + ["", "</details>"]
    if not artifact_url and any(f.get("shot") for f in fails + warns):
        lines += ["", "Screenshots are saved in the run's report directory (named above); a comment cannot embed local files."]
    return "\n".join(lines) + "\n"


def cmd_comment(args):
    path = Path(args.run_dir) / "results.json"
    if not path.is_file():
        _report.cannot_run(f"no results.json in {args.run_dir}")
    print(render_comment(json.loads(path.read_text(encoding="utf-8")), args.max_findings, args.artifact_url), end="")
    return 0


# ---------- list ----------

def cmd_list(args, registry):
    if args.json:
        print(json.dumps([{"name": c["name"], "script": c["script"], "kind": c["kind"],
                           "needs_playwright": c["browser"], "ideas": c["ideas"],
                           "runs_with": c["auto"] or "config"} for c in registry], indent=2))
        return 0
    print(f"{'check':<15}{'kind':<10}{'playwright':<12}{'runs with':<10}ideas")
    for c in registry:
        print(f"{c['name']:<15}{c['kind']:<10}{'yes' if c['browser'] else 'no':<12}"
              f"{c['auto'] or 'config':<10}{', '.join(map(str, c['ideas']))}")
    return 0


def parser():
    p = argparse.ArgumentParser(prog="check.py", description="Run every swarmagents check with one command.")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("list", help="show every registered check").add_argument("--json", action="store_true")
    r = sub.add_parser("run", help="run the checks the given targets make possible")
    r.add_argument("--site", help="URL, built directory or .html file for the page checks (local or staging only)")
    r.add_argument("--docs", nargs="+", metavar="FILE", help="documents for doc_audit and cite_audit")
    r.add_argument("--project", help="project directory for secret_scan and dep_audit")
    r.add_argument("--only", help="comma-separated checks to run, nothing else")
    r.add_argument("--skip", help="comma-separated checks to leave out")
    r.add_argument("--config", help="JSON file with per-check args and enabled flags")
    r.add_argument("--online", action="store_true", help="let cite_audit fetch the cited pages")
    r.add_argument("--pdf", action="store_true", help="also write OUT/report.pdf (needs Playwright)")
    r.add_argument("--jobs", type=int, default=1, help="parallel browser checks (default 1)")
    r.add_argument("--timeout", type=int, default=600, help="seconds before a check counts as crashed (default 600)")
    _report.base_args(r, "check-report")
    c = sub.add_parser("comment", help="print a pull-request comment for a finished run")
    c.add_argument("run_dir", metavar="OUT")
    c.add_argument("--max-findings", type=int, default=20)
    c.add_argument("--artifact-url")
    d = sub.add_parser("pdf", help="convert an HTML report to PDF (needs Playwright)")
    d.add_argument("report")
    d.add_argument("-o", "--out")
    return p


def main(argv=None, registry=None, scripts_dir=None):
    """Entry point. `registry` and `scripts_dir` let tests swap in fake checks."""
    args = parser().parse_args(argv)
    registry = REGISTRY if registry is None else registry
    scripts_dir = scripts_dir or SCRIPTS_DIR
    if args.cmd == "list":
        return cmd_list(args, registry)
    if args.cmd == "run":
        return cmd_run(args, registry, scripts_dir)
    if args.cmd == "comment":
        return cmd_comment(args)
    return cmd_pdf(args)


if __name__ == "__main__":
    sys.exit(main())
