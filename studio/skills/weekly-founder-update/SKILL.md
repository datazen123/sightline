---
name: weekly-founder-update
description: Draft the weekly plain-English update for a non-technical founder from merged PRs, incidents, the agent ledger and the human time log. Use on Fridays or when asked for a founder/client update.
---
# Weekly founder update

1. Gather facts (code, not the LLM, computes every number):
   ```bash
   python3 studio/time/studio_time.py report --since 7d --format json > /tmp/week.json
   ```
   plus `gh api` merged PRs and closed issues for the last 7 days, and `incidents/` notes from the week.
2. Call `founder-explainer` with those facts only.
3. Check: every number in the draft appears in the facts (`studio_time.py verify-numbers draft.md /tmp/week.json`).
4. Save to `updates/YYYY-MM-DD-founder-update.md` and open a PR or a draft. **A human sends it.** The studio never emails a founder or client.
