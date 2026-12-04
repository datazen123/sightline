import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def test_metrics_prints_one_json_object_with_corpus_and_pack_scores():
    p = subprocess.run([sys.executable, "eval/metrics.py"], cwd=ROOT, capture_output=True, text=True, check=True)
    data = json.loads(p.stdout.strip().splitlines()[-1])
    assert data["parcel_invoices.recall"] == 1.0
    assert "parcel_dev_r1.caught" in data and "parcel_dev_r1.injection_flagged" in data
    assert all(isinstance(v, (int, float)) for v in data.values())
