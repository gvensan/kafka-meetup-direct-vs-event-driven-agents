#!/usr/bin/env bash
# Broker cleanup — the inverse of broker-setup.sh. Removes THIS demo's broker
# artifacts (durable queues, and optionally the replay log) so you can start from a
# clean slate — handy after namespace changes left orphaned durable queues, or
# before a fresh rehearsal.
#
# SAFE BY DESIGN:
#   * Run scripts/stop-all.sh FIRST. This refuses to delete a queue that still has a
#     bound consumer (a running agent) unless FORCE=1 — so it can't crash a live demo.
#   * It targets only THIS demo's queues by EXPLICIT name — never a wildcard delete —
#     so a sibling SAM project (e.g. sam-community) on the same broker is untouched.
#
# Usage:
#   scripts/broker-cleanup.sh            # delete the current demo's queues
#   scripts/broker-cleanup.sh --orphans  # + sweep orphaned old-namespace a2a queues
#   scripts/broker-cleanup.sh --replay   # + delete the replay log (broker-setup recreates it)
#   scripts/broker-cleanup.sh --all      # --orphans + --replay
#   FORCE=1 scripts/broker-cleanup.sh    # delete even queues that still have a consumer
set -uo pipefail
cd "$(dirname "$0")/.."
set -a; [ -f .env ] && . ./.env; set +a

SEMP_URL="${SEMP_URL:-http://localhost:8080}"
SEMP_USER="${SEMP_USER:-admin}"
SEMP_PASS="${SEMP_PASS:-admin}"
VPN="${SOLACE_BROKER_VPN:-default}"
NS="${NAMESPACE:-fraudmesh/}"; NS="${NS%/}"          # strip trailing slash
REPLAY_LOG="${REPLAY_LOG_NAME:-fraudReplayLog}"
CFG="$SEMP_URL/SEMP/v2/config/msgVpns/$VPN"
MON="$SEMP_URL/SEMP/v2/monitor/msgVpns/$VPN"

ORPHANS=0; REPLAY=0
for a in "$@"; do case "$a" in
  --orphans) ORPHANS=1 ;;
  --replay)  REPLAY=1 ;;
  --all)     ORPHANS=1; REPLAY=1 ;;
  -h|--help) sed -n '2,20p' "$0"; exit 0 ;;
  *) echo "unknown flag: $a (see --help)"; exit 1 ;;
esac; done

enc() { python3 -c "import urllib.parse,sys;print(urllib.parse.quote(sys.argv[1],safe=''))" "$1"; }
http() { curl -s -o /dev/null -w '%{http_code}' -u "$SEMP_USER:$SEMP_PASS" "$@"; }
q_exists()    { [[ "$(http "$MON/queues/$(enc "$1")")" == "200" ]]; }
q_consumers() { curl -s -u "$SEMP_USER:$SEMP_PASS" "$MON/queues/$(enc "$1")/txFlows?count=5" \
                | python3 -c "import sys,json;print(len(json.load(sys.stdin).get('data',[])))" 2>/dev/null || echo 0; }

del_queue() {  # del_queue <name>
  local q="$1"
  q_exists "$q" || { echo "  • $q (absent)"; return; }
  local c; c="$(q_consumers "$q")"
  if [[ "$c" != "0" && "${FORCE:-0}" != "1" ]]; then
    echo "  ⚠ $q has $c consumer(s) — SKIPPED (stop the agent first, or FORCE=1)"; return
  fi
  local code; code="$(http -X DELETE "$CFG/queues/$(enc "$q")")"
  [[ "$code" == "200" ]] && echo "  ✔ deleted $q" || echo "  ✖ $q -> HTTP $code"
}

echo "Broker cleanup via SEMP @ $SEMP_URL (vpn=$VPN, namespace=$NS)"

echo "[1] Demo queues (ingress, fraud DMQ, sanctions, ${NS}/q/a2a/*) ..."
for q in \
  "acme/q/ingress/fraud" "acme/q/dmq/fraud" "acme/q/sanctions/scored" \
  "$NS/q/a2a/FraudInvestigator" "$NS/q/a2a/Intake" "$NS/q/a2a/FraudScoring" \
  "$NS/q/a2a/Enrichment" "$NS/q/a2a/Decision" "$NS/q/a2a/Sanctions"; do
  del_queue "$q"
done

if [[ "$ORPHANS" == "1" ]]; then
  echo "[2] Orphaned a2a queues in OTHER namespaces (unique demo agent names only) ..."
  # Match /q/a2a/<Name>$ where <Name> is UNIQUE to this demo — sam-community has none
  # of these (its agents are OrchestratorAgent/BuiltInTools/FindMyIp/SamGeoInformation/
  # SamMermaid). FraudInvestigator is unique to this demo too, so it is safe to
  # sweep across namespaces alongside the specialists.
  curl -s -u "$SEMP_USER:$SEMP_PASS" "$MON/queues?select=queueName&count=1000" \
    | python3 -c "
import sys,json,re
uniq=('FraudInvestigator','Intake','FraudScoring','Enrichment','Decision','Sanctions')
for x in json.load(sys.stdin).get('data',[]):
    q=x['queueName']
    if q.startswith('#'):        # skip #P2P/QTMP temporary + reserved
        continue
    m=re.search(r'/q/a2a/([A-Za-z]+)\$', q)
    if m and m.group(1) in uniq: print(q)" \
    | while IFS= read -r q; do [[ -n "$q" ]] && del_queue "$q"; done
fi

if [[ "$REPLAY" == "1" ]]; then
  echo "[3] Delete replay log '$REPLAY_LOG' (broker-setup.sh recreates it) ..."
  # Only our named log — never the broker-shared 'defaultLog'.
  if [[ "$REPLAY_LOG" == "defaultLog" ]]; then
    echo "  • REPLAY_LOG is 'defaultLog' (broker-shared) — refusing to delete; skip"
  elif [[ "$(http "$CFG/replayLogs/$(enc "$REPLAY_LOG")")" == "200" ]]; then
    code="$(http -X DELETE "$CFG/replayLogs/$(enc "$REPLAY_LOG")")"
    [[ "$code" == "200" ]] && echo "  ✔ deleted replay log '$REPLAY_LOG'" || echo "  ✖ replay log -> HTTP $code"
  else
    echo "  • replay log '$REPLAY_LOG' absent (skip)"
  fi
fi

echo
echo "✔ Cleanup done. Re-provision the broker with:  scripts/broker-setup.sh"
