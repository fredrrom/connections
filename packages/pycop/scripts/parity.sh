#!/usr/bin/env bash
# Our search against leanCoP 2.1's, step for step, on the corpora of the
# experiments (Chapter 3, Table tab:pycop-parity): leanCoP's regularity
# check, iterative deepening, leanCoP's order, under leanCoP's default
# options. The rows go to $OUT. Run from the repository root on the
# experiment machine, with the corpora under $CORPORA/raw:
#   OUT=~/runs/parity CPUS=0-7,10-25 packages/pycop/scripts/parity.sh
# Summarize with: pycop parity traces summarize $OUT/<corpus>.jsonl
set -u
: "${OUT:?set OUT to the output directory for the rows}"
CORPORA="${CORPORA:-corpora}"
CPUS="${CPUS:-0-7,10-25}"   # the i9's CPUs 8-9 are unstable
TIMEOUT="${TIMEOUT:-60}"
BUDGET="${BUDGET:-1000000}"
OPTIONS="${OPTIONS:-cut comp(7)}"
mkdir -p "$OUT"
cat > "$OUT/run.json" <<JSON
{"commit": "$(git rev-parse HEAD)", "started": "$(date -Is)",
 "swipl": "$(swipl --version)", "python": "$(uv run -q --package pycop python --version)",
 "cpus": "$CPUS", "timeout_s": $TIMEOUT, "budget": $BUDGET, "options": "$OPTIONS"}
JSON

settings=()
for option in $OPTIONS; do settings+=(--setting "$option"); done

run_corpus() {  # name root pattern [source directory for includes]
  local name="$1" root="$2" pattern="$3" source="${4:-}"
  local args=()
  [ -n "$source" ] && args+=(--source-dir "$source")
  uv run -q --package pycop pycop parity traces run \
    --root "$root" --pattern "$pattern" --out "$OUT/$name.jsonl" \
    --cpus "$CPUS" --timeout "$TIMEOUT" --budget "$BUDGET" \
    "${settings[@]}" "${args[@]}"
}

run_corpus m2k "$CORPORA/raw/m2k" '*.p'
run_corpus mptp-bushy "$CORPORA/raw/mtptp/bushy" '*.p'
run_corpus tptp-v9.2.1-fof "$CORPORA/raw/TPTP-v9.2.1/Problems" '*+*.p' "$CORPORA/raw/TPTP-v9.2.1"
echo "finished $(date -Is)"
