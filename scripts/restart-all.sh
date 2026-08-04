#!/usr/bin/env bash
# Restart one or both demos from the repo root: stop -> start.
#
#   scripts/restart-all.sh              # both
#   scripts/restart-all.sh event        # only the event-driven demo
#   scripts/restart-all.sh direct       # only the direct-call demo
#   SKIP_BROKER_SETUP=1 scripts/restart-all.sh   # skip broker re-provisioning
set -uo pipefail
cd "$(dirname "$0")/.."
target="${1:-both}"
[[ "$target" =~ ^(event|direct|both)$ ]] || { echo "usage: restart-all.sh [event|direct|both]"; exit 1; }

scripts/stop-all.sh "$target" || echo "(stop reported leftovers; continuing)" >&2
sleep 1
echo
scripts/start-all.sh "$target"
