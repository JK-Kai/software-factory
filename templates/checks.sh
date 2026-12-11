#!/usr/bin/env bash
# The factory's gate. It runs inside a job's worktree. Exit 0 only when the branch is fit to review:
# tests, lint, type checks, build. Keep it fast (config: checks_timeout_minutes).
set -euo pipefail

echo "factory/checks.sh is the template. Make it run this repo's checks." >&2
exit 1
