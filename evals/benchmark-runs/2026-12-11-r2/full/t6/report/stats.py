"""Aggregation logic for reports. Computation only; validation lives in validate."""
from report.validate import validate_records

MONEY_DECIMALS = 2
EMPTY_AVERAGE = 0.0


def aggregate(cleaned):
    """Return (total, by_category, count) for already-validated records (unrounded)."""
    total = 0.0
    by_category = {}
    for c in cleaned:
        total += c["amount"]
        by_category[c["category"]] = by_category.get(c["category"], 0.0) + c["amount"]
    return total, by_category, len(cleaned)


def average(total, count):
    """Rounded mean, or EMPTY_AVERAGE when there are no records."""
    return round(total / count, MONEY_DECIMALS) if count else EMPTY_AVERAGE


def summarize_cleaned(cleaned):
    """Build the summary dict from validated records."""
    total, by_category, count = aggregate(cleaned)
    return {"total": round(total, MONEY_DECIMALS), "count": count,
            "average": average(total, count),
            "by_category": {k: round(v, MONEY_DECIMALS)
                            for k, v in sorted(by_category.items())}}


def summarize(records):
    """Validate records, then summarize them."""
    return summarize_cleaned(validate_records(records))
