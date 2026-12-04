#!/usr/bin/env bash
# Install the CTO studio into another git repo in about a minute.
#   bash studio/install.sh /path/to/target-repo
# Copies the studio folder, adds CLAUDE.md / STATUS.md / studio.config.json templates if missing,
# and registers the plugin in the target repo's .claude/settings.json. Never overwrites your files.
set -euo pipefail

SRC="$(cd "$(dirname "$0")" && pwd)"
DST="${1:?usage: install.sh /path/to/target-repo}"
DST="$(cd "$DST" && pwd)"
[ -d "$DST/.git" ] || { echo "error: $DST is not a git repo" >&2; exit 1; }

echo "→ copying studio into $DST/studio"
mkdir -p "$DST/studio"
python3 - "$SRC" "$DST/studio" <<'PY'
import shutil, sys
skip = {"data", "ledger.jsonl", "results.jsonl", "tests", "__pycache__"}
shutil.copytree(sys.argv[1], sys.argv[2], dirs_exist_ok=True, ignore=lambda d, names: {n for n in names if n in skip})
PY
mkdir -p "$DST/studio/time/data"

for f in CLAUDE.md STATUS.md studio.config.json; do
  if [ -e "$DST/$f" ]; then echo "  keep existing $f"; else cp "$SRC/templates/$f" "$DST/$f"; echo "  added $f"; fi
done

mkdir -p "$DST/.claude-plugin" "$DST/.claude"
if [ ! -e "$DST/.claude-plugin/marketplace.json" ]; then
  cat > "$DST/.claude-plugin/marketplace.json" <<'JSON'
{
  "name": "cto-studio-marketplace",
  "owner": { "name": "CTO Studio" },
  "plugins": [{ "name": "cto-studio", "source": "./studio" }]
}
JSON
  echo "  added .claude-plugin/marketplace.json"
fi

python3 - "$DST/.claude/settings.json" <<'PY'
import json, pathlib, sys
p = pathlib.Path(sys.argv[1])
s = json.loads(p.read_text()) if p.exists() else {}
s.setdefault("extraKnownMarketplaces", {})["cto-studio-marketplace"] = {"source": {"source": "directory", "path": "."}}
s.setdefault("enabledPlugins", {})["cto-studio@cto-studio-marketplace"] = True
deny = s.setdefault("permissions", {}).setdefault("deny", [])
for rule in ["Bash(git push --force:*)", "Bash(gh pr merge:*)", "Read(./.env)", "Read(./.env.*)"]:
    if rule not in deny:
        deny.append(rule)
p.write_text(json.dumps(s, indent=2) + "\n")
print("  updated .claude/settings.json")
PY

grep -qxF 'studio/time/data/.timer.json' "$DST/.gitignore" 2>/dev/null || echo 'studio/time/data/.timer.json' >> "$DST/.gitignore"

cat <<'TXT'

Done. Next (about 5 minutes):
  1. Edit CLAUDE.md: product paragraph + test/lint/run commands.
  2. Edit studio.config.json: "check" = your fast lint+test command.
  3. Open Claude Code in the repo and trust the folder; run /plugin to confirm cto-studio is enabled.
     (Or for one session: claude --plugin-dir ./studio)
  4. Try it: /cto-studio:ship-a-feature <issue number>
  5. Log your own minutes as you review: python3 studio/time/studio_time.py start review --issue <n>
TXT
