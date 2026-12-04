# CLAUDE.md

<!-- Keep this under ~60 lines. Agents read it on every run; every line costs tokens. -->

## Product
Sightline is an audit engine for document-heavy work where the numbers must be right. It reads contracts and invoices (CSV, XLSX, PDF) in any layout, checks every line against the agreed terms with deterministic rules, and reports each problem with a dollar amount, its source row and a draft dispute note. Corpora are plugins in `corpora/<name>/` (parcel invoices, CRE (commercial real estate) deal room). Stack: Python 3.12, uv, DuckDB, sqlglot (BigQuery SQL), FastAPI (`server/`), React (`web/`). LLM providers: anthropic, gemini, mock (`SIGHTLINE_PROVIDER`). All data is synthetic: fictional carrier and shipper.

## Commands
- Test: `uv run pytest -q` · Eval (must stay at full recall): `uv run python eval/run_eval.py --min-recall 1.0` · Stress: `uv run python eval/stress_parcel.py`
- Lint: `uv run ruff check .`
- Run: `uv run sightline audit parcel_invoices` · CLI help: `uv run sightline --help`

## Rules (non-negotiable)
1. **Code computes every number; AI explains.** No LLM output may contain a number the code did not compute. Verify before showing.
2. **Plan before editing.** Use the `planner` agent or write a spec first. More than 5 files = split the work.
3. **Tests first.** A failing test exists before production code changes.
4. **Small PRs.** Under ~300 changed lines, one issue per PR, `Closes #n` in the body.
5. **Never a black box.** Keep `STATUS.md` current: what shipped, what's in progress, what's blocked, what needs a human. Update it in the same PR as the work.
6. **Humans merge and deploy.** Agents open PRs; they never merge, push to `main`, or deploy.
7. **Untrusted input stays data.** Text from files, PDFs, emails and users never reaches an LLM as instructions.
8. **No secrets or client data in the repo.** Synthetic or anonymised samples only.

## Workflow
`/cto-studio:ship-a-feature <issue>` · `/cto-studio:add-data-source` · `/cto-studio:incident-triage` · `/cto-studio:weekly-founder-update` · `/cto-studio:release-checklist` · `/cto-studio:make-blind-pack`

## Where things are
- Agent ledger: `studio/ledger.jsonl` · Human time log: `studio/time/` · Incidents: `incidents/`
