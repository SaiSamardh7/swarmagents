"""Text and CSV rendering of cleaned records."""
from report.stats import average, totals

NAME_WIDTH = 12
VALUE_WIDTH = 10
ROW_FMT = "%-" + str(NAME_WIDTH) + "s %" + str(VALUE_WIDTH)
FLOAT_ROW = ROW_FMT + ".2f"
INT_ROW = ROW_FMT + "d"
CSV_HEADER = "category,amount"
CSV_ROW = "%s,%.2f"


def render_text(cleaned):
    total, by_category, count = totals(cleaned)
    lines = ["REPORT"]
    for name in sorted(by_category):
        lines.append(FLOAT_ROW % (name, by_category[name]))
    lines.append(FLOAT_ROW % ("TOTAL", total))
    lines.append(INT_ROW % ("COUNT", count))
    lines.append(FLOAT_ROW % ("AVERAGE", average(total, count)))
    return "\n".join(lines)


def render_csv(cleaned):
    lines = [CSV_HEADER]
    for record in cleaned:
        lines.append(CSV_ROW % (record["category"], record["amount"]))
    return "\n".join(lines)


def render(cleaned, fmt):
    if fmt == "text":
        return render_text(cleaned)
    if fmt == "csv":
        return render_csv(cleaned)
    raise ValueError("unknown format: %s" % fmt)
