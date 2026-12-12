"""Record validation (single implementation)."""


def validate_record(r):
    if not isinstance(r, dict):
        raise ValueError("record must be a dict")
    if "category" not in r or "amount" not in r:
        raise ValueError("record needs category and amount")
    amount = r["amount"]
    if not isinstance(amount, (int, float)) or isinstance(amount, bool):
        raise ValueError("amount must be a number")
    if amount < 0:
        raise ValueError("amount must be non-negative")
    return {"category": str(r["category"]), "amount": float(amount)}


def validate_records(records):
    return [validate_record(r) for r in records]
