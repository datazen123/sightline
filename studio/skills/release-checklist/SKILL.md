---
name: release-checklist
description: Pre-release gate - CI green, migrations, feature flags, secrets, rollback plan, monitoring, changelog. Use before tagging a release or deploying to production.
---
# Release checklist

Run each check and paste the result in the release PR. Any ✗ blocks release.

| # | Check | How |
|---|---|---|
| 1 | CI green on the release commit | `gh api repos/{o}/{r}/commits/{sha}/check-runs` |
| 2 | No open `security` issues of severity high+ | `gh api "repos/{o}/{r}/issues?labels=security&state=open"` |
| 3 | Secrets scan clean | `python3 studio/hooks/scan_secrets.py --all` |
| 4 | Data changes are backward compatible, or have a migration and a rollback | read the diff since the last tag |
| 5 | Risky features are behind a flag, default off | grep for the flag; name it in the PR |
| 6 | Rollback is one step and written down | e.g. "redeploy tag vX.Y.Z-1 on Railway" |
| 7 | Monitoring covers the new paths (errors + latency) | `/ops/metrics` or the log query |
| 8 | Changelog in plain English | `founder-explainer` drafts it from merged PRs |
| 9 | A human approves | the human types "release" — agents never deploy |
