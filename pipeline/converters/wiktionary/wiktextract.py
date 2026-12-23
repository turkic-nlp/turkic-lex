"""Wiktionary (wiktextract / Kaikki) -> unified tables.

    python3 -m converters.wiktionary.wiktextract --edition en     # en, tr, ru, fr, de (or: all)
    python3 -m converters.wiktionary.wiktextract --edition en --limit 200000   # quick test

Input:  data/raw/wiktextract-<ed>/raw-wiktextract-data.jsonl.gz
Output: data/interim/wiktextract-<ed>/ entries, forms, senses, translations (+ REPORT.md)

What comes out
  * Turkic records (lang_code is a Turkic language)
      entries   one per (word, pos, etymology)                quality silver
      forms     canonical form + the record's forms[] (inflected / romanization / alternative / variant)
      senses    glosses in the edition's language (en/tr/ru/fr/de), examples, topics, Wikidata ids
      form-of   senses that only point to another lemma ("plural of X", "alternative form of X") become
                forms of X (kind=form_of, src_entry_id = '<ed>:<lang>:<X>:<pos>' without etymology number:
                stage 4 attaches them to whichever etymology of X exists); no entry is made for them
      translations from short glosses: a gloss of 1-6 short terms ('eye; sight', 'и, тоже, также') gives
                Turkic -> edition-language pairs, evidence 'gloss:<ed>'
  * Any record with a translation table (English 'water' in enwiktionary, Turkish 'imece' in trwiktionary ...)
      translations  record word <-> each translated word (only Turkic targets for non-Turkic records),
                    evidence 'box:<ed>', pivot = '<ed>:<lang>:<word>:<pos>:<box sense>'
                    + Turkic <-> Turkic and Russian <-> Turkic pairs inside the same box (same pivot),
                      evidence 'box-pivot:<ed>' (Russian is read from every box for this)
      entries/senses of the pivot record itself (non-Turkic, e.g. English) so stage 5 can align the box to OEWN
The Russian extraction has no translation tables (wiktextract does not parse them for ruwiktionary);
it contributes Turkic entries with Russian glosses only.
"""
import argparse
import gzip
import itertools
import re
import sys
import time

from ..common.io import Output, raw_path, loads, progress
from ..common.langs import WIKT, TURKIC
from ..common.pos import WIKTEXTRACT
from ..common.text import script_of, normalize, short_gloss_terms

EDITIONS = ["en", "tr", "ru", "fr", "de"]
PIVOT_LANGS = {"en", "ru", "de", "fr"}   # non-Turkic targets kept for Turkic headwords
BOX_PIVOTS = {"ru"}                      # also kept from non-Turkic headwords' boxes, paired with the Turkic words
FORM_SKIP_TAGS = {"table-tags", "inflection-template", "class", "canonical"}
SCRIPT_TAGS = {"Cyrillic": "Cyrl", "Latin": "Latn", "Arabic": "Arab", "Old-Turkic": "Orkh", "Hebrew": "Hebr"}


def lang_of(code):
    """Turkic code -> ISO 639-3; any other code is returned unchanged (en, ru, de ...)."""
    return WIKT.get(code, code) if code else ""


def upos_of(pos):
    return WIKTEXTRACT.get((pos or "").lower(), "X")


def gloss_of(sense):
    gl = sense.get("glosses") or sense.get("raw_glosses") or []
    if isinstance(gl, str):
        return gl, ""
    if not gl:
        return "", ""
    return gl[-1], (" > ".join(gl[:-1]) if len(gl) > 1 else "")


def form_of_targets(sense):
    out = []
    for k in ("form_of", "alt_of"):
        for x in sense.get(k) or []:
            w = x.get("word") if isinstance(x, dict) else x
            if w:
                out.append((k, w))
    return out


def turkic_prefilter():
    codes = sorted({c for c, iso in WIKT.items() if iso in TURKIC}, key=len, reverse=True)
    alt = b"|".join(re.escape(c.encode()) for c in codes)
    return re.compile(rb'"(?:lang_code|code)":\s*"(?:' + alt + rb')"')


def entry_id(ed, lang, word, pos, etym=None):
    return "{}:{}:{}:{}{}".format(ed, lang, word, pos or "", ":{}".format(etym) if etym else "")


def convert(ed, limit=0):
    path = raw_path("wiktextract-" + ed, "raw-wiktextract-data.jsonl.gz")
    rx = turkic_prefilter()
    edition_turkic = lang_of(ed) if lang_of(ed) in TURKIC else None   # 'tr' edition: Turkish is monolingual
    desc = ("Wiktionary, {} edition, via wiktextract/Kaikki. Glosses are in '{}'. "
            "Licence CC BY-SA 4.0 (Wiktionary content).".format(ed, ed))
    with Output("wiktextract-" + ed, layer="core", description=desc) as out:
        out.input(path)
        t0 = time.time()
        n = kept = 0
        with gzip.open(path, "rb") as f:
            for line in f:
                n += 1
                progress(n, 500000, "lines", t0)
                if limit and n > limit:
                    break
                if not rx.search(line):
                    continue
                try:
                    rec = loads(line)
                except ValueError:
                    out.drop("unparseable JSON line")
                    continue
                kept += 1
                handle(out, ed, rec, edition_turkic)
        out.note("{:,} lines read, {:,} records mention a Turkic language".format(n, kept))
        if limit:
            out.note("TEST RUN: stopped after {:,} lines (--limit)".format(limit))


def handle(out, ed, rec, edition_turkic):
    word = (rec.get("word") or "").strip()
    if not word:
        out.drop("record without word")
        return
    code = rec.get("lang_code") or ""
    lang = lang_of(code)
    pos = rec.get("pos") or ""
    upos = upos_of(pos)
    etym = rec.get("etymology_number")
    eid = entry_id(ed, lang, word, pos, etym)
    is_turkic = lang in TURKIC
    has_box = bool(rec.get("translations"))

    if is_turkic:
        turkic_entry(out, ed, rec, lang, word, pos, upos, etym, eid, edition_turkic)
    if has_box:
        boxes(out, ed, rec, lang, word, pos, upos, eid, is_turkic)
    if not is_turkic and not has_box:
        out.drop("non-Turkic record matched only inside nested data")


def turkic_entry(out, ed, rec, lang, word, pos, upos, etym, eid, edition_turkic):
    senses = rec.get("senses") or []
    real = [s for s in senses if not form_of_targets(s) and "form-of" not in (s.get("tags") or [])]
    # form-of senses -> forms of the target lemma
    for s in senses:
        for kind, target in form_of_targets(s):
            out.add("forms", {"src_entry_id": entry_id(ed, lang, target, pos), "form": word,
                              "script": script_of(word), "kind": "form_of" if kind == "form_of" else "alternative",
                              "tags": [t for t in (s.get("tags") or []) if t not in ("form-of", "alt-of")],
                              "extra": {"from_page": word, "gloss": gloss_of(s)[0]}})
    if senses and not real:
        out.drop("form-of-only record (kept as forms of its target)")
        return
    script = script_of(word)
    extra = {}
    if " " in word:
        extra["mwe"] = True
    if rec.get("head_templates"):
        extra["head"] = rec["head_templates"][0].get("expansion", "")[:120]
    out.add("entries", {"src_entry_id": eid, "lang": lang, "script": script, "lemma": word,
                        "lemma_norm": normalize(word, lang), "upos": upos, "src_pos": pos, "etym_no": etym,
                        "quality": "silver", "extra": extra})
    out.add("forms", {"src_entry_id": eid, "form": word, "script": script, "kind": "canonical"})
    seen = {word}
    for fm in rec.get("forms") or []:
        form = (fm.get("form") or "").strip()
        tags = fm.get("tags") or []
        if not form or form in seen or FORM_SKIP_TAGS & set(tags) or form.startswith("-"):
            continue
        seen.add(form)
        fs = script_of(form)
        if "romanization" in tags:
            kind = "romanization"
        elif "alternative" in tags or "alt" in tags:
            kind = "alternative"
        elif any(t in SCRIPT_TAGS for t in tags) or (fs and fs != script):
            kind = "variant"
        else:
            kind = "inflected"
        out.add("forms", {"src_entry_id": eid, "form": form, "script": fs, "kind": kind, "tags": tags})
    for i, s in enumerate(real, 1):
        gloss, parent = gloss_of(s)
        if not gloss:
            continue
        sid = "{}#s{}".format(eid, i)
        ex = [e.get("text", "") for e in (s.get("examples") or [])[:3] if isinstance(e, dict)]
        wd = s.get("wikidata") or []
        sx = {}
        if parent:
            sx["parent"] = parent
        if s.get("tags"):
            sx["tags"] = s["tags"]
        out.add("senses", {"src_sense_id": sid, "src_entry_id": eid, "gloss": gloss, "gloss_lang": ed,
                           "examples": ex, "domain": s.get("topics") or "", "wd_item": wd[0] if wd else "",
                           "extra": sx})
        # short glosses are translations into the edition language (not for Turkish entries in trwiktionary)
        if lang != edition_turkic:
            for term in short_gloss_terms(gloss):
                out.add("translations", {"src_lang": lang, "src_lemma": word, "src_upos": upos, "src_sense_id": sid,
                                         "tgt_lang": lang_of(ed), "tgt_lemma": term, "tgt_upos": upos,
                                         "relation": "equivalent", "direction": "both",
                                         "evidence": "gloss:" + ed, "extra": {"gloss": gloss}})


def boxes(out, ed, rec, lang, word, pos, upos, eid, is_turkic):
    groups = {}
    for t in rec["translations"]:
        tw = (t.get("word") or "").strip()
        tc = t.get("lang_code") or t.get("code") or ""
        if not tw or not tc:
            continue
        tl = lang_of(tc)
        if tl not in TURKIC and tl not in BOX_PIVOTS and (not is_turkic or tl not in PIVOT_LANGS):
            continue
        label = str(t.get("sense_index") or t.get("sense") or "")
        groups.setdefault(label, []).append((tl, tw, t))
    groups = {k: v for k, v in groups.items() if any(tl in TURKIC for tl, _, _ in v)}
    if not groups:
        return
    if not is_turkic:   # keep the pivot record's own entry + senses for box -> OEWN alignment (stage 5)
        out.add("entries", {"src_entry_id": eid, "lang": lang, "script": script_of(word), "lemma": word,
                            "lemma_norm": normalize(word, lang), "upos": upos, "src_pos": pos,
                            "etym_no": rec.get("etymology_number"), "quality": "silver", "extra": {"pivot_only": True}})
        for i, s in enumerate(rec.get("senses") or [], 1):
            gloss, parent = gloss_of(s)
            if gloss:
                out.add("senses", {"src_sense_id": "{}#s{}".format(eid, i), "src_entry_id": eid, "gloss": gloss,
                                   "gloss_lang": ed, "extra": {"parent": parent} if parent else ""})
    for label, items in groups.items():
        box_label = items[0][2].get("sense") or label
        sid = "{}#box:{}".format(eid, label)
        pivot = "{}:{}:{}:{}:{}".format(ed, lang, word, pos, box_label)
        if label:
            out.add("senses", {"src_sense_id": sid, "src_entry_id": eid, "gloss": box_label, "gloss_lang": ed,
                               "extra": {"translation_box": True}})
        for tl, tw, t in items:
            if not is_turkic and tl not in TURKIC:
                continue          # e.g. English 'water' -> Russian 'вода': only used for pivot pairs below
            tx = {k: t[k] for k in ("roman", "tags", "alt", "note") if t.get(k)}
            out.add("translations", {"src_lang": lang, "src_lemma": word, "src_upos": upos, "src_sense_id": sid,
                                     "tgt_lang": tl, "tgt_lemma": tw, "tgt_upos": upos, "pivot": pivot,
                                     "relation": "equivalent", "direction": "both", "evidence": "box:" + ed,
                                     "extra": tx})
        pivot_items = [(tl, tw) for tl, tw, _ in items if tl in TURKIC or (tl in BOX_PIVOTS and tl != lang)]
        for (l1, w1), (l2, w2) in itertools.combinations(sorted(set(pivot_items)), 2):
            if l1 == l2 or (l1 not in TURKIC and l2 not in TURKIC):
                continue
            out.add("translations", {"src_lang": l1, "src_lemma": w1, "src_upos": upos, "tgt_lang": l2,
                                     "tgt_lemma": w2, "tgt_upos": upos, "pivot": pivot, "relation": "equivalent",
                                     "direction": "both", "evidence": "box-pivot:" + ed})


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--edition", default="all", help="en, tr, ru, fr, de or all")
    ap.add_argument("--limit", type=int, default=0, help="stop after N input lines (test run)")
    a = ap.parse_args(argv)
    for ed in (EDITIONS if a.edition == "all" else a.edition.split(",")):
        convert(ed, a.limit)


if __name__ == "__main__":
    sys.exit(main())
