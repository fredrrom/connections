#!/usr/bin/env bash
# Our clausification against leanCoP 2.1's on the corpora of the experiments,
# in the default clausal form and with conj (Chapter 3, Table
# tab:clausification-parity). Our matrices are stored as TPTP cnf in
# $CORPORA/clausified/<corpus>/<form>/ with a manifest and corpus.json; the rows of the
# comparison go to $OUT. Run from the repository root on the experiment
# machine, with the corpora under $CORPORA/raw (connections-download-corpora):
#   OUT=~/runs/clausification CPUS=0-7,10-25 packages/pycop/scripts/clausification.sh
# Summarize with: pycop parity matrices summarize $OUT/<corpus>-<form>.jsonl
set -u
: "${OUT:?set OUT to the output directory for the rows}"
CORPORA="${CORPORA:-corpora}"
CPUS="${CPUS:-0-7,10-25}"   # the i9's CPUs 8-9 are unstable
TIMEOUT="${TIMEOUT:-60}"
MEMORY_MB="${MEMORY_MB:-4096}"
mkdir -p "$OUT"
cat > "$OUT/run.json" <<JSON
{"commit": "$(git rev-parse HEAD)", "started": "$(date -Is)",
 "swipl": "$(swipl --version)", "python": "$(uv run -q --package pycop python --version)",
 "cpus": "$CPUS", "timeout_s": $TIMEOUT, "memory_mb": $MEMORY_MB,
 "corpora": "m2k, mptp-bushy, tptp-v9.2.1-fof"}
JSON

run_corpus() {  # name root pattern [source directory for includes]
  local name="$1" root="$2" pattern="$3" source="${4:-}"
  for form in default conj; do
    local args=()
    [ "$form" = conj ] && args+=(--setting conj)
    [ -n "$source" ] && args+=(--source-dir "$source")
    uv run -q --package pycop pycop parity matrices run \
      --root "$root" --pattern "$pattern" \
      --out "$OUT/$name-$form.jsonl" \
      --store "$CORPORA/clausified/$name/$form" \
      --cpus "$CPUS" --timeout "$TIMEOUT" --memory-mb "$MEMORY_MB" "${args[@]}"
  done
}

run_corpus m2k "$CORPORA/raw/m2k" '*.p'
run_corpus mptp-bushy "$CORPORA/raw/mtptp/bushy" '*.p'
run_corpus tptp-v9.2.1-fof "$CORPORA/raw/TPTP-v9.2.1/Problems" '*+*.p' "$CORPORA/raw/TPTP-v9.2.1"
echo "finished $(date -Is)"
