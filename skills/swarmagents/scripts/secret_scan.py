#!/usr/bin/env python3
"""Find secrets in source files, shipped build output, and logs or reports.

Source and shipped files (idea 63). Specific patterns are certain, so they fail:
aws-access-key, private-key-block, github-token, slack-token, stripe-live-key,
google-api-key, jwt-token, db-url-with-password (a connection URL with an inline
password). generic-secret (warn) is a password/secret/token/api_key assignment
with a long, high-entropy literal. test-key (warn) is a provider test-only key
such as Stripe sk_test_. env-file-tracked (fail) is a .env file that git tracks.
Anything found under --built DIR is public (it ships to browsers), so it is
reported as secret-in-build.

Logs and reports (idea 66, --logs DIR; .swarmagents/runs/ under the current
directory is scanned too when it exists): the same patterns as secret-in-log,
plus bearer-in-log (fail, an Authorization header value) and email-in-log
(warn, personal addresses; example.com/.org and noreply are ignored).

Never reported: placeholders (xxxx, changeme, your-key-here, <TOKEN>, ${VAR},
process.env.X, os.environ[...]), values containing EXAMPLE, lock files, and any
line with `# pragma: allowlist secret`.

Every match is REDACTED in messages and evidence: at most the first 4
characters and never more than a quarter of the value, and only the length for values under
8 characters.

Does NOT cover: git history (a secret deleted in an earlier commit is still
leaked), binary files, secrets split over several lines, or provider-specific
formats beyond the list above.

Usage:
    python3 scripts/secret_scan.py                       # files git tracks here
    python3 scripts/secret_scan.py src/ config/          # specific paths
    python3 scripts/secret_scan.py --built dist/ --logs logs/ --strict
"""
import argparse
import math
import re
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _report  # noqa: E402

SKIP_DIRS = {".git", "node_modules", "__pycache__", ".venv", "venv", "site-packages"}
LOCK_FILES = {"package-lock.json", "yarn.lock", "pnpm-lock.yaml", "poetry.lock", "Cargo.lock",
              "Pipfile.lock", "composer.lock", "npm-shrinkwrap.json", "Gemfile.lock", "go.sum"}
MAX_BYTES = 5_000_000
ALLOW_MARK = "pragma: allowlist secret"
PLACEHOLDER_WORDS = ("xxxx", "changeme", "change-me", "your-", "your_", "example", "placeholder",
                     "dummy", "redacted", "****", "<", ">", "${", "{{", "todo")
ENV_LOOKUPS = ("process.env", "os.environ", "getenv", "import.meta.env")
NAME = r"(?:password|passwd|secret|token|api_?key|apikey)"

# (check id, regex, status). A named group "v" marks the secret part of a match.
SPECIFIC = [
    ("aws-access-key", re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b"), "fail"),
    ("private-key-block", re.compile(r"-----BEGIN (?:[A-Z]+ )*PRIVATE KEY(?: BLOCK)?-----"), "fail"),
    ("github-token", re.compile(r"\b(?:gh[pousr]_[A-Za-z0-9]{36,}|github_pat_[A-Za-z0-9_]{50,})\b"), "fail"),
    ("slack-token", re.compile(r"\bxox[abprs]-[A-Za-z0-9-]{10,}"), "fail"),
    ("stripe-live-key", re.compile(r"\b[sr]k_live_[A-Za-z0-9]{16,}"), "fail"),
    ("test-key", re.compile(r"\b[sr]k_test_[A-Za-z0-9]{16,}"), "warn"),
    ("google-api-key", re.compile(r"\bAIza[0-9A-Za-z_-]{35}\b"), "fail"),
    ("jwt-token", re.compile(r"\beyJ[A-Za-z0-9_-]{8,}\.eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}"), "fail"),
    ("db-url-with-password", re.compile(
        r"\b(?:postgres(?:ql)?|mysql|mariadb|mongodb(?:\+srv)?|redis|amqps?)://[^\s:/@'\"]+:(?P<v>[^\s@/'\"]+)@"), "fail"),
]
GENERIC = re.compile(rf"(?i){NAME}[\w.-]*[\"']?\s*[:=]\s*[\"'](?P<v>[^\"'\s]{{16,}})[\"']")
BEARER = re.compile(r"(?i)\bauthorization\"?\s*[:=]\s*[\"']?(?:bearer|basic|token)\s+(?P<v>[A-Za-z0-9._~+/=-]{8,})")
EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}")


def redact(value):
    """Show at most a quarter of the value (up to 4 characters) and its length; nothing under 8 characters."""
    shown = min(4, len(value) // 4) if len(value) >= 8 else 0
    return f"{value[:shown]}... ({len(value)} chars)" if shown else f"({len(value)} chars)"


def entropy(text):
    return -sum(text.count(c) / len(text) * math.log2(text.count(c) / len(text)) for c in set(text))


def is_placeholder(text):
    low = text.lower()
    return any(w in low for w in PLACEHOLDER_WORDS)


def scan_line(line, kinds):
    """Yield (check id, status, redacted evidence, plain-English label) for one line.
    `kinds` is 'secrets' (source/build) or 'logs' (adds bearer and email)."""
    if ALLOW_MARK in line:
        return
    specific_hit = False
    for check, rx, status in SPECIFIC:
        for m in rx.finditer(line):
            value = m.group("v") if "v" in rx.groupindex else m.group(0)
            if is_placeholder(value) or (check == "db-url-with-password" and any(e in line for e in ENV_LOOKUPS)):
                continue
            specific_hit = True
            yield check, status, redact(value), check.replace("-", " ")
    if kinds == "logs":
        for m in BEARER.finditer(line):
            if not is_placeholder(m.group("v")):
                specific_hit = True
                yield "bearer-in-log", "fail", redact(m.group("v")), "Authorization header value"
    if not specific_hit and not any(e in line for e in ENV_LOOKUPS):
        for m in GENERIC.finditer(line):
            v = m.group("v")
            if not is_placeholder(v) and any(c.isdigit() for c in v) and entropy(v) >= 3.5:
                yield "generic-secret", "warn", redact(v), "password/secret/token assignment with a long random-looking value"
    if kinds == "logs":
        for m in EMAIL.finditer(line):
            addr = m.group(0).lower()
            before = line[m.start() - 1] if m.start() else ""
            if before == ":" or "noreply" in addr or "no-reply" in addr or "donotreply" in addr \
                    or addr.split("@")[1] in ("example.com", "example.org"):
                continue
            yield "email-in-log", "warn", redact(m.group(0)), "personal email address"


def is_text(path):
    try:
        with open(path, "rb") as fh:
            head = fh.read(8000)
        return b"\0" not in head and path.stat().st_size <= MAX_BYTES
    except OSError:
        return False


def walk(root):
    """All candidate files under root, skipping vendored dirs, virtualenvs and lock files."""
    if root.is_file():
        yield root
        return
    for p in sorted(root.iterdir()):
        if p.is_dir():
            if p.name not in SKIP_DIRS and not (p / "pyvenv.cfg").exists():
                yield from walk(p)
        elif p.name not in LOCK_FILES:
            yield p


def git_tracked():
    """Files git tracks in the current directory, or None when this is not a git repo."""
    try:
        out = subprocess.run(["git", "ls-files", "-z"], capture_output=True, check=True).stdout
    except (OSError, subprocess.CalledProcessError):
        return None
    return [Path(p) for p in out.decode("utf-8", "replace").split("\0") if p]


def is_env_file(path):
    n = path.name
    return (n == ".env" or n.startswith(".env.")) and not n.endswith((".example", ".sample", ".template", ".dist"))


def scan_files(files, rep, kinds, scope, tracked_env=()):
    """Scan files; returns the number of findings added. `scope` is source, build or log."""
    count = 0
    ideas = {"source": 63, "build": 63, "log": 66}
    for path in files:
        if path.name in LOCK_FILES or not is_text(path):
            continue
        if scope == "source" and path.resolve() in tracked_env:
            rep.add("env-file-tracked", "fail", f"{path.name} is tracked by git, so its secrets are in the repo history. "
                    "Remove it from git, rotate what it holds, and list it in .gitignore.", path, idea=63)
            count += 1
        for n, line in enumerate(path.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
            for check, status, evidence, label in scan_line(line, kinds):
                if scope == "build" and check not in ("test-key", "generic-secret"):
                    cid, msg = "secret-in-build", f"A {label} is in a file that ships to browsers, so it is public. Revoke it and rebuild without it."
                elif scope == "build":
                    cid, msg = "secret-in-build", f"A {label} ships to browsers. If it is real, treat it as public."
                elif scope == "log":
                    cid = check if check in ("bearer-in-log", "email-in-log") else "secret-in-log"
                    msg = f"A {label} appears in a log or report. Redact it at the source and rotate it if it was real."
                elif status == "fail":
                    cid, msg = check, f"A {label} is committed in this file. Remove it, rotate it, and load it from the environment."
                else:
                    cid, msg = check, f"Looks like a {label}; confirm it is not real, or add `# pragma: allowlist secret`."
                rep.add(cid, status, msg, f"{path}:{n}", evidence, idea=ideas[scope])
                count += 1
    return count


def main():
    ap = argparse.ArgumentParser(description="Find secrets in source, build output and logs. Matches are redacted.")
    ap.add_argument("paths", nargs="*", help="files or directories to scan (default: files git tracks here)")
    ap.add_argument("--built", metavar="DIR", help="build output that ships to browsers; any secret here is public")
    ap.add_argument("--logs", metavar="DIR", help="logs and reports to scan (also .swarmagents/runs/ when present)")
    _report.base_args(ap, "secret-scan-report")
    args = ap.parse_args()

    for p in [*args.paths, args.built, args.logs]:
        if p and not Path(p).exists():
            _report.cannot_run(f"not an existing path: {p}")
    rep = _report.Report("secret_scan", ", ".join(args.paths) or ".", quiet=args.quiet)

    tracked = git_tracked()
    if args.paths:
        files = [f for p in args.paths for f in walk(Path(p))]
    elif tracked is not None:
        files = [p for p in tracked if p.is_file() and p.name not in LOCK_FILES]
    else:
        files = list(walk(Path(".")))
    tracked_env = {p.resolve() for p in (tracked or []) if is_env_file(p)}
    if scan_files(files, rep, "secrets", "source", tracked_env) == 0:
        rep.add("secrets-in-source", "pass", f"No secrets found in {len(files)} source files.", idea=63)

    if args.built:
        if scan_files(list(walk(Path(args.built))), rep, "secrets", "build") == 0:
            rep.add("secrets-in-build", "pass", f"No secrets found in {args.built}.", idea=63)
    if args.logs:
        roots = [Path(args.logs)] + ([Path(".swarmagents/runs")] if Path(".swarmagents/runs").is_dir() else [])
        if scan_files([f for r in roots for f in walk(r)], rep, "logs", "log") == 0:
            rep.add("secrets-in-logs", "pass", "No secrets or personal emails found in logs and reports.", idea=66)
    sys.exit(rep.finish(args.out, args.strict))


if __name__ == "__main__":
    main()
