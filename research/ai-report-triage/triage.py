"""Reproduce the AI-report triage baseline on curl's public HackerOne reports.

    python research/ai-report-triage/triage.py fetch   # download public report JSON + curl metadata
    python research/ai-report-triage/triage.py check   # version-pinned claim checks, prints the table

Labels:
  slop  = listed in curl's public "AI slop" collection (gist by Daniel Stenberg)
  valid = report linked from a confirmed curl CVE in https://curl.se/docs/vuln.json

Report bodies are NOT stored in this repo; `fetch` downloads them to .cache/ for local use.
Checks run against the curl release that was current on the day each report was filed,
so code that was refactored away later does not count against older valid reports.
"""

from __future__ import annotations

import csv
import json
import os
import re
import subprocess
import sys
import time
import urllib.request
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
CACHE = HERE / ".cache"
GIST = "https://gist.githubusercontent.com/bagder/07f7581f6e3d78ef37dfbfc81fd1d1cd/raw/slop.md"
VULN = "https://curl.se/docs/vuln.json"
RELEASES = "https://curl.se/docs/releases.csv"

PATH = re.compile(r"\b((?:lib|src|include|tests|packages|docs)/[\w./-]+\.(?:c|h))\b(?::(\d+))?")
FUNC = re.compile(r"\b((?:Curl|curl|Curl_\w|cf_|ws_|http2_|ssl_)\w*)\s*\(")


def get(url: str, headers: dict | None = None) -> bytes:
    req = urllib.request.Request(url, headers=headers or {"User-Agent": "sightline-research"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return r.read()


def fetch() -> None:
    (CACHE / "h1").mkdir(parents=True, exist_ok=True)
    slop = [int(x) for x in re.findall(r"hackerone\.com/reports/(\d+)\)", get(GIST).decode())]
    vuln = json.loads(get(VULN))
    valid = {}
    for v in vuln:
        for m in re.findall(r"hackerone\.com/reports/(\d+)", json.dumps(v)):
            valid[int(m)] = v["id"]
    (CACHE / "releases.csv").write_bytes(get(RELEASES))
    labels = [{"h1": i, "label": "slop", "cve": None} for i in slop]
    labels += [{"h1": i, "label": "valid", "cve": c} for i, c in valid.items()]
    (CACHE / "labels.json").write_text(json.dumps(labels))
    for x in labels:
        p = CACHE / "h1" / f"{x['h1']}.json"
        if p.exists():
            continue
        p.write_bytes(get(f"https://hackerone.com/reports/{x['h1']}.json", {"Accept": "application/json"}))
        time.sleep(0.8)  # be polite
    print(f"{len(slop)} slop, {len(valid)} valid reports cached in {CACHE}")


def version_on(day: str, releases: list[tuple[str, str]]) -> str | None:
    ver = None
    for d, v in releases:
        if d <= day:
            ver = v
    return ver


def check() -> None:
    rel = sorted((r[3], r[1]) for r in csv.reader(open(CACHE / "releases.csv"), delimiter=";"))
    repo = CACHE / "curl"
    if not repo.exists():
        subprocess.run(["git", "init", "-q", str(repo)], check=True)
        subprocess.run(["git", "-C", str(repo), "remote", "add", "origin", "https://github.com/curl/curl.git"], check=True)
    trees: dict[str, tuple] = {}

    def tree(v: str):
        if v not in trees:
            tag = "curl-" + v.replace(".", "_")
            subprocess.run(["git", "-C", str(repo), "fetch", "-q", "--depth", "1", "origin",
                            f"refs/tags/{tag}:refs/tags/{tag}"], check=True)
            files = set(subprocess.run(["git", "-C", str(repo), "ls-tree", "-r", "--name-only", tag],
                                       capture_output=True, text=True).stdout.split())
            syms = set(subprocess.run(["git", "-C", str(repo), "grep", "-h", "-I", "-o", "-E",
                                       "[A-Za-z_][A-Za-z0-9_]{3,}", tag, "--", "*.c", "*.h"],
                                      capture_output=True, text=True).stdout.split())
            trees[v] = (tag, files, {os.path.basename(f) for f in files}, syms)
        return trees[v]

    out = []
    for x in json.loads((CACHE / "labels.json").read_text()):
        j = json.loads((CACHE / "h1" / f"{x['h1']}.json").read_text())
        ver = version_on((j.get("created_at") or "")[:10], rel)
        if not ver:
            continue
        tag, files, base, syms = tree(ver)
        text = (j.get("title") or "") + "\n" + (j.get("vulnerability_information") or "")
        claims = []
        for p, ln in set(PATH.findall(text)):
            ok = p in files or os.path.basename(p) in base
            claims.append(("path", p, ok))
            if ok and ln and p in files:
                n = subprocess.run(["git", "-C", str(repo), "show", f"{tag}:{p}"],
                                   capture_output=True, text=True, errors="ignore").stdout.count("\n")
                claims.append(("line", f"{p}:{ln}", int(ln) <= n))
        for fn in set(FUNC.findall(text)):
            claims.append(("func", fn, fn in syms))
        out.append({"id": x["h1"], "label": x["label"], "claims": len(claims),
                    "missing": sum(not c[2] for c in claims)})

    ns = sum(o["label"] == "slop" for o in out)
    nv = sum(o["label"] == "valid" for o in out)
    print("| Rule | Slop caught | Valid wrongly flagged |\n|---|---|---|")
    for name, rule in [("any unverifiable claim", lambda o: o["missing"] >= 1),
                       ("2+ unverifiable claims", lambda o: o["missing"] >= 2),
                       ("≥50% of claims unverifiable", lambda o: o["claims"] and o["missing"] / o["claims"] >= .5)]:
        tp = sum(1 for o in out if o["label"] == "slop" and rule(o))
        fp = sum(1 for o in out if o["label"] == "valid" and rule(o))
        print(f"| {name} | {tp}/{ns} ({tp/ns:.0%}) | {fp}/{nv} ({fp/nv:.0%}) |")


if __name__ == "__main__":
    {"fetch": fetch, "check": check}[sys.argv[1] if len(sys.argv) > 1 else "check"]()
