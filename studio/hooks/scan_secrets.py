#!/usr/bin/env python3
"""Block commits that contain secrets.

As a PreToolUse hook (Bash): if the command runs `git commit`, scan the staged diff.
As a CLI: `scan_secrets.py --all` scans every tracked file (used in CI).
"""

import re
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from _common import block, project_dir, read_event  # noqa: E402

PATTERNS = {
    "AWS access key": r"AKIA[0-9A-Z]{16}",
    "private key block": r"-----BEGIN (?:RSA |EC |OPENSSH |DSA |PGP )?PRIVATE KEY-----",
    "GitHub token": r"\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{36,}\b|\bgithub_pat_[A-Za-z0-9_]{40,}",
    "Anthropic key": r"\bsk-ant-[A-Za-z0-9_\-]{20,}",
    "OpenAI-style key": r"\bsk-(?:proj-)?[A-Za-z0-9]{32,}",
    "Google API key": r"\bAIza[0-9A-Za-z_\-]{35}\b",
    "Slack token": r"\bxox[abprs]-[A-Za-z0-9-]{10,}",
    "Stripe live key": r"\b[rs]k_live_[A-Za-z0-9]{20,}",
    "Clerk secret key": r"\bsk_live_[A-Za-z0-9]{20,}",
    "credential in URL": r"[a-z]+://[^\s/:@]+:[^\s/@]{6,}@",
    "assigned secret": (
        r"(?i)\b(?:api[_-]?key|secret|password|passwd|token)\b\s*[:=]\s*['\"][A-Za-z0-9_\-/+=]{16,}['\"]"
    ),
}
BLOCKED_FILES = re.compile(r"(^|/)(\.env(\.[^/]*)?|id_rsa|id_ed25519|.*\.pem|.*\.p12|credentials\.json)$")
ALLOWED_FILES = re.compile(r"(^|/)\.env\.example$")
COMPILED = {name: re.compile(p) for name, p in PATTERNS.items()}


def scan_text(text: str, where: str) -> list[str]:
    hits = []
    for i, line in enumerate(text.splitlines(), 1):
        if "studio-allow-secret" in line:  # explicit, reviewable opt-out for test fixtures
            continue
        for name, rx in COMPILED.items():
            if rx.search(line):
                hits.append(f"{where}:{i}: {name}")
    return hits


def scan_staged(cwd: Path) -> list[str]:
    names = subprocess.run(
        ["git", "diff", "--cached", "--name-only", "--diff-filter=ACMR"],
        cwd=cwd, capture_output=True, text=True, check=False,
    ).stdout.split()
    hits = [f"{n}: blocked file type" for n in names if BLOCKED_FILES.search(n) and not ALLOWED_FILES.search(n)]
    diff = subprocess.run(
        ["git", "diff", "--cached", "-U0", "--diff-filter=ACMR"],
        cwd=cwd, capture_output=True, text=True, check=False,
    ).stdout
    added = "\n".join(ln[1:] for ln in diff.splitlines() if ln.startswith("+") and not ln.startswith("+++"))
    return hits + scan_text(added, "staged diff")


def scan_all(cwd: Path) -> list[str]:
    files = subprocess.run(
        ["git", "ls-files"], cwd=cwd, capture_output=True, text=True, check=False
    ).stdout.split()
    hits = []
    for f in files:
        if BLOCKED_FILES.search(f) and not ALLOWED_FILES.search(f):
            hits.append(f"{f}: blocked file type")
            continue
        p = cwd / f
        try:
            if p.stat().st_size > 2_000_000:
                continue
            hits += scan_text(p.read_text(errors="ignore"), f)
        except (OSError, UnicodeDecodeError):
            continue
    return hits


def main() -> None:
    if "--all" in sys.argv:
        hits = scan_all(Path.cwd())
        for h in hits:
            print(h)
        sys.exit(1 if hits else 0)
    event = read_event()
    cmd = (event.get("tool_input") or {}).get("command", "")
    if not re.search(r"\bgit\b[^|;&]*\bcommit\b", cmd):
        return
    hits = scan_staged(project_dir(event))
    if hits:
        block("Commit blocked: possible secrets.\n" + "\n".join(hits[:20]) +
              "\nRemove them (use env vars / a secret manager). For a fake test value, add "
              "'studio-allow-secret' on that line.")


if __name__ == "__main__":
    main()
