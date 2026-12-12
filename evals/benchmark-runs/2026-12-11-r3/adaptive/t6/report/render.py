"""Report rendering."""

from .stats import compute_stats


def render_text(cleaned):
    stats = compute_stats(cleaned)
    lines = ["REPORT"]
    for key in sorted(stats["by_category"]):
        lines.append("%-12s %10.2f" % (key, stats["by_category"][key]))
    lines.append("%-12s %10.2f" % ("TOTAL", stats["total"]))
    lines.append("%-12s %10d" % ("COUNT", stats["count"]))
    lines.append("%-12s %10.2f" % ("AVERAGE", stats["average"]))
    return "\n".join(lines)


def render_csv(cleaned):
    lines = ["category,amount"]
    for item in cleaned:
        lines.append("%s,%.2f" % (item["category"], item["amount"]))
    return "\n".join(lines)


_RENDERERS = {"text": render_text, "csv": render_csv}


def render(cleaned, fmt):
    if fmt not in _RENDERERS:
        raise ValueError("unknown format: %s" % fmt)
    return _RENDERERS[fmt](cleaned)
