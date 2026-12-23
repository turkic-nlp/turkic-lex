"""Apertium bilingual dictionaries (.dix) -> translations.

    python3 -m converters.apertium.bidix                      # apertium-bidix (28 pairs) + apertium-rus-bidix (3)
    python3 -m converters.apertium.bidix --source apertium-bidix

Input:  data/raw/apertium-bidix/*.dix, data/raw/apertium-rus-bidix/*.dix
Output: data/interim/<source>/translations + apertium_tags.tsv (tag inventory for config/apertium_tags.tsv)
Layer gpl.

Each <e> in a <section> gives one row: left lemma + tags -> right lemma + tags.
  * r="LR" -> direction 'src->tgt', r="RL" -> 'tgt->src', no r -> 'both'
  * entries restricted to a variant (slr / srl / v / alt attributes) are kept with relation 'related'
  * <i> (identity) entries give the same lemma on both sides; <b/> is a space; <g> content is kept
  * <re> (regular expression) and <par> entries are skipped (they are patterns, not words)
Language codes come from the file name (apertium-kaz-tat.kaz-tat.dix, old names like apertium-tt-ky).
English and Russian are written 'en' / 'ru' to match the Wiktionary tables.
"""
import argparse
import collections
import glob
import os
import re
import sys
import xml.etree.ElementTree as ET

from ..common.io import Output, raw_path
from ..common.langs import APERTIUM_OLD, TURKIC
from ..common.pos import APERTIUM_TAG
from ..common.text import script_of

PIVOT = {"eng": "en", "rus": "ru"}


def code(c):
    c = APERTIUM_OLD.get(c, c)
    return PIVOT.get(c, c)


def pair_of(path):
    m = re.match(r"apertium-([a-z]+)-([a-z]+)\.", os.path.basename(path))
    return (code(m.group(1)), code(m.group(2))) if m else (None, None)


def side(el):
    """(lemma, [tags]) of an <l>, <r> or <i> element."""
    if el is None:
        return "", []
    parts, tags = [], []

    def walk(node):
        if node.text:
            parts.append(node.text)
        for ch in node:
            if ch.tag == "b":
                parts.append(" ")
            elif ch.tag == "s":
                tags.append(ch.get("n", ""))
            elif ch.tag == "g":
                walk(ch)
            elif ch.tag == "j":
                parts.append("+")
            if ch.tail:
                parts.append(ch.tail)
    walk(el)
    return re.sub(r"\s+", " ", "".join(parts)).strip(), tags


def convert(source):
    files = sorted(glob.glob(raw_path(source, "*.dix")))
    if not files:
        print("{}: no .dix files in data/raw/{}".format(source, source), file=sys.stderr)
        return
    first_tags = collections.Counter()
    full_tags = collections.Counter()
    desc = "Apertium bilingual dictionaries ({} files). GPL-3.0.".format(len(files))
    with Output(source, layer="gpl", description=desc) as out:
        for path in files:
            out.input(path)
            l1, l2 = pair_of(path)
            if not l1:
                out.drop("file name not understood: " + os.path.basename(path))
                continue
            pairname = "{}-{}".format(l1, l2)
            n_pair = 0
            in_pardef = 0
            for ev, el in ET.iterparse(path, events=("start", "end")):
                if el.tag == "pardef":
                    in_pardef += 1 if ev == "start" else -1
                    continue
                if ev != "end" or el.tag != "e":
                    continue
                if in_pardef:
                    el.clear()
                    continue
                if el.find("re") is not None or el.find("par") is not None:
                    out.drop("regex or paradigm entry")
                    el.clear()
                    continue
                p = el.find("p")
                if p is not None:
                    (a, ta), (b, tb) = side(p.find("l")), side(p.find("r"))
                else:
                    a, ta = side(el.find("i"))
                    b, tb = a, ta
                if not a or not b:
                    out.drop("empty side")
                    el.clear()
                    continue
                if pairname == "kaz-uig" and script_of(b) == "Latn":
                    out.drop("Latin-script Uyghur side of kaz-uig: the words are Karakalpak")
                    el.clear()
                    continue
                r = el.get("r")
                direction = {"LR": "src->tgt", "RL": "tgt->src"}.get(r, "both")
                variant = {k: el.get(k) for k in ("slr", "srl", "v", "alt", "vl", "vr") if el.get(k)}
                relation = "related" if variant else "equivalent"
                fa, fb = (ta[0] if ta else ""), (tb[0] if tb else "")
                first_tags[fa] += 1
                first_tags[fb] += 1
                full_tags[".".join(ta)] += 1
                extra = {"src_tags": ".".join(ta), "tgt_tags": ".".join(tb)}
                extra.update(variant)
                out.add("translations", {"src_lang": l1, "src_lemma": a, "src_upos": APERTIUM_TAG.get(fa, "X"),
                                         "tgt_lang": l2, "tgt_lemma": b, "tgt_upos": APERTIUM_TAG.get(fb, "X"),
                                         "relation": relation, "direction": direction,
                                         "evidence": "apertium:" + os.path.basename(path), "extra": extra})
                n_pair += 1
                el.clear()
            out.note("{}: {:,} entries".format(pairname, n_pair))
        with open(os.path.join(out.dir, "apertium_tags.tsv"), "w", encoding="utf-8") as f:
            f.write("tag\tcount\tupos\n")
            for t, c in first_tags.most_common():
                f.write("{}\t{}\t{}\n".format(t, c, APERTIUM_TAG.get(t, "")))
        unmapped = [t for t, _ in first_tags.most_common() if t and t not in APERTIUM_TAG]
        if unmapped:
            out.note("first tags without a UPOS mapping (-> X): " + ", ".join(unmapped[:40]))


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--source", default="all", help="apertium-bidix, apertium-rus-bidix or all")
    a = ap.parse_args(argv)
    for s in (["apertium-bidix", "apertium-rus-bidix"] if a.source == "all" else a.source.split(",")):
        convert(s)


if __name__ == "__main__":
    sys.exit(main())
