"""Reporting package: validation, aggregation, and rendering split by module."""
from report.validate import validate_records
from report.stats import aggregate, average, summarize
from report.render import render_csv, render_text, unknown_format_error

__all__ = ["generate_report", "summarize"]

def generate_report(records, fmt):
    cleaned = validate_records(records)
    if fmt == "text":
        total, by_category, count = aggregate(cleaned)
        return render_text(by_category, total, count, average(total, count))
    if fmt == "csv":
        return render_csv(cleaned)
    raise unknown_format_error(fmt)
