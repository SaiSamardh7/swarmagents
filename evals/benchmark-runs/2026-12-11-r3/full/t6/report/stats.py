"""Pure aggregation on cleaned records."""

PRECISION = 2
AMOUNT = "amount"
CATEGORY = "category"


def totals(cleaned):
    """Return (total, by_category, count) for cleaned records."""
    total = 0.0
    by_category = {}
    for rec in cleaned:
        total += rec[AMOUNT]
        key = rec[CATEGORY]
        by_category[key] = by_category.get(key, 0.0) + rec[AMOUNT]
    return total, by_category, len(cleaned)


def average(total, count):
    """Rounded mean, or 0.0 when there are no records."""
    return round(total / count, PRECISION) if count else 0.0


def summarize_cleaned(cleaned):
    """Summary dict for cleaned records."""
    total, by_category, count = totals(cleaned)
    return {
        "total": round(total, PRECISION),
        "count": count,
        "average": average(total, count),
        "by_category": {k: round(v, PRECISION)
                        for k, v in sorted(by_category.items())},
    }
