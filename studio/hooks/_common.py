"""Shared helpers for studio hooks. Standard library only, so hooks run in any repo."""

import json
import os
import sys
from pathlib import Path


def read_event() -> dict:
    try:
        return json.load(sys.stdin)
    except (json.JSONDecodeError, ValueError):
        return {}


def project_dir(event: dict) -> Path:
    return Path(os.environ.get("CLAUDE_PROJECT_DIR") or event.get("cwd") or os.getcwd())


def config(event: dict) -> dict:
    """Optional per-repo settings in studio.config.json at the project root."""
    path = project_dir(event) / "studio.config.json"
    if path.exists():
        try:
            return json.loads(path.read_text())
        except json.JSONDecodeError:
            return {}
    return {}


def block(reason: str) -> None:
    """Exit code 2 blocks the tool call; stderr is shown to Claude."""
    print(reason, file=sys.stderr)
    sys.exit(2)
