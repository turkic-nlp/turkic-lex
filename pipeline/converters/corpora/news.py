"""TurkicNLP news-scraper corpus -> word-form frequencies (attestations).

    python3 -m converters.corpora.news [--min-freq 2]

Input:  data/raw/news-corpus/<region>/raw/<source>/<date>.jsonl   one article per line ('language', 'content', 'title')
Output: data/interim/news-corpus/attestations: kind 'form', freq = corpus count, extra = number of documents
        layer eval (news texts are copyrighted; only word counts are derived, the texts are not redistributed)

Many 'Turkic' news sites publish part of their articles in Russian. A document is skipped when Russian function words
make up more than 3% of its tokens, so Russian words do not end up as e.g. Altai or Khakas forms.
"""
import argparse
import collections
import glob
import json
import os
import re
import sys

from ..common.io import Output, raw_path
from ..common.langs import WIKT, BY_CODE
from ..common.text import normalize

TOKEN = re.compile(r"[^\W\d_](?:[^\W\d_]|['’ʼ‘ʻ`´ʹ′\-](?=[^\W\d_]))*", re.U)   # Uzbek o`zbek, g´oya
RU_FUNCTION = set("и в на что с по не для из к как о от это за его а но также он она они был была были при до "
                  "по которые который которая года году более".split())
FOLDER_LANG = {"altai": "alt", "azerbaijan": "aze", "bashkortostan": "bak", "gagauzia": "gag", "kazakhstan": "kaz",
               "khakassia": "kjh", "kumyk": "kum", "kyrgyzstan": "kir", "sakha": "sah", "southern_azerbaijan": "azb",
               "tatarstan": "tat", "turkey": "tur", "turkmenistan": "tuk", "tuva": "tyv", "uyghur": "uig",
               "uzbekistan": "uzb"}


def doc_lang(d, folder):
    code = (d.get("language") or "").strip().lower()
    lang = code if code in BY_CODE else WIKT.get(code.split("-")[0]) if code else None
    return lang or FOLDER_LANG.get(folder)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--min-freq", type=int, default=2)
    a = ap.parse_args(argv)
    with Output("news-corpus", layer="core", description="Word-form frequencies from the TurkicNLP news corpus "
                "snapshot (16 regions). Only counts are derived.") as out:
        files = sorted(glob.glob(raw_path("news-corpus", "*", "raw", "*", "*.jsonl")))
        if not files:
            return out.note("not on disk")
        freq = collections.defaultdict(collections.Counter)
        docs = collections.defaultdict(collections.Counter)
        n_docs, skipped = collections.Counter(), collections.Counter()
        seen_ids = set()
        for path in files:
            folder = path.split(os.sep)[-4]
            if "test_pipeline" in path:
                continue
            with open(path, encoding="utf-8", errors="replace") as f:
                for line in f:
                    try:
                        d = json.loads(line)
                    except ValueError:
                        continue
                    if d.get("id") in seen_ids:
                        continue
                    seen_ids.add(d.get("id"))
                    lang = doc_lang(d, folder)
                    if not lang or lang == "rus":
                        continue
                    text = " ".join(str(d.get(k) or "") for k in ("title", "content") if d.get(k) not in (None, "None"))
                    toks = [t.lower() if lang not in ("tur", "aze", "crh", "gag", "kaa") else
                            normalize(t, lang) for t in TOKEN.findall(text)]
                    if not toks:
                        continue
                    ru = sum(1 for t in toks if t in RU_FUNCTION)
                    if ru / len(toks) > 0.03:
                        skipped[lang] += 1
                        continue
                    n_docs[lang] += 1
                    c = collections.Counter(toks)
                    freq[lang].update(c)
                    docs[lang].update(c.keys())
        out.input(raw_path("news-corpus"))
        for lang, c in sorted(freq.items()):
            kept = 0
            for w, n in c.items():
                if n >= a.min_freq:
                    out.add("attestations", {"lang": lang, "word": w, "word_norm": normalize(w, lang), "kind": "form",
                                             "freq": n, "extra": {"docs": docs[lang][w]}})
                    kept += 1
            out.note("{}: {:,} documents ({:,} skipped as Russian), {:,} tokens, {:,} form types with freq >= {}".format(
                lang, n_docs[lang], skipped[lang], sum(c.values()), kept, a.min_freq))


if __name__ == "__main__":
    sys.exit(main())
