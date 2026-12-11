#!/usr/bin/env bash
# Install or upgrade the factory in a project repo.
#   bash install.sh /path/to/project
# Factory-owned files are refreshed on every run. Project-owned files are copied once, then they're yours.
set -euo pipefail

SRC="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
DST="${1:?usage: install.sh /path/to/project-repo}"
DST="$(cd "$DST" && pwd)"

git -C "$DST" rev-parse --is-inside-work-tree >/dev/null 2>&1 || { echo "$DST is not a git repo" >&2; exit 1; }
[ "$SRC" != "$DST" ] || { echo "install into a project, not into the factory repo itself" >&2; exit 1; }
python3 -c 'import sys; sys.exit(sys.version_info < (3, 9))' || { echo "needs python3 3.9 or newer" >&2; exit 1; }

mkdir -p "$DST/factory/bin" "$DST/.claude/agents" "$DST/.claude/skills"

# Factory-owned: refreshed every time.
rm -f "$DST"/factory/bin/*
cp "$SRC"/factory/bin/* "$DST/factory/bin/"
rm -f "$DST/factory/bin/"*.pyc; rm -rf "$DST/factory/bin/__pycache__"
chmod +x "$DST"/factory/bin/job "$DST"/factory/bin/forge "$DST"/factory/bin/gate "$DST"/factory/bin/route \
         "$DST"/factory/bin/plan "$DST"/factory/bin/intake-scan "$DST"/factory/bin/autorun
[ -e "$SRC/factory/dashboard.html" ] && cp "$SRC/factory/dashboard.html" "$DST/factory/dashboard.html"
for f in "$SRC"/.claude/agents/*.md; do [ -e "$f" ] || continue; cp "$f" "$DST/.claude/agents/"; done
for d in "$SRC"/.claude/skills/*/; do
  [ -d "$d" ] || continue
  name="$(basename "$d")"; rm -rf "$DST/.claude/skills/$name"; cp -R "$d" "$DST/.claude/skills/$name"
done

# Project-owned: copied once.
copied=()
once() { if [ ! -e "$DST/$2" ]; then cp "$SRC/$1" "$DST/$2"; copied+=("$2"); fi; }
once factory/config.json factory/config.json
once templates/checks.sh factory/checks.sh
once templates/project.md factory/project.md
if [ ! -e "$DST/AGENTS.md" ] && [ ! -e "$DST/CLAUDE.md" ]; then once templates/AGENTS.md AGENTS.md; fi

# A fresh config gets the repo's default branch.
if printf '%s\n' "${copied[@]:-}" | grep -qx factory/config.json; then
  base="$(git -C "$DST" symbolic-ref --short refs/remotes/origin/HEAD 2>/dev/null | sed 's#^origin/##' || true)"
  base="${base:-$(git -C "$DST" branch --show-current)}"
  python3 - "$DST/factory/config.json" "${base:-main}" <<'PY'
import json, sys
p, base = sys.argv[1], sys.argv[2]
c = json.load(open(p)); c["base_branch"] = base
open(p, "w").write(json.dumps(c, indent=2) + "\n")
PY
fi

# Runtime state stays out of git.
touch "$DST/.gitignore"
for line in "factory/jobs/" "factory/plans/" ".worktrees/"; do
  grep -qxF "$line" "$DST/.gitignore" || echo "$line" >> "$DST/.gitignore"
done

version="$(git -C "$SRC" describe --always --dirty 2>/dev/null || echo unknown)"
cat > "$DST/factory/FACTORY_VERSION" <<V
$version
Installed from $SRC. Files under factory/bin, factory/dashboard.html, .claude/agents and .claude/skills
are refreshed by every install: change them in the factory repo, not here.
V

echo "Factory $version installed in $DST"
if [ ${#copied[@]} -gt 0 ]; then echo "New project-owned files: ${copied[*]}"; fi
cat <<NEXT

Next:
  1. Fill in factory/project.md and delete its factory:template line.
  2. Make factory/checks.sh run this repo's tests and lint (it fails until you edit it).
  3. Check factory/config.json (base_branch, approval, concurrency, require_ci).
  4. Create the labels on GitHub:   factory/bin/forge setup
  5. Label an issue 'factory', then in Claude Code run:   /factory run
NEXT
