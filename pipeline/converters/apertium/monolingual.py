"""Apertium monolingual lexicons -> entries (+ English glosses).

    python3 -m converters.apertium.monolingual                       # 20 Turkic lexc lexicons + Russian monodix
    python3 -m converters.apertium.monolingual --source apertium-mono

Input:  data/raw/apertium-mono/apertium-<lang>.monolingual  (lexc source of each Turkic analyser)
        data/raw/apertium-rus-mono/apertium-rus.rus.dix      (Russian monodix)
Output: data/interim/<source>/ entries, forms, senses
Layer gpl.

lexc: every line `upper:lower CLASS ; ! "gloss"` inside a LEXICON whose CLASS maps to a part of speech
(N1 -> NOUN, NP-* -> PROPN, V-* -> VERB, A1..A9 -> ADJ, ADV, POST, NUM ...; see common/pos.py) is a stem.
The lemma is the upper side with %-escapes resolved and %<tags%> removed; the continuation class is kept
as the inflection class in `extra`. Morphological continuation lexicons (CASES, POSSESSIVES ...) and
entries starting with a tag are skipped. The quoted comment is usually an English gloss (sense row,
gloss_lang en; Cyrillic glosses are written gloss_lang ru; "Use/MT" and empty ones are ignored).
monodix: <e lm="lemma"><i>stem</i><par n="stem__n"/></e> -> lemma, UPOS from the paradigm suffix.
"""
import argparse
import collections
import glob
import os
import re
import sys
import xml.etree.ElementTree as ET

from ..common.io import Output, raw_path
from ..common.pos import lexc_class, apertium_monodix_par
from ..common.text import script_of, normalize

LEXC_LINE = re.compile(r'^\s*((?:[^!;%\s]|%.)(?:[^!;%]|%.)*?)\s+([A-Za-z][A-Za-z0-9/_-]*)\s*;\s*(?:!\s*(.*))?$')
TAG = re.compile(r"%<[^%]*%>|<[^>]*>")
ARCHI = re.compile(r"%\{[^%]*%\}")
GLOSS = re.compile(r'"([^"]*)"')


def unescape(s):
    s = TAG.sub("", s)
    s = ARCHI.sub("", s)
    s = re.sub(r"%(.)", r"\1", s)
    return s.strip()


def lexc_entries(path):
    lexicon = None
    with open(path, encoding="utf-8", errors="replace") as f:
        for line in f:
            if line.startswith("LEXICON"):
                lexicon = line.split()[1] if len(line.split()) > 1 else None
                continue
            if lexicon is None or lexicon == "Root":
                continue
            s = line.strip()
            if not s or s.startswith("!"):
                continue
            m = LEXC_LINE.match(line.rstrip("\n"))
            if not m:
                continue
            pair, cls, comment = m.group(1), m.group(2), m.group(3) or ""
            upos = lexc_class(cls)
            if not upos:
                continue
            upper = pair.split(":", 1)[0] if re.search(r"(?<!%):", pair) else pair
            if upper.startswith("%<") or upper.startswith("<"):
                continue
            lemma = unescape(upper)
            if not lemma or ">" in lemma or "<" in lemma:
                continue
            g = GLOSS.search(comment)
            gloss = g.group(1).strip() if g else ""
            if gloss in ("Use/MT", "USE/MT") or gloss.startswith("Use/") or gloss.startswith("Dir/"):
                gloss = ""
            yield lemma, upos, cls, lexicon, gloss


def convert_lexc(source="apertium-mono"):
    files = sorted(glob.glob(raw_path(source, "apertium-*.monolingual")))
    desc = "Apertium Turkic morphological lexicons (lexc), {} languages. GPL-3.0.".format(len(files))
    with Output(source, layer="gpl", description=desc) as out:
        for path in files:
            out.input(path)
            lang = re.match(r"apertium-([a-z]+)\.", os.path.basename(path)).group(1)
            seen = {}
            classes = collections.Counter()
            for lemma, upos, cls, lexicon, gloss in lexc_entries(path):
                classes[cls] += 1
                key = (lemma, upos)
                if key in seen:
                    seen[key][0].add(cls)
                    if gloss:
                        seen[key][1].add(gloss)
                    continue
                seen[key] = ({cls}, {gloss} if gloss else set(), lexicon)
            for (lemma, upos), (clss, glosses, lexicon) in seen.items():
                eid = "apertium-{}:{}:{}".format(lang, lemma, upos)
                script = script_of(lemma)
                out.add("entries", {"src_entry_id": eid, "lang": lang, "script": script, "lemma": lemma,
                                    "lemma_norm": normalize(lemma, lang), "upos": upos, "src_pos": "|".join(sorted(clss)),
                                    "quality": "silver", "extra": {"lexicon": lexicon, "inflection_class": sorted(clss)}})
                out.add("forms", {"src_entry_id": eid, "form": lemma, "script": script, "kind": "canonical"})
                for i, g in enumerate(sorted(glosses), 1):
                    out.add("senses", {"src_sense_id": "{}#s{}".format(eid, i), "src_entry_id": eid, "gloss": g,
                                       "gloss_lang": "ru" if script_of(g) == "Cyrl" else "en"})
            out.note("{}: {:,} stems ({} continuation classes)".format(lang, len(seen), len(classes)))


def convert_monodix(source="apertium-rus-mono"):
    files = sorted(glob.glob(raw_path(source, "*.dix")))
    with Output(source, layer="gpl", description="Apertium Russian monolingual dictionary. GPL-3.0.") as out:
        for path in files:
            out.input(path)
            seen = set()
            in_pardef = 0
            for ev, el in ET.iterparse(path, events=("start", "end")):
                if el.tag == "pardef":
                    in_pardef += 1 if ev == "start" else -1
                    continue
                if ev != "end" or el.tag != "e":
                    continue
                if in_pardef or not el.get("lm"):
                    el.clear()
                    continue
                par = el.find("par")
                upos, tag = apertium_monodix_par(par.get("n", "")) if par is not None else ("X", "")
                lemma = el.get("lm").strip()
                key = (lemma, upos)
                el.clear()
                if key in seen:
                    continue
                seen.add(key)
                eid = "apertium-ru:{}:{}".format(lemma, upos)
                out.add("entries", {"src_entry_id": eid, "lang": "ru", "script": script_of(lemma), "lemma": lemma,
                                    "lemma_norm": normalize(lemma, "ru"), "upos": upos, "src_pos": tag,
                                    "quality": "silver"})
            out.note("{}: {:,} lemmas".format(os.path.basename(path), len(seen)))


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--source", default="all", help="apertium-mono, apertium-rus-mono or all")
    a = ap.parse_args(argv)
    todo = ["apertium-mono", "apertium-rus-mono"] if a.source == "all" else a.source.split(",")
    if "apertium-mono" in todo:
        convert_lexc()
    if "apertium-rus-mono" in todo:
        convert_monodix()


if __name__ == "__main__":
    sys.exit(main())
