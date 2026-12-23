#!/usr/bin/env bash
# Word counts from open corpora: download one language's shards, count its word forms, delete the shards.
#
#   ./scripts/count_corpora.sh                       # FineWeb-2, HPLT, Wikipedia, Leipzig, for every language
#   ./scripts/count_corpora.sh corpora wikipedia     # only these parts
#   ONLY="kaz tat" ./scripts/count_corpora.sh        # only these languages
#
# Only word counts are kept (data/interim/mono-*), no text. With turkicnlp[lid] installed, GlotLID drops documents of other
# languages (LID=0 turns that off). HPLT_MAX_MB limits the shards per language; KEEP_SHARDS=1 / KEEP_WIKI=1 keep the raw files;
# RECOUNT=1 counts again what is there. Needs pip install zstandard and room for a few GB per language.
set -uo pipefail
cd "$(dirname "$0")/.."

PHASES="$*"
[ -z "$PHASES" ] && PHASES="corpora wikipedia leipzig"
ONLY=${ONLY:-}
HPLT_MAX_MB=${HPLT_MAX_MB:-4000}
LOG=data/interim/corpora.log
mkdir -p data/interim
say() { echo "### $*" | tee -a "$LOG"; }
want() { [ -z "$ONLY" ] && return 0; for x in $ONLY; do [ "$x" = "$1" ] && return 0; done; return 1; }
has() { case " $PHASES " in *" $1 "*) return 0 ;; *) return 1 ;; esac; }
PY=${PYTHON:-python3}
LIDFLAG=""
if [ "${LID:-1}" = 1 ] && $PY -c "import turkicnlp" 2>/dev/null; then LIDFLAG="--lid"; fi

count_one() {   # count_one <corpus: hplt|fineweb2> <corpus code e.g. kaz_Cyrl> <iso code>
  local corpus=$1 code=$2 iso=$3 raw
  [ "$corpus" = hplt ] && raw="data/raw/hplt/$code" || raw="data/raw/fineweb2/HuggingFaceFW__fineweb-2/data/$code"
  local att="data/interim/mono-$corpus-$code/attestations.parquet"
  if [ -f "$att" ] && [ "${RECOUNT:-0}" != 1 ]; then
    echo "   $corpus $code: counted already (RECOUNT=1 to redo)"; return 0
  fi
  say "corpora: $corpus $code ($iso): download"
  if [ "$corpus" = hplt ]; then
    $PY scripts/download.py --source hplt --only-langs "$code" --max-mb-per-list "$HPLT_MAX_MB" 2>&1 | tail -2
  else
    $PY scripts/download.py --source fineweb2 --only-langs "$code" 2>&1 | tail -2
  fi
  if ! ls "$raw"/* >/dev/null 2>&1 && ! ls "$raw"/*/* >/dev/null 2>&1; then
    echo "   $corpus $code: nothing downloaded (not in this corpus, or the download failed)" | tee -a "$LOG"; return 0
  fi
  echo "   $(du -sh "$raw" | cut -f1) downloaded; counting"
  $PY -m converters.corpora.mono --corpus "$corpus" --langs "$iso" --out-suffix="-$code" $LIDFLAG 2>&1 \
    | tee -a "$LOG" | tail -2
  if [ "${PIPESTATUS[0]}" != 0 ]; then echo "   counting failed: shards kept in $raw" | tee -a "$LOG"; return 1; fi
  grep -h "^- " "data/interim/mono-$corpus-$code/REPORT.md" | head -3
  [ "${KEEP_SHARDS:-0}" = 1 ] || rm -rf "$raw"
}

if has corpora; then
  for pair in tur_Latn:tur azj_Latn:aze azb_Arab:azb kaz_Cyrl:kaz uzn_Latn:uzb tat_Cyrl:tat kir_Cyrl:kir \
              uig_Arab:uig bak_Cyrl:bak crh_Latn:crh tuk_Latn:tuk; do
    code=${pair%%:*}; iso=${pair##*:}
    want "$iso" && count_one hplt "$code" "$iso"
  done
  for pair in chv_Cyrl:chv sah_Cyrl:sah tyv_Cyrl:tyv kaa_Cyrl:kaa kaa_Latn:kaa krc_Cyrl:krc kum_Cyrl:kum \
              gag_Latn:gag gag_Cyrl:gag nog_Cyrl:nog alt_Cyrl:alt kjh_Cyrl:kjh cjs_Cyrl:cjs ota_Arab:ota \
              uzn_Cyrl:uzb uig_Cyrl:uig uig_Latn:uig tat_Latn:tat azj_Cyrl:aze crh_Cyrl:crh tuk_Latn:tuk; do
    code=${pair%%:*}; iso=${pair##*:}
    want "$iso" && count_one fineweb2 "$code" "$iso"
  done
fi

# ------------------------------------------------------------------------------------------------ wikipedia
if has wikipedia; then
  mkdir -p data/raw/wikipedia
  for pair in trwiki:tur azwiki:aze azbwiki:azb kkwiki:kaz uzwiki:uzb ttwiki:tat kywiki:kir ugwiki:uig bawiki:bak \
              crhwiki:crh cvwiki:chv sahwiki:sah tyvwiki:tyv kaawiki:kaa krcwiki:krc gagwiki:gag altwiki:alt tkwiki:tuk; do
    wiki=${pair%%:*}; iso=${pair##*:}
    want "$iso" || continue
    watt="data/interim/mono-wikitext-$wiki/attestations.parquet"
    if [ -f "$watt" ] && [ "${RECOUNT:-0}" != 1 ]; then
      echo "   $wiki: counted already"; continue
    fi
    f=data/raw/wikipedia/$wiki-latest-pages-articles-multistream.xml.bz2
    say "wikipedia: $wiki ($iso)"
    if [ ! -s "$f" ]; then
      curl -fL --retry 3 -o "$f.part" "https://dumps.wikimedia.org/$wiki/latest/$wiki-latest-pages-articles-multistream.xml.bz2" \
        && mv "$f.part" "$f" || { echo "   $wiki: download failed" | tee -a "$LOG"; rm -f "$f.part"; continue; }
    fi
    # only this wiki's dump may be in the folder while counting (the reader takes every dump there)
    mkdir -p data/raw/wikipedia/_hold
    for o in data/raw/wikipedia/*-latest-pages-articles-multistream.xml.bz2; do
      [ "$o" = "$f" ] || mv "$o" data/raw/wikipedia/_hold/ 2>/dev/null
    done
    $PY -m converters.corpora.mono --corpus wikitext --langs "$iso" --out-suffix="-$wiki" 2>&1 | tee -a "$LOG" | tail -2
    st=${PIPESTATUS[0]}
    mv data/raw/wikipedia/_hold/* data/raw/wikipedia/ 2>/dev/null; rmdir data/raw/wikipedia/_hold 2>/dev/null
    if [ "$st" != 0 ]; then echo "   $wiki: counting failed, dump kept" | tee -a "$LOG"; continue; fi
    [ "${KEEP_WIKI:-0}" = 1 ] || rm -f "$f"
  done
fi

# ------------------------------------------------------------------------------------------------ leipzig
if has leipzig; then
  mkdir -p data/raw/leipzig
  for corpus in tat_web_2018 tat_community_2017 bak_community_2017 bak_wikipedia_2021 chv_community_2017 sah_wikipedia_2021; do
    want "${corpus%%_*}" || continue
    if ls data/raw/leipzig/${corpus}_*.tar.gz >/dev/null 2>&1; then echo "   $corpus: present"; continue; fi
    ok=0
    for size in 1M 300K 100K 30K 10K; do
      u="https://downloads.wortschatz-leipzig.de/corpora/${corpus}_${size}.tar.gz"
      if curl -fsL --retry 2 -o "data/raw/leipzig/${corpus}_${size}.tar.gz.part" "$u"; then
        mv "data/raw/leipzig/${corpus}_${size}.tar.gz.part" "data/raw/leipzig/${corpus}_${size}.tar.gz"
        echo "   $corpus: $size" | tee -a "$LOG"; ok=1; break
      fi
      rm -f "data/raw/leipzig/${corpus}_${size}.tar.gz.part"
    done
    [ "$ok" = 1 ] || echo "   $corpus: not found at downloads.wortschatz-leipzig.de; download it by hand (wortschatz.uni-leipzig.de/en/download)" | tee -a "$LOG"
  done
  say "leipzig: word counts"
  $PY -m converters.corpora.mono --corpus leipzig --out-suffix=-ext 2>&1 | tee -a "$LOG" | tail -3
fi

# ------------------------------------------------------------------------------------------------ clean
say "finished $(date '+%Y-%m-%d %H:%M')"
