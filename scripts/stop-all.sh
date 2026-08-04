#!/usr/bin/env bash
# Stop one or both demos from the repo root.
#
#   scripts/stop-all.sh             # both
#   scripts/stop-all.sh event       # only the event-driven demo
#   scripts/stop-all.sh direct      # only the direct-call demo
set -uo pipefail
cd "$(dirname "$0")/.."
target="${1:-both}"

rc=0
if [[ "$target" == "event" || "$target" == "both" ]]; then
  echo "==== EVENT-DRIVEN: stopping ===="
  ( cd event-driven && scripts/stop-all.sh ) || rc=1
fi
if [[ "$target" == "direct" || "$target" == "both" ]]; then
  echo "==== DIRECT-CALL: stopping ===="
  ( cd direct-call && scripts/stop-all.sh ) || rc=1
fi
[[ "$target" =~ ^(event|direct|both)$ ]] || { echo "usage: stop-all.sh [event|direct|both]"; exit 1; }
exit "$rc"
