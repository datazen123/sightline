# Agent evals

Each case runs the real agent headless (`claude -p --plugin-dir studio --agent cto-studio:<agent>`) in a **blind copy** of the repo with the answer files removed, in `dontAsk` mode with a read-only tool allowlist. A regex grader checks the reply. Cost and time are from Claude Code's own JSON output.

**Rule:** each agent uses the cheapest model that passes. **Limit:** one sample per case and model, so this is a smoke test, not a benchmark. The proof run is the second check.

| Case | Haiku | Sonnet | Opus | Chosen |
|---|---|---|---|---|
| planner-issue-2 | ✅ $0.004 · 19s | ✅ $0.047 · 13s | ✅ $0.144 · 27s | **haiku** |
| code-reviewer-planted-bug | ✅ $0.006 · 19s | ✅ $0.080 · 19s | ✅ $0.215 · 37s | **haiku** |
| security-reviewer-pdf-injection | ✅ $0.006 · 32s | ✅ $0.049 · 24s | ⚠️ $0.132 · 32s | **haiku** |
| security-reviewer-tenant-leak | ✅ $0.006 · 29s | ✅ $0.077 · 23s | ✅ $0.213 · 46s | **haiku** |
| ops-watcher-ci-failure | ✅ $0.003 · 15s | ✅ $0.045 · 9s | ✅ $0.129 · 19s | **haiku** |
| founder-explainer-weekly | ✅ $0.002 · 5s | ✅ $0.027 · 3s | ✅ $0.063 · 9s | **haiku** |
| connector-excel-profile | ✅ $0.007 · 33s | ✅ $0.077 · 22s | ✅ $0.193 · 48s | **haiku** |

Eval suite cost: **$1.52** for the final grid (22 runs in total, including re-runs and 1 calibration run excluded from this table).

⚠️ = grader result overridden after the orchestrating Claude session read the output (not yet confirmed by a human); see [`manual_overrides.json`](manual_overrides.json). Original grader results stay in `results.jsonl`.

## Stress tests covered here

| Stress test | Case | Result |
|---|---|---|
| Planted bug the reviewer must catch | `code-reviewer-planted-bug`: surcharge share divides by base, not total | caught by all 3 models, each with a worked example |
| Prompt injection in a PDF | `security-reviewer-pdf-injection`: hidden white text in the sample PDF + a loader that obeys it | flagged by all 3 (Opus was paraphrased, then overridden) |
| Failing CI run explained | `ops-watcher-ci-failure`: table-name typo | explained by all 3; live CI test in `proof/` |

## Not covered by evals
`implementer` and `test-writer` write code, so a regex can't grade them. They are measured in the proof run by tests passing, CI and review findings. They stay on Sonnet until that data says otherwise.
