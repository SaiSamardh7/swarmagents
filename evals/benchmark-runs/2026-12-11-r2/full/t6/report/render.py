"""Output formatting for reports (text and csv). Formatting only."""

TEXT_TITLE = "REPORT"
CSV_HEADER = "category,amount"
ROW_FMT = "%-12s %10.2f"
COUNT_FMT = "%-12s %10d"
CSV_ROW_FMT = "%s,%.2f"
FORMATS = ("text", "csv")


def render_text(by_category, total, count, average):
    """Render the text report from precomputed (unrounded) aggregates."""
    lines = [TEXT_TITLE]
    for name in sorted(by_category):
        lines.append(ROW_FMT % (name, by_category[name]))
    lines.append(ROW_FMT % ("TOTAL", total))
    lines.append(COUNT_FMT % ("COUNT", count))
    lines.append(ROW_FMT % ("AVERAGE", average))
    return "\n".join(lines)


def render_csv(cleaned):
    """Render the csv report from validated records (category, amount)."""
    lines = [CSV_HEADER]
    for rec in cleaned:
        lines.append(CSV_ROW_FMT % (rec["category"], rec["amount"]))
    return "\n".join(lines)


def unknown_format_error(fmt):
    """Return the ValueError raised for an unsupported format."""
    return ValueError("unknown format: %s" % fmt)
