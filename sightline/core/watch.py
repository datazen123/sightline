"""Watch a folder and alert once per new finding.

Built for a cron job or a scheduler: each pass audits everything in the
folder, gives every finding a stable fingerprint, and reports only the ones
never seen before. Re-running on the same files alerts nothing, so a job can
run every few minutes without paging anyone twice. The fingerprint ignores
run-specific ids (P001...) and is built from what identifies the problem: the
corpus, the rule, the documents' own keys (tracking numbers, invoice ids) and
the computed amount. If an amount changes, that is a new alert.

Alerts are stored in the ``alerts`` table (DuckDB locally, BigQuery-portable
columns) and appended to ``runs/alerts.jsonl`` for anything that tails a log.
"""

from __future__ import annotations

import hashlib
import json
import time
from datetime import UTC, datetime
from pathlib import Path

from sightline.core import store
from sightline.core.engine import run_audit
from sightline.core.plugins import get_plugin
from sightline.core.schema import AuditResult, Finding


def fingerprint(f: Finding) -> str:
    keys = {k: v for k, v in f.keys.items() if k != "billed_on"}
    keys["billed_on"] = sorted((f.keys.get("billed_on") or {}).keys())
    amount = None if f.amount_usd is None else f"{f.amount_usd:.2f}"
    raw = json.dumps([f.corpus, f.rule, keys, amount], sort_keys=True, default=str)
    return hashlib.sha256(raw.encode()).hexdigest()[:20]


def _files(corpus: str, folder: Path) -> list[Path]:
    accepts = get_plugin(corpus).config.accepts
    return sorted(p for p in folder.iterdir() if p.is_file() and p.suffix.lower() in accepts)


def watch_once(corpus: str, folder: Path, db: Path | None = None, log: Path | None = None
               ) -> tuple[AuditResult, list[Finding]]:
    """One pass. Returns the audit and the findings that are new since the
    last pass (an empty list when nothing changed)."""
    files = _files(corpus, folder)
    if not files:
        raise ValueError(f"no {corpus} files in {folder}")
    result, _ = run_audit(corpus, files, persist=True)
    con = store.connect(db)
    try:
        seen = {r[0] for r in con.execute("SELECT fingerprint FROM alerts WHERE corpus = ?", [corpus]).fetchall()}
        now = datetime.now(UTC).isoformat(timespec="seconds")
        new: list[Finding] = []
        for f in result.findings:
            fp = fingerprint(f)
            if fp in seen:
                continue
            seen.add(fp)
            new.append(f)
            con.execute("INSERT INTO alerts VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                        [fp, corpus, f.rule, f.title, f.classification, f.amount_usd, result.run_id, now])
    finally:
        con.close()
    if new:
        log = log or store.DB_PATH.parent / "alerts.jsonl"
        log.parent.mkdir(parents=True, exist_ok=True)
        with log.open("a") as fh:
            for f in new:
                fh.write(json.dumps({"at": now, "run_id": result.run_id, "fingerprint": fingerprint(f),
                                     **f.model_dump(include={"corpus", "rule", "title", "classification",
                                                             "amount_usd", "keys", "explanation"})},
                                    default=str) + "\n")
    return result, new


def watch(corpus: str, folder: Path, interval: int, passes: int | None = None, on_pass=None) -> None:
    """Loop ``watch_once`` every ``interval`` seconds (``passes`` limits it, for tests)."""
    n = 0
    while passes is None or n < passes:
        out = watch_once(corpus, folder)
        if on_pass:
            on_pass(*out)
        n += 1
        if passes is None or n < passes:
            time.sleep(interval)
