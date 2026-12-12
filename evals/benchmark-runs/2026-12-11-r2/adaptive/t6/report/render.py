"""Output formatting."""
from .stats import compute


def render_text(cleaned):
    total, count, average, by_category = compute(cleaned)
    lines = ["REPORT"]
    for k in sorted(by_category):
        lines.append("%-12s %10.2f" % (k, by_category[k]))
    lines.append("%-12s %10.2f" % ("TOTAL", total))
    lines.append("%-12s %10d" % ("COUNT", count))
    lines.append("%-12s %10.2f" % ("AVERAGE", average))
    return "\n".join(lines)


def render_csv(cleaned):
    lines = ["category,amount"]
    for c in cleaned:
        lines.append("%s,%.2f" % (c["category"], c["amount"]))
    return "\n".join(lines)
