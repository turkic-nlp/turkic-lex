"""VisDic-style synset XML (Starlang domain/historical wordnets, BalkaNet Turkish WordNet) -> unified tables.

    python3 -m converters.wordnets.visdic                       # starlang-wordnets + balkanet-twn
    python3 -m converters.wordnets.visdic --source balkanet-twn

Format: <SYNSET><ID>..</ID><SYNONYM><LITERAL>word<SENSE>1</SENSE></LITERAL>..</SYNONYM><POS>n</POS>
        <DEF>..</DEF><SNOTE>..</SNOTE><ILR>target<TYPE>hypernym</TYPE></ILR></SYNSET>

starlang-wordnets   data/raw/starlang-wordnets/ (GPL-3.0)                         -> data/interim/starlang-wordnets/
    <domain>_wordnet.xml      28 domain wordnets (health, economy, sport ...): entries + senses, extra.domain
    turkish<YEAR>_wordnet.xml 10 historical wordnets from the TDK dictionary editions 1901-1998:
                              entries + senses with the definition of that edition, extra.edition
    turkish<YEAR>_dictionary.txt  headword lists of the same editions (word + morphological class)
                              -> attestations (kind lemma), so stage 4 knows in which editions a word appears
    quality silver; language 'tur' (the 1901 edition is Ottoman-era Turkish in Latin transcription; extra.edition
    lets stage 4 treat it as historical)
balkanet-twn        data/raw/balkanet-twn/wntur_06oct14.xml (no licence stated -> eval)  -> data/interim/balkanet-twn/
    ENG20-xxxxxxxx-p ids are Princeton WordNet 2.0 synsets -> ILI via CILI's ili-map-pwn20.tab
    (data/raw/cili/ili-map-pwn20.tab); BILI-* ids are BalkaNet-specific concepts (no ILI)
    entries + senses (ili, gloss = DEF/SNOTE) + relations (ILR)                    quality gold
"""
import argparse
import glob
import os
import re
import sys
import xml.etree.ElementTree as ET

from ..common.io import Output, raw_path
from ..common.pos import WORDNET
from ..common.text import script_of, normalize

DICT_POS = {"CL_ISIM": "NOUN", "IS_OA": "PROPN", "IS_ADJ": "ADJ", "CL_FIIL": "VERB", "IS_ADVERB": "ADV",
            "IS_INTERJ": "INTJ", "IS_CONJ": "CCONJ", "IS_POSTP": "ADP", "IS_ZM": "PRON", "IS_QUES": "PART"}


def _source(path):
    """Some VisDic files (BalkaNet) are a bare sequence of <SYNSET> elements without a root: wrap them."""
    import io
    with open(path, "rb") as f:
        data = f.read()
    data = re.sub(rb"^\s*<\?xml[^>]*\?>", b"", data)
    if not data.lstrip().startswith(b"<SYNSETS"):
        data = b"<SYNSETS>" + data + b"</SYNSETS>"
    return io.BytesIO(data)


def synsets(path):
    for ev, el in ET.iterparse(_source(path), events=("end",)):
        if el.tag != "SYNSET":
            continue
        sid = (el.findtext("ID") or "").strip()
        pos = (el.findtext("POS") or "").strip()
        lits = []
        for lit in el.iter("LITERAL"):
            w = (lit.text or "").strip()
            if w:
                lits.append((w, (lit.findtext("SENSE") or "").strip()))
        gloss = (el.findtext("DEF") or "").strip()
        note = (el.findtext("SNOTE") or "").strip()
        rels = [((ilr.text or "").strip(), (ilr.findtext("TYPE") or "").strip()) for ilr in el.findall("ILR")]
        yield sid, pos, lits, gloss, note, rels
        el.clear()


def ili_map(name):
    m = {}
    path = raw_path("cili", name)
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            for line in f:
                p = line.rstrip("\n").split("\t")
                if len(p) >= 2 and not line.startswith("#"):
                    m[p[1]] = p[0]
    return m


def emit(out, src, sid, pos, lits, gloss, gloss_lang, ili="", extra=None, quality="silver"):
    upos = WORDNET.get(pos, "X")
    for w, sense in lits:
        eid = "{}:{}:{}".format(src, w, upos)
        if eid not in out._seen_entries:
            out._seen_entries.add(eid)
            sc = script_of(w)
            out.add("entries", {"src_entry_id": eid, "lang": "tur", "script": sc, "lemma": w,
                                "lemma_norm": normalize(w, "tur"), "upos": upos, "src_pos": pos, "quality": quality,
                                "extra": {"mwe": True} if " " in w else ""})
            out.add("forms", {"src_entry_id": eid, "form": w, "script": sc, "kind": "canonical"})
        sx = {"synset": sid, "sense_no": sense}
        sx.update(extra or {})
        out.add("senses", {"src_sense_id": "{}#{}".format(eid, sid), "src_entry_id": eid, "gloss": gloss,
                           "gloss_lang": gloss_lang if gloss else "", "ili": ili, "extra": sx})


def starlang():
    files = sorted(glob.glob(raw_path("starlang-wordnets", "*_wordnet.xml")))
    with Output("starlang-wordnets", layer="gpl", description="Starlang Turkish domain and historical wordnets. GPL-3.0.") as out:
        out._seen_entries = set()
        for path in files:
            name = os.path.basename(path)[: -len("_wordnet.xml")]
            m = re.match(r"turkish(\d{4})$", name)
            extra = {"edition": int(m.group(1))} if m else {"domain": name}
            out.input(path)
            n = 0
            for sid, pos, lits, gloss, note, rels in synsets(path):
                emit(out, "starlang", sid, pos, lits, gloss, "tur", extra=extra)
                for tgt, typ in rels:
                    if tgt:
                        out.add("relations", {"src_id": sid, "relation": typ or "related", "tgt_id": tgt})
                n += 1
            out.note("{}: {:,} synsets".format(name, n))
        for path in sorted(glob.glob(raw_path("starlang-wordnets", "turkish*_dictionary.txt"))):
            year = int(re.search(r"(\d{4})", os.path.basename(path)).group(1))
            out.input(path)
            n = 0
            with open(path, encoding="utf-8") as f:
                for line in f:
                    p = line.strip().split()
                    if not p:
                        continue
                    w = p[0]
                    tags = p[1:]
                    upos = next((DICT_POS[t] for t in tags if t in DICT_POS), "")
                    out.add("attestations", {"lang": "tur", "word": w, "word_norm": normalize(w, "tur"), "kind": "lemma",
                                             "upos": upos, "extra": {"edition": year, "tags": tags}})
                    n += 1
            out.note("turkish{} dictionary: {:,} headwords".format(year, n))


def balkanet():
    path = raw_path("balkanet-twn", "wntur_06oct14.xml")
    m20 = ili_map("ili-map-pwn20.tab")
    with Output("balkanet-twn", layer="nc", description="BalkaNet Turkish WordNet (2001-2004). No licence stated -> nc.") as out:
        out._seen_entries = set()
        out.input(path)
        if not m20:
            out.note("data/raw/cili/ili-map-pwn20.tab missing: no ILI links")
        n = n_ili = 0
        for sid, pos, lits, gloss, note, rels in synsets(path):
            ili = ""
            mm = re.match(r"ENG20-(\d{8})-([nvarsb])$", sid)
            if mm:
                off = "{}-{}".format(mm.group(1), "a" if mm.group(2) == "s" else mm.group(2))
                ili = m20.get(off) or m20.get(off[:-1] + "s", "")
            n_ili += bool(ili)
            g = gloss or note
            gl = ("tur" if re.search(r"[çğıöşüÇĞİÖŞÜâîû]", g) else "en") if g else ""   # DEF is Turkish or English
            emit(out, "balkanet", sid, pos, lits, g, gl, ili=ili,
                 extra={"pwn20": sid[6:] if sid.startswith("ENG20") else "", "snote": note if gloss else ""},
                 quality="gold")
            if ili:
                out.add("concepts", {"concept_key": sid, "ili": ili, "source": "balkanet-twn", "pwn30": "", "oewn": "",
                                     "wd_item": "", "definition_en": note})
            for tgt, typ in rels:
                if tgt:
                    out.add("relations", {"src_id": sid, "relation": typ or "related", "tgt_id": tgt})
            n += 1
        out.note("{:,} synsets, {:,} mapped to ILI via PWN 2.0".format(n, n_ili))


SOURCES = {"starlang-wordnets": starlang, "balkanet-twn": balkanet}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--source", default="all", help="starlang-wordnets, balkanet-twn or all")
    a = ap.parse_args(argv)
    for s in (list(SOURCES) if a.source == "all" else a.source.split(",")):
        SOURCES[s]()


if __name__ == "__main__":
    sys.exit(main())
