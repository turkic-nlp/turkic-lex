"""Monolingual explanatory dictionaries -> entries, forms, senses.

    python3 -m converters.dictionaries.explanatory                    # all
    python3 -m converters.dictionaries.explanatory --source enedilim-tk

  enedilim-tk           data/raw/enedilim-tk/tk_enedilim_dictionary.json   Turkmen explanatory dictionary (enedilim.com):
                        20k headwords, numbered definitions, examples, POS, syllabification, inflected forms
  uyghur-advanced-dict  data/raw/uyghur-advanced-dict/.../Dict_OCR_Text/   OCR text of the Modern Uyghur explanatory
                        dictionary (ھازىرقى زامان ئۇيغۇر تىلىنىڭ ئىزاھلىق لۇغىتى); headwords are found by the
                        part-of-speech label that follows them

Definitions are in the language itself (gloss_lang = the entry language); they become the senses that stage 5
links to concepts. Both sources are copyrighted dictionaries with no licence stated -> nc layer.
"""
import argparse
import collections
import glob
import json
import os
import re
import sys

from ..common.io import Output, raw_path
from ..common.text import normalize

TK_POS = {"at": "NOUN", "sypat": "ADJ", "işlik": "VERB", "hal": "ADV", "san": "NUM", "çalyşma": "PRON",
          "kömekçi": "ADP", "kömekçi söz": "ADP", "baglaýjy": "CCONJ", "ümlük": "INTJ", "modal söz": "X",
          "bölejik": "PART", "ses meňzeşlik": "X", "atlyk": "NOUN", "sypatlyk": "ADJ"}
TK_UI = re.compile(r"Ýalňyş barada habar ber|Söz hödürle|×|Sözlük geziji")


def enedilim():
    path = raw_path("enedilim-tk", "tk_enedilim_dictionary.json")
    with Output("enedilim-tk", layer="nc", description="Turkmen explanatory dictionary (Türkmen diliniň "
                "düşündirişli sözlügi, enedilim.com): definitions, examples, POS, inflected forms. No licence -> nc.") as out:
        if not os.path.exists(path):
            return out.note("not on disk")
        out.input(path)
        data = json.load(open(path, encoding="utf-8"))
        n_e = n_s = n_f = 0
        # usage/domain labels = short capitalised lines without a full stop that recur across the dictionary
        cand = collections.Counter()
        for e in data.get("entries", []):
            for l in (e.get("raw_text") or "").split("\n")[1:]:
                l = re.sub(r"^\d+\.\s*", "", l.strip())
                if 0 < len(l) < 30 and not l.endswith(".") and l[:1].isupper() and len(l.split()) <= 3:
                    cand[l] += 1
        labels = {l for l, c in cand.items() if c >= 15 and not TK_UI.search(l)}
        out.note("{} usage/domain labels recognised, e.g. {}".format(len(labels), ", ".join(sorted(labels)[:12])))
        for i, e in enumerate(data.get("entries", [])):
            word = (e.get("word") or "").strip()
            if not word:
                continue
            lines = [l.strip() for l in (e.get("raw_text") or "").split("\n")]
            lines = lines[1:]                               # 'X - näme diýmek? - ...' page title
            stop = next((k for k, l in enumerate(lines) if TK_UI.search(l)), len(lines))
            lines = [l for l in lines[:stop] if l]
            pos, senses, examples, domain, see = "", [], [], "", False
            for l in lines:
                if l == "Ýazuw düzgüni":
                    break                                   # spelling-rule section (kept in entries.extra)
                l = re.sub(r"^\d+\.\s*", "", l)
                if l == "seret":
                    see = True
                    continue
                if see:
                    out.add("relations", {"src_id": "tuk:" + word, "relation": "see", "tgt_id": "tuk:" + l})
                    see = False
                    continue
                if l in labels:
                    domain = l                              # usage / domain label: Botanika, Könelişen söz ...
                    continue
                low = l.lower()
                if low == word.lower() or (e.get("syllabification") and l == e["syllabification"]):
                    continue
                if low in TK_POS and not senses:
                    pos = low
                    continue
                if l.startswith("[") and l.endswith("]"):
                    continue                                # pronunciation
                if l.startswith("•"):
                    examples.append(l.lstrip("• ").strip())
                    continue
                if re.fullmatch(r"\(.*\)", l):
                    continue                                # citation (author, work)
                senses.append([l, examples, domain])
                examples, domain = [], ""
            if examples and senses:
                senses[-1][1] += examples
            eid = "enedilim:{}".format(i)
            upos = TK_POS.get(pos, "X")
            out.add("entries", {"src_entry_id": eid, "lang": "tuk", "script": "Latn", "lemma": word,
                                "lemma_norm": normalize(word, "tuk"), "upos": upos, "src_pos": pos, "quality": "silver",
                                "extra": {k: e[k] for k in ("syllabification", "pronunciation", "spelling_rule")
                                          if e.get(k)}})
            out.add("forms", {"src_entry_id": eid, "form": word, "script": "Latn", "kind": "canonical"})
            n_e += 1
            for k, (g, ex, dom) in enumerate(senses, 1):
                out.add("senses", {"src_sense_id": "{}:{}".format(eid, k), "src_entry_id": eid, "gloss": g[:2000],
                                   "gloss_lang": "tuk", "examples": " | ".join(ex)[:2000], "domain": dom})
                n_s += 1
            # inflected forms: the list on the page runs into the site's word navigation ('Sözlük geziji')
            stem = normalize(word, "tuk")[:max(2, len(word) - 2)]
            for form in e.get("forms") or []:
                if form == "Sözlük geziji":
                    break
                if form != word and normalize(form, "tuk").startswith(stem):
                    out.add("forms", {"src_entry_id": eid, "form": form, "script": "Latn", "kind": "inflected"})
                    n_f += 1
        out.note("{:,} headwords, {:,} senses, {:,} inflected forms".format(n_e, n_s, n_f))


# ---------------------------------------------------------------- Uyghur explanatory dictionary (OCR)
UG_POS = {"ئى": "NOUN", "سۈپ": "ADJ", "پ": "VERB", "رەۋ": "ADV", "سان": "NUM", "ئال": "PRON", "تىر": "ADP",
          "باغ": "CCONJ", "يۈك": "PART", "ئىم": "INTJ", "مىق": "NOUN", "تەق": "X", "ياردەمچى": "AUX", "مود": "X"}
UG_WORD = re.compile(r"^[؀-ۿݐ-ݿ‌\-]+$")
CIRCLED = "①②③④⑤⑥⑦⑧⑨⑩"


def _ug_head(par):
    """Return (headword, pos_abbr, body) when a paragraph starts a dictionary entry."""
    toks = par.split()
    for n in (1, 2):                                  # one- or two-word headwords
        if len(toks) <= n:
            break
        head = toks[:n]
        if not all(UG_WORD.match(t) for t in head):
            break
        nxt = toks[n].rstrip(".")
        if nxt in UG_POS:
            return " ".join(head), nxt, " ".join(toks[n + 1:])
        if toks[n][:1] in CIRCLED + "«" or re.fullmatch(r"[0O]", toks[n]):
            if n == 1:
                pos = toks[n + 1].rstrip(".") if len(toks) > n + 1 and toks[n + 1].rstrip(".") in UG_POS else ""
                return head[0], pos, " ".join(toks[n + 1:])
    return None


def uyghur_ocr():
    files = glob.glob(raw_path("uyghur-advanced-dict", "*_unpacked", "*", "Dict_OCR_Text", "*.txt"))
    with Output("uyghur-advanced-dict", layer="nc", description="Modern Uyghur explanatory dictionary, OCR text "
                "(github.com/atie-m2g/uyghur_advanced_dictionary). Copyrighted print, no licence stated, OCR noise -> nc, quality bronze.") as out:
        if not files:
            return out.note("not on disk")
        n = 0
        seen = set()
        for path in files:
            out.input(path)
            text = open(path, encoding="utf-8", errors="replace").read()
            text = re.sub(r"^=+.*?=+\s*$", "\n", text, flags=re.M)          # page / letter markers
            text = re.sub(r"-\n(?=\S)", "", text)                           # hyphenated line breaks
            for par in re.split(r"\n\s*\n", text):
                par = " ".join(par.split())
                hit = _ug_head(par)
                if not hit:
                    continue
                head, pos, body = hit
                if len(body) < 3 or (head, body[:40]) in seen:
                    continue
                seen.add((head, body[:40]))
                eid = "uyghur-adv:{}".format(n)
                upos = UG_POS.get(pos, "X")
                out.add("entries", {"src_entry_id": eid, "lang": "uig", "script": "Arab", "lemma": head,
                                    "lemma_norm": normalize(head, "uig"), "upos": upos, "src_pos": pos,
                                    "quality": "bronze"})
                out.add("forms", {"src_entry_id": eid, "form": head, "script": "Arab", "kind": "canonical"})
                xref = re.match(r"«([^»]+)»", body)
                if xref:
                    out.add("relations", {"src_id": "uig:" + head, "relation": "see", "tgt_id": "uig:" + xref.group(1)})
                parts = [p.strip() for p in re.split("[" + CIRCLED + "]", body) if p.strip()] or [body]
                for k, p in enumerate(parts[:12], 1):
                    gloss, _, ex = p.partition(":")
                    out.add("senses", {"src_sense_id": "{}:{}".format(eid, k), "src_entry_id": eid,
                                       "gloss": gloss.strip()[:1500], "gloss_lang": "uig", "examples": ex.strip()[:1500]})
                n += 1
        out.note("{:,} entries recognised by a following POS label or sense number".format(n))


SOURCES = {"enedilim-tk": enedilim, "uyghur-advanced-dict": uyghur_ocr}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--source", default="all", help=", ".join(SOURCES) + " or all")
    a = ap.parse_args(argv)
    for s in (list(SOURCES) if a.source == "all" else a.source.split(",")):
        SOURCES[s]()


if __name__ == "__main__":
    sys.exit(main())
