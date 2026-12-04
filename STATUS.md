# Status

_Last updated: 2026-12-04 by the orchestrating agent_

| Area | State | Note |
|---|---|---|
| Shipped this week | CTO studio installed | `studio/`, `CLAUDE.md`, `studio.config.json`; install took under 1 s plus about 3 min of config |
| Blocked | #7 offline content-based column mapping (draft; weight header evidence applied, fee roles need header tokens; code review REQUEST_CHANGES after loop limit: tracking column guessed from value shape alone; security review not run) | `propose_by_content` after the heuristic; stress recall 1/10 before and 1/10 after (5/10 target not reached; CSV still rejected, `ship_date` and `zone` unmapped). **Needs a human:** take over the tracking-evidence fix or allow another loop |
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
