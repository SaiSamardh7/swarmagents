#!/usr/bin/env python3
"""Check that what a worker changed stays inside what it was allowed to change.

The allowed paths are the `writes` globs of its item in a run's work graph
(.swarmagents/runs/<id>/workgraph.yml). Changed files come from --files, or
from `git diff --name-only --no-renames <base>` (a renamed file lists both its old and new path)
plus untracked files (read-only git). Git cannot say whether an untracked file that it ignores
(a local `.env`) was changed, so such a file that matches a forbidden pattern is only a warning.

Checks (all carry idea 68):
  out-of-scope-write  fail  a changed file matches none of the item's `writes` globs
  forbidden-path      fail  a changed file matches a --forbid glob, a `policy.forbidden_paths`
                            entry in .swarmagents.yml, or the built-in protected list
                            (.github/workflows/**, .swarmagents.yml, **/.env, **/*.pem, .git/**),
                            unless the item's `writes` names that exact path or glob
  forbidden-path-ignored-file
                      warn  an untracked, git-ignored file matches a forbidden pattern: it exists and git
                            cannot show whether the worker changed it, so a person must look. Never a
                            fail. Not reported when its modification time is older than the --base commit.
  scope-unused        warn  a declared write path that nothing touched (the task may be incomplete)
  unowned-change      fail  (--all-active) a changed file that no active or review item owns
  scope-respected     pass  every changed file is inside the declared scope

An unknown item id, a missing work graph, or an unreadable git state exits 2 (cannot run).

Not covered: what a file contains, deletions undone by a later edit, and writes outside the repository. Globs support `**`, `*`, `?` and `dir/**`.

Usage:
    python3 tools/scope_check.py --workgraph FILE --item ID --base HEAD
    python3 tools/scope_check.py --workgraph FILE --item ID --files a.py tests/b.py --forbid 'docs/**'
    python3 tools/scope_check.py --workgraph FILE --all-active --base main --strict
"""
import argparse
import re
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "skills" / "swarmagents" / "scripts"))
import _report  # noqa: E402

IDEA = 68
BUILTIN_FORBIDDEN = [".github/workflows/**", ".swarmagents.yml", "**/.env", "**/*.pem", ".git/**"]
ACTIVE = ("active", "review")


def glob_to_regex(glob):
    """Translate a path glob (`**`, `*`, `?`, trailing `/`) to a compiled regex."""
    glob = glob.strip()
    glob = glob[2:] if glob.startswith("./") else glob
    if glob.endswith("/"):
        glob += "**"
    out, i = "", 0
    while i < len(glob):
        if glob.startswith("**/", i):
            out, i = out + "(?:.*/)?", i + 3
        elif glob.startswith("**", i):
            out, i = out + ".*", i + 2
        elif glob[i] == "*":
            out, i = out + "[^/]*", i + 1
        elif glob[i] == "?":
            out, i = out + "[^/]", i + 1
        else:
            out, i = out + re.escape(glob[i]), i + 1
    return re.compile(out + r"\Z")


def matches(path, globs):
    return any(glob_to_regex(g).match(path) for g in globs)


def _split_top(s):
    """Split on commas that are not inside [...]."""
    parts, depth, cur = [], 0, ""
    for ch in s:
        depth += ch == "["
        depth -= ch == "]"
        if ch == "," and depth == 0:
            parts.append(cur)
            cur = ""
        else:
            cur += ch
    return parts + [cur]


def _list(value):
    value = value.strip()
    if value.startswith("[") and value.endswith("]"):
        return [v.strip().strip("'\"") for v in value[1:-1].split(",") if v.strip()]
    return [value.strip("'\"")] if value else []


def parse_workgraph(text):
    """Parse the `items:` inline-map subset of workgraph.yml into a list of dicts."""
    items = []
    for line in text.splitlines():
        m = re.match(r"\s*-\s*\{(.*)\}\s*(?:#.*)?$", line)
        if not m:
            continue
        item, last = {}, None
        for part in _split_top(m.group(1)):
            key, sep, value = part.partition(":")
            if sep and re.fullmatch(r"\s*[A-Za-z_]+\s*", key):
                last = key.strip()
                item[last] = value.strip()
            elif last:  # a comma inside a plain-text value such as a title
                item[last] += "," + part
        for key in ("depends_on", "writes"):
            item[key] = _list(item.get(key, ""))
        if item.get("id"):
            items.append(item)
    return items


def read_policy_forbidden(config_path):
    """Return `policy.forbidden_paths` from .swarmagents.yml ([] when the key is absent)."""
    if not config_path.exists():
        return []
    in_policy, result = False, []
    lines = config_path.read_text(encoding="utf-8").splitlines()
    for i, raw in enumerate(lines):
        line = raw.split(" #")[0].rstrip()
        if re.match(r"policy:\s*$", line):
            in_policy = True
        elif in_policy and line and not line[0].isspace():
            in_policy = False
        elif in_policy and re.match(r"\s+forbidden_paths:", line):
            rest = line.split(":", 1)[1].strip()
            if rest:
                return _list(rest)
            base = len(line) - len(line.lstrip())
            for nxt in lines[i + 1:]:
                m = re.match(r"(\s*)-\s*(.+?)\s*(?:#.*)?$", nxt)
                if not m or len(m.group(1)) < base:  # items may sit at the key's own indent
                    break
                result.append(m.group(2).strip("'\""))
            return result
    return result


def has_policy(config_path):
    return config_path.exists() and any(re.match(r"policy:\s*(?:#.*)?$", ln) for ln in
                                       config_path.read_text(encoding="utf-8").splitlines())


def git(args, cwd):
    proc = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True)
    if proc.returncode:
        _report.cannot_run(f"git {' '.join(args)} failed: {proc.stderr.strip()}")
    return proc.stdout


def changed_from_git(base, cwd):
    root = Path(git(["rev-parse", "--show-toplevel"], cwd).strip())
    names = git(["diff", "--name-only", "--no-renames", base], root).splitlines()
    names += git(["ls-files", "--others", "--exclude-standard"], root).splitlines()
    ignored = git(["ls-files", "--others", "--ignored", "--exclude-standard"], root).splitlines()
    return sorted(set(n for n in names if n)), root, sorted(set(n for n in ignored if n))


def base_time(base, root):
    """Commit time (epoch seconds) of the --base ref."""
    return int(git(["log", "-1", "--format=%ct", base], root).strip() or 0)


def explicit(path, writes, pattern=None):
    """True when the item's writes name this exact path (or the forbidden pattern itself)."""
    return path in writes or (pattern is not None and pattern in writes)


def forbidden_hit(path, forbidden, writes):
    """The first forbidden glob that matches and is not explicitly named by `writes`, else None."""
    for g in forbidden:
        if glob_to_regex(g).match(path) and not explicit(path, writes, g):
            return g
    return None


def check_item(rep, item, files, forbidden):
    writes, bad = item["writes"], 0
    for f in files:
        hit = forbidden_hit(f, forbidden, writes)
        if hit:
            bad += 1
            rep.add("forbidden-path", "fail", f"{f} is a protected path ({hit}) that {item['id']} may not change.",
                    f, f"forbidden by {hit}", idea=IDEA)
        elif not matches(f, writes):
            bad += 1
            rep.add("out-of-scope-write", "fail", f"{item['id']} changed {f}, which is outside its declared writes.",
                    f, "writes: " + ", ".join(writes), idea=IDEA)
    for w in writes:
        if not any(glob_to_regex(w).match(f) for f in files):
            rep.add("scope-unused", "warn", f"{item['id']} declares {w} but nothing there changed; the task may be incomplete.",
                    item["id"], w, idea=IDEA)
    if not bad:
        rep.add("scope-respected", "pass", f"All {len(files)} changed file(s) are inside {item['id']}'s scope.", item["id"], idea=IDEA)


def check_all_active(rep, items, files, forbidden):
    active = [it for it in items if it.get("status") in ACTIVE]
    explicit_writes = [w for it in active for w in it["writes"]]
    bad = 0
    for f in files:
        hit = forbidden_hit(f, forbidden, explicit_writes)
        owners = [it["id"] for it in active if matches(f, it["writes"])]
        if hit:
            bad += 1
            rep.add("forbidden-path", "fail", f"{f} is a protected path ({hit}) that no active item names.", f,
                    f"forbidden by {hit}", idea=IDEA)
        elif not owners:
            bad += 1
            others = [it["id"] + " (" + it.get("status", "?") + ")" for it in items if it not in active and matches(f, it["writes"])]
            note = f" Only {', '.join(others)} declares it." if others else ""
            rep.add("unowned-change", "fail", f"{f} changed but no active or review item owns it.{note}", f, "", idea=IDEA)
    for it in active:
        for w in it["writes"]:
            if not any(glob_to_regex(w).match(f) for f in files):
                rep.add("scope-unused", "warn", f"{it['id']} declares {w} but nothing there changed; the task may be incomplete.",
                        it["id"], w, idea=IDEA)
    if not bad:
        rep.add("scope-respected", "pass", f"All {len(files)} changed file(s) are owned by an active or review item.", "", idea=IDEA)


def main():
    ap = argparse.ArgumentParser(description="Check that a worker's changes stay inside its declared write scope.")
    ap.add_argument("--workgraph", required=True, help="path to workgraph.yml")
    which = ap.add_mutually_exclusive_group(required=True)
    which.add_argument("--item", help="work item id to check")
    which.add_argument("--all-active", action="store_true", help="check every active or review item together")
    src = ap.add_mutually_exclusive_group(required=True)
    src.add_argument("--base", help="git ref to diff against (also lists untracked files)")
    src.add_argument("--files", nargs="+", help="changed files, instead of asking git")
    ap.add_argument("--forbid", action="append", default=[], metavar="GLOB", help="extra forbidden glob (repeatable)")
    _report.base_args(ap, "scope-check-report")
    args = ap.parse_args()

    wg = Path(args.workgraph)
    if not wg.is_file():
        _report.cannot_run(f"work graph not found: {wg}")
    items = parse_workgraph(wg.read_text(encoding="utf-8"))
    if not items:
        _report.cannot_run(f"no work items found in {wg}")
    if args.files:
        files, root, ignored = sorted({f[2:] if f.startswith("./") else f for f in args.files}), Path.cwd(), []
    else:
        files, root, ignored = changed_from_git(args.base, Path.cwd())
        since = base_time(args.base, root)
        ignored = [f for f in ignored if (root / f).exists() and (root / f).stat().st_mtime >= since]
    policy_paths = read_policy_forbidden(root / ".swarmagents.yml")
    forbidden = BUILTIN_FORBIDDEN + policy_paths + args.forbid

    rep = _report.Report("scope_check", args.item or "all active items", quiet=args.quiet)
    if not policy_paths and has_policy(root / ".swarmagents.yml"):
        rep.add("policy-forbidden-paths-unread", "skip", ".swarmagents.yml has a policy: section but no forbidden_paths were read "
                "from it, so only the built-in and --forbid paths are enforced. Check the list is under policy: "
                "as `forbidden_paths:` followed by `- path` lines.", str(root / ".swarmagents.yml"), idea=IDEA)
    if args.all_active:
        check_all_active(rep, items, files, forbidden)
    else:
        item = next((it for it in items if it["id"] == args.item), None)
        if not item:
            _report.cannot_run(f"unknown item {args.item!r}; known ids: {', '.join(it['id'] for it in items)}")
        check_item(rep, item, files, forbidden)
    named = [w for it in items if (it["id"] == args.item or it.get("status") in ACTIVE) for w in it["writes"]]
    for f in ignored:
        hit = forbidden_hit(f, forbidden, named)
        if hit:
            rep.add("forbidden-path-ignored-file", "warn", f"{f} matches the protected pattern {hit}, exists and is ignored by git. "
                    "Git cannot show whether the worker changed it, so a person must look.", f, f"forbidden by {hit}", idea=IDEA)
    sys.exit(rep.finish(args.out, args.strict))


if __name__ == "__main__":
    main()
