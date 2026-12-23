"""Smaller lexicons from Hugging Face and elsewhere -> unified tables.

    python3 -m converters.dictionaries.misc_lexicons                 # all
    python3 -m converters.dictionaries.misc_lexicons --source yudakhin

  yudakhin   data/raw/parallel-eval/murat__structured_yudakhin_ru_ky_small/   Russian-Kyrgyz dictionary (Yudakhin),
             structured JSON per article (4.6k articles of the full dictionary)       ru->kir   eval
  muse-tur   data/raw/muse-tur/{en-tr,tr-en}.txt   MUSE English-Turkish ground-truth dictionaries (CC BY-NC 4.0)    nc
  qazan      data/raw/qazan/qazan.nq               Qazan Turkic food knowledge graph pilot: multilingual labels
             of dishes, ingredients, utensils, occasions                       -> translations (via the English label)

Needs pyarrow for the Parquet files.
"""
import argparse
import glob
import json
import os
import re
import sys

from ..common.io import Output, raw_path
from ..common.langs import WIKT
from ..common.text import script_of, normalize
from .web_dicts import Dict, clean, terms, pos_of, POS_RU


def read_parquet(path):
    import pyarrow.parquet as pq
    return pq.read_table(path).to_pylist()


def yudakhin():
    files = sorted(glob.glob(raw_path("parallel-eval", "murat__structured_yudakhin_ru_ky_small", "data", "*.parquet")))
    with Output("yudakhin-ru-ky", layer="nc", description="Yudakhin Russian-Kyrgyz dictionary, structured sample "
                "(huggingface.co/datasets/murat/structured_yudakhin_ru_ky_small). Copyrighted print -> eval.") as out:
        if not files:
            return out.note("not on disk")
        try:
            rows = [r for f in files for r in read_parquet(f)]
        except ImportError:
            return out.note("pyarrow missing: pip3 install pyarrow")
        for f in files:
            out.input(f)
        d = Dict(out, "kir", "ru", "yudakhin")
        n = 0
        for r in rows:
            try:
                art = json.loads(r.get("json") or "{}")
            except ValueError:
                out.drop("bad json")
                continue
            ru = clean(art.get("ru"))
            upos = pos_of((art.get("meta") or "").split()[0] if art.get("meta") else "", POS_RU)
            for k, s in enumerate(art.get("ky") or [], 1):
                sid = "yudakhin:{}:{}".format(r.get("custom_id"), k)
                desc = (s.get("description") or {})
                if desc.get("ky"):
                    out.add("senses", {"src_sense_id": sid, "src_entry_id": "yudakhin:" + ru, "gloss": desc["ky"],
                                       "gloss_lang": "kir",
                                       "examples": " | ".join("{} = {}".format(e.get("ru"), "; ".join(e.get("ky") or []))
                                                              for e in s.get("examples") or [])[:2000]})
                for t in s.get("translations") or []:
                    t = clean(re.sub(r"\([^)]*\)", " ", t))
                    if t and len(t.split()) <= 4:
                        d.pair(ru, t, upos, sense_id=sid, reverse=True)
            n += 1
        out.note("{:,} articles, {:,} pairs".format(n, d.n))


def muse():
    with Output("muse-tur", layer="eval", description="MUSE English-Turkish bilingual dictionaries (Conneau et al. 2018), "
                "CC BY-NC 4.0 -> nc. The tr-en file is also inside kuriyozov-dicts; pairs are deduplicated in the merge.") as out:
        d = Dict(out, "tur", "en", "muse")
        for name, rev in (("tr-en.txt", False), ("en-tr.txt", True)):
            path = raw_path("muse-tur", name)
            if not os.path.exists(path):
                continue
            out.input(path)
            with open(path, encoding="utf-8") as f:
                for line in f:
                    p = line.split()
                    if len(p) == 2 and p[0] != p[1]:
                        if rev:
                            d.pair(p[0], p[1], reverse=True)
                        else:
                            d.pair(p[0], p[1])
        out.note("{:,} pairs".format(d.n))


NQ = re.compile(r'^<([^>]+)>\s+<([^>]+)>\s+(?:"((?:[^"\\]|\\.)*)"(?:@([A-Za-z-]+))?|<([^>]+)>)')
LABEL_P = ("http://www.w3.org/2004/02/skos/core#prefLabel", "http://www.w3.org/2000/01/rdf-schema#label",
           "http://www.w3.org/2004/02/skos/core#altLabel")


def qazan():
    path = raw_path("qazan", "qazan.nq")
    with Output("qazan", layer="nc", description="Qazan Turkic food knowledge graph pilot (w3id.org/qazan): "
                "multilingual labels of dishes, ingredients, utensils and occasions.") as out:
        if not os.path.exists(path):
            return out.note("not on disk")
        out.input(path)
        labels, match = {}, {}
        with open(path, encoding="utf-8") as f:
            for line in f:
                m = NQ.match(line)
                if not m:
                    continue
                s, p, lit, tag, obj = m.groups()
                if p in LABEL_P and lit and tag:
                    labels.setdefault(s, []).append((tag.lower(), json.loads('"' + lit + '"')))
                elif p.endswith("#exactMatch") and obj:
                    match.setdefault(s, []).append(obj)
        n = 0
        for s, ls in labels.items():
            en = [w for t, w in ls if t == "en"]
            wd = next((o.rsplit("/", 1)[-1] for o in match.get(s, []) if "wikidata.org/entity/Q" in o), "")
            for tag, w in ls:
                lang = WIKT.get(tag.split("-")[0]) or ("tur" if tag == "tr" else None)
                if not lang or lang in ("en", "ru"):
                    continue
                if wd:
                    out.add("entities", {"wd_item": wd, "lang": lang, "script": script_of(w), "name": w,
                                         "name_norm": normalize(w, lang), "kind": "label", "site": "qazan",
                                         "quality": "silver"})
                for e in en:
                    out.add("translations", {"src_lang": lang, "src_lemma": w, "tgt_lang": "en", "tgt_lemma": e,
                                             "relation": "equivalent", "direction": "both", "evidence": "qazan",
                                             "extra": {"concept": s, "script_tag": tag}})
                    n += 1
        out.note("{:,} concepts with labels, {:,} pairs to English".format(len(labels), n))


SOURCES = {"yudakhin": yudakhin, "muse-tur": muse, "qazan": qazan}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--source", default="all", help=", ".join(SOURCES) + " or all")
    a = ap.parse_args(argv)
    for s in (list(SOURCES) if a.source == "all" else a.source.split(",")):
        SOURCES[s]()


if __name__ == "__main__":
    sys.exit(main())
