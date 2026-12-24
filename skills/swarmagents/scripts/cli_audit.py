#!/usr/bin/env python3
"""Audit how a command-line program behaves when it is used wrongly (idea 62).

It runs the program you name, with `--help`, a few deliberately invalid
arguments, and no arguments at all, and checks that it behaves like a polite
CLI. Findings:

  fail  help-missing / subcommand-help-missing   --help (and -h) exits non-zero or prints nothing
  fail  bad-flag-exit-zero                       an unknown flag still exits 0
  fail  traceback-on-bad-input                   invalid input prints a raw stack trace (Python, Node, Go, Java)
                                                 and no friendly message
  fail  case-failed                              an expectation in --cases was not met
  warn  error-on-stdout                          a failing run writes its error to stdout and nothing to stderr
  warn  no-args-hangs                            no arguments plus empty stdin is still running at the timeout
  warn  version-missing                          no --version, -V or `version` subcommand prints a version
  warn  exit-code-inconsistent                   a missing required argument exits 0, or above 125

Subcommands are found in the help text (argparse `{a,b}`, click and any
"Commands:" listing) and get the same checks, down to --depth levels (default 2).

Safety: the program is started directly, never through a shell, and only the
command you name is run, with --help-style and invalid arguments. Even so, the
probes run it with no arguments, which is harmful for a program whose default
action is destructive. Audit such a program with --no-probe and --cases only:
then nothing runs except the cases you wrote.

--cases cases.json is a list of
  {"args": [...], "stdin": "...", "exit": 0, "stdout_contains": [...],
   "stderr_contains": [...], "stdout_not_contains": [...]}
and every key except "args" is optional.

Does NOT cover: interactive prompts, programs that need a terminal (TTY),
colour or --json output, shell completion, or behaviour of real (valid) work.
The usage line is parsed heuristically: an unusual format can hide a required
argument, which only means exit-code-inconsistent is not checked.

Usage:
    python3 scripts/cli_audit.py -- python3 app.py
    python3 scripts/cli_audit.py --depth 3 --timeout 5 --strict -- ./mytool
    python3 scripts/cli_audit.py --no-probe --cases cases.json -- ./mytool
Put the program and its own arguments after `--`; options for this audit go before it.
"""
import argparse
import json
import os
import re
import signal
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _report  # noqa: E402

IDEA = 62
BAD_FLAG = "--definitely-not-a-flag"
TRACE_MARKERS = (
    re.compile(r"Traceback \(most recent call last\)"),
    re.compile(r"^\s+at .+\(.+:\d+:\d+\)\s*$", re.M),       # Node
    re.compile(r"^\s+at [\w.$<>]+\(.*\.java:\d+\)", re.M),   # Java
    re.compile(r"^Exception in thread ", re.M),
    re.compile(r"^panic: .*|^goroutine \d+ \[", re.M),       # Go
)
TRACE_LINE = re.compile(
    r"^(Traceback\b|\s|(\w[\w.]*)?(Error|Exception)\b|panic:|goroutine\b|Exception in thread|Caused by|"
    r"\w+(\.\w+)+\(.*\)$|exit status|\^+$|node:|\S+:\d+$)")
SEPARATE = ("COMMAND", "SUBCOMMAND", "ARGS", "ARGS...", "...", "|")


def run(argv, stdin="", timeout=10):
    """Run argv without a shell; return code, out, err, timed_out (the whole process group is killed on timeout)."""
    proc = subprocess.Popen(argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                            text=True, errors="replace", start_new_session=True)
    try:
        out, err = proc.communicate(stdin, timeout=timeout)
        return {"code": proc.returncode, "out": out, "err": err, "timed_out": False}
    except subprocess.TimeoutExpired:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except (AttributeError, ProcessLookupError, PermissionError):
            proc.kill()
        out, err = proc.communicate()
        return {"code": None, "out": out or "", "err": err or "", "timed_out": True}


def parse_subcommands(text):
    """Subcommand names from help text: argparse {a,b} lists and indented 'Commands:' sections."""
    names = []
    for m in re.finditer(r"\{([\w.-]+(?:,[\w.-]+)+)\}", text):
        names += m.group(1).split(",")
    in_section, indent = False, None
    for line in text.splitlines():
        if re.match(r"^\s*(available\s+|sub)?commands?\s*:\s*$", line, re.I):
            in_section, indent = True, None
            continue
        if not in_section:
            continue
        if not line.strip() or not line.startswith(" "):
            in_section = False
            continue
        m = re.match(r"^(\s+)([a-z][\w-]*)(?:\s{2,}|\s*$)", line)
        if m and indent in (None, len(m.group(1))):
            indent = len(m.group(1))
            names.append(m.group(2))
    return [n for n in dict.fromkeys(names) if n != "help"]


def required_positionals(text, depth_in_path):
    """Names of required positional arguments on the usage line (heuristic), skipping the program and subcommand words."""
    lines = text.splitlines()
    start = next((i for i, l in enumerate(lines) if re.match(r"\s*usage:", l, re.I)), None)
    if start is None:
        return []
    usage = [re.sub(r"^\s*usage:\s*", "", lines[start], flags=re.I)]
    for l in lines[start + 1:]:
        if not l.strip():
            break
        usage.append(l.strip())
    s = " ".join(usage)
    while True:
        s2 = re.sub(r"\[[^\[\]]*\]", " ", s)
        if s2 == s:
            break
        s = s2
    tokens = s.split()[1 + depth_in_path:]
    return [t for t in tokens if not t.startswith(("-", "{", "(")) and t not in SEPARATE
            and "..." not in t and re.match(r"^<?[\w.-]+>?$", t)]


def raw_trace(res):
    """True when the output holds a stack trace and no line that reads like a message for a person."""
    text = res["out"] + res["err"]
    if not any(p.search(text) for p in TRACE_MARKERS):
        return False
    return not any(l.strip() and not TRACE_LINE.match(l) for l in text.splitlines())


def check_failure(rep, res, what, loc):
    """Checks that apply to any failing invocation: raw trace, or error text on the wrong stream."""
    if res["timed_out"]:
        return
    if raw_trace(res):
        first = next((l for l in (res["out"] + res["err"]).splitlines() if l.strip()), "")
        rep.add("traceback-on-bad-input", "fail",
                f"{what} prints a raw stack trace instead of a short error message", loc, first, idea=IDEA)
    elif res["code"] != 0 and res["out"].strip() and not res["err"].strip():
        rep.add("error-on-stdout", "warn",
                f"{what} fails (exit {res['code']}) but writes its error to stdout and nothing to stderr",
                loc, res["out"].strip().splitlines()[0], idea=IDEA)


def help_text(cmd, timeout):
    """Output of --help, falling back to -h; None when neither works."""
    for flag in ("--help", "-h"):
        res = run(cmd + [flag], timeout=timeout)
        if res["code"] == 0 and (res["out"] + res["err"]).strip():
            return res["out"] + res["err"]
    return None


def audit_level(rep, cmd, path, args):
    base = cmd + path
    loc = " ".join(base)
    label = " ".join(path) if path else "the program"
    sub = bool(path)
    text = help_text(base, args.timeout)
    if text is None:
        rep.add("subcommand-help-missing" if sub else "help-missing", "fail",
                f"`{label}` has no working --help: it exits non-zero, prints nothing, or does not finish",
                loc, idea=IDEA)
        text = ""
    else:
        rep.add("subcommand-help-missing" if sub else "help-missing", "pass", f"--help works for {label}", loc, idea=IDEA)

    res = run(base + [BAD_FLAG], timeout=args.timeout)
    if res["timed_out"]:
        rep.add("bad-flag-exit-zero", "skip", f"{BAD_FLAG} did not finish within {args.timeout}s", loc, idea=IDEA)
    elif res["code"] == 0:
        rep.add("bad-flag-exit-zero", "fail", f"an unknown flag ({BAD_FLAG}) exits 0 for {label}; "
                "it should exit non-zero", loc, (res["out"] + res["err"]).strip()[:200], idea=IDEA)
    else:
        rep.add("bad-flag-exit-zero", "pass", f"unknown flag is rejected (exit {res['code']})", loc, idea=IDEA)
        check_failure(rep, res, f"an unknown flag on {label}", loc)

    needed = required_positionals(text, len(path))
    if sub and needed:
        missing = run(base, timeout=args.timeout)
        check_required(rep, missing, needed, label, loc)

    if len(path) < args.depth:
        for name in parse_subcommands(text):
            audit_level(rep, cmd, path + [name], args)


def check_required(rep, res, needed, label, loc):
    if res["timed_out"]:
        return
    if res["code"] == 0 or res["code"] > 125:
        rep.add("exit-code-inconsistent", "warn",
                f"running {label} without its required argument ({needed[0]}) exits {res['code']}; "
                "expected a small non-zero code such as 2", loc, idea=IDEA)
    else:
        check_failure(rep, res, f"{label} without its required argument", loc)


def audit_root(rep, cmd, args):
    loc = " ".join(cmd)
    noargs = run(cmd, timeout=args.timeout)
    if noargs["timed_out"]:
        rep.add("no-args-hangs", "warn", f"with no arguments and empty input the program was still running "
                f"after {args.timeout}s; it should print usage or exit", loc, idea=IDEA)
    else:
        rep.add("no-args-hangs", "pass", "program finishes when run with no arguments", loc, idea=IDEA)
    text = help_text(cmd, args.timeout)
    if text is not None:
        needed = required_positionals(text, 0)
        if needed:
            check_required(rep, noargs, needed, "the program", loc)
        elif noargs["code"] not in (None, 0):
            check_failure(rep, noargs, "running with no arguments", loc)
    audit_level(rep, cmd, [], args)
    if not any(version_ok(cmd + v, args.timeout) for v in (["--version"], ["-V"], ["version"])):
        rep.add("version-missing", "warn", "neither --version, -V nor a `version` subcommand prints a version",
                loc, idea=IDEA)
    else:
        rep.add("version-missing", "pass", "version is available", loc, idea=IDEA)


def version_ok(argv, timeout):
    res = run(argv, timeout=timeout)
    return res["code"] == 0 and bool(re.search(r"\d+\.\d+", res["out"] + res["err"]))


def run_cases(rep, cmd, cases, timeout):
    loc = " ".join(cmd)
    for i, case in enumerate(cases, 1):
        argv = [str(a) for a in case.get("args", [])]
        name = f"case {i} ({' '.join(argv) or 'no arguments'})"
        res = run(cmd + argv, case.get("stdin", ""), timeout)
        problems = []
        if res["timed_out"]:
            problems.append(f"did not finish within {timeout}s")
        else:
            if "exit" in case and res["code"] != case["exit"]:
                problems.append(f"expected exit {case['exit']}, got {res['code']}")
            for key, stream, want in (("stdout_contains", "out", True), ("stderr_contains", "err", True),
                                      ("stdout_not_contains", "out", False)):
                for needle in case.get(key, []):
                    if (needle in res[stream]) != want:
                        problems.append(f"{key.split('_')[0]} {'is missing' if want else 'contains'} {needle!r}")
        if problems:
            rep.add("case-failed", "fail", f"{name}: " + "; ".join(problems), loc,
                    (res["out"] + res["err"]).strip()[:200], idea=IDEA)
        else:
            rep.add("case-failed", "pass", f"{name} met every expectation", loc, idea=IDEA)


def main():
    argv = sys.argv[1:]
    opts, cmd = (argv[:argv.index("--")], argv[argv.index("--") + 1:]) if "--" in argv else (argv, [])
    ap = argparse.ArgumentParser(description="Audit a command-line program's help, errors and exit codes. "
                                 "Usage: cli_audit.py [options] -- <command> [args...]")
    ap.add_argument("--cases", help="JSON file with expectations to check")
    ap.add_argument("--timeout", type=float, default=10, help="seconds before a run counts as hung (default 10)")
    ap.add_argument("--depth", type=int, default=2, help="levels of subcommands to follow (default 2)")
    ap.add_argument("--no-probe", action="store_true", help="run only the --cases, never the help and bad-input probes")
    _report.base_args(ap, "cli-audit-report")
    args = ap.parse_args(opts)
    if not cmd:
        ap.error("give the program to audit after `--`, for example: -- python3 app.py")
    if args.no_probe and not args.cases:
        ap.error("--no-probe needs --cases, otherwise there is nothing to run")
    cases = []
    if args.cases:
        try:
            cases = json.loads(Path(args.cases).read_text(encoding="utf-8"))
            assert isinstance(cases, list) and all(isinstance(c, dict) for c in cases)
        except (OSError, ValueError, AssertionError) as err:
            _report.cannot_run(f"--cases must be a JSON list of objects: {err}")
    rep = _report.Report("cli_audit", " ".join(cmd), quiet=args.quiet)
    try:
        if not args.no_probe:
            audit_root(rep, cmd, args)
        run_cases(rep, cmd, cases, args.timeout)
    except OSError as err:
        _report.cannot_run(f"cannot start {cmd[0]!r}: {err}")
    sys.exit(rep.finish(args.out, args.strict))


if __name__ == "__main__":
    main()
