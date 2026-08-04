#!/usr/bin/env bash
# Stop everything the direct-call demo started, then verify zero survivors.
set -uo pipefail
cd "$(dirname "$0")/.."
HERE="$(pwd)"

echo "Stopping direct-call demo processes..."
for pidfile in run/*.pid; do
  [[ -e "$pidfile" ]] || continue
  name="$(basename "$pidfile" .pid)"
  pid="$(cat "$pidfile")"
  if kill -0 "$pid" 2>/dev/null; then
    kill "$pid" 2>/dev/null && echo "  stopped $name (pid $pid)"
  fi
  rm -f "$pidfile"
done

# Orphan sweep, scoped to THIS project dir so a sibling demo is never touched:
# match our module invocations and check each pid's cwd before killing.
sweep() {
  local pattern="$1"
  for pid in $(pgrep -f "$pattern" 2>/dev/null); do
    cwd="$(lsof -a -p "$pid" -d cwd -Fn 2>/dev/null | sed -n 's/^n//p')"
    if [[ "$cwd" == "$HERE" ]]; then
      kill -9 "$pid" 2>/dev/null && echo "  swept orphan $pid ($pattern)"
    fi
  done
}
sleep 1
sweep "src.agents.serve"
sweep "dashboard.backend.app"

left=0
for pid in $(pgrep -f "src.agents.serve" 2>/dev/null); do
  cwd="$(lsof -a -p "$pid" -d cwd -Fn 2>/dev/null | sed -n 's/^n//p')"
  [[ "$cwd" == "$HERE" ]] && left=$((left+1))
done
if [[ "$left" -eq 0 ]]; then
  echo "All direct-call processes stopped."
else
  echo "WARNING: $left agent process(es) still alive"; exit 1
fi
