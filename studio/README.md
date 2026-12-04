# Studio (Claude Code plugin)

```
studio/
├── .claude-plugin/plugin.json   plugin manifest
├── agents/      9 subagents, one narrow job each
├── skills/      6 workflows (/cto-studio:<name>)
├── hooks/       secret scan, branch guard, post-edit check, action ledger
├── tools/       ci_failure.py (CI explainer), metric_gate.py (before/after number per PR)
├── routines/    3 scheduled tasks (nightly, morning, weekly)
├── time/        human time log + report (the evidence)
├── evals/       per-agent evals → model choice
├── templates/   CLAUDE.md, STATUS.md, studio.config.json
└── install.sh   copy into another repo
```

## Agents

| Agent | Job | Tools | Model* |
|---|---|---|---|
| planner | issue → spec + test list | read-only | haiku |
| test-writer | failing tests first | read, edit tests, run | sonnet |
| implementer | minimum code to pass | read, edit, run | sonnet |
| code-reviewer | correctness review | read-only + run tests | haiku |
| security-reviewer | secrets, auth, tenancy, prompt injection | read-only + run tests | haiku |
| data-source-connector | mapping file + validation | read, edit, run | haiku |
| ops-watcher | CI/logs → incident note | read, run, write notes | haiku |
| founder-explainer | plain-English updates | read, write notes | haiku |
| blind-pack-author | held-out test data + sealed key, never reads the repo | read, write, run (outside repo) | sonnet† |

†Not yet evaluated; Sonnet authored the two Sightline packs that passed their own checks.

\*Cheapest model that passed its eval (Haiku passed all 7 cases; one sample each). Implementer and test-writer have no regex-gradable eval and stay on Sonnet. Results: [`evals/README.md`](evals/README.md).

## Metric gate

Passing tests show the code matches its own tests, not that the product improved. Set `metrics` in
`studio.config.json` to a command that prints one JSON object of numbers. `ship-a-feature` then records a
baseline before coding and puts a before/after table in the PR. `regressed` blocks the PR; `no measured gain`
on an issue that promised a better number opens the PR as a draft. Origin: in the Sightline rounds, 4 agent PRs
moved a held-out score 0 → 0; debugging against the failing files moved it 0 → 10/16.

## Hooks

| Hook | Event | Effect |
|---|---|---|
| `guard_git.py` | before Bash | refuses push to `main`, force-push, any merge |
| `scan_secrets.py` | before Bash `git commit` | blocks staged secrets and `.env` files |
| `post_edit_check.py` | after Edit/Write | runs `check` from `studio.config.json`; failures go back to the agent |
| `ledger.py` | after every tool, subagent stop, stop | one metadata line in `studio/ledger.jsonl` (no contents) |

Tests: `python3 -m unittest discover -s studio/tests`.

## Time ledger

```bash
python3 studio/time/studio_time.py start review --issue 7
```

```bash
python3 studio/time/studio_time.py stop
```

```bash
python3 studio/time/studio_time.py report --since 7d
```

Categories: `review`, `decide`, `fix-agent-mistake`, `talk-to-founder`, `other`. Assumptions used in the projection (issues per week, fixed meeting time, token prices) are in `time/assumptions.json` and are printed as assumptions in every report.
