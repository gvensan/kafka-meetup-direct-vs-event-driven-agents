#!/usr/bin/env bash
# Clear all log files in both demos (event-driven + direct-call).
# Files are truncated in place (not deleted) so any running services
# holding the log files open keep writing without interruption.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

for project in event-driven direct-call; do
  dir="$ROOT/$project/logs"
  if [[ ! -d "$dir" ]]; then
    echo "skip: $dir (no logs directory)"
    continue
  fi
  count=0
  for f in "$dir"/*.log; do
    [[ -e "$f" ]] || continue
    : > "$f"
    count=$((count + 1))
  done
  echo "cleared: $project ($count log file(s))"
done
