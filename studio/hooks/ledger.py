#!/usr/bin/env python3
"""Append one line per agent action to the ledger (default studio/ledger.jsonl).

Logs metadata only: time, session, event, tool, agent, file path or a short command
prefix. Never logs file contents, prompts or tool output (they may contain data).
"""

import json
import os
import re
import time
from pathlib import Path

import sys

sys.path.insert(0, str(Path(__file__).parent))
from _common import config, project_dir, read_event  # noqa: E402

REDACT = re.compile(r"(?i)(key|token|secret|password)=\S+")


def summarize(tool: str, ti: dict) -> str:
    if tool == "Bash":
        return REDACT.sub(r"\1=***", (ti.get("command") or "")[:120])
    if "file_path" in ti:
        return ti["file_path"]
    if tool in ("Agent", "Task"):
        return ti.get("subagent_type") or ti.get("description", "")[:80]
    for k in ("pattern", "url", "skill"):
        if k in ti:
            return str(ti[k])[:120]
    return ""


def main() -> None:
    event = read_event()
    root = project_dir(event)
    path = root / config(event).get("ledger", "studio/ledger.jsonl")
    if not path.parent.exists():
        path = root / ".studio" / "ledger.jsonl"
        path.parent.mkdir(exist_ok=True)
    tool = event.get("tool_name", "")
    rec = {
        "ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "session": (event.get("session_id") or "")[:12],
        "event": event.get("hook_event_name", ""),
        "agent": event.get("agent_type") or os.environ.get("STUDIO_AGENT") or "main",
        "tool": tool,
        "target": summarize(tool, event.get("tool_input") or {}),
    }
    resp = event.get("tool_response")
    if isinstance(resp, dict) and "success" in resp:
        rec["ok"] = bool(resp["success"])
    with path.open("a") as f:
        f.write(json.dumps(rec) + "\n")


if __name__ == "__main__":
    main()
