#!/usr/bin/env bash
# Stage 2: convert every source into the unified tables in data/interim/<source>/.
#
#   ./converters/run_all.sh                 # everything (~1 hour; the English Wiktionary is the longest step)
#   ./converters/run_all.sh wordnets apertium   # only some groups: wiktionary, wikidata, apertium, wordnets, wikipedia,
#                                                 geonames, comparative, opus, dictionaries, morphology, russian,
#                                                 corpora, parallel (bitexts), align (word alignment, needs eflomal)
#
# Output: Parquet if pyarrow is installed (recommended: pip3 install pyarrow orjson), otherwise .tsv.gz.
# Each source folder gets a REPORT.md: rows per table and language, POS/script counts, dropped records, examples.
# Logs: data/interim/_logs/<step>.log
set -uo pipefail
cd "$(dirname "$0")/.."
PY=${PYTHON:-python3}
mkdir -p data/interim/_logs
SELECTED=${*:-wordnets apertium wikidata wiktionary geonames wikipedia comparative opus dictionaries morphology russian corpora parallel}
FAILED=()

if ! $PY -c "import pyarrow" 2>/dev/null; then
  echo "Note: pyarrow not installed -> tables are written as .tsv.gz (pip3 install pyarrow orjson for Parquet + speed)."
fi

step() {   # step <log name> <python module> [args...]
  local name=$1; shift
  echo "== $name  ($(date +%H:%M))"
  if $PY -m "$@" > "data/interim/_logs/$name.log" 2>&1; then
    tail -1 "data/interim/_logs/$name.log"
  else
    echo "   FAILED, see data/interim/_logs/$name.log"; tail -3 "data/interim/_logs/$name.log"; FAILED+=("$name")
  fi
}

for g in $SELECTED; do
  case $g in
    wordnets)
      step wordnets-lmf        converters.wordnets.lmf
      step wordnets-tatwordnet converters.wordnets.tatwordnet
      step wordnets-omw-cili   converters.wordnets.omw_cili
      step wordnets-visdic     converters.wordnets.visdic
      step uyghur-wordnet      converters.wordnets.uyghur_wordnet ;;
    apertium)
      step apertium-bidix      converters.apertium.bidix
      step apertium-mono       converters.apertium.monolingual ;;
    wikidata)
      step wikidata-slice      converters.wikidata.slice
      step wikidata-lexemes    converters.wikidata.lexemes ;;
    wiktionary)
      step wiktionary-native   converters.wiktionary.native
      step ruwikt-tables       converters.wiktionary.ruwikt
      for ed in tr ru de fr en; do step "wiktextract-$ed" converters.wiktionary.wiktextract --edition "$ed"; done
      step dbnary              converters.wiktionary.dbnary ;;
    geonames)
      step geonames            converters.geonames.geonames ;;
    wikipedia)
      step wikipedia           converters.wikipedia.wikipedia
      step ruwiki              converters.wikipedia.ruwiki ;;
    comparative)
      step comparative-cldf    converters.comparative.cldf
      step cognet              converters.comparative.cognet ;;
    opus)
      step opus-dic            converters.opus.dic ;;
    dictionaries)
      step open-dicts          converters.dictionaries.open_dicts
      step web-dicts           converters.dictionaries.web_dicts
      step github-dicts        converters.dictionaries.github_dicts
      step explanatory         converters.dictionaries.explanatory
      step misc-lexicons       converters.dictionaries.misc_lexicons
      step extension-lexicons  converters.dictionaries.extension_lexicons
      step panlex              converters.dictionaries.panlex
      if $PY -c "import pymupdf" 2>/dev/null; then
        step wilkens           converters.dictionaries.wilkens
        step pdf-dicts         converters.dictionaries.pdf_dicts
      else
        echo "== wilkens + pdf-dicts skipped: pip3 install pymupdf (PDF parser)"
      fi ;;
    morphology)
      step morphology          converters.morphology.forms
      step treebanks-extra     converters.morphology.treebanks_extra ;;
    russian)
      step opencorpora         converters.russian.opencorpora ;;
    corpora)
      step news-corpus         converters.corpora.news ;;
    parallel)
      step bitext              converters.parallel.bitext ;;
    align)
      if $PY -c "import eflomal" 2>/dev/null; then
        step align             converters.parallel.align
      else
        step align             converters.parallel.align --method cooc
      fi ;;
    *) echo "unknown group: $g"; exit 2 ;;
  esac
done

echo
echo "Reports: data/interim/*/REPORT.md"
if (( ${#FAILED[@]} )); then echo "Failed steps:"; printf '  - %s\n' "${FAILED[@]}"; exit 1; fi
echo "All conversions finished."
