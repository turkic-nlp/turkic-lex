"""Any dictionary, glossary or word list in a table -> unified tables. The quickest way to add a new source.

    python3 -m converters.dictionaries.table --source my-kaz-rus --file words.tsv --layer core

The file is TSV or CSV with a header line. Columns whose name is a language code hold words, the others describe the row:

    kaz     ru              pos    gloss           example
    су      вода; водица    NOUN   мөлдір сұйық    су ішу

  * language codes: ISO 639-3 for Turkic languages (config/languages.json), en, ru, de, fr for the pivots
  * several words in a cell are separated by ';' (--sep changes that)
  * pos (Universal POS tags), gloss, example, etc. are optional; gloss and example belong to the first language column
  * columns form:<tag> hold inflected forms of the first word, e.g. form:pl
One language column gives a word list; with more, every pair of languages in a row becomes a translation.
Use --map to rename the columns of a file:  --map "Kazakh=kaz,Russian=ru,Part of speech=pos"

--layer says which part of the release the source goes into: cc0 or core (open), gpl, nc (non-commercial, or the licence
is not stated or not clear), eval (never released). Then name the source in config/attribution.json.
Output: data/interim/<source>/ entries, senses, forms, translations
"""
import argparse
import csv
import gzip
import itertools
import sys

from ..common.io import Output
from ..common.langs import BY_CODE
from ..common.text import normalize, script_of

PIVOTS = {"en", "ru", "de", "fr"}
UPOS = {"ADJ", "ADP", "ADV", "AUX", "CCONJ", "DET", "INTJ", "NOUN", "NUM", "PART", "PRON", "PROPN", "PUNCT", "SCONJ", "SYM", "VERB", "X"}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--source", required=True, help="short name of the source, e.g. my-kaz-rus")
    ap.add_argument("--file", required=True)
    ap.add_argument("--layer", required=True, choices=["cc0", "core", "gpl", "nc", "eval"])
    ap.add_argument("--quality", default="silver", choices=["gold", "silver", "bronze"])
    ap.add_argument("--map", default="", help="column=new name, separated by commas")
    ap.add_argument("--sep", default=";", help="separator of several words in one cell")
    ap.add_argument("--description", default="")
    a = ap.parse_args(argv)
    names = dict(x.split("=", 1) for x in a.map.split(",") if "=" in x)
    op = gzip.open if a.file.endswith(".gz") else open
    with op(a.file, "rt", encoding="utf-8-sig", newline="") as fh, Output(a.source, layer=a.layer, description=a.description) as out:
        out.input(a.file)
        plain = a.file[:-3] if a.file.endswith(".gz") else a.file
        rows = csv.reader(fh, delimiter="," if plain.endswith(".csv") else "\t", **({} if plain.endswith(".csv") else {"quoting": csv.QUOTE_NONE}))
        head = [names.get(c.strip(), c.strip()) for c in next(rows)]
        langs = [i for i, c in enumerate(head) if c in BY_CODE or c in PIVOTS]
        if not langs:
            sys.exit("no language column in {}: found {}".format(a.file, ", ".join(head)))
        col = {c: i for i, c in enumerate(head)}
        out.note("columns: " + ", ".join(head))
        for n, row in enumerate(rows, 1):
            row = [c.strip() for c in row] + [""] * (len(head) - len(row))
            pos = row[col["pos"]].upper() if "pos" in col else ""
            if pos and pos not in UPOS:
                out.drop("part of speech not known (X used): " + pos)
                pos = "X"
            words = {i: [w.strip() for w in row[i].split(a.sep) if w.strip()] for i in langs}
            for k, i in enumerate(langs):
                for j, w in enumerate(words[i]):
                    lang, eid = head[i], "{}:{}:{}:{}".format(a.source, n, head[i], j)
                    out.add("entries", {"src_entry_id": eid, "lang": lang, "script": script_of(w), "lemma": w, "lemma_norm": normalize(w, lang),
                                        "upos": pos or "X", "src_pos": row[col["pos"]] if "pos" in col else "", "quality": a.quality})
                    if k or j:
                        continue
                    if "gloss" in col and row[col["gloss"]] or "example" in col and row[col["example"]]:
                        out.add("senses", {"src_sense_id": eid + "#1", "src_entry_id": eid, "gloss": row[col["gloss"]] if "gloss" in col else "",
                                           "gloss_lang": lang, "examples": row[col["example"]] if "example" in col else ""})
                    for c, x in col.items():
                        if c.startswith("form:") and row[x]:
                            for f in row[x].split(a.sep):
                                out.add("forms", {"src_entry_id": eid, "form": f.strip(), "script": script_of(f), "kind": "inflected", "tags": c[5:]})
            for i, j in itertools.combinations(langs, 2):
                for x, y in itertools.product(words[i], words[j]):
                    out.add("translations", {"src_lang": head[i], "src_lemma": x, "src_upos": pos or "X", "tgt_lang": head[j], "tgt_lemma": y,
                                             "tgt_upos": pos or "X", "relation": "equivalent", "direction": "both", "evidence": "table:" + a.source})
            if not any(words.values()):
                out.drop("empty row")


if __name__ == "__main__":
    sys.exit(main())
