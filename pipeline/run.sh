#!/usr/bin/env bash
# Build a TurkicLex release.
#
#   ./run.sh extend ../data/turkiclex-2026-12-23      new version = published release + the new sources in data/interim/
#   ./run.sh scratch                               everything from the converted sources in data/interim/
#
# Sources are converted first, one folder per source in data/interim/ (README.md, "Adding a source"). Then this script does:
#   base        read the published release back into tables (extend only)              data/base/
#   normalize   spelling repair, Common Turkic Alphabet, matching keys                data/normalized/
#   merge       join all sources, and the release, into one graph                     data/merged/
#   lemmatize   corpus words and forms -> entries
#   infer       concepts, translations, cognates (ROUNDS rounds)
#   test        integrity checks
#   export      N-Quads, metadata, attribution                                        data/release/turkiclex-<VERSION>/
#
# Options (environment): VERSION=2027-06-01  MEMORY=8GB  THREADS=4  ROUNDS=1  FROM=<step> (skip the steps before it)
set -euo pipefail
cd "$(dirname "$0")"
MODE=${1:-}; RELEASE=${2:-}
VERSION=${VERSION:-$(date +%Y-%m-%d)}; MEMORY=${MEMORY:-6GB}; THREADS=${THREADS:-4}; ROUNDS=${ROUNDS:-1}; FROM=${FROM:-base}
PY=${PYTHON:-python3}
STEPS="base normalize merge lemmatize infer test export"
case "$MODE" in
  extend) [ -d "$RELEASE/open" ] || { echo "Give the unpacked release: ./run.sh extend ../data/turkiclex-<date>" >&2; exit 2; } ;;
  scratch) ;;
  *) sed -n '2,18p' "$0"; exit 2 ;;
esac
case " $STEPS " in *" $FROM "*) ;; *) echo "FROM must be one of: $STEPS" >&2; exit 2 ;; esac
mkdir -p data/merged data/interim
LOG=data/merged/pipeline.log
$PY -c "import duckdb, pyarrow" || { echo "pip install -r requirements.txt" >&2; exit 1; }
command -v caffeinate >/dev/null 2>&1 && { caffeinate -i -w $$ & }

on() {   # is this step to run?
  local seen=0 x
  for x in $STEPS; do [ "$x" = "$FROM" ] && seen=1; [ "$x" = "$1" ] && { [ $seen = 1 ]; return; }; done
}
run() { local t=$SECONDS; echo "== $*" | tee -a "$LOG"; "$@" 2>&1 | tee -a "$LOG"; echo "   $((SECONDS - t)) s" | tee -a "$LOG"; }
RES="--memory $MEMORY --threads $THREADS"
BASE=""; KEEP=""
if [ "$MODE" = extend ]; then BASE="--base data/base"; KEEP="--keep"; fi
echo "### $MODE $RELEASE, version $VERSION, from $FROM, $(date '+%Y-%m-%d %H:%M')" | tee -a "$LOG"

if on base && [ "$MODE" = extend ]; then run $PY -m converters.merge.base --release "$RELEASE" $RES; fi
if on normalize; then run $PY -m converters.normalize.run; fi
if on merge; then
  rm -f data/merged/*.parquet
  run $PY -m converters.merge.build $BASE $RES
fi
if on lemmatize; then run $PY -m converters.merge.lemmatize $RES; fi
if on infer; then
  for r in $(seq 1 "$ROUNDS"); do
    run $PY -m converters.merge.concepts --round "$r" $KEEP $RES
    run $PY -m converters.merge.translate --round "$r" $KEEP $RES
    run $PY -m converters.merge.cognates $RES
    # exit code 10: the round was rolled back, or added too little (needs evaluation.babelnet for the precision gate)
    if [ "$ROUNDS" -gt 1 ]; then
      code=0; $PY -m converters.merge.rounds --round "$r" 2>&1 | tee -a "$LOG" || code=${PIPESTATUS[0]}
      [ "$code" = 10 ] && break; [ "$code" = 0 ] || exit "$code"
    fi
  done
fi
if on test; then run $PY -m pytest tests -q; fi
if on export; then run $PY scripts/export_kg.py --version "$VERSION" $RES; fi
echo "### finished $(date '+%Y-%m-%d %H:%M'): data/release/turkiclex-$VERSION" | tee -a "$LOG"
