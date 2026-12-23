"""Wilkens 2021, Handwörterbuch des Altuigurischen (PDF) -> unified tables.

    pip3 install pymupdf
    python3 -m converters.dictionaries.wilkens                     # PDF from data/raw/wilkens-old-uyghur/
    python3 -m converters.dictionaries.wilkens --pages 100-110     # test on a few pages

Input:  Wilkens_handwoerterbuch.pdf (born-digital, 929 pp. of entries; CC BY-SA 4.0, DOI 10.17875/gup2021-1590)
Output: data/interim/wilkens-old-uyghur/ entries, forms, senses, translations      layer core, quality gold
Language: 'otk' (Old Turkic; the dictionary covers Old Uyghur), extra.variety = "Old Uyghur".

Layout (two columns per page):
  main entry   at the column edge: [homograph number as superscript] headword [~ variant] [< etymology]
               German gloss || Turkish gloss [; German || Turkish ...]   or   headword → cross-reference
  sub-entry    indented, the phrase in italics, then German || Turkish
Wrapped lines of a main entry also start at the column edge; a line there starts a new entry only when it
carries a homograph number or its first word continues the alphabetical order of headwords (Old Uyghur
transliteration collated without diacritics). Wrapped lines of sub-entries stay indented.
Output rows:
  entries       main entries and sub-entries (sub-entries: extra.parent, MWE)
  forms         canonical, '~' variants (kind variant), cross-references 'X → Y' (X as form of Y, kind alternative)
  senses        one per German || Turkish pair: gloss = German (gloss_lang de), Turkish in extra.tr
  translations  otk -> de and otk -> tur from short glosses (evidence 'wilkens')
"""
import argparse
import collections
import os
import re
import sys
import unicodedata

from ..common.io import Output, raw_path
from ..common.text import script_of, normalize, short_gloss_terms

LANG = "otk"
FOLD = str.maketrans({"ä": "a", "ö": "o", "ü": "u", "ı": "i", "č": "c", "š": "s", "ŋ": "n", "ǧ": "g", "γ": "g",
                      "ž": "z", "ḳ": "k", "ẓ": "z", "ṭ": "t", "ʾ": "", "ʿ": ""})


def sort_key(word):
    w = unicodedata.normalize("NFD", word.lower())
    w = "".join(c for c in w if not unicodedata.combining(c))
    w = w.translate(FOLD)
    return re.sub(r"[^a-z]", "", w)


ALPHABET = "abcdeghijklmnoprstuvwyz"


def next_letters(c, n=2):
    i = ALPHABET.find(c)
    return set(ALPHABET[i + 1:i + 1 + n]) if i >= 0 else set()


def finished(text):
    """Has the entry got its gloss and does it end cleanly (not mid-phrase)?"""
    t = text.rstrip()
    if "||" not in t and "→" not in t:
        return False
    if re.search(r"→\s*\d?\s*\S+\)?$", t) and t.count("(") <= t.count(")"):
        return True
    if t.count("(") > t.count(")") or t.endswith(("-", ",", "||", "(", ";", "=", "<", "→", "/")):
        return False
    return not t.endswith("||")


def join_spans(spans):
    t = "".join(x for x, _, _ in spans)
    t = re.sub(r"(?<=[a-zäöüß])-\n(?=[a-zäöüß])", "", t)     # German hyphenation across lines
    return re.sub(r"\s+", " ", t.replace("\n", " ")).strip()


def page_lines(page):
    """[(x, y, [(text, italic, superscript)])] for body lines, both columns."""
    out = []
    for b in page.get_text("dict")["blocks"]:
        for l in b.get("lines", []):
            spans = [(s["text"], "Italic" in s["font"], s["size"] < 7) for s in l["spans"] if s["text"].strip()]
            if spans:
                out.append((l["bbox"][0], l["bbox"][1], spans))
    return out


def columns(page, lines):
    mid = page.rect.width / 2
    body = [l for l in lines if 35 < l[1] < page.rect.height - 40]
    cols = []
    for side in (0, 1):
        col = sorted([l for l in body if (l[0] >= mid - 10) == bool(side)], key=lambda l: l[1])
        if not col:
            continue
        xs = collections.Counter(round(l[0]) for l in col)
        cands = sorted(x for x in xs if sum(v for k, v in xs.items() if abs(k - x) <= 2) >= 3)
        base = cands[0] if cands else min(xs)
        cols.append((base, col))
    return cols


def entries_from_pdf(doc, first, last):
    """Yield (kind, homograph, text_spans) records: kind 'main' or 'sub'."""
    prev_key = ""
    cur = None
    main_head = None
    for pno in range(first, last + 1):
        page = doc[pno]
        for base, col in columns(page, page_lines(page)):
            edge_keys = [sort_key("".join(t for t, _, s in sp if not s).strip().split(" ")[0])
                         for x0, _, sp in col if round(x0) <= base + 6]
            edge_i = -1
            for x, y, spans in col:
                text = "".join(t for t, _, _ in spans).strip()
                if "||" not in text and "→" not in text and cur is None:
                    continue
                indented = round(x) > base + 6
                sup = spans[0][2] and spans[0][0].strip().isdigit()
                if not indented:
                    edge_i += 1
                if indented:
                    if spans[0][1] and (cur is None or finished(join_spans(cur[2]))):   # italic phrase: new sub-entry
                        if cur:
                            yield cur
                        cur = ["sub", None, list(spans), main_head]
                    elif cur:
                        cur[2].append(("\n", False, False))
                        cur[2].extend(spans)
                    continue
                first_word = "".join(t for t, _, s in spans if not s).strip().split(" ")[0]
                k = sort_key(first_word)
                done = cur is None or finished(join_spans(cur[2]))
                same = k and prev_key and k[:1] == prev_key[:1] and k >= prev_key
                ahead = [kk[:1] for kk in edge_keys[edge_i + 1:edge_i + 4] if kk]
                later = k and prev_key and k[:1] in next_letters(prev_key[:1]) and \
                    sum(1 for c in ahead if c == k[:1]) >= min(2, len(ahead))
                starts = sup or not prev_key or (done and (same or later))
                if starts:
                    if cur:
                        yield cur
                    hom = spans[0][0].strip() if sup else None
                    body = spans[1:] if sup else list(spans)
                    cur = ["main", hom, body, None]
                    main_head = "".join(t for t, _, _ in body).strip().split(" ")[0]
                    prev_key = k or prev_key
                elif cur:
                    cur[2].append(("\n", False, False))
                    cur[2].extend(spans)
    if cur:
        yield cur


def split_glosses(text):
    """'jagen || avlamak; umgeben || etrafını sarmak' -> [('jagen', 'avlamak'), ('umgeben', 'etrafını sarmak')]"""
    pairs = []
    for seg in re.split(r";\s*(?=[^|]*\|\|)", text):
        if "||" in seg:
            de, tr = seg.split("||", 1)
            pairs.append((de.strip(" ;,"), tr.strip(" ;,")))
    return pairs


ETYM = re.compile(r"^(<<?\s*(?:[A-Z][\w.]*\s+)?\S+)\s*")


def parse_main(spans):
    text = join_spans(spans)
    m = re.match(r"^(.*?)\s+n\.\s*pr\.", text)
    if m and len(m.group(1).split()) <= 8:
        head, rest = m.group(1), "n. pr." + text[m.end():]
        if " <" in head:                                  # 'Awg(e)n < Syr. ʾwgyn n. pr.' -> etymology
            head, ety = head.split(" <", 1)
            rest = "<" + ety + " " + rest
    else:
        parts = text.split(" ", 1)
        head, rest = parts[0], (parts[1] if len(parts) > 1 else "")
    variants = []
    while rest.startswith("~"):
        mv = re.match(r"^~\s*(\S+)\s*", rest)
        variants.append(mv.group(1))
        rest = rest[mv.end():]
    flags = []
    if rest.startswith("†"):
        flags.append("error_or_ghost")
        rest = rest[1:].strip()
    etym = []
    while rest.startswith("<"):
        me = ETYM.match(rest)
        if not me:
            break
        etym.append(me.group(1))
        rest = rest[me.end():]
    xref = None
    mx = re.match(r"^→\s*(\d?)\s*(\S+)", rest)
    if mx and "||" not in rest:
        xref = (mx.group(2), mx.group(1) or None)
    return head.strip(" ,"), variants, etym, flags, xref, rest


def parse_sub(spans):
    phrase = "".join(t for t, it, _ in spans if it).strip()
    i = 0
    while i < len(spans) and spans[i][1]:
        i += 1
    phrase = join_spans(spans[:i])
    rest = join_spans(spans[i:])
    return phrase, rest


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--pdf", default=raw_path("wilkens-old-uyghur", "Wilkens_handwoerterbuch.pdf"))
    ap.add_argument("--pages", default="", help="e.g. 100-110 (0-based); default: all pages with entries")
    a = ap.parse_args(argv)
    try:
        import pymupdf
    except ImportError:
        sys.exit("needs PyMuPDF: pip3 install pymupdf")
    doc = pymupdf.open(a.pdf)
    if a.pages:
        first, last = (int(x) for x in a.pages.split("-"))
    else:   # dictionary pages: those with many '||'
        dict_pages = [i for i in range(len(doc)) if doc[i].get_text().count("||") >= 10]
        first, last = dict_pages[0], dict_pages[-1]
    desc = ("Wilkens 2021, Handwörterbuch des Altuigurischen (Old Uyghur-German-Turkish), parsed from the PDF. "
            "CC BY-SA 4.0. Pages {}-{}.".format(first + 1, last + 1))
    with Output("wilkens-old-uyghur", layer="core", description=desc) as out:
        out.input(a.pdf)
        n_main = n_sub = n_x = 0
        seen = collections.Counter()
        for kind, hom, spans, parent in entries_from_pdf(doc, first, last):
            if kind == "main":
                head, variants, etym, flags, xref, rest = parse_main(spans)
                if not head or not re.search(r"\w", head):
                    out.drop("main entry without headword")
                    continue
                if xref:
                    out.add("forms", {"src_entry_id": "wilkens:{}{}".format(xref[0], ":" + xref[1] if xref[1] else ""),
                                      "form": head, "script": script_of(head), "kind": "alternative",
                                      "extra": {"cross_reference": True, "flags": flags}})
                    n_x += 1
                    continue
                pairs = split_glosses(rest)
                eid = "wilkens:{}{}".format(head, ":" + hom if hom else "")
                seen[eid] += 1
                if seen[eid] > 1:
                    eid += "#{}".format(seen[eid])
                upos = "PROPN" if "n. pr." in rest else ("VERB" if head.endswith("-") else "X")
                extra = {"variety": "Old Uyghur"}
                if etym:
                    extra["etymology"] = etym
                if flags:
                    extra["flags"] = flags
                n_main += 1
            else:
                head, rest = parse_sub(spans)
                if not head:
                    out.drop("sub-entry without phrase")
                    continue
                pairs = split_glosses(rest)
                eid = "wilkens:{}>{}".format(parent or "", head)
                seen[eid] += 1
                if seen[eid] > 1:
                    eid += "#{}".format(seen[eid])
                upos = "X"
                extra = {"variety": "Old Uyghur", "parent": parent, "mwe": " " in head}
                hom = None
                variants = []
                n_sub += 1
            sc = script_of(head)
            out.add("entries", {"src_entry_id": eid, "lang": LANG, "script": sc, "lemma": head,
                                "lemma_norm": normalize(head, LANG), "upos": upos, "etym_no": hom or "",
                                "quality": "gold" if kind == "main" else "silver", "extra": extra})
            out.add("forms", {"src_entry_id": eid, "form": head, "script": sc, "kind": "canonical"})
            for v in variants:
                out.add("forms", {"src_entry_id": eid, "form": v, "script": script_of(v), "kind": "variant"})
            for i, (de, tr) in enumerate(pairs, 1):
                sid = "{}#s{}".format(eid, i)
                out.add("senses", {"src_sense_id": sid, "src_entry_id": eid, "gloss": de, "gloss_lang": "de",
                                   "extra": {"tr": tr}})
                for tl, g in (("de", de), ("tur", tr)):
                    for t in short_gloss_terms(g):
                        out.add("translations", {"src_lang": LANG, "src_lemma": head, "src_upos": upos,
                                                 "src_sense_id": sid, "tgt_lang": tl, "tgt_lemma": t,
                                                 "relation": "equivalent", "direction": "both", "evidence": "wilkens"})
        out.note("{:,} main entries, {:,} sub-entries, {:,} cross-references".format(n_main, n_sub, n_x))


if __name__ == "__main__":
    sys.exit(main())
