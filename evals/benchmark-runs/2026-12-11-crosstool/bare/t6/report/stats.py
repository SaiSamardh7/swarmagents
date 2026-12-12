"""Aggregate statistics over validated records."""
from .validate import validate_records

PRECISION = 2


def compute_stats(cleaned):
    total = 0.0
    by_category = {}
    for c in cleaned:
        total += c["amount"]
        by_category[c["category"]] = by_category.get(c["category"], 0.0) + c["amount"]
    count = len(cleaned)
    average = round(total / count, PRECISION) if count else 0.0
    return {"total": total, "count": count, "average": average,
            "by_category": dict(sorted(by_category.items()))}


def summarize(records):
    s = compute_stats(validate_records(records))
    return {"total": round(s["total"], PRECISION), "count": s["count"],
            "average": s["average"],
            "by_category": {k: round(v, PRECISION) for k, v in s["by_category"].items()}}
