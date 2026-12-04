#!/usr/bin/env python3
"""Metric gate: did this change move the number it was meant to move?

Passing tests prove the code does what its own tests say. They do not prove the product got better.
The gate runs the project's metrics command before and after a change and puts the difference in the PR.

  python3 studio/tools/metric_gate.py baseline --issue 8   # before any code change
  python3 studio/tools/metric_gate.py compare  --issue 8   # after; prints a markdown table

studio.config.json:
  "metrics": {
    "command": "uv run python eval/metrics.py",   # prints ONE JSON object of numbers on stdout
    "higher_is_better": ["recall", "caught"],
    "lower_is_better": ["false_findings"],
    "must_not_drop": ["recall"]                   # any drop here = regressed, exit 2
  }

Verdicts: improved · no measured gain · mixed (some better, some worse) · regressed (a guarded metric dropped,
or something got worse and nothing got better; exits 2).
Baselines live in studio/time/data/metrics-<issue>.json.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

EPS = 1e-9


def compare(before: dict, after: dict, cfg: dict) -> tuple[list[tuple], str]:
    up, down = set(cfg.get("higher_is_better", [])), set(cfg.get("lower_is_better", []))
    guarded = set(cfg.get("must_not_drop", []))
    rows: list[tuple] = []
    better = worse = dropped = 0
    for k in sorted(set(before) | set(after)):
        b, a = before.get(k), after.get(k)
        if b is None:
            rows.append((k, None, a, "new"))
            continue
        if a is None:
            rows.append((k, b, None, "missing"))
            continue
        delta = a - b
        if abs(delta) < EPS:
            state = "same"
        elif k in up or k in down:
            state = "better" if (delta > 0) == (k in up) else "worse"
        else:
            state = "changed"
        better += state == "better"
        worse += state == "worse"
        dropped += k in guarded and delta < -EPS
        rows.append((k, b, a, state))
    verdict = ("regressed" if dropped else "mixed" if worse and better else "regressed" if worse
               else "improved" if better else "no measured gain")
    return rows, verdict


def table(rows: list[tuple], verdict: str) -> str:
    def fmt(v):
        return "—" if v is None else v
    lines = ["| Metric | Before | After | |", "|---|---|---|---|"]
    lines += [f"| {k} | {fmt(b)} | {fmt(a)} | {s} |" for k, b, a, s in rows]
    return "\n".join(lines) + f"\n\n**Verdict: {verdict}**\n"


def run_metrics(root: Path) -> tuple[dict, dict]:
    cfg_path = root / "studio.config.json"
    cfg = json.loads(cfg_path.read_text()) if cfg_path.exists() else {}
    m = cfg.get("metrics") or {}
    if not m.get("command"):
        print('studio.config.json has no "metrics" command; add one (see metric_gate.py docstring)', file=sys.stderr)
        raise SystemExit(1)
    p = subprocess.run(m["command"], shell=True, cwd=root, capture_output=True, text=True,
                       timeout=int(m.get("timeout_s", 900)), check=False)
    try:
        data = json.loads(p.stdout.strip().splitlines()[-1]) if p.stdout.strip() else None
    except json.JSONDecodeError:
        data = None
    if not isinstance(data, dict):
        print(f"metrics command output is not a JSON object (exit {p.returncode}):\n{(p.stdout + p.stderr)[-800:]}",
              file=sys.stderr)
        raise SystemExit(1)
    return {k: v for k, v in data.items() if isinstance(v, (int, float)) and not isinstance(v, bool)}, m


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("mode", choices=["baseline", "compare"])
    ap.add_argument("--issue", required=True)
    a = ap.parse_args()
    root = Path.cwd()
    store = root / "studio" / "time" / "data" / f"metrics-{a.issue}.json"
    numbers, cfg = run_metrics(root)
    if a.mode == "baseline":
        store.parent.mkdir(parents=True, exist_ok=True)
        store.write_text(json.dumps(numbers, indent=1, sort_keys=True) + "\n")
        print(json.dumps(numbers, sort_keys=True))
        return
    if not store.exists():
        print(f"no baseline at {store}; run `baseline` before changing code", file=sys.stderr)
        raise SystemExit(1)
    rows, verdict = compare(json.loads(store.read_text()), numbers, cfg)
    print(table(rows, verdict))
    raise SystemExit(2 if verdict == "regressed" else 0)


if __name__ == "__main__":
    main()
