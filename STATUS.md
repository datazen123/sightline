# Status

_Last updated: 2026-12-04 by the orchestrating agent_

| Area | State | Note |
|---|---|---|
| Shipped this week | CTO studio installed | `studio/`, `CLAUDE.md`, `studio.config.json`; install took under 1 s plus about 3 min of config |
| Shipped | #14 header-token offline mapping | `tokenize_header` plus a mutual-best token pass after exact synonyms in `propose_heuristic`; values confirm, never create, a mapping |
| In progress | #14 follow-up: evidence gaps (bare weight, freight, total, postal, dt, resid Y/N, combined dims) | committed on `claude/beautiful-gates-42syje-14`, not pushed; last dims-unit fix not re-reviewed (2-loop limit); needs a human: `kg` bare weight maps to lb field with no conversion |
| In progress | #14 round 3: CSV/XLSX shared footer rule, midnight/banner dates, bare postal = dest_zip (ZIP+4 → 5), kg/oz → lb conversion | committed, not pushed; loop-2 fixes not re-reviewed (2-loop limit); needs a human: review, `claims_csv` formula injection (pre-existing) |
| In progress | Round 3: metric gate (`eval/metrics.py`, `studio/tools/metric_gate.py`); dev pack `eval/packs/parcel_dev_r1` | header-mapping robustness, prompt-injection guard, 3PL (third-party logistics) corpus, email intake |
| Blocked | Real-model evals (R2 blind pack 0/15 offline; the LLM mapper is unmeasured) | no LLM (large language model) key in this environment; all scores are offline (mock provider) |
| **Needs a human** | Merge decisions; make repo private | say "merge PR N" |
| CI on main | 🟢 | 121 tests, eval 10/10 parcel, 4/4 CRE (commercial real estate) |
| Blocked | #11 messy carrier exports | planner sized it L (~430 lines, over the 300 limit); needs a human to approve a split: A dates + banner date, B CSV reader, C XLSX header + footer total, D dims + blank-as-zero |
| In progress | #11 slice A (dates + banner invoice date) | committed on `claude/beautiful-gates-42syje-11a`, PR body in `.studio-pr/issue-11-A.md`, not pushed; ~120 prod + 280 test lines (over 300 total); B, C, D still to do; needs a human to review and push |
| In progress | #11 slice B (CSV reader: delimiter sniffing, blank rows, header finder, banner context) | committed on `claude/beautiful-gates-42syje-11b`, PR body in `.studio-pr/issue-11-B.md`, not pushed; security PASS; code review still REQUEST_CHANGES on one item (banner with 3+ text cells read as header); needs a human to review and push; C, D still to do |
| In progress | #11 slice D (dimensions type, blank-as-zero guard, negative-discount regression; closes #11) | committed on `claude/beautiful-gates-42syje-11d`, PR body in `.studio-pr/issue-11-D.md`, not pushed; security PASS, code review round 2 only STATUS/test nits (fixed); no corpus uses `dimensions` yet; needs a human to review and push |
| Blocked | #11 slice C (XLSX header finder + footer TOTAL as control total) | committed on `claude/beautiful-gates-42syje-11c`, PR body in `.studio-pr/issue-11-C.md`, not pushed; code review REQUEST_CHANGES after 2 loops (4 major items open), security FAIL (2 medium); needs a human decision; D still to do |
| In progress | #8 slice A (prompt-injection detector `sightline/core/injection.py`, wired into parcel and CRE plugins) | flags instruction-like text as `suspicious_instruction_text` (judgment_required, $0, pattern id only); spotlighting is slice B, still to do; PR body in `.studio-pr/issue-8.md`, not pushed (draft); code review still REQUEST_CHANGES after 2 loops (`disregard`/`act as an auditor` match contract wording; PDF tracking link; Cf-char strip), security PASS; needs a human decision |
| Open security issues | 1 | prompt-injection: detector built (#8 slice A, not merged); text is still not fenced from the LLM until slice B (spotlighting) lands |

## Baseline (2026-12-04, offline)

| Measure | Value |
|---|---|
| Tests | 121 passing (37 s) |
| Parcel eval | recall 10/10, precision 1.00, amounts 8/8 |
| CRE eval | recall 4/4, precision 0.80 |
| Stress (renamed CSV headers + XLSX total off by $1) | recall 1/10. The XLSX rejection is by design (5 of the misses); the CSV rejection is the fixable gap (4 misses) |

## Rounds 1–3 (2026-12-04, offline)

| Measure | Baseline | Now |
|---|---|---|
| Dev pack R1 (`eval/packs/parcel_dev_r1`) | 0/16 | 10/16, precision 0.71, amounts 9/9 |
| Blind pack R2 (held outside the repo) | 0/15 | 0/15; injection line flagged |
| Tests | 121 | 550 |

Full report: cto-studio `proof/SIGHTLINE_ROUNDS.md`.
