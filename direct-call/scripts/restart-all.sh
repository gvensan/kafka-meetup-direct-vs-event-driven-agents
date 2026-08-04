#!/usr/bin/env bash
# Full restart of the DIRECT-CALL demo: stop everything, then bring it all back
# (console backend + 4 specialists + orchestrator). No broker to provision here.
#
# Usage:
#   scripts/restart-all.sh
#
# Note: a restart resets the RUNTIME only. Anything that was in flight when you
# stopped is gone for good - there is no queue in this demo. State stores
# (db/*.db) are kept; clear them from the console's Reset button if needed.
set -uo pipefail
cd "$(dirname "$0")/.."

echo "== Stopping direct-call demo =="
if ! scripts/stop-all.sh; then
  echo "stop-all reported leftovers; continuing anyway" >&2
fi

sleep 1

echo
echo "== Starting direct-call demo =="
scripts/run-all.sh

echo
echo "Restart complete. Sanctions starts UNWIRED (Beat 3):  scripts/demo-op.sh sanctions up"
