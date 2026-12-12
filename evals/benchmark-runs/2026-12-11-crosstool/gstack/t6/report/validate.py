"""Record validation (single source of truth)."""


def _check(r):
    if not isinstance(r, dict):
        raise ValueError("record must be a dict")
    if "category" not in r or "amount" not in r:
        raise ValueError("record needs category and amount")
    amount = r["amount"]
    if not isinstance(amount, (int, float)) or isinstance(amount, bool):
        raise ValueError("amount must be a number")
    if amount < 0:
        raise ValueError("amount must be non-negative")


def clean_records(records):
    """Validate records and return normalized copies."""
    cleaned = []
    for r in records:
        _check(r)
        cleaned.append({"category": str(r["category"]), "amount": float(r["amount"])})
    return cleaned
