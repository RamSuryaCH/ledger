#!/usr/bin/env bash
# Script behind docs/demo.gif and docs/demo.txt. Recorded with:
#   asciinema rec --overwrite --cols 100 --rows 30 -i 2 -t "Ledger v0.1" -c docs/demo.sh docs/demo.cast
#   /workspace/demo-tools/agg --theme monokai --font-family "DejaVu Sans Mono" --font-size 16 --idle-time-limit 1.5 docs/demo.cast docs/demo.gif
# Run from the repo root. Uses a throwaway directory; does not touch ~/.ledger.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
export PATH="$ROOT/.venv/bin:$PATH"
export HOME=/tmp/u
export TERM=xterm-256color
unset LEDGER_HOME

rm -rf /tmp/u/grants /tmp/u/.ledger
mkdir -p /tmp/u/grants
cd /tmp/u/grants

type_cmd() {
  printf '\033[1;32m$\033[0m '
  local s=$1
  local i
  for ((i=0; i<${#s}; i++)); do
    printf '%s' "${s:i:1}"
    sleep 0.025
  done
  echo
  sleep 0.25
}

run() {
  type_cmd "$1"
  eval "$1"
  echo
  sleep 0.7
}

clear
printf '\033[1;36m# Ledger v0.1 — track deadlines and log agent runs, all on your machine\033[0m\n\n'
sleep 0.8

run 'ledger init'
run 'ledger track add "Grant application" --due 2026-12-04 --kind application'
run 'ledger track add "Conference talk CFP" --due 2026-12-02'
run 'ledger track add "Lab residency form" --due 2027-03-01'
run 'ledger track list'

run 'printf "Draft budget table\n" > budget.md'
run 'printf "Added a 3-year table with personnel and travel.\n" > answer.md'
run 'ledger log record --prompt "Draft the budget table" --output-file answer.md --files budget.md'
run 'printf "Revised budget table, travel cut to one trip\n" > budget.md'
run 'ledger log record --prompt "Tighten the budget and cut travel" --output "Cut travel to one trip per year." --files budget.md'
run 'ledger log'

# Use the two hashes from the log output via the tool itself
OLDER=$(ledger log list | awk '/Draft the budget table/{print $1; exit}')
# list may have HEAD in the first column on the tip. Get both 12-char hashes:
mapfile -t HASHES < <(ledger log list | grep -Eo '[0-9a-f]{12}' | awk '!seen[$0]++')
NEWER=${HASHES[0]}
OLDER=${HASHES[1]}
run "ledger log diff ${OLDER} ${NEWER}"
run 'ledger track nudge --lead-days 3 --no-notify'
run 'ledger log branch create try-shorter'
run 'ledger log branch list'
run 'ledger status'

sleep 1.5
