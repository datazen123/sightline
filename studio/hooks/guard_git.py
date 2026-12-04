#!/usr/bin/env python3
"""Refuse pushes to protected branches and any merge done by an agent.

PreToolUse hook on Bash. Protected branches default to main/master; override with
{"protected_branches": [...]} in studio.config.json.
"""

import re
import shlex
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from _common import block, config, project_dir, read_event  # noqa: E402


def current_branch(cwd: Path) -> str:
    return subprocess.run(
        ["git", "rev-parse", "--abbrev-ref", "HEAD"], cwd=cwd, capture_output=True, text=True, check=False
    ).stdout.strip()


def check(cmd: str, branch: str, protected: set[str]) -> str | None:
    for part in re.split(r"&&|\|\||;|\|", cmd):
        try:
            words = shlex.split(part)
        except ValueError:
            words = part.split()
        if not words:
            continue
        if words[:2] == ["gh", "pr"] and len(words) > 2 and words[2] == "merge":
            return "Agents never merge. Ask the human to merge the PR."
        if words[0] == "gh" and "api" in words and any(re.search(r"/pulls/\d+/merge\b", w) for w in words):
            return "Agents never merge. Ask the human to merge the PR."
        if "git" not in words or "push" not in words:
            continue
        args = words[words.index("push") + 1:]
        if any(a in ("--force", "-f", "--mirror", "--all") for a in args):
            return "Force / mirror / all-branch pushes are not allowed for agents."
        refs = [a for a in args if not a.startswith("-")]
        targets = [r.split(":")[-1].removeprefix("refs/heads/").lstrip("+") for r in refs[1:]]
        if not targets:
            targets = [branch]
        hit = sorted(set(targets) & protected)
        if hit:
            return f"Push to protected branch {hit[0]!r} refused. Push a feature branch and open a PR."
    return None


def main() -> None:
    event = read_event()
    cmd = (event.get("tool_input") or {}).get("command", "")
    protected = set(config(event).get("protected_branches", ["main", "master"]))
    reason = check(cmd, current_branch(project_dir(event)), protected)
    if reason:
        block(reason)


if __name__ == "__main__":
    main()
