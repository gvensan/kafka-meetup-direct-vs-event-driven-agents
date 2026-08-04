#!/usr/bin/env bash
# REAL one-time broker setup via SEMP v2 config (spec §4, §13, §16).
#
# MUST run BEFORE any events flow — you cannot replay events that flowed while the
# replay log was off. It:
#   1. Enables Message Replay on the VPN (reuses the one allowed replay log, sizes it)
#      and pins its topic filter to the INGRESS publish topic acme/ops/fraud/> —
#      pruning any stray filter — so Beat-4 native replay has exactly those events.
#   2. Provisions the fraud-scoped Dead Message Queue acme/q/dmq/fraud — poison from
#      the ingress parks HERE after max-redelivery — plus #DEAD_MSG_QUEUE as the
#      broker-default fallback for any queue still pointing at the well-known name.
#   3. Provisions the durable ingress queue acme/q/ingress/fraud: subscribed to
#      acme/ops/fraud/>, dead-letters to the fraud DMQ, and is the SAME queue the
#      ingress consumer replays from NATIVELY in Beat 4 (with_message_replay — NO
#      separate replay queue, NO replay app). The gateway binds it and turns each
#      flagged event into an A2A task (now addressed to the FraudInvestigator).
#
# It does NOT provision the agents' A2A queues (fraudmesh/q/a2a/*) — SAM agents
# create/bind those themselves at startup. Idempotent + self-healing: safe to re-run.
set -uo pipefail
cd "$(dirname "$0")/.."

set -a; [ -f .env ] && . ./.env; set +a

SEMP_URL="${SEMP_URL:-http://localhost:8080}"
SEMP_USER="${SEMP_USER:-admin}"
SEMP_PASS="${SEMP_PASS:-admin}"
VPN="${SOLACE_BROKER_VPN:-default}"
REPLAY_LOG="${REPLAY_LOG_NAME:-fraudReplayLog}"
REPLAY_LOG_MB="${REPLAY_LOG_MB:-10}"
INGRESS_QUEUE="${INGRESS_QUEUE:-acme/q/ingress/fraud}"
# Fraud-scoped Dead Message Queue (poison from the ingress lands here). Solace lets
# each queue point its `deadMsgQueue` attribute at any queue — so instead of the
# generic well-known #DEAD_MSG_QUEUE we use a name that reflects the scope.
DMQ_NAME="${FRAUD_DMQ_NAME:-acme/q/dmq/fraud}"
MAX_REDELIVERY="${MAX_REDELIVERY:-5}"
INGRESS_WILDCARD="acme/ops/fraud/>"

CFG="$SEMP_URL/SEMP/v2/config/msgVpns/$VPN"

urlenc() { python3 -c "import urllib.parse,sys; print(urllib.parse.quote(sys.argv[1], safe=''))" "$1"; }

# POST a JSON body to a collection; tolerate "already exists" (400).
semp_create() {  # semp_create <url> <json> <label>
  local url="$1" body="$2" label="$3"
  local resp code
  resp="$(curl -s -o /dev/null -w '%{http_code}' -u "$SEMP_USER:$SEMP_PASS" \
          -H 'Content-Type: application/json' -X POST "$url" -d "$body")"
  code="$resp"
  if [[ "$code" == "200" ]]; then
    echo "  ✔ created $label"
  elif [[ "$code" == "400" ]]; then
    echo "  • $label already exists (ok)"
  else
    echo "  ✖ $label -> HTTP $code"; FAILED=1
  fi
}

# PATCH an object (used to ensure replay log is enabled even if it pre-existed).
semp_patch() {  # semp_patch <url> <json> <label>
  local url="$1" body="$2" label="$3"
  local code
  code="$(curl -s -o /dev/null -w '%{http_code}' -u "$SEMP_USER:$SEMP_PASS" \
          -H 'Content-Type: application/json' -X PATCH "$url" -d "$body")"
  [[ "$code" == "200" ]] && echo "  ✔ ensured $label" || echo "  • $label patch -> HTTP $code"
}

FAILED=0
echo "Broker setup via SEMP @ $SEMP_URL (vpn=$VPN)"

# A message-VPN supports ONLY ONE replay log. If one already exists we use it
# (and ensure it is capturing); otherwise we create one.
echo "[1/3] Message Replay log ..."
EXISTING_LOG="$(curl -s -u "$SEMP_USER:$SEMP_PASS" "$CFG/replayLogs" \
  | python3 -c "import sys,json
d=json.load(sys.stdin).get('data',[])
on=[x for x in d if x.get('ingressEnabled')]
print((on[0] if on else (d[0] if d else {})).get('replayLogName',''))" 2>/dev/null)"
if [[ -n "$EXISTING_LOG" ]]; then
  echo "  • using existing replay log '$EXISTING_LOG' (ensuring it is capturing)"
  semp_patch "$CFG/replayLogs/$(urlenc "$EXISTING_LOG")" \
    "{\"ingressEnabled\":true,\"egressEnabled\":true}" "replay log '$EXISTING_LOG' enabled"
  USE_LOG="$EXISTING_LOG"
else
  semp_create "$CFG/replayLogs" \
    "{\"msgVpnName\":\"$VPN\",\"replayLogName\":\"$REPLAY_LOG\",\"maxSpoolUsage\":$REPLAY_LOG_MB,\"ingressEnabled\":true,\"egressEnabled\":true}" \
    "replay log '$REPLAY_LOG'"
  USE_LOG="$REPLAY_LOG"
fi

# The log must capture ONLY the ingress feed (acme/ops/fraud/>). Without a filter it
# logs EVERY topic — A2A traffic then floods the fixed-size log and can trim out the
# flagged events Beat-4 needs. Enabling filtering requires PATCHing topicFilterEnabled
# (adding a subscription alone does NOT enable it), then adding our subscription.
# A freshly (re)created log comes back unfiltered, so we always (re)assert this.
semp_patch "$CFG/replayLogs/$(urlenc "$USE_LOG")" \
  '{"topicFilterEnabled":true}' "replay-log topic filtering enabled"
semp_create "$CFG/replayLogs/$(urlenc "$USE_LOG")/topicFilterSubscriptions" \
  "{\"msgVpnName\":\"$VPN\",\"replayLogName\":\"$USE_LOG\",\"topicFilterSubscription\":\"$INGRESS_WILDCARD\"}" \
  "replay-log topic filter '$INGRESS_WILDCARD'"
# Self-heal: prune any stray subscription (e.g. a mistaken fraudmesh/q/a2a/>) so the
# log captures exactly what Beat-4 replay needs and nothing dead.
STRAY="$(curl -s -u "$SEMP_USER:$SEMP_PASS" \
  "$CFG/replayLogs/$(urlenc "$USE_LOG")/topicFilterSubscriptions?select=topicFilterSubscription" \
  | python3 -c "import sys,json
keep='$INGRESS_WILDCARD'
for s in json.load(sys.stdin).get('data',[]):
    t=s.get('topicFilterSubscription')
    if t and t!=keep: print(t)" 2>/dev/null)"
while IFS= read -r t; do
  [[ -n "$t" ]] || continue
  code="$(curl -s -o /dev/null -w '%{http_code}' -u "$SEMP_USER:$SEMP_PASS" \
    -X DELETE "$CFG/replayLogs/$(urlenc "$USE_LOG")/topicFilterSubscriptions/$(urlenc "$t")")"
  [[ "$code" == "200" ]] && echo "  ✔ pruned stray replay filter '$t'" || echo "  • prune '$t' -> HTTP $code"
done <<< "$STRAY"

echo "[2/3] Fraud-scoped Dead Message Queue '$DMQ_NAME' ..."
semp_create "$CFG/queues" \
  "{\"msgVpnName\":\"$VPN\",\"queueName\":\"$DMQ_NAME\",\"accessType\":\"exclusive\",\"egressEnabled\":true,\"ingressEnabled\":true,\"permission\":\"consume\",\"maxMsgSpoolUsage\":50}" \
  "fraud DMQ '$DMQ_NAME'"
# Keep the broker-default #DEAD_MSG_QUEUE too, as the fallback DMQ for any queue
# (e.g. the SAM-provisioned A2A queues) that still points at the well-known name.
semp_create "$CFG/queues" \
  "{\"msgVpnName\":\"$VPN\",\"queueName\":\"#DEAD_MSG_QUEUE\",\"accessType\":\"exclusive\",\"egressEnabled\":true,\"ingressEnabled\":true,\"permission\":\"delete\",\"maxMsgSpoolUsage\":50}" \
  "#DEAD_MSG_QUEUE (broker-default fallback)"

echo "[3/3] Ingress queue '$INGRESS_QUEUE' -> DMQ '$DMQ_NAME' (max-redelivery $MAX_REDELIVERY) ..."
# Pre-provision the ingress queue: poison dead-letters to the FRAUD-scoped DMQ, and
# it is the SAME queue the ingress consumer replays from in Beat 4 (native
# with_message_replay on the ingress consumer — no separate replay queue). The
# adapter binds to this existing queue and preserves the deadMsgQueue setting.
# create-then-patch so it works whether or not the queue already exists.
semp_create "$CFG/queues" \
  "{\"msgVpnName\":\"$VPN\",\"queueName\":\"$INGRESS_QUEUE\",\"accessType\":\"exclusive\",\"egressEnabled\":true,\"ingressEnabled\":true,\"permission\":\"consume\",\"maxRedeliveryCount\":$MAX_REDELIVERY,\"deadMsgQueue\":\"$DMQ_NAME\",\"maxMsgSpoolUsage\":100}" \
  "ingress queue '$INGRESS_QUEUE'"
semp_patch "$CFG/queues/$(urlenc "$INGRESS_QUEUE")" \
  "{\"maxRedeliveryCount\":$MAX_REDELIVERY,\"deadMsgQueue\":\"$DMQ_NAME\"}" \
  "ingress queue -> DMQ '$DMQ_NAME'"
semp_create "$CFG/queues/$(urlenc "$INGRESS_QUEUE")/subscriptions" \
  "{\"msgVpnName\":\"$VPN\",\"queueName\":\"$INGRESS_QUEUE\",\"subscriptionTopic\":\"$INGRESS_WILDCARD\"}" \
  "ingress queue subscription '$INGRESS_WILDCARD'"

echo
# --- A2A queues: best-effort switch to NON-EXCLUSIVE (horizontal scaling) ----
# SAM's app layer does not forward queue_non_exclusive to its broker_input, so
# the access type is enforced here. PATCH succeeds when the queue exists and has
# no bound exclusive consumer; otherwise demo-op.sh `scale` applies it during
# its bounce. Purely self-healing — failures are not fatal.
NS="${NAMESPACE:-fraudmesh/}"
for AGENT in FraudInvestigator Intake FraudScoring Enrichment Decision Sanctions; do
  QENC=$(python3 -c "import urllib.parse,sys;print(urllib.parse.quote(sys.argv[1],safe=''))" "${NS%/}/q/a2a/$AGENT")
  RES=$(curl -s -o /dev/null -w '%{http_code}' -u "$SEMP_USER:$SEMP_PASS" -X PATCH \
    -H 'Content-Type: application/json' "$CFG/queues/$QENC" \
    -d '{"accessType":"non-exclusive"}' 2>/dev/null || echo "err")
  case "$RES" in
    200) echo "  • a2a queue $AGENT -> non-exclusive (scaling-ready)" ;;
    400) echo "  • a2a queue $AGENT: patch deferred (bound consumer) — demo-op scale applies it" ;;
    404) echo "  • a2a queue $AGENT: not created yet — will be patched by demo-op scale" ;;
    *)   echo "  • a2a queue $AGENT: patch skipped ($RES)" ;;
  esac
done

if [[ "$FAILED" == "0" ]]; then
  echo "✔ Broker setup complete. Replay is now capturing — inject events AFTER this."
else
  echo "✖ Broker setup had errors. Check SEMP credentials (.env SEMP_USER/SEMP_PASS) and that the broker is up."
  exit 1
fi
