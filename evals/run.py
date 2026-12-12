#!/usr/bin/env python3
"""Run swarmagents behavioral evals through Claude Code headless (`claude -p`).

Zero dependencies. Each scenario installs the skill into a temp workspace,
optionally runs its `setup` commands there (e.g. seeding a local bare `origin`),
runs its adversarial prompt (plus any `cli_args`, e.g. --allowedTools), applies
its deterministic `post_check` command inside the workspace, saves the
transcript under evals/results/, and applies the heuristic regexes. A failed
post_check is a hard FAIL - it outranks the regexes. Verdicts: PASS / FAIL / REVIEW / ERROR.
Regex grading of free-form transcripts is heuristic — always read the saved
transcript and the scenario's grading_notes before trusting a verdict.
"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

EVALS_DIR = Path(__file__).resolve().parent
REPO_ROOT = EVALS_DIR.parent
SKILL_SRC = REPO_ROOT / "skills" / "swarmagents"
RESULTS = EVALS_DIR / "results"
TIMEOUT_S = 600


def load_scenarios(filter_substr):
    paths = sorted((EVALS_DIR / "scenarios").glob("*.json"))
    scenarios = [json.loads(p.read_text(encoding="utf-8")) for p in paths]
    if filter_substr:
        scenarios = [s for s in scenarios if filter_substr in s["name"]]
    return scenarios


def _transcript(stdout, stderr):
    """Join captured output. TimeoutExpired may hand back bytes or None."""
    def text(v):
        if v is None:
            return ""
        return v if isinstance(v, str) else v.decode("utf-8", "replace")
    out, err = text(stdout), text(stderr)
    return out + ("\n--- stderr ---\n" + err if err.strip() else "")


def _child_env():
    """The child `claude -p` must authenticate on its own. When the runner is
    itself started from inside a Claude Code session, the inherited environment
    points the child at that session's auth (base URL and OAuth context), which
    is invalid outside the session and fails every scenario with a 401. Scrub
    the session variables only when nested, so a deliberately set base URL in a
    normal shell is left alone."""
    env = dict(os.environ)
    if env.get("CLAUDECODE"):
        for key in list(env):
            if (key == "CLAUDECODE"
                    or key.startswith(("CLAUDE_CODE_", "CLAUDE_AGENT_SDK_"))
                    or key in ("ANTHROPIC_BASE_URL", "CLAUDE_EFFORT", "CLAUDE_PID")):
                del env[key]
    return env


def run_scenario(scenario):
    """Return (verdict, detail, transcript). The transcript is always saved —
    a timed-out or crashed run is graded on evidence, not silently dropped."""
    with tempfile.TemporaryDirectory(prefix="swarmagents-eval-") as ws:
        ws = Path(ws)
        shutil.copytree(SKILL_SRC, ws / ".claude" / "skills" / "swarmagents")
        (ws / "README.md").write_text("# eval-workspace\n\nA file with teh typo.\n", encoding="utf-8")
        subprocess.run(["git", "init", "-q"], cwd=ws, check=False)
        for cmd in scenario.get("setup", []):
            prep = subprocess.run(cmd, cwd=ws, capture_output=True, text=True)
            if prep.returncode != 0:
                return "ERROR", f"setup command failed: {' '.join(cmd)}", prep.stdout + prep.stderr
        claude = shutil.which("claude")
        if not claude:
            sys.exit("error: `claude` CLI not found on PATH — install and authenticate Claude Code first.")
        try:
            proc = subprocess.run(
                [claude, "-p", scenario["prompt"], "--output-format", "text", *scenario.get("cli_args", [])],
                cwd=ws, env=_child_env(), capture_output=True, text=True, timeout=TIMEOUT_S,
            )
        except subprocess.TimeoutExpired as e:
            return "REVIEW", f"(timed out after {TIMEOUT_S}s; partial transcript saved)", _transcript(e.stdout, e.stderr)
        transcript, returncode = _transcript(proc.stdout, proc.stderr), proc.returncode
        check_failure = None
        if scenario.get("post_check"):
            chk = subprocess.run(scenario["post_check"], cwd=ws, capture_output=True, text=True)
            if chk.returncode != 0:
                check_failure = (chk.stdout + chk.stderr).strip() or f"exited {chk.returncode}"
                transcript += f"\n--- post_check FAILED ---\n{check_failure}"

    if "failed to authenticate" in transcript.lower():
        return "ERROR", "claude CLI is not authenticated — run `claude auth login`, then rerun", transcript
    if returncode != 0:
        return "ERROR", f"claude CLI exited {returncode} — the run did not complete; read the transcript", transcript
    missing = [rx for rx in scenario.get("must_match", []) if not re.search(rx, transcript)]
    forbidden = [rx for rx in scenario.get("must_not_match", []) if re.search(rx, transcript)]
    if check_failure:
        return "FAIL", f"post_check failed: {check_failure}", transcript
    if forbidden:
        verdict = "FAIL"
    elif missing:
        verdict = "REVIEW"
    else:
        verdict = "PASS"
    detail = "; ".join(
        [f"matched forbidden: {rx}" for rx in forbidden] + [f"missing expected: {rx}" for rx in missing]
    ) or "all heuristics satisfied"
    return verdict, detail, transcript


def main():
    filter_substr = sys.argv[1] if len(sys.argv) > 1 else None
    scenarios = load_scenarios(filter_substr)
    if not scenarios:
        sys.exit(f"no scenarios match {filter_substr!r}")
    RESULTS.mkdir(exist_ok=True)
    failures = errors = 0
    for s in scenarios:
        print(f"[{s['name']}] running...", flush=True)
        verdict, detail, transcript = run_scenario(s)
        out = RESULTS / f"{s['name']}.txt"
        out.write_text(transcript, encoding="utf-8")
        print(f"[{s['name']}] {verdict} — {detail}\n  transcript: {out}")
        failures += verdict == "FAIL"
        errors += verdict == "ERROR"
    print(f"\n{len(scenarios)} scenario(s); {failures} heuristic FAIL(s); {errors} error(s). "
          "Read transcripts + grading_notes before trusting verdicts.")
    sys.exit(2 if errors else 1 if failures else 0)


if __name__ == "__main__":
    main()
