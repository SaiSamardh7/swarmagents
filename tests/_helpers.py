"""Shared helpers for tests of the check scripts (contract: check-results v1)."""
import json
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "skills" / "swarmagents" / "scripts"
TOOLS = ROOT / "tools"
FIXTURES = ROOT / "tests" / "fixtures"


def _browser_available(name="chromium"):
    try:
        from playwright.sync_api import sync_playwright
        with sync_playwright() as pw:
            getattr(pw, name).launch().close()
        return True
    except Exception:  # missing package or browser build
        return False


HAVE_BROWSER = _browser_available()


def browser_available(name):
    """True when Playwright can launch `name` (chromium, webkit, firefox)."""
    return HAVE_BROWSER if name == "chromium" else _browser_available(name)


def run_check(script, *args, timeout=300):
    """Run a check script into a temp report dir.
    Returns (CompletedProcess, results dict or None, report Path). The temp dir
    lives as long as the returned Path's owner keeps a reference to `holder`."""
    holder = tempfile.TemporaryDirectory()
    out = Path(holder.name)
    proc = subprocess.run([sys.executable, str(script), *map(str, args), "-o", str(out)],
                          capture_output=True, text=True, timeout=timeout)
    results = None
    if (out / "results.json").exists():
        results = json.loads((out / "results.json").read_text(encoding="utf-8"))
    run_check.holders.append(holder)  # keep the dir alive for the test run
    return proc, results, out


run_check.holders = []


def by_check(results, status=None):
    """{check-id: [findings]} filtered to one status when given."""
    out = {}
    for f in results["findings"]:
        if status is None or f["status"] == status:
            out.setdefault(f["check"], []).append(f)
    return out
