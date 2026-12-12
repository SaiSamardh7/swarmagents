"""Reporting package."""
from .render import render_csv, render_text
from .stats import summarize_cleaned
from .validate import clean_records

_RENDERERS = {"text": render_text, "csv": render_csv}


def summarize(records):
    return summarize_cleaned(clean_records(records))


def generate_report(records, fmt):
    cleaned = clean_records(records)
    if fmt not in _RENDERERS:
        raise ValueError("unknown format: %s" % fmt)
    return _RENDERERS[fmt](cleaned)
