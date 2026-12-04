---
name: ship-a-feature
description: Take one backlog issue to an open pull request - plan, failing tests, code, code review, security review, PR. Use when asked to work, fix or ship an issue.
---
# Ship a feature (issue → PR)

```
issue ─► planner ─► test-writer ─► implementer ─► code-reviewer ─┐
                                        ▲                         │ REQUEST_CHANGES
                                        └─────────────────────────┘ (max 2 loops, then ask human)
         security-reviewer (if auth / data / ingest / LLM / logs touched) ─► PR (draft if any doubt)
```

## Steps
1. **Branch**: `git checkout -b <prefix>-<issue#>-<slug>` from the agreed base. Never work on `main`.
2. **Plan**: call the `planner` agent with the issue text. If Size = L, stop and propose a split. If it lists open questions, put them in the PR body under "Needs human decision" and continue only with what is unblocked.
3. **Tests first**: call `test-writer` with the spec. Confirm the new tests fail for the stated reason. Commit: `test: <issue> failing tests`.
4. **Implement**: call `implementer` with the spec and test names. Commit: `fix|feat: <issue>`.
5. **Review**: call `code-reviewer` with the base ref. On REQUEST_CHANGES, send findings to `implementer`, then review again. Max 2 loops. Still failing → stop, mark PR draft, ask human.
6. **Security**: call `security-reviewer` if the diff touches auth, data reads, ingest, LLM calls, logs or dependencies. FAIL blocks the PR.
7. **Record**: `python3 studio/time/studio_time.py agent --issue <n> --agent <name> --model <m> --tokens <t> --seconds <s>` for each agent call (numbers from the agent's usage report). Note rework when a review loop happened: `--rework`.
8. **PR**: push the branch; open a PR with: Spec, Tests added, Review verdicts (paste the findings), Security verdict, "Human time to review: log with `studio_time.py log`". Never merge.

## Done when
- CI is green, both reviewers pass, PR body links the issue (`Closes #n`), diff under ~300 lines.
