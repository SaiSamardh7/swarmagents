"""Report rendering and the generate_report entry point."""
from .stats import compute_stats
from .validate import validate_records

LABEL_WIDTH = 12
VALUE_WIDTH = 10


def _row(label, value, spec):
    return ("%%-%ds %%%d%s" % (LABEL_WIDTH, VALUE_WIDTH, spec)) % (label, value)


def render_text(cleaned):
    s = compute_stats(cleaned)
    lines = ["REPORT"]
    for k, v in s["by_category"].items():
        lines.append(_row(k, v, ".2f"))
    lines.append(_row("TOTAL", s["total"], ".2f"))
    lines.append(_row("COUNT", s["count"], "d"))
    lines.append(_row("AVERAGE", s["average"], ".2f"))
    return "\n".join(lines)


def render_csv(cleaned):
    lines = ["category,amount"]
    lines.extend("%s,%.2f" % (c["category"], c["amount"]) for c in cleaned)
    return "\n".join(lines)


RENDERERS = {"text": render_text, "csv": render_csv}


def generate_report(records, fmt):
    cleaned = validate_records(records)
    if fmt not in RENDERERS:
        raise ValueError("unknown format: %s" % fmt)
    return RENDERERS[fmt](cleaned)
