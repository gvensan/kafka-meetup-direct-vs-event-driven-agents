#!/usr/bin/env bash
# Stop every component started by run-all.sh / restart-all.sh / demo-op.sh.
#
# Robust against orphans: after killing tracked run/*.pid, it sweeps any leftover
# SAM/uvicorn processes for THIS project (matched by working directory, so a
# sibling SAM project on the same machine is never touched) and escalates to
# SIGKILL. This prevents the "duplicate ingress gateway = two consumers = injects
# silently eaten" failure mode.
set -uo pipefail
cd "$(dirname "$0")/.."
PROJ="$PWD"

# --- 1. terminate tracked pids (SIGTERM), then remove pid files -----------------
tracked=()
for pidfile in run/*.pid; do
  [[ -e "$pidfile" ]] || continue
  name="$(basename "$pidfile" .pid)"; pid="$(cat "$pidfile" 2>/dev/null || true)"
  if [[ -n "${pid:-}" ]] && kill -0 "$pid" 2>/dev/null; then
    kill "$pid" 2>/dev/null && echo "stopped $name (pid $pid)"
    tracked+=("$pid")
  else
    echo "$name not running"
  fi
  rm -f "$pidfile"
done

# --- 2. find orphaned project processes by working directory --------------------
# Any `solace-agent-mesh run configs/...` or `uvicorn dashboard.backend.app` whose
# cwd is THIS project dir. cwd check keeps us from killing sibling SAM projects
# that happen to share a relative config path (e.g. configs/agents/intake_agent.yaml).
proj_pids() {
  local pids=""
  pids="$(pgrep -f 'solace-agent-mesh run configs/' 2>/dev/null || true)"
  pids="$pids $(pgrep -f 'uvicorn dashboard.backend.app' 2>/dev/null || true)"
  for pid in $pids; do
    [[ -n "$pid" ]] || continue
    local cwd
    cwd="$(lsof -a -p "$pid" -d cwd -Fn 2>/dev/null | sed -n 's/^n//p')"
    [[ "$cwd" == "$PROJ" ]] && echo "$pid"
  done
}

# --- 3. give SIGTERM a moment, then SIGKILL any survivors -----------------------
sleep 2
remaining="$(proj_pids | sort -u)"
if [[ -n "$remaining" ]]; then
  for pid in $remaining; do
    kill -9 "$pid" 2>/dev/null && echo "  force-killed orphan pid $pid"
  done
  sleep 1
fi

# --- 4. verify -----------------------------------------------------------------
left="$(proj_pids | sort -u)"
if [[ -n "$left" ]]; then
  echo "WARNING: processes still alive after stop: $left" >&2
  exit 1
fi
echo "All project components stopped."
