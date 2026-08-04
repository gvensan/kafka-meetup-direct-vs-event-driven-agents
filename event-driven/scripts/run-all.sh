#!/usr/bin/env bash
# Bring up the demo: the 4 core agents (separate processes so they can be killed
# individually for Beat 2) + the fraud ingress gateway + the dashboard backend.
#
# Sanctions is NOT started here — it joins LIVE in Beat 3 via:
#     scripts/demo-op.sh sanctions up
#
# Prereqs: broker running, scripts/broker-setup.sh run once, .env filled in,
# Python deps installed (pip install -r requirements.txt and dashboard deps).
set -euo pipefail
cd "$(dirname "$0")/.."

# Export .env to all child processes (SAM auto-loads it, but uvicorn does not).
set -a; [ -f .env ] && . ./.env; set +a

mkdir -p run logs db
SAM="${SAM_CLI:-solace-agent-mesh}"
# Interpreter for the dashboard — must have fastapi/uvicorn/requests installed.
# Override with DASHBOARD_PYTHON if `python3` isn't it.
PYBIN="${DASHBOARD_PYTHON:-python3}"

start() {  # start <name> <command...>
  local name="$1"; shift
  if [[ -f "run/$name.pid" ]] && kill -0 "$(cat "run/$name.pid")" 2>/dev/null; then
    echo "  $name already running (pid $(cat run/$name.pid))"; return
  fi
  nohup "$@" >"logs/$name.log" 2>&1 &
  echo $! >"run/$name.pid"
  echo "  started $name (pid $!) -> logs/$name.log"
}

echo "Starting core agents..."
start intake   "$SAM" run configs/agents/intake_agent.yaml
start fraud    "$SAM" run configs/agents/fraud_scoring_agent.yaml
start enrich   "$SAM" run configs/agents/enrichment_agent.yaml
start decision "$SAM" run configs/agents/decision_agent.yaml

echo "Starting orchestrator (the conductor — drives the specialists over A2A)..."
start orchestrator "$SAM" run configs/agents/orchestrator_agent.yaml

echo "Starting fraud ingress gateway..."
start gateway  "$SAM" run configs/gateways/fraud_ingress.yaml

echo "Starting dashboard (http://localhost:${DASHBOARD_PORT:-8002}) ..."
start dashboard "$PYBIN" -m uvicorn dashboard.backend.app:app \
  --host 0.0.0.0 --port "${DASHBOARD_PORT:-8002}"

echo
echo "All components started. Tail logs with:  tail -f logs/*.log"
echo "Open the Mesh Console:  http://localhost:${DASHBOARD_PORT:-8002}"
echo "Add Sanctions live (Beat 3):  scripts/demo-op.sh sanctions up"
echo "Stop everything:  scripts/stop-all.sh"
