#!/usr/bin/env python3
"""After a file edit, run the repo's fast check (lint + tests) and report failures to Claude.

Command comes from studio.config.json: {"check": "cd app && make check"}. If unset, does nothing.
PostToolUse cannot undo an edit; exit code 2 feeds the failure back so the agent fixes it.
"""

import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from _common import config, project_dir, read_event  # noqa: E402


def main() -> None:
    event = read_event()
    path = (event.get("tool_input") or {}).get("file_path", "")
    if path.endswith((".md", ".txt", ".jsonl")):
        return
    cfg = config(event)
    cmd = cfg.get("check")
    if not cmd:
        return
    r = subprocess.run(
        cmd, shell=True, cwd=project_dir(event), capture_output=True, text=True,  # noqa: S602
        timeout=int(cfg.get("check_timeout_s", 120)), check=False,
    )
    if r.returncode != 0:
        tail = (r.stdout + r.stderr).strip().splitlines()[-30:]
        print("Post-edit check failed (lint/tests). If you are in the tests-first step and only the new "
              "tests fail, that is expected; otherwise fix it:\n" + "\n".join(tail), file=sys.stderr)
        sys.exit(2)


if __name__ == "__main__":
    main()
