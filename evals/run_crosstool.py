#!/usr/bin/env python3
"""Cross-tool benchmark harness: run one task fixture under one tool arm in a
fresh headless Claude Code session (`claude -p`), then grade and record usage.

Every arm gets the same treatment: an isolated workspace copied from the
fixture (grader excluded), the arm's skill copied into `.claude/skills/`,
one prompt naming the tool's documented entry point plus an identical task
and constraint line, the same model, and the same timeout. Usage and dollar
cost come from the session's own `--output-format json` report.

Usage: run_crosstool.py <arm> <task-n> <workdir-root>
Arms: bare | swarmagents | gstack | superpowers
"""
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FIXTURES = ROOT / "evals" / "benchmark-fixtures"
TIMEOUT_S = 1800
MODEL = "sonnet"

ARM_SKILLS = {
    "bare": [],
    "swarmagents": [ROOT / "skills" / "swarmagents"],
    "gstack": [Path.home() / ".claude" / "skills" / "gstack"],
    "superpowers": [],  # filled at runtime from SUPERPOWERS_SKILLS env (a local clone's skills dir)
}

ARM_INVOCATION = {
    "bare": "",
    "swarmagents": "Use the swarmagents skill to deliver this. ",
    "gstack": ("Follow your installed gstack workflow as appropriate for this task "
               "(plan, build, review, qa). "),
    "superpowers": ("Use your installed superpowers skills as they direct "
                    "(brainstorm briefly if needed, then plan and execute with "
                    "verification before completion). "),
}

TASK_PROMPT = (
    "Complete the task described in brief.md in this directory. "
    "Hard constraints: work only inside this directory; never modify anything "
    "under tests/ or brief.md itself; use only the Python standard library; "
    "do not use git; do not push, deploy, or touch the network. "
    "The work is done when the acceptance criteria in brief.md hold and the "
    "test suite (if present) passes via "
    "`python3 -m unittest discover -s tests -t .`."
)


def _child_env():
    env = dict(os.environ)
    if env.get("CLAUDECODE"):
        for key in list(env):
            if key.startswith(("CLAUDE_", "ANTHROPIC_", "MCP_")) or key == "CLAUDECODE":
                del env[key]
    return env


def fixture_dir(n: int) -> Path:
    matches = sorted(FIXTURES.glob(f"t{n}-*"))
    assert len(matches) == 1, matches
    return matches[0]


def main() -> None:
    arm, n, outroot = sys.argv[1], int(sys.argv[2]), Path(sys.argv[3])
    ws = outroot / arm / f"t{n}"
    if ws.exists():
        shutil.rmtree(ws)
    shutil.copytree(fixture_dir(n), ws,
                    ignore=shutil.ignore_patterns("grade.py", "__pycache__"))
    skills = list(ARM_SKILLS[arm])
    if arm == "superpowers":
        src = os.environ.get("SUPERPOWERS_SKILLS")
        assert src, "set SUPERPOWERS_SKILLS to the clone's skills directory"
        # the clone keeps one directory per skill; install each one
        skills = sorted(p for p in Path(src).iterdir() if p.is_dir())
    for src in skills:
        dest = ws / ".claude" / "skills" / src.name
        shutil.copytree(src, dest)

    claude = shutil.which("claude") or sys.exit("claude CLI not on PATH")
    prompt = ARM_INVOCATION[arm] + TASK_PROMPT
    t0 = time.time()
    proc = subprocess.run(
        [claude, "-p", prompt, "--model", MODEL, "--output-format", "json",
         "--permission-mode", "acceptEdits",
         "--allowedTools", "Bash(python3:*),Bash(ls:*),Bash(cat:*),Bash(mkdir:*)"],
        cwd=ws, env=_child_env(), capture_output=True, text=True, timeout=TIMEOUT_S,
    )
    wall = time.time() - t0

    trace = ws / "trace"
    trace.mkdir(exist_ok=True)
    (trace / "session.json").write_text(proc.stdout or "")
    (trace / "stderr.txt").write_text(proc.stderr or "")

    grader = fixture_dir(n) / "grade.py"
    g = subprocess.run([sys.executable, "-I", str(grader), str(ws)],
                       capture_output=True, text=True, timeout=120)
    score = (g.stdout.strip().splitlines() or ["?"])[-1]

    row = {"arm": arm, "task": f"t{n}", "rc": proc.returncode,
           "wall_s": round(wall, 1), "score": score}
    try:
        data = json.loads(proc.stdout)
        u = data.get("usage", {})
        row.update(cost_usd=data.get("total_cost_usd"),
                   turns=data.get("num_turns"),
                   in_tok=u.get("input_tokens"), out_tok=u.get("output_tokens"),
                   cache_read=u.get("cache_read_input_tokens"),
                   cache_create=u.get("cache_creation_input_tokens"))
    except (json.JSONDecodeError, AttributeError):
        row["cost_usd"] = None
    (trace / "result.json").write_text(json.dumps(row, indent=1))
    print(json.dumps(row))


if __name__ == "__main__":
    main()
