"""Report rendering."""
from .stats import compute_stats
from .validate import clean_records

LABEL_WIDTH = 12
VALUE_WIDTH = 10
ROW_FLOAT = "%%-%ds %%%d.2f" % (LABEL_WIDTH, VALUE_WIDTH)
ROW_INT = "%%-%ds %%%dd" % (LABEL_WIDTH, VALUE_WIDTH)


def render_text(cleaned):
    total, count, average, by_category = compute_stats(cleaned)
    lines = ["REPORT"]
    lines += [ROW_FLOAT % (k, by_category[k]) for k in sorted(by_category)]
    lines.append(ROW_FLOAT % ("TOTAL", total))
    lines.append(ROW_INT % ("COUNT", count))
    lines.append(ROW_FLOAT % ("AVERAGE", average))
    return "\n".join(lines)


def render_csv(cleaned):
    rows = ["%s,%.2f" % (c["category"], c["amount"]) for c in cleaned]
    return "\n".join(["category,amount"] + rows)


_RENDERERS = {"text": render_text, "csv": render_csv}


def generate_report(records, fmt):
    cleaned = clean_records(records)
    if fmt not in _RENDERERS:
        raise ValueError("unknown format: %s" % fmt)
    return _RENDERERS[fmt](cleaned)
