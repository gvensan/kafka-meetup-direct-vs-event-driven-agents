#!/usr/bin/env bash
# Start one or both demos from the repo root.
#
#   scripts/start-all.sh            # both: event-driven (mesh) + direct-call
#   scripts/start-all.sh event      # only the event-driven demo  -> console :8002
#   scripts/start-all.sh direct     # only the direct-call demo   -> console :8003
#
# Each demo stays fully self-contained - this just drives the per-demo scripts
# with the right cwd. SKIP_BROKER_SETUP=1 skips re-provisioning the broker.
set -uo pipefail
cd "$(dirname "$0")/.."
target="${1:-both}"

start_event() {
  echo "==== EVENT-DRIVEN (Solace Agent Mesh) ===================================="
  ( cd event-driven
    if [[ "${SKIP_BROKER_SETUP:-0}" != "1" ]]; then
      if ! scripts/broker-setup.sh; then
        echo "!! broker-setup failed - is the Solace container up? Skipping the event-driven start." >&2
        return 1
      fi
    fi
    scripts/run-all.sh )
}

start_direct() {
  echo "==== DIRECT-CALL (A2A over HTTP, no broker) ==============================="
  ( cd direct-call && scripts/run-all.sh )
}

rc=0
case "$target" in
  event)  start_event  || rc=1 ;;
  direct) start_direct || rc=1 ;;
  both)   start_event  || rc=1
          echo
          start_direct || rc=1 ;;
  *) echo "usage: start-all.sh [event|direct|both]"; exit 1 ;;
esac

echo
echo "Consoles:  Event-Driven http://localhost:8002   ·   Direct-Call http://localhost:8003"
echo "(each console's header has the mode switch to jump to the other)"
exit "$rc"
