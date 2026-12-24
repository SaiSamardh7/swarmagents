#!/usr/bin/env python3
"""Audit a project's dependencies for known vulnerabilities and loose pins.

Looks for requirements*.txt, pyproject.toml, package.json and package-lock.json
in the project directory (idea 64).

Checks:
  vulnerable-dependency  fail   pip-audit or npm audit reports a known advisory
                                (npm: high/critical fail, moderate/low warn).
                                Says the package, installed version, advisory id
                                and the fixed version.
  audit-not-run          skip   the audit tool is missing or failed. Says which
                                tool and the command that installs it. An audit
                                that did not run is never reported as clean.
  unpinned-dependency    warn   a requirement with no version, or a package.json
                                range of * or latest.
  no-lockfile            warn   package.json without a lock file.
  version-range-no-lockfile
                         warn   a requirement given as a range (>=, ~=, >, <, a
                                wildcard; ^ ~ or x in package.json) with no lock
                                file beside it, so the installed version drifts.
                                Ranges are fine, and not reported, when a lock
                                file (uv.lock, poetry.lock, Pipfile.lock,
                                pdm.lock, package-lock.json, ...) is present.

Needs `pip-audit` (pip install pip-audit) and `npm` (comes with Node.js) for the
vulnerability lookups; both query the network. Standard library only.

Does NOT cover: Poetry/Pipenv/yarn/pnpm lock files, transitive Python
dependencies that no requirements file lists, licences, or outdated-but-safe
packages.

Usage:
    python3 scripts/dep_audit.py                 # audit the current directory
    python3 scripts/dep_audit.py path/to/project --strict
"""
import argparse
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _report  # noqa: E402

IDEA = 64
NPM_FAIL = ("high", "critical")
NODE_LOCKS = ("package-lock.json", "yarn.lock", "pnpm-lock.yaml", "npm-shrinkwrap.json")
LOOSE = {"*", "latest", "x", ""}
PY_LOCKS = ("uv.lock", "poetry.lock", "Pipfile.lock", "pdm.lock")
NODE_RANGE = re.compile(r"^[\^~<>]|\|\||\s-\s|(^|\.)[xX*]($|\.)")
REQ_NAME = re.compile(r"^\s*([A-Za-z0-9][A-Za-z0-9._-]*)(\[[^\]]*\])?\s*(.*)$")


def run_tool(cmd, cwd):
    """Run an audit tool; returns (parsed JSON or None, stderr tail). Exit codes are ignored
    because both tools exit non-zero when they find something."""
    try:
        proc = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, timeout=300)
    except (OSError, subprocess.TimeoutExpired) as err:
        return None, str(err)
    try:
        data = json.loads(proc.stdout)
    except ValueError:
        data = None
    if isinstance(data, (dict, list)):
        return data, ""
    return None, (proc.stderr or proc.stdout).strip()[-200:]


def not_run(rep, tool, install, why=""):
    if why:
        msg = f"{tool} ran but gave no usable results, so the audit did not complete: {why}. Install or update it with: {install}"
    else:
        msg = f"{tool} is not installed, so the audit did not run. Install it with: {install}"
    rep.add("audit-not-run", "skip", msg, tool, idea=IDEA)


def check_requirement(rep, line, where, locked=True):
    """Warn when a requirement line carries no version specifier at all, or (no lock file) a range."""
    spec = line.split("#")[0].split(";")[0].strip()
    if not spec or spec.startswith(("-", ".", "/")) or "://" in spec or " @ " in spec:
        return
    m = REQ_NAME.match(spec)
    if m and not re.search(r"[=<>~!]", m.group(3)):
        rep.add("unpinned-dependency", "warn", f"{m.group(1)} has no version pin, so any release will install. "
                f"Pin it, for example {m.group(1)}==<current version>.", where, spec, idea=IDEA)
    elif m and not locked and re.search(r"[<>~!]|==.*\*", m.group(3)):
        rep.add("version-range-no-lockfile", "warn", f"{m.group(1)} is given as a range ({m.group(3).strip()}) and there is "
                f"no lock file, so the installed version can change between installs. Pin it with "
                f"{m.group(1)}==<current version> or commit a lock file.", where, spec, idea=IDEA)


def python_audit(rep, root, reqs):
    exe = shutil.which("pip-audit")
    if not exe:
        return not_run(rep, "pip-audit", "pip install pip-audit")
    runs = [[exe, "-f", "json", "-r", str(r)] for r in reqs] or [[exe, "-f", "json", str(root)]]
    found, completed = 0, True
    for cmd in runs:
        data, err = run_tool(cmd, root)
        if data is None:
            completed = False
            not_run(rep, "pip-audit", "pip install pip-audit", err or "empty output")
            continue
        deps = data.get("dependencies", []) if isinstance(data, dict) else data
        for dep in deps:
            for v in dep.get("vulns", []):
                found += 1
                fix = ", ".join(v.get("fix_versions") or []) or "none released yet"
                rep.add("vulnerable-dependency", "fail",
                        f"{dep['name']} {dep.get('version', '?')} has advisory {v['id']}. Fixed in: {fix}.",
                        cmd[-1] if "-r" in cmd else "pyproject.toml", f"{dep['name']}=={dep.get('version', '?')} {v['id']}", idea=IDEA)
    if completed and not found:
        rep.add("python-dependencies", "pass", "pip-audit found no known vulnerabilities.", idea=IDEA)


def advisory_id(via):
    url = via.get("url", "")
    return url.rsplit("/", 1)[-1] if url else str(via.get("source", "unknown advisory"))


def node_audit(rep, root):
    exe = shutil.which("npm")
    if not exe:
        return not_run(rep, "npm", "install Node.js from https://nodejs.org (it includes npm)")
    data, err = run_tool([exe, "audit", "--json"], root)
    if not isinstance(data, dict) or "vulnerabilities" not in data:
        reason = err or (data.get("error", {}).get("summary") if isinstance(data, dict) else None) or "unexpected output"
        return not_run(rep, "npm", "install Node.js from https://nodejs.org (it includes npm)", reason)
    try:
        packages = json.loads((root / "package-lock.json").read_text(encoding="utf-8")).get("packages", {})
    except (OSError, ValueError):
        packages = {}
    for name, v in sorted(data["vulnerabilities"].items()):
        sev = v.get("severity", "low")
        advisories = [advisory_id(x) for x in v.get("via", []) if isinstance(x, dict)] or ["via " + ", ".join(map(str, v.get("via", [])))]
        fix = v.get("fixAvailable")
        fixed = (f"{fix['name']}@{fix['version']}" if isinstance(fix, dict) else "an update is available (npm audit fix)" if fix else "no fix released yet")
        installed = packages.get(f"node_modules/{name}", {}).get("version", "unknown version")
        rep.add("vulnerable-dependency", "fail" if sev in NPM_FAIL else "warn",
                f"{name} {installed} has a {sev} advisory ({', '.join(advisories)}). Fix: {fixed}.",
                "package-lock.json", f"{name} {installed} {sev}", idea=IDEA)
    if not data["vulnerabilities"]:
        rep.add("node-dependencies", "pass", "npm audit found no known vulnerabilities.", idea=IDEA)


def main():
    ap = argparse.ArgumentParser(description="Audit dependencies for known vulnerabilities and loose pins.")
    ap.add_argument("project", nargs="?", default=".", help="project directory (default: current)")
    _report.base_args(ap, "dep-audit-report")
    args = ap.parse_args()
    root = Path(args.project).resolve()  # once, so cwd=root and -r paths never double up
    if not root.is_dir():
        _report.cannot_run(f"not a directory: {args.project}")
    rep = _report.Report("dep_audit", args.project, quiet=args.quiet)

    reqs = sorted(root.glob("requirements*.txt"))
    pyproject, pkg, lock = root / "pyproject.toml", root / "package.json", root / "package-lock.json"
    if not (reqs or pyproject.exists() or pkg.exists() or lock.exists()):
        rep.add("no-manifests", "skip", "No requirements*.txt, pyproject.toml or package.json found, so nothing was audited.", idea=IDEA)

    py_locked = any((root / n).exists() for n in PY_LOCKS)
    for r in reqs:
        for n, line in enumerate(r.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
            check_requirement(rep, line, f"{r.name}:{n}", py_locked)
    if pyproject.exists():
        block = re.search(r"(?m)^dependencies\s*=\s*\[(.*?)\]", pyproject.read_text(encoding="utf-8", errors="replace"), re.S)
        for dep in re.findall(r"[\"']([^\"']+)[\"']", block.group(1) if block else ""):
            check_requirement(rep, dep, "pyproject.toml", py_locked)
    if reqs or pyproject.exists():
        python_audit(rep, root, reqs)

    if pkg.exists():
        try:
            manifest = json.loads(pkg.read_text(encoding="utf-8"))
        except ValueError:
            manifest = {}
            rep.add("package-json-unreadable", "skip", "package.json is not valid JSON, so its versions were not checked.", "package.json", idea=IDEA)
        node_locked = any((root / n).exists() for n in NODE_LOCKS)
        for section in ("dependencies", "devDependencies", "optionalDependencies"):
            for name, rng in (manifest.get(section) or {}).items():
                if not node_locked and ":" not in str(rng) and str(rng).strip() not in LOOSE and NODE_RANGE.search(str(rng).strip()):
                    rep.add("version-range-no-lockfile", "warn", f"{name} is given as the range '{rng}' in package.json and "
                            "there is no lock file, so the installed version can change between installs. "
                            "Run `npm install` and commit package-lock.json.", "package.json", f"{name}: {rng}", idea=IDEA)
                if str(rng).strip() in LOOSE:
                    rep.add("unpinned-dependency", "warn", f"{name} accepts '{rng}' in package.json, so any release will install. "
                            "Use a specific version or a caret range.", "package.json", f"{name}: {rng}", idea=IDEA)
        if not any((root / n).exists() for n in NODE_LOCKS):
            rep.add("no-lockfile", "warn", "package.json has no lock file, so installs are not reproducible. "
                    "Run `npm install` and commit package-lock.json.", "package.json", idea=IDEA)
    if lock.exists():
        node_audit(rep, root)
    elif pkg.exists():
        rep.add("audit-not-run", "skip", "npm audit needs package-lock.json, so the audit did not run. "
                "Create one with: npm install --package-lock-only", "npm", idea=IDEA)
    sys.exit(rep.finish(args.out, args.strict))


if __name__ == "__main__":
    main()
