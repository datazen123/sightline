---
name: make-blind-pack
description: Build a held-out test pack the product team never sees, then score the product on it before and after a round of work. Use before a round of improvements, and again with a NEW author to check gains generalise.
---
# Make a blind pack

```
rules + error types ─► blind-pack-author (no repo access, own layouts) ─► pack + key OUTSIDE the repo
                                                                     └─► score before ─► work ─► score after
```

## Why
Agents that write their own tests can ship passing code that moves nothing. In one Sightline round, 4 PRs and
about 2,600 lines of agent code left a held-out score at 0/16. The number moved only when someone looked at
real failing files.

## Steps
1. **Brief**: give `blind-pack-author` the domain rules, error-type ids, the key format, an output folder
   outside the repo, and the formats earlier packs used (so it invents new ones). Run it in the FOREGROUND.
2. **Check**: run the pack's `check.py` yourself. It must pass.
3. **Score before**: run the product on the pack with a scorer that prints totals only (caught, precision,
   amounts correct, files accepted). Do not print the inputs or the rejection reasons to the agents that build.
4. **Work**: ship issues with `ship-a-feature`, using a *dev* pack (one already inspected) as the metric
   (`studio.config.json` → `metrics`).
5. **Score after**: same scorer. Put before and after in STATUS.md and the round report.
6. **Retire**: once anyone has read a pack's failures, it is a dev pack. Move it into the repo as a dev
   fixture, and use a NEW author for the next blind pack.

## Done when
- The key never entered the repo before scoring, and the report states which packs were blind and which were dev.
