"""DBnary (Wiktionary as OntoLex, with sense-disambiguated translations) -> unified tables.

    python3 -m converters.wiktionary.dbnary                 # every edition found in data/raw/dbnary/
    python3 -m converters.wiktionary.dbnary --edition ru

Inputs (data/raw/dbnary/, from https://kaiko.getalp.org/static/ontolex/latest/):
  <ed>_dbnary_ontolex.ttl.bz2      entries, senses (definitions), translations (+ the gloss of their box)
  <ed>_dbnary_enhancement.ttl.bz2  dbnary:isTranslationOf links from a translation to the word sense it translates
Output: data/interim/dbnary-<ed>/ entries, senses, translations                         layer core (CC BY-SA)

The value over the Wiktextract conversion of the same edition is the sense grouping: Russian Wiktionary's
translation tables carry no sense labels in Wiktextract, and DBnary's enhancement links each translation to one
numbered sense. Translations are grouped like Wiktextract translation boxes:
  group = the linked word sense (enhancement) | else the box gloss | else the whole entry
  pivot = 'dbnary-<ed>:<lang>:<word>:<pos>:<sense definition or gloss>'
  rows  = headword -> Turkic word (evidence 'box:dbnary-<ed>'); Turkic headword -> en/ru/de/fr too;
          Turkic <-> Turkic and Turkic <-> Russian pairs inside one group (evidence 'box-pivot:dbnary-<ed>')
Entries and senses are written only for headwords that have a group with a Turkic translation; senses carry
the edition-language definition, so step 2 can align the group to a concept.
The same Wiktionary content also arrives through wiktextract-<ed>: count evidence by type, not by source.
"""
import argparse
import bz2
import collections
import glob
import itertools
import os
import re
import sys
import time

from ..common.io import Output, raw_path
from ..common.langs import WIKT, TURKIC, INDIVIDUAL, from_wiki_code
from ..common.text import script_of, normalize

PIVOT_LANGS = {"en", "ru", "de", "fr"}
BOX_PIVOTS = {"ru"}
ISO3_PIVOT = {"eng": "en", "rus": "ru", "deu": "de", "fra": "fr"}
CODE_SCRIPT = {"lat": "Latn", "latn": "Latn", "cyr": "Cyrl", "cyrl": "Cyrl", "arab": "Arab", "ar": "Arab"}
LEXINFO_UPOS = {"noun": "NOUN", "commonNoun": "NOUN", "properNoun": "PROPN", "verb": "VERB", "adjective": "ADJ",
                "adverb": "ADV", "pronoun": "PRON", "numeral": "NUM", "cardinalNumeral": "NUM", "interjection": "INTJ",
                "conjunction": "CCONJ", "coordinatingConjunction": "CCONJ", "subordinatingConjunction": "SCONJ",
                "preposition": "ADP", "postposition": "ADP", "adposition": "ADP", "particle": "PART",
                "determiner": "DET", "article": "DET", "affix": "X", "suffix": "X", "prefix": "X"}

STR = r'"((?:[^"\\]|\\.)*)"'
RE_TYPE = re.compile(r"\brdf:type\s+(\S+?)\s*[;.,]?(?:\s|$)")
RE = {k: re.compile(v) for k, v in {
    "written": r"dbnary:writtenForm\s+" + STR,
    "tlang": r"dbnary:targetLanguage\s+lexvo:(\w+)",
    "tcode": r"dbnary:targetLanguageCode\s+" + STR,
    "of": r"dbnary:isTranslationOf\s+(\S+)",
    "gloss": r"dbnary:gloss\s+(\S+)",
    "label": r"rdfs:label\s+" + STR,
    "lang": r"dcterms:language\s+lexvo:(\w+)",
    "lexinfo": r"lexinfo:partOfSpeech\s+lexinfo:(\w+)",
    "dpos": r"dbnary:partOfSpeech\s+" + STR,
    "def": r"skos:definition\s+\[\s*rdf:value\s+" + STR,
    "num": r"dbnary:senseNumber\s+" + STR,
    "value": r"rdf:value\s+" + STR,
    "senses": r"ontolex:sense\s+((?:\S+\s*,\s*)*\S+)",
}.items()}
_ESC = re.compile(r"\\(u[0-9a-fA-F]{4}|U[0-9a-fA-F]{8}|.)")


def unescape(s):
    def rep(m):
        c = m.group(1)
        if c[0] in "uU":
            return chr(int(c[1:], 16))
        return {"n": "\n", "t": "\t", "r": "", "b": "", "f": ""}.get(c, c)
    return _ESC.sub(rep, s)


def term(t):
    return t.rstrip(";,.").strip() if t else ""


def get(block, key, string=False):
    m = RE[key].search(block)
    if not m:
        return ""
    return unescape(m.group(1)).strip() if string else term(m.group(1))


def blocks(path):
    """Top-level Turtle statements of a DBnary dump: subjects are separated by blank lines."""
    buf = []
    with bz2.open(path, "rt", encoding="utf-8", errors="replace") as fh:
        for line in fh:
            if line.strip():
                if not line.startswith("@prefix"):
                    buf.append(line)
            elif buf:
                yield "".join(buf)
                buf = []
    if buf:
        yield "".join(buf)


def our_lang(iso3="", code=""):
    """lexvo ISO 639-3 or a Wiktionary code ('tt.lat') -> (TurkicLex code, script hint)."""
    if iso3:
        if iso3 in ISO3_PIVOT:
            return ISO3_PIVOT[iso3], None
        iso3 = INDIVIDUAL.get(iso3, iso3)
        return (iso3 if iso3 in TURKIC else WIKT.get(iso3, iso3)), None
    if code:
        base, _, var = code.lower().partition(".")
        lang, script = from_wiki_code(base)
        if lang is None:
            lang = ISO3_PIVOT.get(base, base)
        return lang, CODE_SCRIPT.get(var) or script
    return "", None


def keep_target(tl):
    return tl in TURKIC or tl in PIVOT_LANGS


def convert(ed):
    onto = raw_path("dbnary", "{}_dbnary_ontolex.ttl.bz2".format(ed))
    enh = raw_path("dbnary", "{}_dbnary_enhancement.ttl.bz2".format(ed))
    name = "dbnary-" + ed
    ed_lang = ISO3_PIVOT.get({"ru": "rus", "en": "eng", "de": "deu", "fr": "fra"}.get(ed, ""), WIKT.get(ed, ed))
    t0 = time.time()
    entries, senses, glosses = {}, {}, {}
    trans = []                                  # (tr_id, entry_iri, tl, word, script, gloss_iri)
    n_tr = 0
    for b in blocks(onto):
        subj = b.split(None, 1)[0]
        m = RE_TYPE.search(b)
        typ = m.group(1) if m else ""
        if typ == "dbnary:Translation":
            n_tr += 1
            tl, sc = our_lang(get(b, "tlang"), get(b, "tcode", True))
            if not keep_target(tl):
                continue
            w = get(b, "written", True)
            if w:
                trans.append((subj, get(b, "of"), tl, w, sc, get(b, "gloss")))
        elif typ == "ontolex:LexicalEntry":
            lang, _ = our_lang(get(b, "lang"))
            ss = RE["senses"].search(b)
            entries[subj] = (get(b, "label", True), lang or ed_lang, get(b, "lexinfo"), get(b, "dpos", True),
                             [term(x) for x in ss.group(1).split(",")] if ss else [])
        elif typ == "ontolex:LexicalSense":
            senses[subj] = (get(b, "def", True), get(b, "num", True))
        elif typ == "dbnary:Gloss":
            glosses[subj] = get(b, "value", True)
    print("  {}: {:,} entries, {:,} senses, {:,} translations ({:,} kept) ({:.0f} s)".format(
        name, len(entries), len(senses), n_tr, len(trans), time.time() - t0), file=sys.stderr, flush=True)
    to_sense = {}
    if os.path.exists(enh):
        keep = {t[0] for t in trans}
        for b in blocks(enh):
            subj = b.split(None, 1)[0]
            if subj in keep:
                s = get(b, "of")
                if s in senses:
                    to_sense[subj] = s

    with Output(name, layer="core", description="DBnary {} edition (Wiktionary as OntoLex) with sense-disambiguated "
                "translations from the enhancement dataset. CC BY-SA.".format(ed)) as out:
        out.input(onto)
        if os.path.exists(enh):
            out.input(enh)
        by_entry = collections.defaultdict(list)
        for t in trans:
            by_entry[t[1]].append(t)
        n_groups = n_linked = 0
        for eiri, items in by_entry.items():
            if eiri not in entries:
                out.drop("translation of an unknown entry")
                continue
            word, lang, lexinfo, dpos, sense_iris = entries[eiri]
            if not word or not lang:
                out.drop("entry without label or language")
                continue
            is_turkic = lang in TURKIC
            upos = LEXINFO_UPOS.get(lexinfo, "X")
            pos = lexinfo or dpos
            groups = collections.OrderedDict()
            for tid, _, tl, w, sc, giri in items:
                if not is_turkic and tl not in TURKIC and tl not in BOX_PIVOTS:
                    continue
                s = to_sense.get(tid)
                if s:
                    key, label = s, senses[s][0] or "sense " + senses[s][1]
                elif giri and glosses.get(giri):
                    key, label = giri, glosses[giri]
                else:
                    key, label = "", ""
                groups.setdefault(key, (label, []))[1].append((tl, w, sc, bool(s)))
            groups = {k: v for k, v in groups.items() if any(tl in TURKIC for tl, _, _, _ in v[1])}
            if not groups:
                continue
            eid = "{}:{}:{}:{}".format(name, lang, word, pos)
            script = script_of(word)
            out.add("entries", {"src_entry_id": eid, "lang": lang, "script": script, "lemma": word,
                                "lemma_norm": normalize(word, lang), "upos": upos, "src_pos": pos, "quality": "silver",
                                "extra": "" if is_turkic else {"pivot_only": True}})
            out.add("forms", {"src_entry_id": eid, "form": word, "script": script, "kind": "canonical"})
            for siri in sense_iris:
                d, num = senses.get(siri, ("", ""))
                if d:
                    out.add("senses", {"src_sense_id": "{}#{}".format(eid, siri.rsplit(":", 1)[-1]),
                                       "src_entry_id": eid, "gloss": d, "gloss_lang": ed_lang,
                                       "extra": {"sense_number": num}})
            for key, (label, its) in groups.items():
                n_groups += 1
                if key in senses:
                    sid = "{}#{}".format(eid, key.rsplit(":", 1)[-1])
                elif key:
                    sid = "{}#box:{}".format(eid, key.rsplit(":", 1)[-1])
                    out.add("senses", {"src_sense_id": sid, "src_entry_id": eid, "gloss": label, "gloss_lang": ed_lang,
                                       "extra": {"translation_box": True}})
                else:
                    sid = ""
                pivot = "{}:{}:{}:{}:{}".format(name, lang, word, pos, label)
                for tl, w, sc, linked in its:
                    if not is_turkic and tl not in TURKIC:
                        continue
                    n_linked += linked
                    out.add("translations", {"src_lang": lang, "src_lemma": word, "src_upos": upos,
                                             "src_sense_id": sid, "tgt_lang": tl, "tgt_lemma": w, "tgt_upos": upos,
                                             "pivot": pivot, "relation": "equivalent", "direction": "both",
                                             "evidence": "box:" + name,
                                             "extra": {k: v for k, v in (("script", sc), ("sense_linked", linked)) if v}})
                pv = sorted({(tl, w) for tl, w, _, _ in its if tl in TURKIC or (tl in BOX_PIVOTS and tl != lang)})
                for (l1, w1), (l2, w2) in itertools.combinations(pv, 2):
                    if l1 == l2 or (l1 not in TURKIC and l2 not in TURKIC):
                        continue
                    out.add("translations", {"src_lang": l1, "src_lemma": w1, "src_upos": upos, "tgt_lang": l2,
                                             "tgt_lemma": w2, "tgt_upos": upos, "pivot": pivot,
                                             "relation": "equivalent", "direction": "both",
                                             "evidence": "box-pivot:" + name})
        out.note("{:,} translation groups; {:,} headword translations linked to a numbered sense by the enhancement "
                 "dataset".format(n_groups, n_linked))


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--edition", default="all", help="ru, tr, ... or all (every <ed>_dbnary_ontolex.ttl.bz2 found)")
    a = ap.parse_args(argv)
    found = sorted(os.path.basename(p).split("_")[0] for p in glob.glob(raw_path("dbnary", "*_dbnary_ontolex.ttl.bz2")))
    for ed in (found if a.edition == "all" else a.edition.split(",")):
        convert(ed)


if __name__ == "__main__":
    sys.exit(main())
