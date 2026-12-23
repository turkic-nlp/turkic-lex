"""GWA-LMF wordnets (KeNet, UZWORDNET, OEWN) -> unified tables.

    python3 -m converters.wordnets.lmf                 # kenet, uzwordnet, oewn
    python3 -m converters.wordnets.lmf --source kenet

Inputs (data/raw/):
  kenet/kenet.xml                          Turkish, GPL-3.0          layer gpl,  quality gold
  uzwordnet/uzwordnet_ili.xml              Uzbek (ILI-linked)        layer core, quality bronze (72-76% accuracy)
  oewn/english-wordnet-2025-plus.xml.gz    English (the ILI side)    layer core, quality gold
  odenet/deWordNet.xml                     German (ILI-linked)       layer core, quality silver
Output: data/interim/<source>/ entries, forms, senses, concepts, relations
  entries    one per LexicalEntry (lemma, UPOS from partOfSpeech)
  forms      canonical + <Form> variants
  senses     one per Sense; gloss = the synset's Definition (in the wordnet's language), ili, examples
  concepts   one per Synset with an ILI (concept_key = synset id; definition_en for OEWN)
  relations  SynsetRelation and SenseRelation (hypernym, antonym ...)
"""
import argparse
import gzip
import sys
import xml.etree.ElementTree as ET

from ..common.io import Output, raw_path
from ..common.langs import WIKT
from ..common.pos import WORDNET
from ..common.text import script_of, normalize

SOURCES = {
    "kenet": ("kenet", "kenet.xml", "gpl", "gold", "KeNet, Turkish WordNet (Starlang). GPL-3.0."),
    "uzwordnet": ("uzwordnet", "uzwordnet_ili.xml", "core", "bronze", "UZWORDNET (GWC 2021), ILI-linked. CC BY-SA 4.0. "
                  "Estimated accuracy 72-76%, hence bronze."),
    "oewn": ("oewn", "english-wordnet-2025-plus.xml.gz", "core", "gold", "Open English WordNet 2025+. CC BY 4.0."),
    "odenet": ("odenet", "deWordNet.xml", "core", "silver", "OdeNet, Offenes Deutsches WordNet 1.4 (openThesaurus, "
               "linked to PWN automatically with some hand checking). CC BY-SA 4.0."),
}


def text_of(el):
    return "".join(el.itertext()).strip() if el is not None else ""


def convert(key):
    folder, fname, layer, quality, desc = SOURCES[key]
    path = raw_path(folder, fname)
    opener = gzip.open if fname.endswith(".gz") else open
    with Output(key, layer=layer, description=desc) as out, opener(path, "rb") as fh:
        out.input(path)
        lang = "en"
        senses = []          # (sense_id, entry_id, synset_id, upos)
        synsets = {}         # synset id -> (ili, definition, examples)
        n_entries = 0
        for ev, el in ET.iterparse(fh, events=("start", "end")):
            tag = el.tag.split("}")[-1]
            if ev == "start":
                if tag == "Lexicon":
                    code = el.get("language", "en")
                    lang = WIKT.get(code, code)
                continue
            if tag == "LexicalEntry":
                lem = el.find("Lemma")
                if lem is None or not lem.get("writtenForm"):
                    out.drop("entry without lemma")
                    el.clear()
                    continue
                word = lem.get("writtenForm").strip()
                pos = lem.get("partOfSpeech", "")
                upos = WORDNET.get(pos, "X")
                eid = el.get("id")
                script = script_of(word)
                out.add("entries", {"src_entry_id": eid, "lang": lang, "script": script, "lemma": word,
                                    "lemma_norm": normalize(word, lang), "upos": upos, "src_pos": pos,
                                    "quality": quality, "extra": {"mwe": True} if " " in word else ""})
                out.add("forms", {"src_entry_id": eid, "form": word, "script": script, "kind": "canonical"})
                for fm in el.findall("Form"):
                    w = fm.get("writtenForm")
                    if w and w != word:
                        out.add("forms", {"src_entry_id": eid, "form": w, "script": script_of(w), "kind": "variant"})
                for s in el.findall("Sense"):
                    senses.append((s.get("id"), eid, s.get("synset"), upos))
                    for rel in s.findall("SenseRelation"):
                        out.add("relations", {"src_id": s.get("id"), "relation": rel.get("relType"),
                                              "tgt_id": rel.get("target")})
                n_entries += 1
                el.clear()
            elif tag == "Synset":
                sid = el.get("id")
                ili = el.get("ili") or ""
                if ili in ("in",):
                    ili = ""
                defs = [text_of(d) for d in el.findall("Definition") if text_of(d)]
                exs = [text_of(x) for x in el.findall("Example") if text_of(x)]
                synsets[sid] = (ili, " | ".join(defs), exs[:3])
                for rel in el.findall("SynsetRelation"):
                    out.add("relations", {"src_id": sid, "relation": rel.get("relType"), "tgt_id": rel.get("target")})
                if ili:
                    out.add("concepts", {"concept_key": sid, "ili": ili, "oewn": sid if key == "oewn" else "",
                                         "definition_en": defs[0] if (defs and lang == "en") else "", "source": key,
                                         "pwn30": "", "wd_item": ""})
                el.clear()
        n_ili = 0
        for sense_id, eid, syn, upos in senses:
            ili, definition, exs = synsets.get(syn, ("", "", []))
            n_ili += bool(ili)
            out.add("senses", {"src_sense_id": sense_id, "src_entry_id": eid, "gloss": definition,
                               "gloss_lang": lang if definition else "", "examples": exs, "ili": ili,
                               "extra": {"synset": syn}})
        out.note("{:,} entries, {:,} senses, {:,} synsets; {:,} senses ({:.0%}) have an ILI".format(
            n_entries, len(senses), len(synsets), n_ili, n_ili / max(len(senses), 1)))


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--source", default="all", help="kenet, uzwordnet, oewn, odenet or all")
    a = ap.parse_args(argv)
    for k in (list(SOURCES) if a.source == "all" else a.source.split(",")):
        convert(k)


if __name__ == "__main__":
    sys.exit(main())
