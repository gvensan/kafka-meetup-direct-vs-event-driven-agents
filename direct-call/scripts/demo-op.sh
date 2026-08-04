#!/usr/bin/env bash
# Demo-driver op hook for the DIRECT-CALL demo, called by the console backend
# (/api/op) and usable from a terminal. Actions:
#   kill <Agent>       stop one agent server (the next call to it FAILS: the
#                      chain breaks and the in-flight investigation is lost)
#   restart <Agent>    start it again. NOTE: nothing resumes - there was no
#                      queue holding the work, so whatever was in flight is gone.
#   parser <v1|v2>     switch the Intake parser and restart Intake (Beat 4)
#   sanctions up       the Beat-3 contrast: wiring in Sanctions means starting
#                      its server AND redeploying the orchestrator with
#                      SANCTIONS_WIRED=true (edit-the-caller coupling)
#   sanctions down     stop it and redeploy the orchestrator unwired
#   status             which agent endpoints are answering
set -uo pipefail
cd "$(dirname "$0")/.."

set -a; [ -f .env ] && . ./.env; set +a

PYBIN="${DIRECT_PYTHON:-python3}"
action="${1:-}"; target="${2:-}"; extra="${3:-}"

lc() { echo "$1" | tr '[:upper:]' '[:lower:]'; }

agent_for() {  # map short name -> serve.py agent arg
  case "$(lc "$1")" in
    intake)             echo "Intake" ;;
    fraud|fraudscoring) echo "FraudScoring" ;;
    enrich|enrichment)  echo "Enrichment" ;;
    decision)           echo "Decision" ;;
    sanctions)          echo "Sanctions" ;;
    orchestrator|orch)  echo "OrchestratorAgent" ;;
    *) echo "" ;;
  esac
}

pidname_for() {
  case "$(lc "$1")" in
    fraud|fraudscoring) echo "fraud" ;;
    enrich|enrichment)  echo "enrich" ;;
    orchestratoragent)  echo "orchestrator" ;;
    *) lc "$1" ;;
  esac
}

start_proc() {  # start_proc <name> <command...>
  local name="$1"; shift
  nohup "$@" >"logs/$name.log" 2>&1 &
  echo $! >"run/$name.pid"
  echo "started $name (pid $!)"
}

stop_proc() {  # stop_proc <name> <serve-arg>
  local name="$1" agent="$2"
  [[ -f "run/$name.pid" ]] && kill "$(cat run/$name.pid)" 2>/dev/null || true
  pkill -f "src.agents.serve $agent\$" 2>/dev/null || true
  rm -f "run/$name.pid"
}

mkdir -p run logs db

case "$action" in
  kill)
    agent="$(agent_for "$target")"; name="$(pidname_for "$target")"
    [[ -n "$agent" ]] || { echo "unknown target $target"; exit 1; }
    if pgrep -f "src.agents.serve $agent\$" >/dev/null 2>&1; then
      stop_proc "$name" "$agent"
      echo "killed $name - its endpoint is now dead. The next direct call to it FAILS and the chain breaks; any in-flight work is LOST (no queue held it)."
    else
      stop_proc "$name" "$agent"
      echo "$name was not running"
    fi
    ;;

  restart)
    agent="$(agent_for "$target")"; name="$(pidname_for "$target")"
    [[ -n "$agent" ]] || { echo "unknown target $target"; exit 1; }
    stop_proc "$name" "$agent"; sleep 1
    if [[ "$agent" == "OrchestratorAgent" ]]; then
      # keep the LIVE wiring across a hub restart (run/sanctions.state is written
      # by `sanctions up|down`; .env alone would silently unwire it)
      wired="$(cat run/sanctions.state 2>/dev/null || echo "${SANCTIONS_WIRED:-false}")"
      SANCTIONS_WIRED="$wired" start_proc "$name" "$PYBIN" -m src.agents.serve "$agent"
    elif [[ "$agent" == "Intake" ]]; then
      # keep the LIVE parser across a plain Intake restart (run/parser.state is
      # written by `parser v1|v2`; .env alone would silently revert to v2)
      pver="$(cat run/parser.state 2>/dev/null || echo "${PARSER_VERSION:-v2}")"
      PARSER_VERSION="$pver" start_proc "$name" "$PYBIN" -m src.agents.serve "$agent"
    else
      start_proc "$name" "$PYBIN" -m src.agents.serve "$agent"
    fi
    echo "$name is back up - but NOTHING resumes: requests that failed while it was down are gone for good."
    ;;

  parser)
    ver="$(lc "$target")"
    [[ "$ver" == "v1" || "$ver" == "v2" ]] || { echo "parser v1|v2"; exit 1; }
    # persist the LIVE parser so plain restarts and the console's tile label
    # keep telling the truth (a bare .env fallback would silently revert to v2)
    echo "$ver" > run/parser.state
    stop_proc intake Intake; sleep 1
    PARSER_VERSION="$ver" start_proc intake "$PYBIN" -m src.agents.serve Intake
    echo "Intake restarted with parser $ver"
    ;;

  sanctions)
    case "$(lc "$target")" in
      up)
        echo true > run/sanctions.state
        start_proc sanctions "$PYBIN" -m src.agents.serve Sanctions
        stop_proc orchestrator OrchestratorAgent; sleep 1
        SANCTIONS_WIRED=true start_proc orchestrator "$PYBIN" -m src.agents.serve OrchestratorAgent
        echo "Sanctions wired IN: its server is up AND the Orchestrator was REDEPLOYED with SANCTIONS_WIRED=true. In point-to-point wiring a new capability means editing + restarting the caller."
        ;;
      down)
        echo false > run/sanctions.state
        stop_proc sanctions Sanctions
        stop_proc orchestrator OrchestratorAgent; sleep 1
        SANCTIONS_WIRED=false start_proc orchestrator "$PYBIN" -m src.agents.serve OrchestratorAgent
        echo "Sanctions unwired: server stopped and the Orchestrator redeployed without it."
        ;;
      *) echo "sanctions up|down"; exit 1 ;;
    esac
    ;;

  status)
    for a in OrchestratorAgent Intake FraudScoring Enrichment Decision Sanctions; do
      if pgrep -f "src.agents.serve $a\$" >/dev/null 2>&1; then echo "$a: up"; else echo "$a: down"; fi
    done
    ;;

  *)
    echo "usage: demo-op.sh kill|restart <agent> | parser v1|v2 | sanctions up|down | status"
    exit 1
    ;;
esac
