---
name: incident-triage
description: Explain a failing CI run, error spike or alert and write an incident note with likely cause and one next step. Never deploys or re-runs. Use when CI is red or something looks broken.
---
# Incident triage

1. Call `ops-watcher` with what you know: a CI run URL or id, a branch, or a log excerpt.
2. It fetches the failing job log with `python3 studio/tools/ci_failure.py {owner}/{repo} {run_id}`, finds the first real error, maps it to a commit and `file:line`, and tries to reproduce locally.
3. It writes `incidents/YYYY-MM-DD-<slug>.md` (format in the agent file).
4. If the cause is a code bug: open an issue labelled `bug` linking the note. Fixing it is a separate `ship-a-feature` run.
5. If customer data or secrets may be exposed: stop and tell the human first. Do nothing else.

Ops-watcher never deploys, merges, re-runs CI or edits code.
