"""Text and CSV rendering."""
from .stats import compute_stats

ROW = "%-12s %10.2f"
COUNT_ROW = "%-12s %10d"


def render_text(cleaned):
    s = compute_stats(cleaned)
    lines = ["REPORT"]
    for k in sorted(s["by_category"]):
        lines.append(ROW % (k, s["by_category"][k]))
    lines.append(ROW % ("TOTAL", s["total"]))
    lines.append(COUNT_ROW % ("COUNT", s["count"]))
    lines.append(ROW % ("AVERAGE", s["average"]))
    return "\n".join(lines)


def render_csv(cleaned):
    lines = ["category,amount"]
    for c in cleaned:
        lines.append("%s,%.2f" % (c["category"], c["amount"]))
    return "\n".join(lines)


RENDERERS = {"text": render_text, "csv": render_csv}
