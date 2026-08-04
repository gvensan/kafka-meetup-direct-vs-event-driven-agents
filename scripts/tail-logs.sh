#!/usr/bin/env bash
# Tail all log files in both demos (event-driven + direct-call).
# Usage:
#   tail-logs.sh                 # follow logs from both projects
#   tail-logs.sh event-driven    # follow only event-driven logs
#   tail-logs.sh direct-call     # follow only direct-call logs
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

projects=("${1:-event-driven}" )
if [[ $# -eq 0 ]]; then
  projects=(event-driven direct-call)
fi

files=()
for project in "${projects[@]}"; do
  dir="$ROOT/$project/logs"
  if [[ ! -d "$dir" ]]; then
    echo "skip: $dir (no logs directory)" >&2
    continue
  fi
  for f in "$dir"/*.log; do
    [[ -e "$f" ]] && files+=("$f")
  done
done

if [[ ${#files[@]} -eq 0 ]]; then
  echo "no log files found" >&2
  exit 1
fi

# -F follows across truncation (clear-logs.sh) and recreation
exec tail -F "${files[@]}"
