#!/usr/bin/env python3
"""Tell a user whether their swarmagents setup works, and how to fix what does not (check-results v1).

Each finding carries the exact command that fixes it in its message.

  python-too-old        fail  Python is older than 3.9
  git-missing           warn  git is not on PATH
  skill-not-installed   warn  no swarmagents skill in .claude/skills, ~/.claude/skills or a plugin cache
  config-missing        warn  no .swarmagents.yml in the project
  config-invalid        fail  .swarmagents.yml does not pass tools/validate_config.py
  playwright-missing    warn  Playwright is not importable: browser checks will not run
  browser-missing       warn  Playwright is installed but Chromium cannot be launched
  optional-tool-missing skip  pip-audit or npm is absent: the dependency audit will skip those ecosystems
  script-broken         fail  a skills/swarmagents/scripts/*.py file does not compile

Does NOT cover: whether the model ids in your config exist on your platform
(the tool cannot know them), whether the skill is the current version, or
network and login state. Scripts are compiled with py_compile, never run, so
a script that compiles but fails at run time is not caught here.

`--init` is the setup wizard: it writes a .swarmagents.yml with the documented
defaults when none exists, asks three plain questions when stdin is a terminal
(Enter keeps the default), and never overwrites an existing file. Model ids stay
null: the orchestrator fills them in from the models your platform offers.

Usage:
  python3 tools/doctor.py                 # check the current directory
  python3 tools/doctor.py path/to/project --init
  python3 tools/doctor.py --init --yes    # write defaults, ask nothing
  Flags: -o/--out DIR (default doctor-report), --strict, --quiet.
"""
import argparse
import importlib
import os
import py_compile
import shutil
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "skills" / "swarmagents" / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import _report  # noqa: E402
import validate_config  # noqa: E402

REPO = Path(__file__).resolve().parent.parent
MIN_PYTHON = (3, 9)
OPTIONAL_TOOLS = {
    "pip-audit": "pip install pip-audit",
    "npm": "install Node.js from https://nodejs.org (it ships npm)",
}
PLUGIN_GLOBS = ("plugins/cache/*/*/*/skills/swarmagents/SKILL.md",
                "plugins/cache/*/*/skills/swarmagents/SKILL.md")

CONFIG_TEMPLATE = """\
# Written by `python3 tools/doctor.py --init`. Every key is optional; see
# .swarmagents.example.yml and skills/swarmagents/SKILL.md for what each one does.
models:
  # Left null on purpose: the orchestrator fills these in from the models your
  # platform actually offers on its first run. This tool cannot know them.
  orchestrator: null
  product_requirements: null
  frontend: null
  backend: null
  database_integration: null
  tester_qa: null
  code_reviewer: null
  deployment: null

execution:
  mode: auto
  optimize_for: {optimize_for}
  prefer_fresh_workers: true
  allow_inherited_forks: false
  max_active_workers: auto
  max_worker_launches: auto
  max_repair_rounds: auto

cost_reporting:
  enabled: true
  currency: USD
  token_budget: {token_budget}
  cost_budget: null
  checkpoints_percent: [50, 80, 100]
  on_budget_exhausted: {on_budget_exhausted}
  rates: {{}}

policy:
  forbidden_paths: []
  required_checks: []
  require_named_approval: true   # not disableable
  max_files_per_item: null
"""

# (question, config key, default, allowed answers or None for a number)
QUESTIONS = (
    ("Optimize for cost, speed, quality, balanced or budget?", "optimize_for", "balanced",
     sorted(validate_config.OPTIMIZE)),
    ("Token budget for a run (a number, or Enter for no ceiling)?", "token_budget", "null", None),
    ("When the budget runs out: ask or hard-stop?", "on_budget_exhausted", "ask",
     sorted(validate_config.ON_EXHAUSTED)),
)


def check_python(rep, version=None):
    version = tuple(version or sys.version_info[:3])
    if version < MIN_PYTHON:
        rep.add("python-too-old", "fail",
                f"Python {'.'.join(map(str, version[:3]))} is too old; swarmagents tools need "
                f"{'.'.join(map(str, MIN_PYTHON))} or newer. Fix: install Python 3.9+ "
                "(https://www.python.org/downloads/) and run these tools with `python3`.", idea=51)
    else:
        rep.add("python-version", "pass", f"Python {'.'.join(map(str, version[:3]))} is new enough", idea=51)


def check_git(rep):
    if shutil.which("git"):
        rep.add("git-present", "pass", "git is available", idea=51)
    else:
        rep.add("git-missing", "warn",
                "git was not found on PATH, so branches, diffs and delivery packages will not work. "
                "Fix: macOS `xcode-select --install`; Debian/Ubuntu `sudo apt install git`; "
                "Windows https://git-scm.com/download/win", idea=51)


def find_skill(project):
    """Return the first place an agent can find the skill, or None."""
    home = Path.home()
    candidates = [project / ".claude" / "skills" / "swarmagents" / "SKILL.md",
                  home / ".claude" / "skills" / "swarmagents" / "SKILL.md",
                  project / "skills" / "swarmagents" / "SKILL.md"]  # a source checkout of swarmagents
    for pattern in PLUGIN_GLOBS:
        candidates += sorted((home / ".claude").glob(pattern))
    return next((c.parent for c in candidates if c.is_file()), None)


def check_skill(rep, skill_dir):
    if skill_dir:
        rep.add("skill-installed", "pass", f"the swarmagents skill is at {skill_dir}", idea=51)
    else:
        rep.add("skill-not-installed", "warn",
                "no swarmagents skill was found in .claude/skills, ~/.claude/skills or a plugin cache, "
                "so an agent cannot load it. Fix: run `/plugin marketplace add SaiSamardh7/swarmagents` "
                "then `/plugin install swarmagents@swarmagents` inside Claude Code.", idea=51)


def check_config(rep, project):
    path = project / ".swarmagents.yml"
    if not path.is_file():
        rep.add("config-missing", "warn",
                "no .swarmagents.yml in this project, so defaults apply. "
                f"Fix: `python3 {REPO / 'tools' / 'doctor.py'} {project} --init` "
                "(or let the skill write it on its first run).", path, idea=99)
        return
    errors = validate_config.validate(path)
    if errors:
        rep.add("config-invalid", "fail",
                f".swarmagents.yml has {len(errors)} problem(s); first: {errors[0]}. "
                f"Fix: edit the file, then run `python3 {REPO / 'tools' / 'validate_config.py'} {path}` "
                "until it prints OK.", path, "\n".join(errors), idea=99)
    else:
        rep.add("config-valid", "pass", ".swarmagents.yml is valid", path, idea=99)


def check_browser(rep, import_module=importlib.import_module, launch=None):
    try:
        import_module("playwright.sync_api")
    except ImportError:
        rep.add("playwright-missing", "warn",
                "Playwright is not importable, so the browser checks (click, layout, accessibility) "
                "will not run. Fix: `pip install playwright && python3 -m playwright install chromium`",
                idea=51)
        rep.add("browser-missing", "skip", "not tried: Playwright must be installed first", idea=51)
        return
    rep.add("playwright-present", "pass", "Playwright is importable", idea=51)
    try:
        (launch or _launch_chromium)()
        rep.add("browser-present", "pass", "Chromium launches", idea=51)
    except Exception as err:  # any launch failure means the browser checks cannot run
        rep.add("browser-missing", "warn",
                "Chromium could not be launched, so the browser checks will not run. "
                "Fix: `python3 -m playwright install chromium`",
                evidence=str(err).strip().splitlines()[0] if str(err).strip() else "", idea=51)


def _launch_chromium():
    from playwright.sync_api import sync_playwright
    with sync_playwright() as pw:
        try:
            pw.chromium.launch().close()
        except Exception:
            pw.chromium.launch(channel="chrome").close()  # an installed Chrome also works


def check_optional_tools(rep):
    for tool, fix in OPTIONAL_TOOLS.items():
        if shutil.which(tool):
            rep.add("optional-tool-present", "pass", f"{tool} is available", idea=51)
        else:
            rep.add("optional-tool-missing", "skip",
                    f"{tool} is not installed; the dependency audit will skip what needs it. Fix: {fix}",
                    idea=51)


def scripts_dir(project, skill_dir):
    for base in (project / "skills" / "swarmagents", skill_dir, REPO / "skills" / "swarmagents"):
        if base and (Path(base) / "scripts").is_dir():
            return Path(base) / "scripts"
    return None


def check_scripts(rep, directory):
    if directory is None:
        rep.add("script-broken", "skip", "no skills/swarmagents/scripts directory found to check", idea=51)
        return
    broken = 0
    files = sorted(directory.glob("*.py"))
    with tempfile.TemporaryDirectory() as tmp:
        for n, script in enumerate(files):
            try:
                py_compile.compile(str(script), cfile=str(Path(tmp) / f"{n}.pyc"), doraise=True)
            except py_compile.PyCompileError as err:
                broken += 1
                rep.add("script-broken", "fail",
                        f"{script.name} does not compile: {str(err.msg).strip().splitlines()[-1]}. "
                        "Fix: reinstall the skill (`/plugin install swarmagents@swarmagents`) or "
                        f"restore the file with `git checkout -- {script}`.", script, idea=51)
    if not broken:
        rep.add("scripts-compile", "pass", f"all {len(files)} check scripts compile", directory, idea=51)


def init_config(project, answers=None, interactive=False, ask=input):
    """Write .swarmagents.yml with defaults. Returns (written, message).
    Never overwrites and never follows a link: any existing path, even a dangling symlink, is refused."""
    path = project / ".swarmagents.yml"
    if os.path.lexists(path):
        return False, f"{path} already exists; left untouched"
    values = {key: default for _, key, default, _ in QUESTIONS}
    values.update(answers or {})
    if interactive:
        for question, key, default, allowed in QUESTIONS:
            reply = ask(f"{question} [{default}] ").strip()
            if not reply:
                continue
            ok = reply in allowed if allowed else (reply.isdigit() and int(reply) > 0)
            if ok:
                values[key] = reply
            else:
                print(f"  '{reply}' is not valid here; keeping {default}")
    try:
        with open(path, "x", encoding="utf-8") as handle:  # exclusive: fails if anything appeared meanwhile
            handle.write(CONFIG_TEMPLATE.format(**values))
    except FileExistsError:
        return False, f"{path} already exists; left untouched"
    return True, f"wrote {path}"


def main():
    ap = argparse.ArgumentParser(description="Check that swarmagents is installed and configured.")
    ap.add_argument("project", nargs="?", default=".", help="project directory (default: .)")
    ap.add_argument("--init", action="store_true", help="write a starter .swarmagents.yml when none exists")
    ap.add_argument("--yes", action="store_true", help="with --init, write the defaults without asking")
    _report.base_args(ap, "doctor-report")
    args = ap.parse_args()
    project = Path(args.project).resolve()
    if not project.is_dir():
        _report.cannot_run(f"not a directory: {args.project}")

    rep = _report.Report("doctor", project, quiet=True)  # printed below with the full fix text
    if args.init:
        written, message = init_config(project, interactive=sys.stdin.isatty() and not args.yes)
        rep.add("config-init", "pass" if written else "skip", message, project / ".swarmagents.yml", idea=99)
    skill = find_skill(project)
    check_python(rep)
    check_git(rep)
    check_skill(rep, skill)
    check_config(rep, project)
    check_browser(rep)
    check_optional_tools(rep)
    check_scripts(rep, scripts_dir(project, skill))
    if not args.quiet:
        for f in rep.findings:
            if f["status"] != "pass":
                print(f"{f['status'].upper():<5} {f['check']}: {f['message']}")
    sys.exit(rep.finish(args.out, args.strict))


if __name__ == "__main__":
    main()
