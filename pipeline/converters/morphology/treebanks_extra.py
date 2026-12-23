"""Extra Turkic treebanks -> attestations (lemma + UPOS counts, word-form counts).

    python3 -m converters.morphology.treebanks_extra

  tuecl-parallel  data/raw/tuecl-parallel/*_tuecl-ud-test.conllu   TueCL parallel UD test sets in 13 Turkic languages
                  (incl. Karakalpak, Kumyk, Kyrgyz, Sakha, Crimean Tatar, Uyghur, Uzbek)              -> eval
  generated-ud    data/raw/generated-ud/<lang>/*.conllu            silver UD treebanks translated from Turkish
                  (Azerbaijani, Bashkir, Tatar, Turkmen); lemmas/POS are projected, quality bronze  -> eval
Lemma + UPOS pairs are evidence for entries; forms are evidence for inflected forms (stage 3).
"""
import argparse
import collections
import glob
import os
import re
import sys

from ..common.io import Output, raw_path
from ..common.langs import WIKT
from ..common.text import normalize

LETTER = re.compile(r"[^\W\d_]", re.U)


def read_conllu(path, lem, frm):
    n = 0
    with open(path, encoding="utf-8") as f:
        for line in f:
            if not line or line[0] in "#\n":
                continue
            c = line.rstrip("\n").split("\t")
            if len(c) < 10 or "-" in c[0] or "." in c[0]:
                continue
            if c[3] in ("PUNCT", "SYM", "X", "NUM") or not LETTER.search(c[1]):
                continue
            n += 1
            frm[c[1]] += 1
            if c[2] and c[2] != "_":
                lem[(c[2], c[3])] += 1
    return n


def emit(out, lang, lem, frm, name, kind_note):
    for (lemma, upos), n in lem.items():
        out.add("attestations", {"lang": lang, "word": lemma, "word_norm": normalize(lemma, lang), "kind": "lemma",
                                 "upos": upos, "freq": n, "extra": {"treebank": name, "annotation": kind_note}})
    for form, n in frm.items():
        out.add("attestations", {"lang": lang, "word": form, "word_norm": normalize(form, lang), "kind": "form",
                                 "freq": n, "extra": {"treebank": name, "annotation": kind_note}})


def main(argv=None):
    argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter).parse_args(argv)
    with Output("treebanks-extra", layer="eval", description="TueCL parallel UD test sets (13 Turkic languages) and "
                "silver UD treebanks translated from Turkish (aze, bak, tat, tuk) -> attestations.") as out:
        for path in sorted(glob.glob(raw_path("tuecl-parallel", "*.conllu"))):
            code = os.path.basename(path).split("_")[0]
            lang = WIKT.get(code)
            if not lang:
                out.note("{}: language not mapped".format(path))
                continue
            out.input(path)
            lem, frm = collections.Counter(), collections.Counter()
            n = read_conllu(path, lem, frm)
            emit(out, lang, lem, frm, "TueCL-" + code, "gold")
            out.note("TueCL {} ({}): {:,} tokens, {:,} lemma types, {:,} form types".format(code, lang, n, len(lem), len(frm)))
        for d in sorted(glob.glob(raw_path("generated-ud", "*", ""))):
            lang = os.path.basename(os.path.dirname(d))
            if lang not in WIKT.values():
                continue
            lem, frm = collections.Counter(), collections.Counter()
            n = 0
            for path in sorted(glob.glob(os.path.join(d, "*.conllu"))):
                out.input(path)
                n += read_conllu(path, lem, frm)
            emit(out, lang, lem, frm, "generated-ud-" + lang, "silver (projected from Turkish)")
            out.note("generated UD {}: {:,} tokens, {:,} lemma types, {:,} form types".format(lang, n, len(lem), len(frm)))


if __name__ == "__main__":
    sys.exit(main())
