"""Record validation: the single definition of every validation rule."""

ERR_NOT_DICT = "record must be a dict"
ERR_MISSING_FIELDS = "record needs category and amount"
ERR_AMOUNT_TYPE = "amount must be a number"
ERR_AMOUNT_NEGATIVE = "amount must be non-negative"
MIN_AMOUNT = 0
REQUIRED_FIELDS = ("category", "amount")


def validate_record(record):
    """Validate one record; return {"category": str, "amount": float}."""
    if not isinstance(record, dict):
        raise ValueError(ERR_NOT_DICT)
    if any(f not in record for f in REQUIRED_FIELDS):
        raise ValueError(ERR_MISSING_FIELDS)
    amount = record["amount"]
    if not isinstance(amount, (int, float)) or isinstance(amount, bool):
        raise ValueError(ERR_AMOUNT_TYPE)
    if amount < MIN_AMOUNT:
        raise ValueError(ERR_AMOUNT_NEGATIVE)
    return {"category": str(record["category"]), "amount": float(amount)}


def validate_records(records):
    """Validate all records in order; return the cleaned list."""
    return [validate_record(r) for r in records]
