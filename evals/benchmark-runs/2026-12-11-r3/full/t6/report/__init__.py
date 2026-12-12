from report.validate import validate_records
from report.stats import summarize_cleaned
from report.render import render

__all__ = ["generate_report", "summarize"]


def generate_report(records, fmt):
    return render(validate_records(records), fmt)


def summarize(records):
    return summarize_cleaned(validate_records(records))
