"""OpenCorpora morphological dictionary -> Russian entries and forms.   (Russian pivot side)

    python3 -m converters.russian.opencorpora
    python3 -m converters.russian.opencorpora --no-forms     # lemmas only (forms are ~5M rows)

Input:  data/raw/opencorpora-dict/dict.opcorpora.xml.bz2 (CC BY-SA 3.0)
Output: data/interim/opencorpora/ entries (lang ru), forms (kind inflected, tags = OpenCorpora grammemes)
Layer core. Lemmas with the grammemes Name, Surn, Patr, Geox or Orgn are PROPN.
Russian lemmas and forms let stage 4/6 lemmatise Russian glosses and translations (ruwiktionary glosses,
Apertium kaz-rus/tat-rus, parallel corpora) and match them to one Russian entry.
"""
import argparse
import bz2
import sys
import xml.etree.ElementTree as ET

from ..common.io import Output, raw_path
from ..common.text import script_of, normalize

POS = {"NOUN": "NOUN", "ADJF": "ADJ", "ADJS": "ADJ", "COMP": "ADJ", "VERB": "VERB", "INFN": "VERB", "PRTF": "VERB",
       "PRTS": "VERB", "GRND": "VERB", "NUMR": "NUM", "ADVB": "ADV", "NPRO": "PRON", "PRED": "ADV", "PREP": "ADP",
       "CONJ": "CCONJ", "PRCL": "PART", "INTJ": "INTJ"}
PROPER = {"Name", "Surn", "Patr", "Geox", "Orgn", "Trad"}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--no-forms", action="store_true")
    a = ap.parse_args(argv)
    path = raw_path("opencorpora-dict", "dict.opcorpora.xml.bz2")
    with Output("opencorpora", layer="core", description="OpenCorpora dictionary (Russian). CC BY-SA 3.0.") as out, \
            bz2.open(path, "rb") as fh:
        out.input(path)
        n = 0
        for ev, el in ET.iterparse(fh, events=("end",)):
            if el.tag != "lemma":
                continue
            l = el.find("l")
            if l is None or not l.get("t"):
                el.clear()
                continue
            word = l.get("t")
            gram = [g.get("v") for g in l.findall("g")]
            pos = next((g for g in gram if g in POS), "")
            upos = "PROPN" if PROPER & set(gram) else POS.get(pos, "X")
            eid = "opencorpora:{}".format(el.get("id"))
            sc = script_of(word)
            out.add("entries", {"src_entry_id": eid, "lang": "ru", "script": sc, "lemma": word,
                                "lemma_norm": normalize(word, "ru"), "upos": upos, "src_pos": ",".join(gram),
                                "quality": "silver"})
            out.add("forms", {"src_entry_id": eid, "form": word, "script": sc, "kind": "canonical"})
            if not a.no_forms:
                seen = {word}
                for f in el.findall("f"):
                    t = f.get("t")
                    if t and t not in seen:
                        seen.add(t)
                        out.add("forms", {"src_entry_id": eid, "form": t, "script": sc, "kind": "inflected",
                                          "tags": [g.get("v") for g in f.findall("g")]})
            n += 1
            el.clear()
        out.note("{:,} lemmas".format(n))


if __name__ == "__main__":
    sys.exit(main())
