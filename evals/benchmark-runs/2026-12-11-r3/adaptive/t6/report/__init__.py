"""Reporting package."""

from .render import render
from .stats import summarize_cleaned
from .validate import clean_records


def summarize(records):
    return summarize_cleaned(clean_records(records))


def generate_report(records, fmt):
    cleaned = clean_records(records)
    return render(cleaned, fmt)
