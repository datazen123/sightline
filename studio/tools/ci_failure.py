#!/usr/bin/env python3
"""Read-only CI helper for the ops-watcher: failed jobs, failed steps and the log lines around errors.

  python3 studio/tools/ci_failure.py <owner/repo> <run_id>

Uses `gh api` GET requests only. One simple command is easy to allowlist, unlike ad-hoc
shell pipelines, which a strict permission mode refuses.
"""

import json
import re
import subprocess
import sys

ERR = re.compile(r"(FAILED|Error|error:|AssertionError|Traceback|##\[error\]|failed,|E   )")


def gh(path: str) -> str:
    return subprocess.run(["gh", "api", path], capture_output=True, text=True, check=True).stdout


def main() -> None:
    repo, run_id = sys.argv[1], sys.argv[2]
    if not re.fullmatch(r"[\w.-]+/[\w.-]+", repo) or not run_id.isdigit():
        sys.exit("usage: ci_failure.py owner/repo run_id")
    run = json.loads(gh(f"repos/{repo}/actions/runs/{run_id}"))
    print(f"run {run_id}: {run['name']} {run['status']}/{run['conclusion']} event={run['event']} "
          f"branch={run['head_branch']} sha={run['head_sha'][:7]} url={run['html_url']}")
    jobs = json.loads(gh(f"repos/{repo}/actions/runs/{run_id}/jobs"))["jobs"]
    for j in jobs:
        failed = [s["name"] for s in j.get("steps", []) if s.get("conclusion") == "failure"]
        print(f"job {j['name']}: {j['conclusion']}" + (f" — failed steps: {failed}" if failed else ""))
        if j["conclusion"] != "failure":
            continue
        log = gh(f"repos/{repo}/actions/jobs/{j['id']}/logs").splitlines()
        hits = [i for i, line in enumerate(log) if ERR.search(line)]
        shown: set[int] = set()
        for i in hits[:12]:
            for k in range(max(0, i - 3), min(len(log), i + 4)):
                if k not in shown:
                    shown.add(k)
                    print("  | " + log[k][:300])
        if not hits:
            print("  | (no error lines matched; last 40 lines)")
            for line in log[-40:]:
                print("  | " + line[:300])


if __name__ == "__main__":
    main()
