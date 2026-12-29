#!/usr/bin/env python3
"""Run a test suite under a per-test time budget and kill the tests that overrun (check-results v1).

Each test runs in its own subprocess, timed on the wall clock. The tool compares
that time against a recorded budget and reports one finding per test:

  within-budget     pass  finished at or under its recorded budget
  slow              warn  finished, but slower than budget x --slack (not yet killed)
  killed-over-budget fail the test passed budget x --kill-factor; the process (and its
                          children) were killed with SIGKILL so a runaway cannot hang CI
  no-budget         skip  ran, but no budget is recorded for it, so nothing could be compared
  test-not-passing  warn  the test process exited non-zero for a reason other than the timeout

Budgets live in a JSON file (default `<tests_dir>/.time_budgets.json`):

    {"schema": "swarmagents-timebudgets/1", "updated": "2026-12-28",
     "tests": {"test_mod.Case.test_name": 1.4}}   # seconds, recorded by --update-baseline

The recorded time includes interpreter start-up and imports, because every test is
measured the same way; a budget recorded with `--update-baseline` and the times
checked against it are therefore comparable. A budget edited by hand must account
for that same start-up cost. A test with no recorded budget is never killed early:
it is only bounded by `--default-timeout`, and its comparison is reported "no-budget",
never guessed as a pass.

Honest about what it is NOT: a timing watchdog, not a correctness gate. It reports a
non-zero exit as a warning so a crashing test is never shown as a clean pass, but it
does not parse which assertion failed — run the suite itself for that. Per-test
subprocess isolation adds real start-up overhead, so wall-clock times here are larger
than an in-process run; keep the comparison within this tool. Killing uses POSIX
process groups; on a platform without `os.killpg` it falls back to killing the one
process, which may leave grandchildren behind.

Usage:
  python3 tools/test_watchdog.py                      # suite in ./tests, default budgets file
  python3 tools/test_watchdog.py tests --strict       # exit 1 if any test is killed
  python3 tools/test_watchdog.py tests --update-baseline   # record current times as the budget
  python3 tools/test_watchdog.py tests -k test_click  # only test ids containing "test_click"
  Flags: --budgets FILE, --pattern GLOB (default test_*.py), --slack 1.5, --kill-factor 3.0,
         --min-timeout 2.0, --default-timeout 60.0, -o/--out DIR, --strict, --quiet.
"""
import argparse
import datetime
import json
import os
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "skills" / "swarmagents" / "scripts"))
import _report  # noqa: E402

BUDGETS_SCHEMA = "swarmagents-timebudgets/1"
DEFAULT_BUDGETS_NAME = ".time_budgets.json"


def timing_verdict(elapsed, budget, killed, slack):
    """The timing-only verdict for one test as (status, check-id).

    Pure and total; the runner adds the non-zero-exit nuance on top. `budget` is
    None when no budget is recorded. A killed test is always a failure.
    """
    if killed:
        return "fail", "killed-over-budget"
    if budget is None:
        return "skip", "no-budget"
    if elapsed > budget * slack:
        return "warn", "slow"
    return "pass", "within-budget"


def hard_timeout(budget, kill_factor, min_timeout, default_timeout):
    """Seconds a test may run before it is killed.

    With a budget: `budget * kill_factor`, but never below `min_timeout` so
    sub-second budgets are not killed by ordinary start-up jitter. Without one:
    `default_timeout`, never below `min_timeout`.
    """
    if budget is None:
        return max(default_timeout, min_timeout)
    return max(budget * kill_factor, min_timeout)


def load_budgets(path, explicit):
    """Return {test-id: seconds}. A missing default file is empty, not an error;
    an unreadable or malformed file the user named explicitly stops the run."""
    if not path.exists():
        if explicit:
            _report.cannot_run(f"budgets file not found: {path}")
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        tests = data["tests"] if isinstance(data, dict) else data
        return {str(k): float(v) for k, v in dict(tests).items()}
    except (ValueError, TypeError, KeyError) as err:
        _report.cannot_run(f"budgets file is not valid {BUDGETS_SCHEMA}: {path} ({err})")


def discover_ids(tests_dir, pattern):
    """Test ids (module.Case.method) found under tests_dir, sorted.

    A module that fails to import surfaces as its own id so the caller can report
    it rather than silently drop it.
    """
    ids = []
    suite = unittest.TestLoader().discover(str(tests_dir), pattern=pattern, top_level_dir=str(tests_dir))

    def walk(s):
        for item in s:
            if isinstance(item, unittest.TestSuite):
                walk(item)
            else:
                ids.append(item.id())

    walk(suite)
    return sorted(set(ids))


def _kill_group(proc):
    """Kill the test's whole process group (SIGKILL), or just the process where that is unavailable."""
    if hasattr(os, "killpg"):
        try:
            os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
            return
        except (ProcessLookupError, PermissionError, OSError):
            pass
    proc.kill()


def run_one(test_id, cwd, timeout):
    """Run one test id in a fresh subprocess. Return (elapsed_s, returncode, killed, tail_of_output).

    Output goes to a temp file, not a pipe, and the time is taken with proc.wait():
    a pipe's EOF waits for every inherited write-end to close, so a test that passes
    quickly but backgrounds a child holding stdout would otherwise block to the full
    timeout and be mis-timed as a runaway. wait() returns when the test process itself
    exits, whatever its children do.
    """
    start = time.monotonic()
    out_file = tempfile.TemporaryFile(mode="w+b")
    proc = subprocess.Popen(
        [sys.executable, "-m", "unittest", test_id],
        cwd=str(cwd), stdout=out_file, stderr=subprocess.STDOUT,
        start_new_session=True,  # own process group, so a runaway's children die with it
    )
    killed = False
    try:
        proc.wait(timeout=timeout)
    except subprocess.TimeoutExpired:
        killed = True
        _kill_group(proc)
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            pass  # group kill unavailable and the process is wedged; report it as killed regardless
    elapsed = time.monotonic() - start
    out_file.seek(0)
    text = out_file.read().decode("utf-8", "replace")
    out_file.close()
    tail = "\n".join(text.strip().splitlines()[-3:])
    return elapsed, proc.returncode, killed, tail


def run(tests_dir, budgets, ids, args, rep, record=None):
    """Run every id, add a finding per test, and (when record is given) collect learned times."""
    for test_id in ids:
        budget = budgets.get(test_id)
        timeout = hard_timeout(budget if record is None else None,
                               args.kill_factor, args.min_timeout, args.default_timeout)
        elapsed, code, killed, tail = run_one(test_id, tests_dir, timeout)
        if record is not None:
            if not killed and code == 0:
                record[test_id] = round(elapsed, 2)
                rep.add("baseline-recorded", "pass",
                        f"recorded {elapsed:.2f}s as the budget for {test_id}", test_id)
            else:
                why = "killed at the default timeout" if killed else f"exited {code}"
                rep.add("baseline-skipped", "skip",
                        f"did not record {test_id}: {why}, so its time is not trustworthy", test_id)
            continue

        status, check = timing_verdict(elapsed, budget, killed, args.slack)
        failed = code != 0 and not killed
        if failed and status in ("pass", "skip"):
            status, check = "warn", "test-not-passing"
        budget_txt = f"budget {budget:.2f}s" if budget is not None else "no recorded budget"
        if killed and budget is not None:
            # Name the limit that actually set the timeout: budget x kill-factor, or the min-timeout floor.
            basis = (f"budget {budget:.2f}s x {args.kill_factor} kill-factor"
                     if budget * args.kill_factor >= args.min_timeout
                     else f"{args.min_timeout:g}s min-timeout floor over budget {budget:.2f}s")
            message = f"{test_id} ran past {timeout:.1f}s ({basis}) and was killed"
        elif killed:
            message = f"{test_id} ran past the {timeout:.1f}s default timeout and was killed (no recorded budget)"
        elif check == "slow":
            message = f"{test_id} took {elapsed:.2f}s, over {budget_txt} x {args.slack} slack"
        elif check == "test-not-passing":
            message = f"{test_id} exited {code} in {elapsed:.2f}s; timing not judged ({budget_txt})"
        elif check == "no-budget":
            message = (f"{test_id} ran in {elapsed:.2f}s; no budget recorded to compare "
                       f"(add one with --update-baseline)")
        else:
            message = f"{test_id} finished in {elapsed:.2f}s, within {budget_txt}"
        rep.add(check, status, message, test_id, evidence=tail if (killed or failed or check == "slow") else "")


def write_budgets(path, record):
    path.write_text(json.dumps(
        {"schema": BUDGETS_SCHEMA,
         "updated": datetime.date.today().isoformat(),
         "tests": dict(sorted(record.items()))},
        indent=2) + "\n", encoding="utf-8")


def main(argv=None):
    ap = argparse.ArgumentParser(description="Run a test suite under a per-test time budget and kill overruns.")
    ap.add_argument("tests_dir", nargs="?", default="tests", help="directory of tests to run (default: tests)")
    ap.add_argument("--budgets", help=f"budgets JSON (default: <tests_dir>/{DEFAULT_BUDGETS_NAME})")
    ap.add_argument("--pattern", default="test_*.py", help="test file glob for discovery (default: test_*.py)")
    ap.add_argument("-k", "--filter", help="only run test ids containing this substring")
    ap.add_argument("--slack", type=float, default=1.5, help="warn when a test exceeds budget x this (default: 1.5)")
    ap.add_argument("--kill-factor", type=float, default=3.0,
                    help="kill when a test exceeds budget x this (default: 3.0)")
    ap.add_argument("--min-timeout", type=float, default=2.0,
                    help="never kill a test before this many seconds (default: 2.0)")
    ap.add_argument("--default-timeout", type=float, default=60.0,
                    help="kill timeout for a test with no recorded budget (default: 60.0)")
    ap.add_argument("--update-baseline", action="store_true",
                    help="record current times as the budget instead of checking against it")
    _report.base_args(ap, "watchdog-report")
    args = ap.parse_args(argv)

    if args.kill_factor < args.slack:
        _report.cannot_run(f"--kill-factor ({args.kill_factor}) must be >= --slack ({args.slack})")
    tests_dir = Path(args.tests_dir).resolve()
    if not tests_dir.is_dir():
        _report.cannot_run(f"not a directory: {args.tests_dir}")
    budgets_path = Path(args.budgets).resolve() if args.budgets else tests_dir / DEFAULT_BUDGETS_NAME
    # In --update-baseline mode the file is the output we are about to write, not an input to compare
    # against, so a missing one is expected and existing budgets are ignored.
    budgets = {} if args.update_baseline else load_budgets(budgets_path, explicit=bool(args.budgets))

    ids = discover_ids(tests_dir, args.pattern)
    if args.filter:
        ids = [i for i in ids if args.filter in i]
    rep = _report.Report("test_watchdog", tests_dir, quiet=args.quiet)
    if not ids:
        rep.add("no-tests", "skip",
                f"no tests matched {args.pattern!r} under {tests_dir}"
                + (f" with --filter {args.filter!r}" if args.filter else ""), tests_dir)
        sys.exit(rep.finish(args.out, args.strict))

    record = {} if args.update_baseline else None
    run(tests_dir, budgets, ids, args, rep, record=record)
    if record is not None:
        write_budgets(budgets_path, record)
        if not args.quiet:
            print(f"wrote {len(record)} budget(s) to {budgets_path}")
    sys.exit(rep.finish(args.out, args.strict))


if __name__ == "__main__":
    main()
