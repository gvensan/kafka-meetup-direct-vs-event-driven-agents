#!/usr/bin/env bash
# Bring up the DIRECT-CALL demo: 4 specialist A2A HTTP servers + the
# orchestrator server (each its own OS process so it can be killed individually)
# + the console backend.
#
# Sanctions is NOT started here - Beat 3 shows that in a point-to-point wiring
# it can only join via a redeploy:  scripts/demo-op.sh sanctions up
#
# Prereqs: .env filled in (LLM key), google-adk env at DIRECT_PYTHON.
set -euo pipefail
cd "$(dirname "$0")/.."

set -a; [ -f .env ] && . ./.env; set +a

mkdir -p run logs db
PYBIN="${DIRECT_PYTHON:-python3}"

start() {  # start <name> <command...>
  local name="$1"; shift
  if [[ -f "run/$name.pid" ]] && kill -0 "$(cat "run/$name.pid")" 2>/dev/null; then
    echo "  $name already running (pid $(cat run/$name.pid))"; return
  fi
  nohup "$@" >"logs/$name.log" 2>&1 &
  echo $! >"run/$name.pid"
  echo "  started $name (pid $!) -> logs/$name.log"
}

echo "Starting console backend first (http://localhost:${DASHBOARD_PORT:-8003}) ..."
start dashboard "$PYBIN" -m uvicorn dashboard.backend.app:app \
  --host 0.0.0.0 --port "${DASHBOARD_PORT:-8003}"

echo "Starting specialist A2A HTTP servers..."
start intake   "$PYBIN" -m src.agents.serve Intake
start fraud    "$PYBIN" -m src.agents.serve FraudScoring
start enrich   "$PYBIN" -m src.agents.serve Enrichment
start decision "$PYBIN" -m src.agents.serve Decision

echo "Starting orchestrator (the hub of waiting - drives peers over blocking HTTP)..."
start orchestrator "$PYBIN" -m src.agents.serve OrchestratorAgent

echo
echo "All components started. Tail logs with:  tail -f logs/*.log"
echo "Open the Direct-Call Console:  http://localhost:${DASHBOARD_PORT:-8003}"
echo "Wire in Sanctions (Beat 3, requires orchestrator redeploy):  scripts/demo-op.sh sanctions up"
echo "Stop everything:  scripts/stop-all.sh"
