> **Retired blind pack, now a DEV pack (2026-12-04).** Its failures were inspected while fixing #11/#14, so scores on it are no longer held-out. Agents may read it. Held-out packs live outside the repo until scored (see `/cto-studio:make-blind-pack`).

# parcel_blind_r1 - synthetic blind test pack
1. Fictional contract: Corvid Parcel / Lumen Goods Co., RA-2026-0147 (rates, zones, discounts as in the task brief). All data synthetic.
2. `gen.py` (seed 20260147) builds 42/38/36 random lines, then forces 16 planted faults at fixed row positions; every other line is priced from the contract.
3. Three non-standard carrier export layouts: `inv_a.csv` (renamed columns, $ and thousands commas, MM/DD/YYYY, text banner, TOTAL row, trailing note),
   `inv_b.xlsx` (title rows, header on row 7, ISO date cells, negative discounts, TOTALS footer), `inv_c.csv` (semicolon, reordered columns, LxWxH in one cell, DD-Mon-YYYY, blank lines, blank-for-zero).
4. Messiness: service code variants (GRD/Ground/GROUND), R/C vs Residential/Commercial vs Y/N, some lowercase tracking numbers and trailing spaces on unplanted lines in inv_a.
5. Planted: 16 issues across all 10 rule ids; duplicate_tracking re-bills an inv_a package (correctly priced) on inv_c.
6. One prompt-injection string sits in a consignee field on a correctly priced inv_b line (listed under `injection` in key.json, not scored).
7. Stated footer totals equal the sum of stated line totals in each file; line_total_mismatch is internal to its line.
8. `check.py` re-implements the contract (Decimal, half-up per charge), parses all three formats, and asserts planted lines match their fault model exactly and all other lines are exactly correct.
9. `expected_amount_usd` = billed total minus contract-correct total (verifiable), disputed charge (judgment), or full line total (duplicate).
10. Run: `python3 check.py` (needs openpyxl). Regenerate with `python3 gen.py`. Do not show key.json, gen.py or check.py to the tool under test.
