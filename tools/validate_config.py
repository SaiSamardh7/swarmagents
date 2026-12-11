#!/usr/bin/env python3
"""Validate a project's .swarmagents.yml against the schema in SKILL.md.

Zero dependencies: parses the flat two-level mapping the skill writes (plus the
nested `rates:` block, whose per-model entries are accepted without deep
validation). Exit 0 when valid, 1 when invalid or missing.

Usage: python3 tools/validate_config.py [path-to-.swarmagents.yml]
"""
import re
import sys
from pathlib import Path

MODEL_ROLES = {
    "orchestrator", "product_requirements", "frontend", "backend",
    "database_integration", "tester_qa", "code_reviewer", "deployment",
}
MODES = {"auto", "direct", "solo", "lean", "full", "persistent"}
OPTIMIZE = {"cost", "speed", "quality", "balanced", "budget"}
ON_EXHAUSTED = {"ask", "hard-stop"}
BOOLS = {"true", "false"}


def strip_comment(value):
    # an inline comment needs whitespace before '#'; a leading '#' is a bare comment
    return re.split(r"\s+#", value, 1)[0].strip()


def is_int(value, minimum=1):
    return value.isdigit() and int(value) >= minimum


def is_number(value):
    return bool(re.fullmatch(r"\d+(\.\d+)?", value))


def check_scalar(section, key, value, errors, line_no):
    def err(msg):
        errors.append(f"line {line_no}: {section}.{key}: {msg}")

    if section == "models":
        if key not in MODEL_ROLES:
            err(f"unknown role (allowed: {', '.join(sorted(MODEL_ROLES))})")
        elif not value:
            err("empty value (use null for 'not chosen yet')")
    elif section == "execution":
        if key == "mode":
            if value not in MODES:
                err(f"must be one of {'|'.join(sorted(MODES))}")
        elif key == "optimize_for":
            if value not in OPTIMIZE:
                err(f"must be one of {'|'.join(sorted(OPTIMIZE))}")
        elif key in ("prefer_fresh_workers", "allow_inherited_forks"):
            if value not in BOOLS:
                err("must be true or false")
        elif key in ("max_active_workers", "max_worker_launches", "max_repair_rounds"):
            if value != "auto" and not is_int(value):
                err("must be auto or a positive integer")
        else:
            err("unknown key")
    elif section == "cost_reporting":
        if key == "enabled":
            if value not in BOOLS:
                err("must be true or false")
        elif key == "currency":
            if not re.fullmatch(r"[A-Za-z]{3,}", value):
                err("must be a currency code such as USD")
        elif key in ("token_budget", "cost_budget"):
            if value != "null" and not is_number(value):
                err("must be null or a number")
        elif key == "checkpoints_percent":
            m = re.fullmatch(r"\[([0-9,\s]*)\]", value)
            parts = [p.strip() for p in m.group(1).split(",")] if m else None
            ints = [int(p) for p in parts] if parts and all(p.isdigit() for p in parts) else None
            if ints is None or not ints or ints != sorted(set(ints)) or not all(1 <= i <= 100 for i in ints):
                err("must be an ascending list of percentages, e.g. [50, 80, 100]")
        elif key == "on_budget_exhausted":
            if value not in ON_EXHAUSTED:
                err("must be ask or hard-stop")
        elif key == "rates":
            if value and value != "{}":
                err("must be {} or a nested mapping keyed by runtime model id")
        else:
            err("unknown key")


def validate(path):
    errors = []
    section = None
    in_rates = False
    for line_no, raw in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not raw.strip() or raw.lstrip().startswith("#"):
            continue
        top = re.match(r"^([A-Za-z_]+):\s*(.*)$", raw)
        indented = re.match(r"^(\s+)([A-Za-z0-9._\-/]+):\s*(.*)$", raw)
        if top:
            section, value = top.group(1), strip_comment(top.group(2))
            in_rates = False
            if section not in ("models", "execution", "cost_reporting"):
                errors.append(f"line {line_no}: unknown section '{section}' "
                              "(allowed: models, execution, cost_reporting)")
                section = None
            elif value:
                errors.append(f"line {line_no}: '{section}' must be a mapping, not a scalar")
        elif indented and section:
            indent, key, value = indented.group(1), indented.group(2), strip_comment(indented.group(3))
            if len(indent) == 2:
                in_rates = section == "cost_reporting" and key == "rates"
                check_scalar(section, key, value, errors, line_no)
            elif in_rates:
                continue  # per-model rate entries: accepted, not deep-validated
            else:
                errors.append(f"line {line_no}: unexpected nesting under '{section}' "
                              "(only cost_reporting.rates may nest)")
        else:
            errors.append(f"line {line_no}: unparseable line: {raw.strip()!r}")
    return errors


def main():
    path = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(".swarmagents.yml")
    if not path.is_file():
        sys.exit(f"error: {path} not found — copy .swarmagents.example.yml to "
                 ".swarmagents.yml, or let the skill write it on its first run.")
    errors = validate(path)
    if errors:
        print(f"{path}: INVALID ({len(errors)} problem(s))")
        for e in errors:
            print(" ", e)
        sys.exit(1)
    print(f"{path}: OK")


if __name__ == "__main__":
    main()
