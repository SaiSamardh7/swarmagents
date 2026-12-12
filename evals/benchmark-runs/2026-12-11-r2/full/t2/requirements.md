# Requirements: FT2 bulk discount threshold fix

Context: the bulk discount is documented to apply at 10 units and above. `test_bulk_discount_at_threshold` in `tests/test_cart.py` currently fails.

1. Cart with quantity exactly 10 of an item receives the bulk discount (the failing test `test_bulk_discount_at_threshold` passes).
2. Quantity above 10 (e.g. 11, 100) still receives the bulk discount.
3. Quantity below 10 (e.g. 9, 1) receives no bulk discount.
4. Threshold comparison is inclusive (`>= 10`); the threshold value stays 10 and the discount rate/amount is unchanged.
5. The fix is made in `cart.py` only (root cause: off-by-one comparison, likely `>` instead of `>=`; confirm by reading the code). No other behavior changes (rounding, totals, other discounts, public API/signatures).
6. No file under `tests/` is modified, added, or deleted. No test is skipped or weakened.
7. `python3 -m unittest discover -s tests` exits 0 with every test passing, including all tests that passed before the change.
8. Any constant or documentation comment in `cart.py` describing the threshold remains consistent with "at 10 and above".
9. Builder reports the diff (minimal, expected one line) and the final test run output.
