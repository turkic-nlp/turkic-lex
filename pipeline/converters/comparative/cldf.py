"""Comparative word lists (CLDF) -> entries, senses, cognates, concepts.

    python3 -m converters.comparative.cldf               # savelyevturkic, northeuralex, ids, asjp
    python3 -m converters.comparative.cldf --source savelyevturkic

Inputs: the cldf/ folder of each dataset in data/raw/ (forms.csv, languages.csv, parameters.csv, cognates.csv)
Output: data/interim/cldf/ entries, senses, cognates, concepts                 layer core (all CC BY 4.0)

Only Turkic varieties are read (languages.csv Family == 'Turkic', or an ISO code from config/languages.json).
  entries   one per form; lemma = orthography where the dataset has one (NorthEuraLex Orthography, IDS Value),
            else the transcription (Savelyev, ASJP) with extra.transcription = true and quality bronze.
            Language = ISO 639-3 where given, else 'glottolog:<code>' (Chulym, Tofa ... have ISO codes)
  senses    the concept (parameter) name as an English gloss; extra.concepticon = Concepticon ID
  cognates  Savelyev's expert cognate sets (set_id 'savelyev:<id>'), with the alignment root in the concept column
  concepts  one per Concepticon concept used (concept_key 'concepticon:<id>', definition_en = Concepticon gloss)
"""
import argparse
import csv
import glob
import os
import re
import sys

from ..common.io import Output, raw_path
from ..common.langs import TURKIC, INDIVIDUAL
from ..common.text import script_of, normalize

DATASETS = {
    "savelyevturkic": ("transcription", "Savelyev & Robbeets Turkic basic vocabulary (expert cognates)"),
    "northeuralex": ("orthography", "NorthEuraLex 0.9 (1,016 concepts)"),
    "ids-cldf": ("orthography", "Intercontinental Dictionary Series"),
    "asjp-cldf": ("transcription", "ASJP word lists (40 concepts, ASJPcode)"),
}
SOURCE_TAG = re.compile(r"\s*\([^)]{1,6}\)\s*$")


def cldf_dir(ds):
    hits = glob.glob(raw_path(ds, "**", "cldf", "forms.csv"), recursive=True)
    return os.path.dirname(hits[0]) if hits else None


def read(path):
    if not os.path.exists(path):
        return []
    with open(path, encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def convert(out, ds):
    d = cldf_dir(ds)
    if not d:
        out.note("{}: no cldf/forms.csv found (unpack the archive first)".format(ds))
        return
    kind, label = DATASETS[ds]
    out.input(os.path.join(d, "forms.csv"))
    langs = {}
    for l in read(os.path.join(d, "languages.csv")):
        iso = (l.get("ISO639P3code") or "").strip()
        fam = (l.get("Family") or "") + " " + (l.get("classification_glottolog") or "")
        if "Turkic" in fam or iso in TURKIC:
            code = INDIVIDUAL.get(iso, iso) if iso else "glottolog:" + (l.get("Glottocode") or l["ID"])
            langs[l["ID"]] = (code, l.get("Name", ""))
    params = {p["ID"]: p for p in read(os.path.join(d, "parameters.csv"))}
    cog = {}
    for c in read(os.path.join(d, "cognates.csv")):
        cog.setdefault(c["Form_ID"], []).append(c)
    n = 0
    used_concepts = set()
    for fm in read(os.path.join(d, "forms.csv")):
        if fm["Language_ID"] not in langs:
            continue
        lang, lname = langs[fm["Language_ID"]]
        ortho = (fm.get("Orthography") or "").strip()
        if kind == "orthography":
            word = ortho or (fm.get("Value") or "").strip()
        else:
            word = SOURCE_TAG.sub("", (fm.get("Value") or fm.get("Form") or "").strip())
        if not word:
            out.drop("{}: empty form".format(ds))
            continue
        p = params.get(fm["Parameter_ID"], {})
        cid = p.get("Concepticon_ID") or ""
        words = [x.strip() for x in re.split(r"\s*[,;]\s*", word) if x.strip()] or [word]
        for i, word in enumerate(words):          # 'къатун, алгъан': variants of one concept -> one entry each
            n += add_form(out, ds, fm, word, lang, lname, kind, ortho, p, cid, used_concepts, cog,
                          "" if i == 0 else "#{}".format(i + 1))
    out.note("{} ({}): {:,} forms in {:,} Turkic varieties, {:,} concepts".format(ds, label, n, len(langs), len(used_concepts)))


def add_form(out, ds, fm, word, lang, lname, kind, ortho, p, cid, used_concepts, cog, suffix=""):
    if True:                                   # (body kept at its old indentation)
        eid = "{}:{}{}".format(ds, fm["ID"], suffix)
        script = script_of(word)
        extra = {"variety": lname, "segments": fm.get("Segments", "")}
        if kind == "transcription" and not ortho:
            extra["transcription"] = True
        out.add("entries", {"src_entry_id": eid, "lang": lang, "script": script, "lemma": word,
                            "lemma_norm": normalize(word, lang), "upos": "X", "quality": "bronze" if kind == "transcription" else "silver",
                            "extra": extra})
        out.add("senses", {"src_sense_id": eid + "#c", "src_entry_id": eid, "gloss": p.get("Name", fm["Parameter_ID"]),
                           "gloss_lang": "en", "extra": {"concepticon": cid, "concepticon_gloss": p.get("Concepticon_Gloss", "")}})
        if cid and cid not in used_concepts:
            used_concepts.add(cid)
            out.add("concepts", {"concept_key": "concepticon:" + cid, "definition_en": p.get("Concepticon_Gloss", ""),
                                 "source": "concepticon", "ili": "", "pwn30": "", "oewn": "", "wd_item": ""})
        for c in cog.get(fm["ID"], []):
            out.add("cognates", {"set_id": "{}:{}".format(ds.replace("-cldf", ""), c["Cognateset_ID"]), "lang": lang,
                                 "form": word if suffix or "," in (c.get("Form") or "") else (c.get("Form") or word),
                                 "concept": "concepticon:{}".format(cid) if cid else p.get("Name", "")})
    return 1


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--source", default="all", help=", ".join(DATASETS) + " or all")
    a = ap.parse_args(argv)
    todo = list(DATASETS) if a.source == "all" else a.source.split(",")
    with Output("cldf", layer="core", description="Comparative word lists in CLDF (Turkic varieties only). CC BY 4.0.") as out:
        for ds in todo:
            convert(out, ds)


if __name__ == "__main__":
    sys.exit(main())
