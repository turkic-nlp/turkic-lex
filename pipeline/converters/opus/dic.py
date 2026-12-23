"""OPUS word-alignment dictionaries (.dic) -> translations.

    python3 -m converters.opus.dic
    python3 -m converters.opus.dic --min-freq 3 --min-score 0.3

Input:  data/raw/opus/<corpus>/<version>/dic/<l1>-<l2>.dic.gz  (from scripts/download.py --source opus)
        columns: alignment count, score, source word, target word, then two conditional probabilities
Output: data/interim/opus-dic/translations
Layer per corpus, from config/sources.json -> opus.corpus_licences (unknown corpora -> eval), so NC
corpora such as TED2020 or QED stay in the eval layer.

Kept: word pairs aligned at least --min-freq times with score >= --min-score, both sides containing
letters, not identical strings (cognates/loans of identical spelling are added by stage 6 anyway, and
identical pairs from OPUS are mostly names and untranslated tokens).
"""
import argparse
import glob
import gzip
import json
import os
import re
import sys

from ..common.io import Output, raw_path, ROOT
from ..common.langs import WIKT

LETTER = re.compile(r"[^\W\d_]", re.U)
PIVOTS = {"en", "ru", "de", "fr"}


def corpus_licences():
    with open(os.path.join(ROOT, "config", "sources.json"), encoding="utf-8") as f:
        for s in json.load(f)["sources"]:
            if s["id"] == "opus":
                return s.get("corpus_licences", {})
    return {}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--min-freq", type=int, default=2)
    ap.add_argument("--min-score", type=float, default=0.2)
    a = ap.parse_args(argv)
    lic = corpus_licences()
    files = sorted(glob.glob(raw_path("opus", "*", "*", "dic", "*.dic.gz")))
    with Output("opus-dic", layer="core", description="OPUS word-alignment dictionaries; layer per corpus licence.") as out:
        for path in files:
            parts = path.split(os.sep)
            corpus, version = parts[-4], parts[-3]
            m = re.match(r"([a-z_-]+?)-([a-z_-]+)\.dic\.gz$", parts[-1])
            if not m:
                out.drop("file name not understood")
                continue
            l1, l2 = (WIKT.get(m.group(1), m.group(1)), WIKT.get(m.group(2), m.group(2)))
            layer, licence = lic.get(corpus, ["eval", "unknown"])
            out.input(path)
            n = 0
            with gzip.open(path, "rt", encoding="utf-8", errors="replace") as f:
                for line in f:
                    p = line.rstrip("\n").split("\t")
                    if len(p) < 4:
                        continue
                    try:
                        freq, score = int(float(p[0])), float(p[1])
                    except ValueError:
                        continue
                    w1, w2 = p[2].strip(), p[3].strip()
                    if freq < a.min_freq or score < a.min_score:
                        out.drop("below frequency/score threshold")
                        continue
                    if w1 == w2 or not LETTER.search(w1) or not LETTER.search(w2):
                        out.drop("identical, numeric or punctuation pair")
                        continue
                    out.add("translations", {"src_lang": l1, "src_lemma": w1, "tgt_lang": l2, "tgt_lemma": w2,
                                             "relation": "equivalent", "direction": "both", "layer": layer,
                                             "evidence": "opus-dic:{}".format(corpus),
                                             "extra": {"freq": freq, "score": round(score, 3), "version": version,
                                                       "p": p[4:6], "licence": licence}})
                    n += 1
            out.note("{} {} {}-{}: {:,} pairs (layer {})".format(corpus, version, l1, l2, n, layer))


if __name__ == "__main__":
    sys.exit(main())
