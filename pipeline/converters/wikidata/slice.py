"""Wikidata slice -> unified tables.

    python3 -m converters.wikidata.slice

Input:  data/raw/wikidata-slice/ (labels, aliases, descriptions, sitelinks, en, pivots, claims .tsv.gz),
        written by scripts/filter_wikidata_dump.py; data/raw/cili/ili-map-pwn31.tab for P8814 -> ILI.
Output: data/interim/wikidata-slice/
  entities      one row per (item, language, name): kind = label | alias | sitelink | mul
                  label/sitelink silver, alias and mul bronze; English and Russian labels/aliases included
                  (lang 'en' / 'ru') as the pivot side
  descriptions  short glosses per language (Turkic, en, ru)
  statements    P31, P279, P361, P527, P1566, P8814
  concepts      items with a WordNet 3.1 synset (P8814), mapped to ILI through CILI
Layer cc0 (Wikidata is CC0).

Noise filter (BabelNet plan §0): aliases in a Latin script for a language whose only script is Cyrillic
(e.g. English surnames copied into Kazakh) are dropped and counted. Sitelink titles lose their
disambiguator: 'Ankara (il)' -> 'Ankara' (the full title stays in the `site`-specific row's name only if
nothing was stripped).
"""
import argparse
import gzip
import itertools
import re
import sys
import time

from ..common.io import Output, raw_path, progress
from ..common.langs import BY_CODE, from_wiki_code, site_lang
from ..common.text import script_of, normalize

SRC = "wikidata-slice"
DISAMB = re.compile(r"\s*\([^()]*\)\s*$")
LIMIT = 0   # rows per input file (test runs)


def rows(name):
    path = raw_path(SRC, name + ".tsv.gz")
    with gzip.open(path, "rt", encoding="utf-8") as f:
        header = f.readline().rstrip("\n").split("\t")
        for line in (itertools.islice(f, LIMIT) if LIMIT else f):
            parts = line.rstrip("\n").split("\t")
            if len(parts) < len(header):
                parts += [""] * (len(header) - len(parts))
            yield dict(zip(header, parts))


def cyrillic_only(lang):
    l = BY_CODE.get(lang)
    return bool(l) and l.get("scripts") == ["Cyrl"]


def ili_map31():
    m = {}
    try:
        with open(raw_path("cili", "ili-map-pwn31.tab"), encoding="utf-8") as f:
            for line in f:
                p = line.rstrip("\n").split("\t")
                if len(p) >= 2:
                    m[p[1]] = p[0]
    except FileNotFoundError:
        pass
    return m


def main(argv=None):
    global LIMIT
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--limit", type=int, default=0, help="read only the first N rows of each input file (test)")
    LIMIT = ap.parse_args(argv).limit
    desc = "Turkic slice of the full Wikidata dump (labels, aliases, descriptions, sitelinks, statements). CC0."
    with Output(SRC, layer="cc0", description=desc) as out:
        t0 = time.time()
        if LIMIT:
            out.note("TEST RUN: only the first {:,} rows of each input file (--limit)".format(LIMIT))
        for kind, quality in (("labels", "silver"), ("aliases", "bronze")):
            out.input(raw_path(SRC, kind + ".tsv.gz"))
            k = "label" if kind == "labels" else "alias"
            for i, r in enumerate(rows(kind), 1):
                progress(i, 2000000, kind, t0)
                lang, script = from_wiki_code(r["lang"])
                name = r.get("label") or r.get("alias") or ""
                if not lang or not name:
                    out.drop("{}: unknown language code or empty name".format(kind))
                    continue
                script = script or script_of(name)
                if lang == "mul":
                    out.add("entities", {"wd_item": r["qid"], "lang": "mul", "script": script, "name": name,
                                         "name_norm": normalize(name), "kind": "mul", "quality": "bronze"})
                    continue
                if k == "alias" and cyrillic_only(lang) and script == "Latn":
                    out.drop("alias: Latin-script alias in a Cyrillic-only language (noise filter)")
                    continue
                out.add("entities", {"wd_item": r["qid"], "lang": lang, "script": script, "name": name,
                                     "name_norm": normalize(name, lang), "kind": k, "site": r["lang"],
                                     "quality": quality})
        out.input(raw_path(SRC, "sitelinks.tsv.gz"))
        for r in rows("sitelinks"):
            lang = site_lang(r["site"])
            title = r.get("title") or ""
            if not lang or not title:
                out.drop("sitelink: unknown site or empty title")
                continue
            bare = DISAMB.sub("", title) or title
            out.add("entities", {"wd_item": r["qid"], "lang": lang, "script": script_of(bare), "name": bare,
                                 "name_norm": normalize(bare, lang), "kind": "sitelink", "site": r["site"],
                                 "quality": "silver"})
        out.input(raw_path(SRC, "descriptions.tsv.gz"))
        for r in rows("descriptions"):
            lang, script = from_wiki_code(r["lang"])
            if lang and r.get("description"):
                out.add("descriptions", {"wd_item": r["qid"], "lang": lang, "script": script or script_of(r["description"]),
                                         "text": r["description"]})
        # statements first: remember the items with a WordNet 3.1 synset (P8814)
        out.input(raw_path(SRC, "claims.tsv.gz"))
        wn31 = {}
        for r in rows("claims"):
            out.add("statements", {"wd_item": r["qid"], "prop": r["prop"], "value": r["value"]})
            if r["prop"] == "P8814":
                wn31.setdefault(r["qid"], []).append(r["value"].strip())
        # English side (every kept item)
        en_desc = {}
        out.input(raw_path(SRC, "en.tsv.gz"))
        for r in rows("en"):
            if r.get("en_label"):
                out.add("entities", {"wd_item": r["qid"], "lang": "en", "script": "Latn", "name": r["en_label"],
                                     "name_norm": normalize(r["en_label"]), "kind": "label", "quality": "silver"})
            if r.get("en_description"):
                out.add("descriptions", {"wd_item": r["qid"], "lang": "en", "script": "Latn", "text": r["en_description"]})
                if r["qid"] in wn31:
                    en_desc[r["qid"]] = r["en_description"]
        # Russian (and any other pivot language the filter was run with)
        try:
            out.input(raw_path(SRC, "pivots.tsv.gz"))
            for r in rows("pivots"):
                pl = r["lang"]
                if r.get("label"):
                    out.add("entities", {"wd_item": r["qid"], "lang": pl, "script": script_of(r["label"]), "name": r["label"],
                                         "name_norm": normalize(r["label"]), "kind": "label", "quality": "silver"})
                for a in filter(None, (r.get("aliases") or "").split("|")):
                    out.add("entities", {"wd_item": r["qid"], "lang": pl, "script": script_of(a), "name": a,
                                         "name_norm": normalize(a), "kind": "alias", "quality": "bronze"})
                if r.get("description"):
                    out.add("descriptions", {"wd_item": r["qid"], "lang": pl, "script": script_of(r["description"]),
                                             "text": r["description"]})
        except FileNotFoundError:
            out.note("pivots.tsv.gz not found: no Russian labels (rerun the filter to get them)")
        m31 = ili_map31()
        n_wn = n_ili = 0
        for qid, offs in wn31.items():
            for off in offs:
                n_wn += 1
                ili = m31.get(off, "")
                n_ili += bool(ili)
                out.add("concepts", {"concept_key": "wd:" + qid, "ili": ili, "wd_item": qid, "pwn30": "", "oewn": "",
                                     "definition_en": en_desc.get(qid, ""), "source": SRC})
        out.note("P8814 (WordNet 3.1 synset) on {:,} items; {:,} mapped to an ILI via ili-map-pwn31.tab".format(n_wn, n_ili))
        if not m31:
            out.note("data/raw/cili/ili-map-pwn31.tab missing: concepts have no ILI")


if __name__ == "__main__":
    sys.exit(main())
