"""Statistics over cleaned records."""

ROUND_DIGITS = 2


def compute_stats(cleaned):
    total = 0.0
    by_category = {}
    for item in cleaned:
        total += item["amount"]
        cat = item["category"]
        by_category[cat] = by_category.get(cat, 0.0) + item["amount"]
    count = len(cleaned)
    average = round(total / count, ROUND_DIGITS) if count else 0.0
    return {"total": total, "count": count, "average": average,
            "by_category": by_category}


def summarize_cleaned(cleaned):
    stats = compute_stats(cleaned)
    return {"total": round(stats["total"], ROUND_DIGITS),
            "count": stats["count"],
            "average": stats["average"],
            "by_category": {k: round(v, ROUND_DIGITS)
                            for k, v in sorted(stats["by_category"].items())}}
