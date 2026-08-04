#!/usr/bin/env bash
# Restart the whole demo cleanly: stop everything, (re)provision the broker, then
# bring the core agents + ingress gateway + dashboard back up.
#
# Use this to recover from a crashed/half-dead run (e.g. broker queues pruned out
# from under the agents, leaving live PIDs looping on "receiver terminated").
#
#   scripts/restart-all.sh                 # stop -> broker-setup -> run
#   SKIP_BROKER_SETUP=1 scripts/restart-all.sh   # skip re-provisioning (faster)
#
# Sanctions is NOT restarted (it's the Beat-3 live-join). After restart:
#   scripts/demo-op.sh sanctions up
set -euo pipefail
cd "$(dirname "$0")/.."

echo "==> Stopping current components (tracked + orphans, cwd-scoped) ..."
# stop-all.sh now does a robust cwd-scoped sweep + SIGKILL and exits non-zero if
# anything survives. Abort the restart rather than start duplicates on top.
if ! scripts/stop-all.sh; then
  echo "ERROR: could not fully stop existing components — aborting restart to avoid duplicates." >&2
  exit 1
fi

if [[ "${SKIP_BROKER_SETUP:-0}" != "1" ]]; then
  echo "==> Re-provisioning broker (replay log + fraud DMQ + ingress queue) ..."
  scripts/broker-setup.sh
else
  echo "==> Skipping broker-setup (SKIP_BROKER_SETUP=1)"
fi

echo "==> Starting components ..."
scripts/run-all.sh

echo
echo "Restart complete. Add Sanctions live (Beat 3):  scripts/demo-op.sh sanctions up"
