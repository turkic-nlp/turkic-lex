"""OMW Wiktionary wordnets + CILI -> unified tables.

    python3 -m converters.wordnets.omw_cili                 # both
    python3 -m converters.wordnets.omw_cili --source cili

omw-wikt  data/raw/omw-wikt/wn-wikt-<code>.tab   lines 'offset-pos <TAB> code:lemma <TAB> lemma'
          -> entries (one per language, lemma, POS), senses (one per lemma x synset: pwn30 + ili)
          layer core, quality bronze (automatically extracted from Wiktionary)
wolf      data/raw/wolf/wn-data-fra.tab (WOLF, OMW 1.4 format, same columns)  layer gpl (CeCILL-C), quality bronze
cili      data/raw/cili/cili.tsv.xz (ILI + English definition) and ili-map-pwn30/31.tab
          -> concepts: concept_key = ILI, ili, pwn30 offset, definition_en                 layer core
"""
import argparse
import glob
import lzma
import os
import re
import sys

from ..common.io import Output, raw_path
from ..common.langs import WIKT
from ..common.pos import WORDNET
from ..common.text import script_of, normalize


def pwn30_map():
    m = {}
    with open(raw_path("cili", "ili-map-pwn30.tab"), encoding="utf-8") as f:
        for line in f:
            p = line.rstrip("\n").split("\t")
            if len(p) >= 2:
                m[p[1]] = p[0]
    return m


def ili_for(offset, m):
    if offset in m:
        return m[offset]
    if offset.endswith("-a") and offset[:-1] + "s" in m:      # satellite adjectives
        return m[offset[:-1] + "s"]
    if offset.endswith("-s") and offset[:-1] + "a" in m:
        return m[offset[:-1] + "a"]
    return ""


def convert_omw():
    files = sorted(glob.glob(raw_path("omw-wikt", "wn-wikt-*.tab")))
    _convert_tab("omw-wikt", files, "core", "OMW 'wikt' wordnets (Bond & Foster 2013), from Wiktionary "
                 "translations. CC BY-SA. Quality bronze.")


def convert_wolf():
    _convert_tab("wolf", [raw_path("wolf", "wn-data-fra.tab")], "gpl",
                 "WOLF, Wordnet Libre du Français (OMW 1.4 tab). CeCILL-C. Quality bronze (automatically built).",
                 lang_of=lambda path: "fr")


def _convert_tab(name, files, layer, description, lang_of=None):
    m = pwn30_map()
    with Output(name, layer=layer, description=description) as out:
        for path in files:
            out.input(path)
            if lang_of:
                lang = lang_of(path)
            else:
                code = re.match(r"wn-wikt-([a-z-]+)\.tab", os.path.basename(path)).group(1)
                lang = {"rus": "ru", "eng": "en", "deu": "de", "fra": "fr"}.get(code) or WIKT.get(code, code)
            entries = {}
            n = 0
            with open(path, encoding="utf-8") as f:
                for line in f:
                    if line.startswith("#"):
                        continue
                    p = line.rstrip("\n").split("\t")
                    if len(p) < 3 or not p[1].endswith(":lemma"):
                        continue
                    offset, word = p[0], p[2].strip()
                    pos = offset.rsplit("-", 1)[-1]
                    upos = WORDNET.get(pos, "X")
                    eid = "{}:{}:{}:{}".format(name, lang, word, upos)
                    if eid not in entries:
                        entries[eid] = True
                        script = script_of(word)
                        out.add("entries", {"src_entry_id": eid, "lang": lang, "script": script, "lemma": word,
                                            "lemma_norm": normalize(word, lang), "upos": upos, "src_pos": pos,
                                            "quality": "bronze"})
                        out.add("forms", {"src_entry_id": eid, "form": word, "script": script, "kind": "canonical"})
                    out.add("senses", {"src_sense_id": "{}#{}".format(eid, offset), "src_entry_id": eid,
                                       "pwn30": offset, "ili": ili_for(offset, m)})
                    n += 1
            out.note("{}: {:,} entries, {:,} senses".format(lang, len(entries), n))


def convert_cili():
    m30 = {v: k for k, v in pwn30_map().items()}
    with Output("cili", layer="core", description="Collaborative Interlingual Index (CILI). CC BY 4.0.") as out:
        path = raw_path("cili", "cili.tsv.xz")
        out.input(path)
        with lzma.open(path, "rt", encoding="utf-8") as f:
            header = f.readline().rstrip("\n").split("\t")
            for line in f:
                p = dict(zip(header, line.rstrip("\n").split("\t")))
                ili = p.get("ILI") or p.get("ili")
                if not ili:
                    continue
                out.add("concepts", {"concept_key": ili, "ili": ili, "pwn30": m30.get(ili, ""),
                                     "definition_en": p.get("Definition", ""), "source": "cili",
                                     "oewn": "", "wd_item": ""})


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--source", default="all", help="omw-wikt, wolf, cili or all")
    a = ap.parse_args(argv)
    todo = ["omw-wikt", "wolf", "cili"] if a.source == "all" else a.source.split(",")
    if "wolf" in todo:
        convert_wolf()
    if "omw-wikt" in todo:
        convert_omw()
    if "cili" in todo:
        convert_cili()


if __name__ == "__main__":
    sys.exit(main())
