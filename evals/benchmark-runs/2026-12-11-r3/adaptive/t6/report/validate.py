"""Record validation."""


def _check(record):
    if not isinstance(record, dict):
        raise ValueError("record must be a dict")
    if "category" not in record or "amount" not in record:
        raise ValueError("record needs category and amount")
    amount = record["amount"]
    if not isinstance(amount, (int, float)) or isinstance(amount, bool):
        raise ValueError("amount must be a number")
    if amount < 0:
        raise ValueError("amount must be non-negative")


def clean_records(records):
    cleaned = []
    for record in records:
        _check(record)
        cleaned.append({"category": str(record["category"]),
                        "amount": float(record["amount"])})
    return cleaned
