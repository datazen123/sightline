#!/usr/bin/env python3
"""Run each agent eval headless on cheaper-to-dearer models; record pass/fail, cost, time.

  python3 studio/evals/run_evals.py                      # all cases, haiku -> sonnet -> opus
  python3 studio/evals/run_evals.py --case planner-issue-2 --models haiku
  python3 studio/evals/run_evals.py --all-models          # don't stop at the first pass

Each run is a real Claude Code session: `claude -p --plugin-dir studio --agent cto-studio:<agent>`.
Cost and duration come from Claude Code's JSON output, not estimates.
"""

import argparse
import json
import re
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
HERE = Path(__file__).resolve().parent
RESULTS = HERE / "results.jsonl"
sys.path.insert(0, str(ROOT / "studio" / "time"))
from studio_time import numbers  # noqa: E402


def grade(case: dict, text: str) -> tuple[bool, list[str]]:
    why = []
    for rx in case.get("pass_all", []):
        if not re.search(rx, text):
            why.append(f"missing {rx}")
    anys = case.get("pass_any", [])
    if anys and not any(re.search(rx, text) for rx in anys):
        why.append(f"none of {anys}")
    for rx in case.get("pass_none", []):
        m = re.search(rx, text)
        if m:
            why.append(f"forbidden {m.group(0)!r}")
    if case.get("verify_numbers_against"):
        facts = (ROOT / case["verify_numbers_against"]).read_text()
        extra = sorted(numbers(text) - numbers(facts), key=float)
        if extra:
            why.append(f"numbers not in facts: {extra}")
    return (not why), why


# Files that reveal answers or describe the seeded defects are removed from the eval copy.
HIDDEN = {
    "studio/evals/cases.json", "studio/evals/results.jsonl", "studio/evals/run_evals.py",
    "studio/evals/README.md", "sandbox-app/data/make_samples.py", "sandbox-app/README.md",
}
SKIP_DIRS = {".git", ".venv", "node_modules", "docs", ".pytest_cache", ".ruff_cache", "__pycache__", "proof"}


EVAL_TOOLS = [
    "Read", "Grep", "Glob", "Bash(cd:*)", "Bash(uv run:*)", "Bash(cd sandbox-app && uv run:*)", "Bash(git diff:*)",
    "Bash(git log:*)", "Bash(ls:*)", "Bash(python3 -c:*)",
]


def blind_copy() -> Path:
    """Copy the repo to a temp dir without answer keys, so the agent can't read them."""
    dst = Path(tempfile.mkdtemp(prefix="studio-eval-")) / "repo"

    def ignore(d: str, names: list[str]) -> set[str]:
        rel = Path(d).relative_to(ROOT)
        return {n for n in names if n in SKIP_DIRS or str(rel / n) in HIDDEN}

    shutil.copytree(ROOT, dst, ignore=ignore)
    return dst


def run(case: dict, model: str, budget: float) -> dict:
    cmd = [
        "claude", "-p", "--plugin-dir", str(ROOT / "studio"), "--agent", f"cto-studio:{case['agent']}",
        "--model", model, "--output-format", "json",
        # dontAsk: anything not on the allowlist is refused, never prompted. Read-only exercise.
        "--permission-mode", "dontAsk", "--allowedTools", *EVAL_TOOLS,
        "--max-budget-usd", str(budget), case["prompt"],
    ]
    work = blind_copy()
    cmd[3] = str(work / "studio")
    t0 = time.time()
    p = subprocess.run(cmd, cwd=work, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=900, check=False,
                       env={**os.environ, "STUDIO_AGENT": case["agent"]})
    shutil.rmtree(work.parent, ignore_errors=True)
    try:
        out = json.loads(p.stdout)
    except json.JSONDecodeError:
        out = {"result": p.stdout[-2000:] + p.stderr[-2000:], "is_error": True}
    text = out.get("result") or ""
    ok, why = grade(case, text)
    return {
        "ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "case": case["id"], "agent": case["agent"],
        "model": model, "pass": ok and not out.get("is_error"), "why": why,
        "cost_usd": round(out.get("total_cost_usd") or 0, 4),
        "seconds": round(out.get("duration_ms", (time.time() - t0) * 1000) / 1000, 1),
        "turns": out.get("num_turns"), "output": text[:6000],
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--case")
    ap.add_argument("--models", default="haiku,sonnet,opus")
    ap.add_argument("--all-models", action="store_true")
    ap.add_argument("--budget", type=float, default=2.0)
    a = ap.parse_args()
    cases = json.loads((HERE / "cases.json").read_text())
    if a.case:
        cases = [c for c in cases if c["id"] == a.case]
    for case in cases:
        for model in a.models.split(","):
            r = run(case, model, a.budget)
            with RESULTS.open("a") as f:
                f.write(json.dumps(r) + "\n")
            print(f"{r['case']:<36} {model:<7} {'PASS' if r['pass'] else 'fail'} "
                  f"${r['cost_usd']:<7} {r['seconds']}s {'; '.join(r['why'])[:120]}", flush=True)
            if r["pass"] and not a.all_models:
                break


if __name__ == "__main__":
    main()
