# Scheduled routines

Three Claude Code **scheduled tasks** (cloud). They run while you sleep and leave work for you to review. None of them merges, deploys or emails anyone.

| Task | When (your time) | Output | Your time |
|---|---|---|---|
| Nightly grooming + draft PRs | 01:07, Mon–Fri | groomed issues + up to 2 draft PRs | 0 until morning |
| Morning digest | 07:41, Mon–Fri | `digests/YYYY-MM-DD.md` on a branch, PR comment | ~10 min to read |
| Weekly founder update | Fri 14:23 | `updates/YYYY-MM-DD-founder-update.md` draft PR | ~15 min to edit + send |

Odd minutes on purpose: most schedules fire at :00 and can be delayed.

## Set them up (about 5 minutes)

**Web:** open `claude.ai/code/routines` → **New task** → paste a prompt below → **Schedule** trigger → pick this repo and its environment → model → **Create**. Use **Run now** once to test.

**CLI:** in a session in the repo, run `/schedule` and describe the task, e.g.

```text
/schedule weekdays at 1:07am America/New_York: <paste the nightly prompt>
```

Cron is 5 fields, read as UTC unless prefixed, e.g. `CRON_TZ=America/New_York 7 1 * * 1-5`. Minimum interval is 1 hour. Source: [scheduled tasks docs](https://code.claude.com/docs/en/web-scheduled-tasks), summarised in [`docs/research.md`](../../docs/research.md#16-scheduled-tasks-formerly-routines).

**Environment for these tasks:** network limited to GitHub + package registries; **no production or client secrets**. They work on synthetic fixtures and code, never on live client data.

## Prompts

### 1. Nightly grooming + draft PRs
```text
You are running the nightly routine for this repo. Follow CLAUDE.md.
1. List open issues (gh api). For each issue without the label `groomed`: call the planner agent,
   post its spec as an issue comment, add `groomed` and a size label (size:S/M/L). If it has open
   questions, add `needs-human` instead and stop on that issue.
2. Pick at most 2 issues labelled `groomed` + size:S with no open PR. For each, run the
   ship-a-feature skill on a new branch and open the PR as a DRAFT.
3. Never merge, never push to main, never touch secrets. Stop after 2 PRs or 60 minutes.
4. Append a summary to the PR body: agent runs, tokens, review verdicts.
```

### 2. Morning digest
```text
Write today's morning digest for the human owner. Facts only from: PRs opened/updated in the
last 24h, CI runs in the last 24h, issues labelled needs-human, incidents/ notes, and
`python3 studio/time/studio_time.py report --since 1d --format json`.
If any CI run on main failed, run the incident-triage skill first.
Use the founder-explainer agent for wording, but this digest is for the engineer: sections
"Shipped", "Waiting on you (with links, in priority order)", "Blocked", "CI / incidents".
Keep it under 200 words. Verify numbers with `studio_time.py verify-numbers`.
Commit to digests/YYYY-MM-DD.md on branch digest/YYYY-MM-DD and open a PR. Do not merge.
```

### 3. Weekly founder update
```text
Run the weekly-founder-update skill for the last 7 days. Save the draft to
updates/YYYY-MM-DD-founder-update.md on branch update/YYYY-MM-DD and open a draft PR.
Do not send it anywhere. The human edits and sends it.
```
