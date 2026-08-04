#!/usr/bin/env bash
# Reset the broker's demo-scoped TRANSIENT state so a rehearsal starts clean:
#   * purge the fraud DMQ (acme/q/dmq/fraud) and the broker-default #DEAD_MSG_QUEUE
#     (drops quarantined poison + dead-lettered A2A sub-task failures)
#   * reset the Message Replay log (drops ALL captured events — incl. any poison —
#     so a Beat-4 "replay all" only replays events injected AFTER this reset)
#
# SAFE while agents run: it only deletes the dead-letter queues and the replay log,
# then re-provisions them via broker-setup.sh. It does NOT touch the live a2a/ingress
# queues, so the running agents and any in-flight work are unaffected.
#
# NOTE: resetting the replay log means events injected BEFORE this cannot be replayed.
# Inject the events you want to replay AFTER running this.
set -uo pipefail
cd "$(dirname "$0")/.."
set -a; [ -f .env ] && . ./.env; set +a

SEMP_URL="${SEMP_URL:-http://localhost:8080}"
SEMP_USER="${SEMP_USER:-admin}"
SEMP_PASS="${SEMP_PASS:-admin}"
VPN="${SOLACE_BROKER_VPN:-default}"
REPLAY_LOG="${REPLAY_LOG_NAME:-fraudReplayLog}"
CFG="$SEMP_URL/SEMP/v2/config/msgVpns/$VPN"

enc() { python3 -c "import urllib.parse,sys;print(urllib.parse.quote(sys.argv[1],safe=''))" "$1"; }
del() { curl -s -o /dev/null -w '%{http_code}' -u "$SEMP_USER:$SEMP_PASS" -X DELETE "$1"; }

echo "reset-broker: purge DMQs + reset replay log (vpn=$VPN)"
for q in "acme/q/dmq/fraud" "#DEAD_MSG_QUEUE"; do
  code="$(del "$CFG/queues/$(enc "$q")")"
  case "$code" in 200) echo "  ✔ purged $q";; 400) echo "  • $q absent (ok)";; *) echo "  ✖ $q -> HTTP $code";; esac
done
code="$(del "$CFG/replayLogs/$(enc "$REPLAY_LOG")")"
case "$code" in 200) echo "  ✔ reset replay log '$REPLAY_LOG'";; 400) echo "  • replay log '$REPLAY_LOG' absent (ok)";; *) echo "  ✖ replay log -> HTTP $code";; esac

echo "  re-provisioning (broker-setup.sh) ..."
if scripts/broker-setup.sh >/dev/null 2>&1; then
  echo "✔ broker reset complete — DMQs empty, replay log capturing fresh."
else
  echo "✖ broker-setup.sh failed after purge — run it manually."; exit 1
fi
