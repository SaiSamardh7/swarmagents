"""Record validation for the report package."""

CATEGORY = "category"
AMOUNT = "amount"


def _validate_record(r):
    if not isinstance(r, dict):
        raise ValueError("record must be a dict")
    if CATEGORY not in r or AMOUNT not in r:
        raise ValueError("record needs category and amount")
    amount = r[AMOUNT]
    if not isinstance(amount, (int, float)) or isinstance(amount, bool):
        raise ValueError("amount must be a number")
    if amount < 0:
        raise ValueError("amount must be non-negative")
    return {CATEGORY: str(r[CATEGORY]), AMOUNT: float(amount)}


def validate_records(records):
    """Return cleaned copies of records, raising ValueError on the first bad one."""
    return [_validate_record(r) for r in records]
