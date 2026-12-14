#!/usr/bin/env bash
# Clausification parity with leanCoP 2.1 on every TPTP FOF problem, in the
# default clausal form and with conj (Chapter 3, Table tab:clausification-parity).
# Run from the repository root on the experiment machine:
#   TPTP=~/dev/phd/connections/corpora/TPTP-v9.2.1 OUT=~/runs/clausification \
#   CPUS=0-7,10-25 packages/pycop/experiments/clausification/run.sh
# Raw rows stay in $OUT; summarize them into packages/pycop/reports/clausification.
set -u
: "${TPTP:?set TPTP to the TPTP root}" "${OUT:?set OUT to the output directory}"
CPUS="${CPUS:-0-7,10-25}"   # the i9's CPUs 8-9 are unstable
TIMEOUT="${TIMEOUT:-60}"
MEMORY_MB="${MEMORY_MB:-4096}"
mkdir -p "$OUT"
cat > "$OUT/run.json" <<JSON
{"commit": "$(git rev-parse HEAD)", "started": "$(date -Is)",
 "swipl": "$(swipl --version)", "python": "$(uv run -q --package pycop python --version)",
 "cpus": "$CPUS", "timeout_s": $TIMEOUT, "memory_mb": $MEMORY_MB,
 "corpus": "$(basename "$TPTP") FOF (*+*.p)"}
JSON
for SETTING in default conj; do
  ARGS=()
  [ "$SETTING" = conj ] && ARGS=(--setting conj)
  uv run -q --package pycop python -m pycop.parity.clausification_corpus run \
    --root "$TPTP/Problems" --source-dir "$TPTP" --pattern '*+*.p' \
    --out "$OUT/tptp-fof-$SETTING.jsonl" --cpus "$CPUS" \
    --timeout "$TIMEOUT" --memory-mb "$MEMORY_MB" "${ARGS[@]}"
done
echo "finished $(date -Is)"
