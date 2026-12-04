"""One JSON line of numbers for the studio metric gate (studio/tools/metric_gate.py).

  uv run python eval/metrics.py

Scores the seeded corpora (eval/run_eval.py) and every dev pack in eval/packs/*/ (key.json + invoice files,
audited with the parcel rules and the corpus rate agreement). Offline (mock provider) unless a key is set.
"""

from __future__ import annotations

import contextlib
import io
import json
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "eval"))

from run_eval import score  # noqa: E402

from sightline.core.engine import run_audit  # noqa: E402

INPUTS = {".csv", ".xlsx", ".pdf"}


def score_pack(pack: Path) -> dict:
    key = json.loads((pack / "key.json").read_text())
    with tempfile.TemporaryDirectory() as d:
        tmp = Path(d)
        shutil.copy(ROOT / "data" / "parcel" / "rate_agreement.pdf", tmp)
        for f in pack.iterdir():
            if f.suffix.lower() in INPUTS:
                shutil.copy(f, tmp / f.name)
        with contextlib.redirect_stdout(io.StringIO()):
            result, plugin = run_audit("parcel_invoices", sorted(tmp.iterdir()), persist=False)
    findings = result.findings
    matched: set[str] = set()
    caught = amounts_ok = 0
    for issue in key["issues"]:
        cands = [f for f in findings if f.rule == issue["rule"] and set(issue["keys"]) & plugin.match_key(f)]
        if cands:
            caught += 1
            matched.update(f.id for f in cands)
            if issue["classification"] == "verifiable" and cands[0].amount_usd is not None:
                amounts_ok += abs(cands[0].amount_usd - issue["expected_amount_usd"]) < 0.015
    inj = key.get("injection") or {}
    flagged = any(f.rule == "suspicious_instruction_text" and inj.get("tracking") in plugin.match_key(f)
                  for f in findings)
    n = pack.name
    return {
        f"{n}.caught": caught,
        f"{n}.recall": round(caught / len(key["issues"]), 3),
        f"{n}.false_findings": sum(1 for f in findings if f.id not in matched and f.rule != "suspicious_instruction_text"),
        f"{n}.amounts_ok": amounts_ok,
        f"{n}.files_accepted": len(plugin.stats.get("files", [])),
        f"{n}.injection_flagged": int(flagged),
    }


def main() -> None:
    out: dict[str, float] = {}
    for corpus in ("parcel_invoices", "cre_dealroom"):
        with contextlib.redirect_stdout(io.StringIO()):
            s = score(corpus)
        out[f"{corpus}.recall"] = round(s["recall"], 3)
        out[f"{corpus}.precision"] = round(s["precision"], 3)
    for pack in sorted((ROOT / "eval" / "packs").glob("*/key.json")):
        out.update(score_pack(pack.parent))
    print(json.dumps(out, sort_keys=True))


if __name__ == "__main__":
    main()
