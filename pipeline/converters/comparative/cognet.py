"""CogNet v2 cognate database -> cognates, senses (with WordNet concepts), translations.

    python3 -m converters.comparative.cognet

Input:  data/raw/cognet/CogNet.zip (GitHub archive; CogNet-v2.0.zip inside holds the TSV)
        concept id <TAB> lang1 <TAB> word1 <TAB> lang2 <TAB> word2 <TAB> translit1 <TAB> translit2
        concept id = Princeton WordNet 3.0 synset ('n14996158'), mapped to ILI with data/raw/cili/ili-map-pwn30.tab
Output: data/interim/cognet/                                           layer nc (CC BY-NC-SA 4.0)
  cognates      one set per (concept, connected group of words); every pair with a Turkic word is kept
  senses        Turkic word -> WordNet concept (pwn30 + ili): CogNet's words come from wordnets/dictionaries in UKC,
                so each Turkic word is a lexicalisation of the concept
  translations  Turkic word <-> cognate word in another Turkic language or a pivot language (en, ru, de, fr),
                evidence 'cognet' (cognates with the same meaning are translations)
"""
import argparse
import collections
import io
import os
import sys
import zipfile

from ..common.io import Output, raw_path
from ..common.langs import BY_CODE, INDIVIDUAL
from ..common.text import script_of, normalize

TURKIC = set(BY_CODE) | set(INDIVIDUAL)
PIVOT = {"eng": "en", "rus": "ru", "deu": "de", "fra": "fr"}
EXTRA_CODES = {"uzn": "uzb", "azj": "aze", "tuk": "tuk", "kaz": "kaz", "ota": "ota"}


def lang_of(code):
    if code in INDIVIDUAL:
        return INDIVIDUAL[code]
    if code in EXTRA_CODES:
        return EXTRA_CODES[code]
    return code if code in BY_CODE else None


def ili30():
    m = {}
    p = raw_path("cili", "ili-map-pwn30.tab")
    if os.path.exists(p):
        with open(p, encoding="utf-8") as f:
            for line in f:
                a = line.rstrip("\n").split("\t")
                if len(a) >= 2:
                    m[a[1]] = a[0]
    return m


def rows():
    path = raw_path("cognet", "CogNet.zip")
    with zipfile.ZipFile(path) as z:
        inner = [n for n in z.namelist() if n.endswith("CogNet-v2.0.zip")]
        if inner:
            with zipfile.ZipFile(io.BytesIO(z.read(inner[0]))) as z2:
                name = next(n for n in z2.namelist() if n.endswith(".tsv"))
                with z2.open(name) as f:
                    for line in io.TextIOWrapper(f, encoding="utf-8", errors="replace"):
                        yield line.rstrip("\n").split("\t")
        else:
            name = next(n for n in z.namelist() if n.endswith(".tsv") and "CogNet-v" in n)
            with z.open(name) as f:
                for line in io.TextIOWrapper(f, encoding="utf-8", errors="replace"):
                    yield line.rstrip("\n").split("\t")


def main(argv=None):
    argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter).parse_args(argv)
    path = raw_path("cognet", "CogNet.zip")
    with Output("cognet", layer="nc", description="CogNet v2 (Batsuren et al.), cognate pairs from UKC with WordNet 3.0 "
                "concepts. CC BY-NC-SA 4.0 -> nc.") as out:
        if not os.path.exists(path):
            return out.note("not on disk")
        out.input(path)
        ili = ili30()
        # union-find per concept so that pairs a~b, b~c become one set
        parent = {}

        def find(x):
            while parent.setdefault(x, x) != x:
                parent[x] = parent[parent[x]]
                x = parent[x]
            return x

        pairs, n_rows = [], 0
        for r in rows():
            if len(r) < 5 or r[0] == "concept id":
                continue
            n_rows += 1
            l1, l2 = lang_of(r[1]), lang_of(r[3])
            if not (l1 or l2):
                continue
            a, b = (r[0], r[1], r[2]), (r[0], r[3], r[4])
            parent[find(a)] = find(b)
            pairs.append((r[0], r[1], r[2], r[3], r[4], l1, l2))
        sets, seen_member, seen_sense, seen_entry = {}, set(), set(), set()
        n_tr = 0
        for concept, c1, w1, c2, w2, l1, l2 in pairs:
            root = find((concept, c1, w1))
            if root not in sets:
                sets[root] = len(sets)
            sid = "cognet:{}:{}".format(concept, sets[root])
            pos, off = concept[0], concept[1:]
            pwn30 = "{}-{}".format(off.zfill(8), pos)
            ili_id = ili.get(pwn30) or (ili.get("{}-s".format(off.zfill(8)), "") if pos == "a" else "")
            for code, w, lang in ((c1, w1, l1), (c2, w2, l2)):
                key = (sid, code, w)
                if key not in seen_member:
                    seen_member.add(key)
                    out.add("cognates", {"set_id": sid, "lang": lang or code, "form": w, "concept": pwn30})
                if not lang:
                    continue
                eid = "cognet:{}:{}:{}".format(lang, w, pos)
                if eid not in seen_entry:
                    seen_entry.add(eid)
                    out.add("entries", {"src_entry_id": eid, "lang": lang, "script": script_of(w), "lemma": w,
                                        "lemma_norm": normalize(w, lang),
                                        "upos": {"n": "NOUN", "v": "VERB", "a": "ADJ", "s": "ADJ", "r": "ADV"}.get(pos, "X"),
                                        "quality": "silver"})
                if (eid, pwn30) not in seen_sense:
                    seen_sense.add((eid, pwn30))
                    out.add("senses", {"src_sense_id": "{}:{}".format(eid, pwn30), "src_entry_id": eid,
                                       "ili": ili_id, "pwn30": pwn30})
            for (sl, sw, tc, tw, tl) in ((l1, w1, c2, w2, l2), (l2, w2, c1, w1, l1)):
                if not sl:
                    continue
                tgt = tl or PIVOT.get(tc)
                if tgt and sw != tw:
                    out.add("translations", {"src_lang": sl, "src_lemma": sw, "tgt_lang": tgt, "tgt_lemma": tw,
                                             "relation": "equivalent", "direction": "both", "evidence": "cognet",
                                             "extra": {"pwn30": pwn30}})
                    n_tr += 1
        out.note("{:,} CogNet rows read, {:,} pairs with a Turkic word, {:,} cognate sets, {:,} translations".format(
            n_rows, len(pairs), len(sets), n_tr))


if __name__ == "__main__":
    sys.exit(main())
