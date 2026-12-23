"""Dictionaries that exist only as PDF -> unified tables (needs PyMuPDF: pip3 install pymupdf).

    python3 -m converters.dictionaries.pdf_dicts                         # all
    python3 -m converters.dictionaries.pdf_dicts --source peacecorps-tuk

  peacecorps-tuk   data/raw/peacecorps-tuk/turkmen_dict.pdf   Peace Corps Turkmen-English / English-Turkmen dictionary
                   (1996/99, three columns, 1990s Latin orthography: ÿ->ý, ñ->ň, lost ş printed as '?')
  krc-vocabulary   data/raw/krc-vocabulary/vocabulary.pdf     Karachay-Balkar vocabulary of Proto-Turkic origin
                   (Studia Turcologica Cracoviensia): Karachay-Balkar headwords with Proto-Turkic reconstructions
                   -> entries + cognate sets (krc, trk-pro); the long cognate lists are OCR-damaged and not used
"""
import argparse
import glob
import json
import os
import re
import sys

from ..common.io import Output, raw_path, ROOT
from ..common.text import normalize
from .web_dicts import Dict, clean, terms

try:
    import pymupdf as fitz
except ImportError:  # pragma: no cover
    try:
        import fitz
    except ImportError:
        fitz = None

TK_LETTERS = re.compile(r"[ýäöüňçşžÝÄÖÜŇÇŞŽ]")
EN_STOP = set("a an the to of in on at for by with be as or and not is it one's oneself someone something "
              "smb smth up out off from into over".split())


def fix_tk(s):
    """1990s Turkmen Latin -> current: ÿ->ý, ñ->ň; '?' inside a word was ş."""
    s = s.replace("ÿ", "ý").replace("Ÿ", "Ý").replace("ñ", "ň").replace("Ñ", "Ň")
    return re.sub(r"(?<=\w)\?|\?(?=\w)", "ş", s)


def known_turkmen():
    words = set()
    p = raw_path("enedilim-tk", "tk_enedilim_dictionary.json")
    if os.path.exists(p):
        d = json.load(open(p, encoding="utf-8"))
        for ws in (d.get("letters") or {}).values():
            words.update(w.lower() for w in ws)
    for p in glob.glob(raw_path("turkmen-dictionaries", "sozluk1", "by_direction", "Туркменский-Английский.tsv")):
        with open(p, encoding="utf-8") as f:
            for line in f:
                parts = line.split("\t")
                if len(parts) > 1:
                    words.add(parts[1].strip().lower())
    return words


def columns(page):
    """Lines of a multi-column page as (column, x0, text) in reading order."""
    d = page.get_text("dict")
    lines = []
    for b in d["blocks"]:
        for l in b.get("lines", []):
            seg, x0, prev_x1 = [], None, None
            for s in l["spans"]:
                if prev_x1 is not None and s["bbox"][0] - prev_x1 > 15 and "".join(seg).strip():
                    lines.append((x0, l["bbox"][1], "".join(seg).strip()))     # a gap: next column
                    seg, x0 = [], None
                if x0 is None:
                    x0 = s["bbox"][0]
                seg.append(s["text"])
                prev_x1 = s["bbox"][2]
            if "".join(seg).strip():
                lines.append((x0, l["bbox"][1], "".join(seg).strip()))
    # columns = clusters of line starts separated by more than 40 pt
    xs = sorted(round(l[0]) for l in lines)
    bounds, prev = [], None
    for x in xs:
        if prev is None or x - prev > 40:
            bounds.append(x)
        prev = x
    out = []
    for c, lo in enumerate(bounds):
        hi = bounds[c + 1] if c + 1 < len(bounds) else 10 ** 6
        band = [l for l in lines if lo - 0.5 <= l[0] < hi - 0.5]
        if not band:
            continue
        counts = {}
        for l in band:
            counts[round(l[0])] = counts.get(round(l[0]), 0) + 1
        start = min(x for x, n in counts.items() if n >= 2) if any(n >= 2 for n in counts.values()) else lo
        for x, y, t in sorted(band, key=lambda l: l[1]):
            out.append((c, x - start, t))
    return out


def peacecorps():
    path = raw_path("peacecorps-tuk", "turkmen_dict.pdf")
    with Output("peacecorps-tuk", layer="nc", description="Peace Corps Turkmen-English / English-Turkmen dictionary "
                "(PDF). Probably US public domain (verify) -> eval for now.") as out:
        if not os.path.exists(path):
            return out.note("not on disk")
        if fitz is None:
            return out.note("PyMuPDF missing: pip3 install pymupdf")
        out.input(path)
        doc = fitz.open(path)
        entries, direction, started = [], "tk-en", False
        for pno in range(len(doc)):
            for col, indent, t in columns(doc[pno]):
                if re.match(r"^Turkmen/English Dictionary \d+$|^\d+$|^References$", t):
                    continue
                if re.fullmatch(r"[A-ZÄÇŇÖŞÜÝŽ]", t.strip()):      # letter heading
                    if t.strip() == "A" and started:
                        direction = "en-tk"                       # second 'A': English-Turkmen part starts
                    started = True
                    continue
                if not started:
                    continue                                      # introduction pages
                if t.startswith("The following works were used"):
                    started = False                               # references at the end
                    continue
                if indent > 4 and entries:
                    entries[-1][2] += " " + t
                    continue
                parts = re.split(r"\s{2,}", t.strip(), maxsplit=1)
                entries.append([direction, parts[0].strip(), parts[1].strip() if len(parts) > 1 else ""])
        tk = Dict(out, "tuk", "en", "peacecorps")
        n = {"tk-en": 0, "en-tk": 0}
        for direction, head, gloss in entries:
            gloss = re.sub(r"(\w)- (\w)", r"\1\2", gloss)
            if not head or not gloss:
                continue
            if direction == "tk-en":
                head = fix_tk(re.sub(r"\(r\)|\s+r\.$", "", head)).strip()
                gloss = re.sub(r"^r\.\s*", "", gloss)                  # 'r.' = Russian loan
                for part in re.split(r"(?:^|\s)\d+\.\s", gloss):
                    part = part.split(":")[0]
                    for t in terms(part):
                        tk.pair(head, t, extra=gloss)
                n["tk-en"] += 1
            else:
                for t in re.split(r"[,;]", fix_tk(gloss)):
                    t = clean(re.sub(r"\(r\)|^r\.\s*", "", t.strip()))
                    if t and len(t.split()) <= 4:
                        tk.pair(head, t, reverse=True, extra=gloss)
                n["en-tk"] += 1
        out.note("{:,} Turkmen-English and {:,} English-Turkmen entries; {:,} pairs".format(n["tk-en"], n["en-tk"], tk.n))


# ---------------------------------------------------------------- Karachay-Balkar vocabulary (Proto-Turkic origin)
KRC_SECTIONS = {"NOUNS": "NOUN", "ADJECTIVES": "ADJ", "NUMERALS": "NUM", "PRONOUNS": "PRON", "ADVERBS": "ADV",
                "CONJUNCTIONS": "CCONJ", "PARTICLES": "PART", "POSTPOSITIONS": "ADP", "VERBS": "VERB"}
KRC_ENTRY = re.compile(r"(?:^|\n)\s*([a-zçğıöşüñqxjäéáóúâ'’\-]+(?:\s[a-zçğıöşüñqxjäé'’\-]+)?)\s*\((?:K-B|K|B)[^)]*\)\s*"
                       r"'([^']{1,120})'", re.I)
PT = re.compile(r"<\s*PT\s*\*\s*([^\s;,:]+)")


def krc():
    path = raw_path("krc-vocabulary", "vocabulary.pdf")
    with Output("krc-vocabulary", layer="eval", description="Karachay-Balkar vocabulary of Proto-Turkic origin "
                "(Studia Turcologica Cracoviensia), PDF with OCR text. Copyrighted -> eval.") as out:
        if not os.path.exists(path):
            return out.note("not on disk")
        if fitz is None:
            return out.note("PyMuPDF missing: pip3 install pymupdf")
        out.input(path)
        doc = fitz.open(path)
        text = "\n".join(doc[p].get_text() for p in range(len(doc)))
        start = text.find("KARACHAY-BALKAR VOCABULARY")
        text = text[start:] if start > 0 else text
        # section headers give the part of speech
        marks = [(m.start(), KRC_SECTIONS[m.group(1)]) for m in
                 re.finditer(r"\n\s*\d+\.\s*(" + "|".join(KRC_SECTIONS) + r")\b", text)]
        n = 0
        for m in KRC_ENTRY.finditer(text):
            head, gloss = m.group(1).strip(), m.group(2)
            upos = "X"
            for pos_at, p in marks:
                if pos_at <= m.start():
                    upos = p
            tail = text[m.end():m.end() + 400]
            pt = PT.search(tail)
            eid = "krc-voc:{}".format(n)
            out.add("entries", {"src_entry_id": eid, "lang": "krc", "script": "Latn", "lemma": head,
                                "lemma_norm": normalize(head, "krc"), "upos": upos, "quality": "bronze",
                                "extra": {"gloss_ru_translit": gloss}})
            out.add("forms", {"src_entry_id": eid, "form": head, "script": "Latn", "kind": "canonical"})
            if pt:
                sid = "krc-voc:" + pt.group(1)
                out.add("cognates", {"set_id": sid, "lang": "trk-pro", "form": "*" + pt.group(1), "concept": ""})
                out.add("cognates", {"set_id": sid, "lang": "krc", "form": head, "concept": ""})
            n += 1
        out.note("{:,} Karachay-Balkar headwords (scholarly Latin transcription); Russian glosses are "
                 "transliterated and OCR-damaged, so they are kept in entries.extra only".format(n))


SOURCES = {"peacecorps-tuk": peacecorps, "krc-vocabulary": krc}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--source", default="all", help=", ".join(SOURCES) + " or all")
    a = ap.parse_args(argv)
    for s in (list(SOURCES) if a.source == "all" else a.source.split(",")):
        SOURCES[s]()


if __name__ == "__main__":
    sys.exit(main())
