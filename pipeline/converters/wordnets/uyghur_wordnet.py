"""English-Uyghur WordNet (Abiderexiti & Sun 2019) -> unified tables.

    python3 -m converters.wordnets.uyghur_wordnet

Input:  data/raw/uyghur-wordnet/extracted/CUDD.uy2en.{train,dev,test}.json   Uyghur word -> PWN 3.0 synsets (NLTK names)
        data/raw/uyghur-wordnet/extracted/CUDD.uydef.{train,dev,test}.json   Uyghur word -> [{def, egs}] (Uyghur definitions)
        data/raw/cili/pwn30-nltk-names.tsv (NLTK name -> PWN 3.0 offset) and ili-map-pwn30.tab (offset -> ILI)
        (unpack dataset.rar there first, e.g. with unar)
        pwn30-nltk-names.tsv is made by scripts/nltk_names.py
Output: data/interim/uyghur-wordnet/ entries, forms, senses       layer nc (CC BY-NC-SA 4.0), quality silver
  senses  one per (word, synset): ili + pwn30 + extra.synset (NLTK name)
          one per Uyghur definition: gloss (gloss_lang uig), examples
"""
import collections
import glob
import json
import sys

from ..common.io import Output, raw_path
from ..common.pos import WORDNET
from ..common.text import script_of, normalize


MAX_SYNSETS = 10


def read_map(path, key_col, val_col):
    m = {}
    try:
        with open(path, encoding="utf-8") as f:
            for line in f:
                if line.startswith("#"):
                    continue
                p = line.rstrip("\n").split("\t")
                if len(p) > max(key_col, val_col):
                    m[p[key_col]] = p[val_col]
    except FileNotFoundError:
        pass
    return m


def jsonl(pattern):
    for path in sorted(glob.glob(pattern)):
        with open(path, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line:
                    try:
                        yield path, json.loads(line)
                    except ValueError:
                        continue


def main(argv=None):
    base = raw_path("uyghur-wordnet", "extracted")
    names = read_map(raw_path("cili", "pwn30-nltk-names.tsv"), 0, 1)
    ili30 = read_map(raw_path("cili", "ili-map-pwn30.tab"), 1, 0)
    with Output("uyghur-wordnet", layer="nc", description="English-Uyghur WordNet dataset (CCL 2019). CC BY-NC-SA 4.0.") as out:
        if not names:
            out.note("data/raw/cili/pwn30-nltk-names.tsv missing: synsets cannot be mapped to ILI")
        entries = {}

        def entry(word, upos):
            eid = "uywordnet:{}:{}".format(word, upos)
            if eid not in entries:
                entries[eid] = True
                sc = script_of(word)
                out.add("entries", {"src_entry_id": eid, "lang": "uig", "script": sc, "lemma": word,
                                    "lemma_norm": normalize(word, "uig"), "upos": upos, "quality": "silver"})
                out.add("forms", {"src_entry_id": eid, "form": word, "script": sc, "kind": "canonical"})
            return eid

        n_map = n_ili = 0
        for p in sorted(glob.glob(base + "/CUDD.*.json")):
            out.input(p)
        # the dataset was built automatically: words with very many synsets are translations gone wrong, not polysemy
        count = collections.Counter()
        for path, rec in jsonl(base + "/CUDD.uy2en.*.json"):
            for word, syns in rec.items():
                count[word] += len(syns)
        for path, rec in jsonl(base + "/CUDD.uy2en.*.json"):
            for word, syns in rec.items():
                if count[word] > MAX_SYNSETS:
                    out.drop("synsets of a word with more than {}".format(MAX_SYNSETS), len(syns))
                    syns = []
                    entry(word, "X")
                for syn in syns:
                    pos = syn.split(".")[-2] if syn.count(".") >= 2 else ""
                    eid = entry(word, WORDNET.get(pos, "X"))
                    off = names.get(syn, "")
                    ili = ili30.get(off) or (ili30.get(off[:-1] + "a", "") if off.endswith("-s") else "")
                    n_map += 1
                    n_ili += bool(ili)
                    out.add("senses", {"src_sense_id": "{}#{}".format(eid, syn), "src_entry_id": eid, "ili": ili,
                                       "pwn30": off, "extra": {"synset": syn}})
        n_def = 0
        for path, rec in jsonl(base + "/CUDD.uydef.*.json"):
            for word, defs in rec.items():
                eid = next((e for e in entries if e.startswith("uywordnet:{}:".format(word))), None) or entry(word, "X")
                for i, d in enumerate(defs, 1):
                    g = (d.get("def") or "").strip()
                    if not g:
                        continue
                    egs = d.get("egs")
                    out.add("senses", {"src_sense_id": "{}#def{}".format(eid, i), "src_entry_id": eid, "gloss": g,
                                       "gloss_lang": "uig", "examples": [] if egs in (None, "NULL") else egs})
                    n_def += 1
        out.note("{:,} words; {:,} word-synset links, {:,} with an ILI; {:,} Uyghur definitions".format(
            len(entries), n_map, n_ili, n_def))


if __name__ == "__main__":
    sys.exit(main())
