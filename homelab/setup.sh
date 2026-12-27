#!/usr/bin/env bash
# Sign in and start (or update) the factory. Run it again to rebuild or replace a token.
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")"
umask 077
touch .env
get() { sed -n "s/^$1=//p" .env; }
put() { local rest; rest="$(grep -v "^$1=" .env || true)"; printf '%s\n' "$rest" "$1=$2" | sed '/^$/d' > .env.new; mv .env.new .env; }
ask() { # name, prompt
  local v=""
  if [ -n "$(get "$1")" ]; then read -rsp "$2 (Enter keeps the saved one): " v; else while [ -z "$v" ]; do read -rsp "$2: " v; done; fi
  echo; [ -z "$v" ] || put "$1" "$(printf %s "$v" | tr -d '[:space:]')"
}

[ -n "$(get ALLOWED_HOSTS)" ] || put ALLOWED_HOSTS "${FACTORY_HOST:+$FACTORY_HOST,}localhost:8790,127.0.0.1:8790"
CLAUDE_CODE_OAUTH_TOKEN=x GH_TOKEN=x docker compose build

if [ -z "$(get CLAUDE_CODE_OAUTH_TOKEN)" ]; then
  echo; echo "1. Claude: open the link below, approve, and copy the token it prints."
  docker run --rm -it factory-runner claude setup-token
fi
ask CLAUDE_CODE_OAUTH_TOKEN "Paste the Claude token (hidden)"

if [ -z "$(get GH_TOKEN)" ]; then cat <<'T'

2. GitHub: create a fine-grained token at https://github.com/settings/personal-access-tokens/new
   Repository access: only the repositories the factory may work on.
   Repository permissions: Contents, Issues, Pull requests and Commit statuses: read and write. Actions: read.
T
fi
ask GH_TOKEN "Paste the GitHub token (hidden)"

docker compose up -d
echo "The factory is running."
