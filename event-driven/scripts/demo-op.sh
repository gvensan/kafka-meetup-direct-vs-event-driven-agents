#!/usr/bin/env bash
# Demo-driver op hook called by the dashboard backend (/api/op) and usable from a
# terminal (spec §13). Actions:
#   kill <Agent>          stop one agent process (Beat 2 — backlog parks on its durable queue)
#   restart <Agent>       start it again, draining the parked backlog (Beat 2)
#   parser <v1|v2>        switch the Intake delay/region parser and restart Intake (Beat 4)
#   sanctions up          start the Sanctions agent + its subscriber gateway LIVE (Beat 3)
#   sanctions down        stop them again
#   poison                inject one malformed event (Beat 2 poison -> DMQ)
#   replay [all|from <id>] NATIVE Solace Message Replay (Beat 4): restart the
#                          ingress gateway so its consumer binds with
#                          with_message_replay(); the broker replays the original
#                          flagged events to it and the live agents reprocess.
set -uo pipefail
cd "$(dirname "$0")/.."

set -a; [ -f .env ] && . ./.env; set +a

SAM="${SAM_CLI:-solace-agent-mesh}"
PYBIN="${INJECT_PYTHON:-python3}"
action="${1:-}"; target="${2:-}"; extra="${3:-}"

lc() { echo "$1" | tr '[:upper:]' '[:lower:]'; }

config_for() {  # map agent/gateway name -> config path
  case "$(lc "$1")" in
    intake)    echo "configs/agents/intake_agent.yaml" ;;
    fraud|fraudscoring) echo "configs/agents/fraud_scoring_agent.yaml" ;;
    enrich|enrichment)  echo "configs/agents/enrichment_agent.yaml" ;;
    decision)  echo "configs/agents/decision_agent.yaml" ;;
    sanctions) echo "configs/agents/sanctions_agent.yaml" ;;
    orchestrator|orch) echo "configs/agents/orchestrator_agent.yaml" ;;
    gateway)   echo "configs/gateways/fraud_ingress.yaml" ;;
    *) echo "" ;;
  esac
}

pidname_for() {  # map name -> run/<name>.pid label used by run-all.sh
  case "$(lc "$1")" in
    fraud|fraudscoring) echo "fraud" ;;
    enrich|enrichment)  echo "enrich" ;;
    *) lc "$1" ;;
  esac
}

start_proc() {  # start_proc <name> <command...>
  local name="$1"; shift
  nohup "$@" >"logs/$name.log" 2>&1 &
  echo $! >"run/$name.pid"
  echo "started $name (pid $!)"
}

mkdir -p run logs db

case "$action" in
  kill)
    name="$(pidname_for "$target")"; cfg="$(config_for "$target")"
    [[ -n "$cfg" ]] || { echo "unknown target $target"; exit 1; }
    [[ -f "run/$name.pid" ]] && kill "$(cat run/$name.pid)" 2>/dev/null || true
    if pkill -f "$cfg" 2>/dev/null; then
      echo "killed $name (process gone; backlog now parks on its durable queue)"
    else
      echo "$name was not running"
    fi
    rm -f "run/$name.pid"
    ;;
  restart)
    name="$(pidname_for "$target")"; cfg="$(config_for "$target")"
    [[ -n "$cfg" ]] || { echo "unknown target $target"; exit 1; }
    pkill -f "$cfg" 2>/dev/null && sleep 1 || true
    start_proc "$name" "$SAM" run "$cfg"
    echo "restarted $name (draining parked backlog, nothing lost)"
    ;;
  parser)
    ver="$(lc "$target")"
    [[ "$ver" == "v1" || "$ver" == "v2" ]] || { echo "parser version must be v1 or v2"; exit 1; }
    # Update .env so the value survives SAM's dotenv load, then restart Intake.
    if grep -q '^PARSER_VERSION=' .env 2>/dev/null; then
      sed -i '' -E "s/^PARSER_VERSION=.*/PARSER_VERSION=\"$ver\"/" .env 2>/dev/null \
        || sed -i -E "s/^PARSER_VERSION=.*/PARSER_VERSION=\"$ver\"/" .env
    else
      echo "PARSER_VERSION=\"$ver\"" >> .env
    fi
    pkill -f "configs/agents/intake_agent.yaml" 2>/dev/null && sleep 1 || true
    rm -f run/intake.pid
    PARSER_VERSION="$ver" start_proc intake "$SAM" run configs/agents/intake_agent.yaml
    echo "parser switched to $ver in .env (Intake restarted)"
    ;;
  sanctions)
    sub="$(lc "$target")"
    if [[ "$sub" == "up" ]]; then
      # Beat 3: bring Sanctions online — agent + its subscriber gateway. ZERO
      # changes to any running agent or producer; it just subscribes.
      start_proc sanctions    "$SAM" run configs/agents/sanctions_agent.yaml
      start_proc sanctions_gw "$SAM" run configs/gateways/sanctions_ingress.yaml
      echo "Sanctions is live — subscribing acme/agent/*/scored/> ; screens the next scored txn."
    elif [[ "$sub" == "down" ]]; then
      pkill -f "configs/agents/sanctions_agent.yaml" 2>/dev/null || true
      pkill -f "configs/gateways/sanctions_ingress.yaml" 2>/dev/null || true
      rm -f run/sanctions.pid run/sanctions_gw.pid
      # Delete the subscriber queue so the next "sanctions up" client-creates it
      # fresh and only captures scored events from the NEXT join (the Beat-3 story).
      sleep 1
      qenc="$(python3 -c "import urllib.parse;print(urllib.parse.quote('acme/q/sanctions/scored',safe=''))")"
      curl -s -o /dev/null -u "${SEMP_USER:-admin}:${SEMP_PASS:-admin}" -X DELETE \
        "${SEMP_URL:-http://localhost:8080}/SEMP/v2/config/msgVpns/${SOLACE_BROKER_VPN:-default}/queues/$qenc" 2>/dev/null || true
      echo "Sanctions stopped (subscriber queue removed)."
    else
      echo "usage: demo-op.sh sanctions {up|down}"; exit 1
    fi
    ;;
  poison)
    "$PYBIN" scripts/inject.py --poison
    ;;
  replay)
    # NATIVE replay: the ingress consumer itself binds with with_message_replay().
    # We restart ONLY the gateway with INGRESS_REPLAY set; the broker replays the
    # original flagged events to that consumer and the live (v2) agents reprocess.
    mode="$(lc "${target:-all}")"
    if [[ "$mode" == "from" ]]; then
      [[ -n "$extra" ]] || { echo "usage: demo-op.sh replay from <rgmid>"; exit 1; }
      loc="$extra"
    else
      loc="all"
    fi
    pkill -f "configs/gateways/fraud_ingress.yaml" 2>/dev/null && sleep 1 || true
    rm -f run/gateway.pid
    export INGRESS_REPLAY="$loc"
    start_proc gateway "$SAM" run configs/gateways/fraud_ingress.yaml
    unset INGRESS_REPLAY
    echo "ingress gateway restarted in REPLAY mode ($loc) — broker replays the original"
    echo "flagged events to the ingress consumer; Intake (v2) + agents reprocess."
    ;;
  scale)
    # Horizontal scale-out for ANY agent: N instances of the same YAML compete
    # on the agent's durable NON-EXCLUSIVE A2A queue (broker round-robins tasks).
    # usage: demo-op.sh scale <agent> <count 1-4>
    # Scaling UP restarts the agent's instances (in-flight work PARKS on the
    # queue during the bounce - nothing lost) so a pre-existing exclusive queue
    # can be patched to non-exclusive first. Scaling DOWN kills extras only.
    name="$(pidname_for "$target")"; cfg="$(config_for "$target")"
    [[ -n "$cfg" && "$name" != "gateway" ]] || { echo "unknown agent: $target"; exit 1; }
    case "$name" in
      intake) aq="Intake" ;; fraud) aq="FraudScoring" ;; enrich) aq="Enrichment" ;;
      decision) aq="Decision" ;; sanctions) aq="Sanctions" ;; orchestrator) aq="FraudInvestigator" ;;
      *) aq="" ;;
    esac
    n="${extra:-2}"
    [[ "$n" =~ ^[1-4]$ ]] || { echo "count must be 1-4"; exit 1; }
    letters=(_ A B C D)
    if [[ "$n" -gt 1 ]]; then
      # bounce all instances so the queue can be (re)patched non-exclusive
      pkill -f "$cfg" 2>/dev/null && sleep 1 || true
      rm -f run/"$name".pid run/"$name"[2-4].pid
      if [[ -n "$aq" ]]; then
        ns="${NAMESPACE:-fraudmesh/}"; qn="${ns%/}/q/a2a/$aq"
        qenc=$(python3 -c "import urllib.parse,sys; print(urllib.parse.quote(sys.argv[1],safe=''))" "$qn")
        curl -s -X PATCH -u "${SEMP_USER:-admin}:${SEMP_PASS:-admin}" -H 'Content-Type: application/json' \
          "${SEMP_URL:-http://localhost:8080}/SEMP/v2/config/msgVpns/${SOLACE_BROKER_VPN:-default}/queues/$qenc" \
          -d '{"accessType":"non-exclusive"}' >/dev/null 2>&1 || true
      fi
      for i in $(seq 1 "$n"); do
        inst="${letters[$i]}"
        pidname="$name"; [[ "$i" -gt 1 ]] && pidname="$name$i"
        INSTANCE_ID="$inst" start_proc "$pidname" "$SAM" run "$cfg"
      done
      echo "$aq scaled to $n instance(s) (${letters[1]}..${letters[$n]}) competing on ${aq:+${NAMESPACE:-}q/a2a/$aq} - broker round-robins tasks. Zero agent code changed."
    else
      for i in 2 3 4; do
        [[ -f run/"$name$i".pid ]] && kill "$(cat run/"$name$i".pid)" 2>/dev/null && echo "stopped instance ${letters[$i]}" || true
        rm -f run/"$name$i".pid
      done
      echo "$aq back to a single instance (A). Unfinished work from stopped instances re-delivers to A - the queue held it."
    fi
    ;;
  scale2)
    # legacy alias used by the console button: scale2 up|down == scale fraud 2|1
    if [[ "$(lc "$target")" == "up" ]]; then exec "$0" scale fraud 2; else exec "$0" scale fraud 1; fi
    ;;
  *)
    echo "usage: demo-op.sh {kill|restart <Agent> | parser <v1|v2> | sanctions <up|down> | scale <agent> <1-4> | poison | replay [all|from <id>]}"
    exit 1
    ;;
esac
