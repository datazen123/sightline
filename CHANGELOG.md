# Changelog

## 0.3.0 (December 2026)

**Pay gate, renewal brief, scheduled audits, BigQuery export.**

- `sightline paycheck` / `POST /paycheck`: APPROVE, SHORT-PAY or HOLD per invoice before payment. Each overcharge is withheld from the invoice that billed it, claims carry evidence and the contract clause, and deadlines come from the agreement's dispute window. Claims export as CSV.
- Contract parser reads the dispute window (clause 1.10) and verifies it against the page text like every other term.
- `sightline negotiate` / `POST /negotiate`: prices each standard renewal ask (deeper discounts, DIM divisor, fuel %, residential fee, capped increase) on the shipper's own volume, plus mix and cost drivers. Markdown brief.
- `sightline watch DIR`: audits a folder on a schedule and alerts once per problem, using stable fingerprints. `--fail-on-new` for cron paging.
- `sightline sql --dataset ...`: tables and views transpiled to BigQuery with sqlglot; tests fail if a statement can't be expressed.
- New tables `alerts`, `pay_decisions`; new views `v_pay_gate`, `v_alerts_by_rule`.
- Eval now checks the pay gate withholds exactly the planted overbilling; the stress test checks unverifiable files are held.
- Web page: Pay check button, decisions table and claim list with a copy button.
- Tests: 74 → 121.

## 0.2.x (November 2026)

- Target-price floor learner; credits net against duplicates; adjustments without a shipment go to a person.
- Credits reconcile as negative money; DIM divisor and 2027 rate-season scenarios.
- Phone-readable diagrams; glossary.
