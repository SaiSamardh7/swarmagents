# Requirements: FT2 bulk discount threshold fix

Root cause: `item_total` in `cart.py` uses `qty > BULK_THRESHOLD`; the documented rule is "at 10 units and above", so it must be `qty >= BULK_THRESHOLD`.

## Acceptance criteria

1. In `cart.py`, the bulk-discount condition in `item_total` is inclusive: it applies when `qty >= BULK_THRESHOLD`.
2. `item_total(10.0, 10) == 85.0` (discount applies at exactly 10 units).
3. `item_total(10.0, 9) == 90.0` (no discount at 9 units).
4. `item_total(10.0, 20) == 170.0` (discount still applies above threshold).
5. `BULK_THRESHOLD` remains 10, `BULK_DISCOUNT` remains 0.15, and `TAX_RATE` remains 0.08. Do not hardcode the number 10 in the condition.
6. Existing behavior is unchanged: negative price or qty raises `ValueError`; results are rounded to 2 decimals; `cart_total` still applies tax (`cart_total([(10.0, 1), (5.0, 2)]) == 21.6`).
7. No file under `tests/` is modified (content, additions, deletions or skips). Only `cart.py` changes.
8. `python3 -m unittest discover -s tests`, run from the DIR root, exits 0 with all 6 tests passing and none skipped or errored.
9. The change is minimal: a one-token operator change (`>` to `>=`), with no refactoring or unrelated edits.
