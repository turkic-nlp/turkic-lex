"""Russian Wiktionary translation tables -> Russian <-> Turkic translations.

    python3 -m converters.wiktionary.ruwikt
    python3 -m converters.wiktionary.ruwikt --limit 20000      # test on the first N pages

Input:  data/raw/wiktionary-ru-xml/**/ruwiktionary-latest-pages-articles.xml.bz2
Output: data/interim/ruwikt-tables/translations                 layer core (CC BY-SA 4.0)

wiktextract does not extract the translation tables of ruwiktionary, so this reads them from the raw dump:
only the Russian section of each page ({{-ru-}}), each {{перев-блок|<sense>|tt=[[…]]|ba=…}} table.
  box        Russian headword -> Turkic word, sense = the table's first parameter, evidence 'box:ruwikt'
  box-pivot  Turkic <-> Turkic pairs from the same table, evidence 'box-pivot:ruwikt'
POS comes from the Russian morphology template above the table ({{сущ ru …}}, {{гл ru …}}, {{прил ru …}} …).
Empty slots (<!-- Татарский --> placeholders) are skipped.
"""
import argparse
import bz2
import glob
import html
import itertools
import re
import sys
import xml.etree.ElementTree as ET

from ..common.io import Output, raw_path
from ..common.langs import WIKT, TURKIC

NS = "{http://www.mediawiki.org/xml/export-0.11/}"
RU_SECTION = re.compile(r"^=\s*\{\{-ru-\}\}\s*=\s*$", re.M)
LANG_SECTION = re.compile(r"^=\s*\{\{-[a-z-]+-\}\}\s*=\s*$", re.M)
BLOCK = re.compile(r"\{\{перев-блок\s*(\|[^\n]*)?\n(.*?)\n\}\}", re.S)
POS_TPL = re.compile(r"\{\{(сущ|гл|прил|adv|нареч|мест|числ|союз|предл|part|част|interj|межд|прич|деепр|Фам|Ф) ru")
POS_MAP = {"сущ": "NOUN", "гл": "VERB", "прил": "ADJ", "adv": "ADV", "нареч": "ADV", "мест": "PRON", "числ": "NUM",
           "союз": "CCONJ", "предл": "ADP", "part": "PART", "част": "PART", "interj": "INTJ", "межд": "INTJ",
           "прич": "VERB", "деепр": "VERB", "Фам": "PROPN", "Ф": "PROPN"}
LINK = re.compile(r"\[\[([^\]|#]+)(?:[|#][^\]]*)?\]\]")
COMMENT = re.compile(r"<!--.*?-->", re.S)


def words(value):
    v = COMMENT.sub("", value)
    links = LINK.findall(v)
    if links:
        return [w.strip() for w in links if w.strip()][:6]
    v = re.sub(r"\{\{[^{}]*\}\}|\([^)]*\)|'''?", "", v)
    return [w.strip() for w in re.split(r"[,;]", v) if 0 < len(w.strip()) <= 60][:6]


def russian_section(text):
    m = RU_SECTION.search(text)
    if not m:
        return ""
    nxt = LANG_SECTION.search(text, m.end())
    return text[m.end(): nxt.start() if nxt else len(text)]


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--limit", type=int, default=0)
    a = ap.parse_args(argv)
    hits = glob.glob(raw_path("wiktionary-ru-xml", "**", "*pages-articles*.xml.bz2"), recursive=True)
    if not hits:
        sys.exit("ruwiktionary dump not found under data/raw/wiktionary-ru-xml/ "
                 "(python3 scripts/download.py --source wiktionary-ru-xml)")
    path = hits[0]
    with Output("ruwikt-tables", layer="core", description="Russian Wiktionary translation tables (Turkic slots). CC BY-SA 4.0.") as out, \
            bz2.open(path, "rb") as fh:
        out.input(path)
        if a.limit:
            out.note("TEST RUN: first {:,} pages (--limit)".format(a.limit))
        n_pages = n_blocks = 0
        title = ns = None
        for ev, el in ET.iterparse(fh, events=("end",)):
            tag = el.tag
            if tag == NS + "title":
                title = el.text
            elif tag == NS + "ns":
                ns = el.text
            elif tag == NS + "page":
                n_pages += 1
                if a.limit and n_pages > a.limit:
                    break
                rev = el.find(NS + "revision")
                txt = rev.find(NS + "text").text if rev is not None and rev.find(NS + "text") is not None else ""
                el.clear()
                if ns != "0" or not txt or "перев-блок" not in txt or not title:
                    continue
                sec = html.unescape(russian_section(txt)) if "{{-ru-}}" in txt else ""
                if not sec:
                    continue
                pos_marks = [(m.start(), POS_MAP[m.group(1)]) for m in POS_TPL.finditer(sec)]
                for k, bm in enumerate(BLOCK.finditer(sec)):
                    upos = next((u for p0, u in reversed(pos_marks) if p0 < bm.start()), "X")
                    gloss = (bm.group(1) or "").lstrip("|").split("|")[0].strip()
                    pivot = "ruwikt:{}:{}:{}".format(title, upos, gloss or k + 1)
                    items = []
                    for line in bm.group(2).split("\n"):
                        kv = re.match(r"^\s*\|\s*([a-z-]{2,7})\s*=(.*)$", line)
                        if not kv:
                            continue
                        lang = WIKT.get(kv.group(1))
                        if lang not in TURKIC:
                            continue
                        for w in words(kv.group(2)):
                            items.append((lang, w))
                    if not items:
                        continue
                    n_blocks += 1
                    for lang, w in dict.fromkeys(items):
                        out.add("translations", {"src_lang": "ru", "src_lemma": title, "src_upos": upos,
                                                 "src_sense_id": pivot, "tgt_lang": lang, "tgt_lemma": w,
                                                 "tgt_upos": upos, "pivot": pivot, "relation": "equivalent",
                                                 "direction": "both", "evidence": "box:ruwikt",
                                                 "extra": {"sense": gloss} if gloss else ""})
                    for (l1, w1), (l2, w2) in itertools.combinations(sorted(set(items)), 2):
                        if l1 != l2:
                            out.add("translations", {"src_lang": l1, "src_lemma": w1, "src_upos": upos, "tgt_lang": l2,
                                                     "tgt_lemma": w2, "tgt_upos": upos, "pivot": pivot,
                                                     "relation": "equivalent", "direction": "both",
                                                     "evidence": "box-pivot:ruwikt"})
        out.note("{:,} pages read, {:,} translation tables with Turkic entries".format(n_pages, n_blocks))


if __name__ == "__main__":
    sys.exit(main())
