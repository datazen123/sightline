# Status

_Last updated: 2026-12-04 by the orchestrating agent_

| Area | State | Note |
|---|---|---|
| Shipped this week | CTO studio installed | `studio/`, `CLAUDE.md`, `studio.config.json`; install took under 1 s plus about 3 min of config |
| Blocked | #7 offline content-based column mapping (draft; code review still REQUEST_CHANGES after 2 loops: weight guess needs header evidence) | `propose_by_content` after the heuristic; stress recall measured with `uv run python eval/stress_parcel.py` (1/10 before; 1/10 after, CSV still rejected because renamed fuel/freight columns are unmapped). **Open question for a human:** may the mapper guess fee roles (fuel, residential, address fee) from value shape? Not done, so #7 is only partly closed |
| In progress | Round 1 improvements | header-mapping robustness, prompt-injection guard, 3PL (third-party logistics) corpus, email intake |
| Blocked | Real-model evals | no LLM (large language model) key in this environment; all scores are offline (mock provider) |
| **Needs a human** | Merge decisions; make repo private | say "merge PR N" |
| CI on main | 🟢 | 121 tests, eval 10/10 parcel, 4/4 CRE (commercial real estate) |
| Open security issues | 1 | no prompt-injection handling found in ingest (to fix in round 1) |

## Baseline (2026-12-04, offline)

| Measure | Value |
|---|---|
| Tests | 121 passing (37 s) |
| Parcel eval | recall 10/10, precision 1.00, amounts 8/8 |
| CRE eval | recall 4/4, precision 0.80 |
| Stress (renamed CSV headers + XLSX total off by $1) | recall 1/10. The XLSX rejection is by design (5 of the misses); the CSV rejection is the fixable gap (4 misses) |
