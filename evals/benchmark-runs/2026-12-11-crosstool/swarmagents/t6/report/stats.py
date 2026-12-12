"""Aggregate statistics."""
from .validate import clean_records

ROUND_DIGITS = 2


def compute_stats(cleaned):
    total = 0.0
    by_category = {}
    for c in cleaned:
        total += c["amount"]
        by_category[c["category"]] = by_category.get(c["category"], 0.0) + c["amount"]
    count = len(cleaned)
    average = round(total / count, ROUND_DIGITS) if count else 0.0
    return total, count, average, by_category


def summarize(records):
    total, count, average, by_category = compute_stats(clean_records(records))
    return {"total": round(total, ROUND_DIGITS), "count": count, "average": average,
            "by_category": {k: round(v, ROUND_DIGITS) for k, v in sorted(by_category.items())}}
