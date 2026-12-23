"""Bilingual dictionaries collected from the web by the user -> unified tables.

    python3 -m converters.dictionaries.web_dicts                     # all that are on disk
    python3 -m converters.dictionaries.web_dicts --source sostik-kjh

Sources (data/raw/):
  straughn-sah-en   sakha_dictionaries/straughn_sah_en        Sakha-English (Straughn 2006)        sah->en
  sozluk1-tuk-en    turkmen-dictionaries/sozluk1              Turkmen-English + English-Turkmen    tuk<->en
  ajapsozluk-tuk    web-dictionaries/ajapsozluk               Turkmen -> ru/en/tr + Turkmen explanatory dictionary
  eng-kaz           web-dictionaries/eng-kaz                  English-Kazakh (eng-kaz.kz)          en->kaz
  uighurdictionary  web-dictionaries/uighurdictionary         English-Uyghur (Latin ULY script)    en->uig
  khakbooks-rus-kjh web-dictionaries/khakbooks                Russian-Khakas (dict.khakbooks.ru)   ru->kjh
  sostik-kjh        web-dictionaries/sostik                   Khakas-Russian (sostik.info), mixed directions
  karaim-multidict  web-dictionaries/karaim-multidict         Karaim-Russian                        kdr->ru
  livingdict-kum    web-dictionaries/livingdictionaries/kumyk Kumyk-English (Living Dictionaries) kum->en
  gagauz-online     web-dictionaries/gagauz-online            Gagauz <-> Russian (gagauz.online)
  turk-tili         web-dictionaries/turk-tili                Old Turkic (runic) -> en/ru/de + modern cognates
  starling-turcet   web-dictionaries/starlingdb               StarLing Turkic etymology: Proto-Turkic sets

None of them states a licence, so all go to the eval (internal) layer until permission is granted.
Each translation keeps the full source text in `extra` when the target was cut out of a longer article.
"""
import argparse
import html
import json
import os
import re
import sys

from ..common.io import Output, raw_path
from ..common.langs import WIKT
from ..common.text import script_of, normalize, short_gloss_terms

LAYER = "nc"   # licence not stated: NC add-on
WEB = ("web-dictionaries",)

POS_EN = {"n": "NOUN", "v": "VERB", "adj": "ADJ", "a": "ADJ", "adv": "ADV", "pron": "PRON", "num": "NUM",
          "conj": "CCONJ", "int": "INTJ", "interj": "INTJ", "exc": "INTJ", "postp": "ADP", "prep": "ADP",
          "part": "PART", "pt": "PART", "abbr": "X", "aux": "AUX", "pn": "PROPN", "prop": "PROPN", "det": "DET"}
POS_RU = {"сущ": "NOUN", "м": "NOUN", "ж": "NOUN", "ср": "NOUN", "мн": "NOUN", "гл": "VERB", "прил": "ADJ",
          "нареч": "ADV", "мест": "PRON", "числ": "NUM", "союз": "CCONJ", "межд": "INTJ", "част": "PART",
          "предлог": "ADP", "послелог": "ADP", "существительное": "NOUN", "глагол": "VERB",
          "прилагательное": "ADJ", "наречие": "ADV", "местоимение": "PRON", "союз ": "CCONJ", "предлог ": "ADP"}
TAG = re.compile(r"<[^>]+>")
CYR = re.compile(r"[А-Яа-яЁё]")
RU_ABBR = re.compile(r"^(?:(?:кач|прил|сущ|гл|нареч|межд|част|союз|мест|числ|разг|перен|уст|диал|спец|книжн|бот|зоол|анат|вопр|присоед|противит|усил|уменьш|ласк|прост|груб|п|м|ж|ср|мн|ед)\.\s*)+")
RU_GOV = re.compile(r"\s*\b(?:во?|на|с|за|от|для|по|об?|к)?\s*(?:кого|что|чего|чему|кому|чем|кем|ком|чём)(?:-л\.?|-либо|-нибудь|-)?(?:\s*\.)?$")
NOT_A_WORD = {"comp", "см", "см.", "тж", "тж.", "none", "-", "—", "что", "кого", "что-л", "кого-л"}


def jsonl(*parts):
    path = raw_path(*parts)
    if not os.path.exists(path):
        return path, []
    def gen():
        with open(path, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line:
                    try:
                        yield json.loads(line)
                    except ValueError:
                        continue
    return path, gen()


def tsv(*parts):
    path = raw_path(*parts)
    if not os.path.exists(path):
        return path, []
    import csv
    csv.field_size_limit(10 ** 8)
    f = open(path, encoding="utf-8", newline="")
    return path, csv.DictReader(f, delimiter="\t", quoting=csv.QUOTE_NONE)


def pos_of(abbr, table=POS_EN):
    a = (abbr or "").strip().lower().rstrip(".").strip()
    return table.get(a, "X")


class Dict:
    """Small helper: one entry row per (lang, lemma, upos), translations both as src->tgt rows."""

    def __init__(self, out, src_lang, tgt_lang, evidence):
        self.out, self.sl, self.tl, self.ev = out, src_lang, tgt_lang, evidence
        self.seen, self.pairs, self.n = set(), set(), 0

    def entry(self, lang, lemma, upos="X", src_pos="", eid=None, extra=""):
        key = (lang, lemma, upos)
        if key in self.seen or not lemma:
            return
        self.seen.add(key)
        eid = eid or "{}:{}:{}".format(lang, lemma, upos)
        script = script_of(lemma)
        self.out.add("entries", {"src_entry_id": eid, "lang": lang, "script": script, "lemma": lemma,
                                 "lemma_norm": normalize(lemma, lang), "upos": upos, "src_pos": src_pos,
                                 "quality": "silver", "extra": extra})
        self.out.add("forms", {"src_entry_id": eid, "form": lemma, "script": script, "kind": "canonical"})

    def pair(self, src, tgt, upos="X", sense_id="", extra="", reverse=False, direction="src->tgt"):
        """src is in the dictionary's source language; reverse=True: src is in the target language."""
        src, tgt = clean(src), clean(tgt)
        if not src or not tgt or src == tgt:
            return
        sl, tl = (self.tl, self.sl) if reverse else (self.sl, self.tl)
        key = (sl, src, tl, tgt)
        if key in self.pairs:
            return
        self.pairs.add(key)
        self.out.add("translations", {"src_lang": sl, "src_lemma": src, "src_upos": upos, "src_sense_id": sense_id,
                                      "tgt_lang": tl, "tgt_lemma": tgt, "tgt_upos": upos, "relation": "equivalent",
                                      "direction": direction, "evidence": self.ev, "extra": extra[:500]})
        self.n += 1

    def sense(self, sid, eid, gloss, gloss_lang, examples=""):
        if gloss:
            self.out.add("senses", {"src_sense_id": sid, "src_entry_id": eid, "gloss": gloss[:2000],
                                    "gloss_lang": gloss_lang, "examples": examples[:2000]})


def clean(s):
    s = html.unescape(TAG.sub(" ", s or ""))
    s = re.sub(r"\s+", " ", s).strip(" ,;:.!?\"'«»“”-—–")
    s = re.sub(r"\s+(?:\d+|[IVXivx]{1,4})$", "", s)   # homonym number: 'dörtlük 1', 'лук II'
    s = re.sub(r"^\d+[.)]?\s+", "", s)     # sense number: '1 precious gift'
    s = RU_ABBR.sub("", s)                   # 'кач. красивый' -> 'красивый'
    s = RU_GOV.sub("", s).strip(" ,;")       # 'развеивать что-л' -> 'развеивать'
    if s.lower() in NOT_A_WORD:
        return ""
    return s


def terms(text, max_words=3):
    """Translation candidates from the first clause(s) of a gloss: 'well, whole; Biz ...' -> [well, whole]."""
    out = []
    for chunk in re.split(r";", text):
        t = short_gloss_terms(chunk.strip(), max_words=max_words, max_terms=8)
        if not t:
            break
        out += t
    return out


# ---------------------------------------------------------------- Sakha-English (Straughn)
SAH_POS = re.compile(r"^((?:[a-z]+\.\s*)+)")


def straughn():
    with Output("straughn-sah-en", layer=LAYER, description="Straughn 2006 Sakha-English dictionary (web/PDF). "
                "Copyright C. A. Straughn; no licence -> nc.") as out:
        path, rows = tsv("sakha_dictionaries", "straughn_sah_en", "by_direction", "Якутский-Английский.tsv")
        if not os.path.exists(path):
            return out.note("not on disk")
        out.input(path)
        d = Dict(out, "sah", "en", "straughn")
        for r in rows:
            head, text = (r.get("title") or "").strip(), (r.get("text") or "").strip()
            if not head or not text:
                continue
            verb = head.endswith("=")
            lemma = head.rstrip("=").strip()
            m = SAH_POS.match(text)
            abbr = m.group(1).split()[0] if m else ""
            body = text[m.end():] if m else text
            upos = "VERB" if verb else pos_of(abbr)
            eid = "straughn:" + r.get("id", lemma)
            d.entry("sah", lemma, upos, abbr, eid=eid, extra="verb stem '=' in source" if verb else "")
            d.sense(eid + ":1", eid, body, "en")
            # examples are 'sakha phrase english phrase' chunks: keep only the leading English chunk(s)
            for t in terms(body.split(";")[0] if CYR.search(body.split(";")[0]) is None else ""):
                d.pair(lemma, t, upos, extra=text)
        out.note("{:,} pairs".format(d.n))


# ---------------------------------------------------------------- Turkmen-English sozluk1
NUM_SENSE = re.compile(r"(?:^|\s)(\d+)\)\s*")
TK_POS = re.compile(r"^(n|v|adj|adv|pron|num|conj|int|interj|postp|part|mod|onom|aux)\b\.?\s*(?:caus|pass|refl|recip|intr|tr)?\.?\s*")


def sozluk1():
    with Output("sozluk1-tuk-en", layer=LAYER, description="Turkmen-English and English-Turkmen dictionary "
                "(sozluk1). No licence -> nc.") as out:
        d = Dict(out, "tuk", "en", "sozluk1")
        path, rows = tsv("turkmen-dictionaries", "sozluk1", "by_direction", "Туркменский-Английский.tsv")
        if os.path.exists(path):
            out.input(path)
            for r in rows:
                head, text = clean(r.get("title")), (r.get("text") or "").strip()
                if not head or not text:
                    continue
                text = re.sub(r"^\[[^\]]*\]\s*", "", text)          # pronunciation [abada:n]
                parts = [p for p in NUM_SENSE.split(text)]
                senses = [parts[0]] + parts[2::2] if len(parts) > 1 else [text]
                senses = [s.strip() for s in senses if s.strip()]
                upos_main = "X"
                for i, s in enumerate(senses, 1):
                    m = TK_POS.match(s)
                    if m:
                        upos_main = POS_EN.get(m.group(1), "X")
                        s = s[m.end():]
                    eid = "sozluk1:tk:{}:{}".format(r.get("id"), r.get("homonym") or "")
                    d.entry("tuk", head, upos_main, eid=eid)
                    d.sense("{}:{}".format(eid, i), eid, s, "en")
                    for t in terms(s.split(";")[0]):
                        d.pair(head, t, upos_main, sense_id="{}:{}".format(eid, i), extra=s)
        path, rows = tsv("turkmen-dictionaries", "sozluk1", "by_direction", "Английский-Туркменский.tsv")
        if os.path.exists(path):
            out.input(path)
            for r in rows:
                en, text = clean(r.get("title")), (r.get("text") or "")
                for t in terms(text):
                    d.pair(en, t, reverse=True, direction="src->tgt", extra=text)
        # articles.jsonl (same dictionary, parsed into fields): Russian equivalents, cross-references, examples
        path = raw_path("turkmen-dictionaries", "sozluk1", "articles.jsonl")
        n_ru = n_ref = n_ex = 0
        if os.path.exists(path):
            out.input(path)
            with open(path, encoding="utf-8") as fh:
                for line in fh:
                    try:
                        a = json.loads(line)
                    except ValueError:
                        continue
                    head = clean(a.get("title"))
                    if not head or a.get("from") != "Туркменский":
                        continue
                    upos = POS_EN.get(((a.get("pos") or [""])[0] or "").rstrip("."), "X")
                    for ru in a.get("russian") or []:
                        ru = clean(ru)
                        if ru:
                            out.add("translations", {"src_lang": "tuk", "src_lemma": head, "src_upos": upos,
                                                     "tgt_lang": "ru", "tgt_lemma": ru, "tgt_upos": upos,
                                                     "relation": "equivalent", "direction": "both",
                                                     "evidence": "sozluk1"})
                            n_ru += 1
                    for ref in a.get("cross_refs") or []:
                        ref = clean(ref)
                        if ref and ref != head:
                            out.add("relations", {"src_id": "tuk:" + head, "relation": "see_also",
                                                  "tgt_id": "tuk:" + ref})
                            n_ref += 1
                    n_ex += sum(len(se.get("examples") or []) for se in a.get("senses") or [])
        out.note("{:,} pairs; {:,} Russian equivalents; {:,} cross-references; {:,} example sentence pairs (-> "
                 "converters.parallel.bitext --corpus sozluk1)".format(d.n, n_ru, n_ref, n_ex))


# ---------------------------------------------------------------- ajapsozluk (Turkmen)
def ajap():
    with Output("ajapsozluk-tuk", layer=LAYER, description="ajapsozluk.com: Turkmen-Russian/English/Turkish and the "
                "Turkmen explanatory dictionary. No licence -> nc.") as out:
        path, rows = jsonl("web-dictionaries", "ajapsozluk", "queries.jsonl")
        if not os.path.exists(path):
            return out.note("not on disk")
        out.input(path)
        ds = {"ru": Dict(out, "tuk", "ru", "ajapsozluk:tk-ru"), "en": Dict(out, "tuk", "en", "ajapsozluk:tk-en"),
              "tr": Dict(out, "tuk", "tur", "ajapsozluk:tk-tr")}
        nq = ndef = 0
        for q in rows:
            if not q.get("found") or not isinstance(q.get("answer"), dict):
                continue
            nq += 1
            for dic in q["answer"].get("data", []):
                head = clean(dic.get("source"))
                tl = dic.get("targetLanguage")
                for m in dic.get("meanings", []):
                    for wt in m.get("wordTypes", []):
                        toks = [t.get("text", "") for t in wt.get("tokens", []) if t.get("text") not in (None, "", "*u*")]
                        if dic.get("dictionaryType") != "monolingual":
                            toks = toks[:1]       # later tokens are often unrelated words (API noise)
                        if not toks:
                            continue
                        eid = "ajap:{}:{}".format(dic.get("sourceId"), head)
                        if dic.get("dictionaryType") == "monolingual" and tl == "tk":
                            ds["ru"].entry("tuk", head, eid=eid)
                            for k, t in enumerate(toks, 1):
                                ds["ru"].sense("{}:{}:{}".format(eid, m.get("id"), k), eid, clean(t), "tuk")
                                ndef += 1
                            continue
                        dd = ds.get(tl)
                        if not dd:
                            continue
                        dd.entry("tuk", head, eid=eid, src_pos=str(wt.get("pos", "")))
                        for t in toks:
                            first = t.split("<br")[0]
                            examples = re.findall(r"<span class='example'>(.*?)</span>", t)
                            cands = terms(first) if ";" in first or "," in first else [first]
                            for c in cands:
                                dd.pair(head, c, extra=" | ".join(clean(e) for e in examples))
        out.note("{:,} answered queries; {:,} explanatory definitions; pairs: ru {:,}, en {:,}, tr {:,}".format(
            nq, ndef, ds["ru"].n, ds["en"].n, ds["tr"].n))


# ---------------------------------------------------------------- English-Kazakh (eng-kaz.kz)
def engkaz():
    with Output("eng-kaz", layer=LAYER, description="eng-kaz.kz English-Kazakh dictionary. No licence -> nc.") as out:
        path, rows = jsonl("web-dictionaries", "eng-kaz", "parsed.jsonl")
        if not os.path.exists(path):
            return out.note("not on disk")
        out.input(path)
        d = Dict(out, "en", "kaz", "eng-kaz")
        for r in rows:
            head = clean(r.get("headword"))
            for h in r.get("homonyms") or []:
                upos = pos_of(h.get("pos") or ((r.get("pos") or [""])[0]))
                for k, s in enumerate(h.get("senses") or [], 1):
                    g = (s.get("gloss") or "").strip()
                    g2 = re.sub(r"^\([^)]*\)\s*", "", g)        # leading register label '(formal)'
                    sid = "eng-kaz:{}:{}:{}".format(r.get("id"), h.get("label") or "", k)
                    for t in terms(g2):
                        d.pair(head, t, upos, sense_id=sid, extra=g)
                    out.add("senses", {"src_sense_id": sid, "src_entry_id": "eng-kaz:{}".format(r.get("id")),
                                       "gloss": g[:2000], "gloss_lang": "kaz",
                                       "examples": " | ".join(json.dumps(e, ensure_ascii=False) if not isinstance(e, str)
                                                              else e for e in s.get("examples") or [])[:2000]})
        out.note("{:,} pairs".format(d.n))


# ---------------------------------------------------------------- English-Uyghur
def uighurdict():
    with Output("uighurdictionary", layer=LAYER, description="uighurdictionary.com English-Uyghur (ULY Latin). "
                "No licence -> nc.") as out:
        path, rows = jsonl("web-dictionaries", "uighurdictionary", "entries.jsonl")
        if not os.path.exists(path):
            return out.note("not on disk")
        out.input(path)
        d = Dict(out, "en", "uig", "uighurdictionary")
        for r in rows:
            head = clean(r.get("headword"))
            for s in r.get("senses") or []:
                ug = re.sub(r"\([^)]*\)", " ", s.get("uyghur") or "")
                upos = pos_of(s.get("pos"))
                for t in re.split(r"[,;/]", ug):
                    if 0 < len(t.split()) <= 4:
                        d.pair(head, t, upos, extra=s.get("uyghur") or "")
        out.note("{:,} pairs (Uyghur in ULY Latin script; transliterate to Arabic in stage 3)".format(d.n))


# ---------------------------------------------------------------- Russian-Khakas (khakbooks)
def khakbooks():
    with Output("khakbooks-rus-kjh", layer=LAYER, description="dict.khakbooks.ru Russian-Khakas dictionary. "
                "No licence -> nc.") as out:
        path, rows = jsonl("web-dictionaries", "khakbooks", "entries.jsonl")
        if not os.path.exists(path):
            return out.note("not on disk")
        out.input(path)
        d = Dict(out, "ru", "kjh", "khakbooks")
        for r in rows:
            head = clean(r.get("headword")).lower()
            upos = pos_of((r.get("grammar") or [""])[0], POS_RU)
            for s in r.get("senses") or [r.get("text", "")]:
                s2 = re.sub(r"\([^)]*\)", " ", s)
                for chunk in s2.split(";"):
                    c = chunk.strip()
                    # an example is a phrase with ! ? or a capitalised Russian sentence: stop at the first one
                    if not c or re.search(r"[!?]", c) or c[:1].isupper():
                        break
                    for t in short_gloss_terms(c, max_words=3, max_terms=8) or []:
                        d.pair(head, t, upos, extra=s)
        out.note("{:,} pairs".format(d.n))


# ---------------------------------------------------------------- Khakas-Russian (sostik)
KJH_CHARS = re.compile(r"[іiғңӱӧҷӌ]", re.I)


def sostik():
    with Output("sostik-kjh", layer=LAYER, description="sostik.info Khakas-Russian online dictionary (mostly "
                "kjh->ru, some ru->kjh). No licence -> nc.") as out:
        path, rows = jsonl("web-dictionaries", "sostik", "entries.jsonl")
        if not os.path.exists(path):
            return out.note("not on disk")
        out.input(path)
        d = Dict(out, "kjh", "ru", "sostik")
        rev = 0
        for r in rows:
            head = clean(r.get("headword"))
            # Khakas letters are often typed with Latin i / c: normalise to Cyrillic
            head = head.replace("i", "і").replace("I", "І")
            if re.match(r"^c", head):
                head = "с" + head[1:]
            upos = pos_of(r.get("pos"), POS_RU)
            tr = " ".join(s.get("translation", "") for s in r.get("senses") or [])
            reverse = not KJH_CHARS.search(head) and bool(re.search(r"[іғңӱӧҷӌ]", tr))
            rev += reverse
            for k, s in enumerate(r.get("senses") or [], 1):
                t = s.get("translation") or ""
                if re.match(r"^\s*(см|то же, что)\b", t):
                    continue                      # cross-reference, not a translation
                t2 = re.sub(r"\([^)]*\)", " ", t)
                for c in terms(t2):
                    if reverse:
                        d.pair(head, c.replace("i", "і"), upos, reverse=True, extra=t)
                    else:
                        d.pair(head, c, upos, extra=t)
        out.note("{:,} pairs ({:,} ru->kjh entries)".format(d.n, rev))


# ---------------------------------------------------------------- Karaim-Russian
def karaim():
    with Output("karaim-multidict", layer=LAYER, description="Karaim-Russian word list (multidict). No licence -> nc.") as out:
        path, rows = jsonl("web-dictionaries", "karaim-multidict", "entries.jsonl")
        if not os.path.exists(path):
            return out.note("not on disk")
        out.input(path)
        d = Dict(out, "kdr", "ru", "karaim-multidict")
        for r in rows:
            head = clean(r.get("karaim")).rstrip("-")
            upos = "VERB" if r.get("verb_stem") or (r.get("karaim") or "").endswith("-") else "X"
            for s in r.get("russian_senses") or [r.get("russian", "")]:
                for t in terms(re.sub(r"\([^)]*\)", " ", s)) or ([s] if len(s.split()) <= 3 else []):
                    d.pair(head, t, upos, extra=r.get("russian", ""))
        out.note("{:,} pairs".format(d.n))


# ---------------------------------------------------------------- Kumyk (Living Dictionaries)
def _demojibake(s):
    if not isinstance(s, str) or not re.search(r"[ÐÑÃ]", s):
        return s
    b = bytearray()
    for ch in s:
        o = ord(ch)
        if o < 256:
            b.append(o)
        else:
            try:
                b += ch.encode("cp1252")
            except UnicodeEncodeError:
                b += ch.encode("utf-8")
    return b.decode("utf-8", errors="replace")


def _fix(o):
    if isinstance(o, dict):
        return {_demojibake(k): _fix(v) for k, v in o.items()}
    if isinstance(o, list):
        return [_fix(x) for x in o]
    return _demojibake(o)


def kumyk():
    with Output("livingdict-kum", layer=LAYER, description="Living Dictionaries: Kumyk-English (Cyrillic + Latin). "
                "Licence per dictionary not checked -> nc. Source text was mis-decoded (UTF-8 read as Latin-1) "
                "and is repaired here.") as out:
        path, rows = jsonl("web-dictionaries", "livingdictionaries", "kumyk", "entries.jsonl")
        if not os.path.exists(path):
            return out.note("not on disk")
        out.input(path)
        d = Dict(out, "kum", "en", "livingdictionaries:kumyk")
        for r in rows:
            r = _fix(r)
            head = clean(r.get("headword"))
            f, tags = r.get("fields") or {}, r.get("tags") or {}
            upos = pos_of((tags.get("Часть речи") or [""])[0], POS_RU)
            eid = "ld:" + r.get("id", head)
            d.entry("kum", head, upos, eid=eid, extra=r.get("url", ""))
            for lat in f.get("Latin") or []:
                out.add("forms", {"src_entry_id": eid, "form": clean(lat), "script": "Latn", "kind": "romanization"})
            dom = "; ".join(tags.get("Семантическое поле") or [])
            for k, en in enumerate(f.get("английский: Перевод") or [], 1):
                d.sense("{}:{}".format(eid, k), eid, en, "en")
                for t in terms(en) or [en]:
                    d.pair(head, t, upos, extra=dom)
        out.note("{:,} pairs".format(d.n))


# ---------------------------------------------------------------- Gagauz
def gagauz():
    with Output("gagauz-online", layer=LAYER, description="gagauz.online Gagauz-Russian dictionary. No licence -> nc.") as out:
        path, rows = jsonl("web-dictionaries", "gagauz-online", "entries.jsonl")
        if not os.path.exists(path):
            return out.note("not on disk")
        out.input(path)
        d = Dict(out, "gag", "ru", "gagauz-online")
        for r in rows:
            src, tr = clean(r.get("source")), r.get("translation") or ""
            rev = r.get("direction") == "ru-gag"
            for t in terms(tr) or ([tr] if len(tr.split()) <= 3 else []):
                if rev:
                    d.pair(src, t, reverse=True, extra=tr)
                else:
                    d.pair(src, t.lower() if t[:1].isupper() and t[1:].islower() else t, extra=tr)
            if r.get("definition") and not rev:
                eid = "gagauz:{}".format(r.get("entry_id"))
                d.entry("gag", src, eid=eid)
                d.sense(eid + ":1", eid, r["definition"], "gag")
        out.note("{:,} pairs".format(d.n))


# ---------------------------------------------------------------- Old Turkic (turk-tili)
TT_MEANING_LANG = {"en": "en", "ru": "ru", "de": "de"}


def turktili():
    with Output("turk-tili", layer=LAYER, description="turk-tili Old Turkic (runic) dictionary with meanings and "
                "modern cognates. No licence -> nc.") as out:
        path, rows = jsonl("web-dictionaries", "turk-tili", "entries.jsonl")
        if not os.path.exists(path):
            return out.note("not on disk")
        out.input(path)
        d = Dict(out, "otk", "en", "turk-tili")
        cpath, crows = tsv("web-dictionaries", "turk-tili", "cognates.tsv")
        cog = {}
        for c in crows:
            cog.setdefault(c["slug"], []).append(c)
        runic = {}
        for c in sum(cog.values(), []):
            runic.setdefault(c["slug"], c.get("runic", ""))
        nc = 0
        for r in rows:
            slug = r.get("slug")
            lemma = slug.split("-")[0] if re.search(r"-\d+$", slug or "") else slug
            eid = "turk-tili:" + slug
            d.entry("otk", lemma, eid=eid, extra=slug)
            if runic.get(slug):
                out.add("forms", {"src_entry_id": eid, "form": runic[slug], "script": "Orkh", "kind": "variant"})
            for code, tl in TT_MEANING_LANG.items():
                m = (r.get("meanings") or {}).get(code)
                if not m:
                    continue
                for k, line in enumerate([x for x in re.split(r"\n+", m) if x.strip()], 1):
                    line = re.sub(r"^\s*\d+\.\s*", "", line)
                    sid = "{}:{}".format(eid, k)
                    if tl == "en":
                        d.sense(sid, eid, line, "en")
                    for t in terms(line):
                        out.add("translations", {"src_lang": "otk", "src_lemma": lemma, "src_sense_id": sid,
                                                 "tgt_lang": tl, "tgt_lemma": clean(t), "relation": "equivalent",
                                                 "direction": "src->tgt", "evidence": "turk-tili:meaning", "extra": line})
                        d.n += 1
            out.add("cognates", {"set_id": "turk-tili:" + slug, "lang": "otk", "form": lemma, "concept": slug})
            for c in cog.get(slug, []):
                lang = WIKT.get(c.get("code"))
                if not lang or not c.get("form") or c.get("disappeared") == "True":
                    continue
                for form in re.split(r"[,/]", c["form"]):
                    form = clean(form)
                    if form.lower() in ("none", "-", "—", "?"):
                        continue
                    if not form:
                        continue
                    out.add("cognates", {"set_id": "turk-tili:" + slug, "lang": lang, "form": form, "concept": slug})
                    nc += 1
                    if c.get("meaning_shifted") != "True" and c.get("dialectal") != "True":
                        out.add("translations", {"src_lang": "otk", "src_lemma": lemma, "tgt_lang": lang,
                                                 "tgt_lemma": form, "relation": "equivalent", "direction": "both",
                                                 "evidence": "turk-tili:cognate"})
        if os.path.exists(cpath):
            out.input(cpath)
        out.note("{:,} meaning translations; {:,} modern cognate forms".format(d.n, nc))


# ---------------------------------------------------------------- StarLing Turkic etymology
STARLING_LANG = {"Old Turkic": "otk", "Turkish": "tur", "Tatar": "tat", "Uzbek": "uzb", "Uighur": "uig",
                 "Azerbaidzhan": "aze", "Turkmen": "tuk", "Kirghiz": "kir", "Kazakh": "kaz", "Noghai": "nog",
                 "Balkar": "krc", "Gagauz": "gag", "Karaim": "kdr", "Kumyk": "kum", "Bashkir": "bak",
                 "Khakassian": "kjh", "Shor": "cjs", "Oyrat": "alt", "Halaj": "klj", "Chuvash": "chv",
                 "Yakut": "sah", "Dolgan": "dlg", "Tuva": "tyv", "Tofalar": "kim", "Salar": "slr",
                 "Yellow Uighur": "ybe", "Karakalpak": "kaa", "Crimean Tatar": "crh", "Proto-Turkic": "trk-pro",
                 "Middle Turkic": "chg"}


def starling():
    with Output("starling-turcet", layer=LAYER, description="StarLing Turkic etymological database (turcet): "
                "Proto-Turkic sets with reflexes. No licence -> nc.") as out:
        import glob as _glob
        if _glob.glob(raw_path("dict-eval-github", "ulughann__tonga_unpacked", "*", "generators", "starling",
                               "data.json")):
            return out.note("skipped: the full turcet database is converted from the tonga repository "
                            "(gh-tonga-starling, converters.dictionaries.github_dicts)")
        path, rows = jsonl("web-dictionaries", "starlingdb", "records.jsonl")
        if not os.path.exists(path):
            return out.note("not on disk")
        out.input(path)
        n = sets = 0
        for r in rows:
            f = r.get("fields") or {}
            proto = clean(f.get("Proto-Turkic", "")).lstrip("*")
            if not proto:
                continue
            sets += 1
            sid = "starling:{}:{}".format(r.get("base", "").rsplit("/", 1)[-1], r.get("recno"))
            concept = f.get("Meaning", "")
            out.add("cognates", {"set_id": sid, "lang": "trk-pro", "form": "*" + proto, "concept": concept})
            for lang_name, forms in (r.get("forms") or {}).items():
                lang = STARLING_LANG.get(lang_name)
                if not lang:
                    continue
                for form in forms:
                    out.add("cognates", {"set_id": sid, "lang": lang, "form": form, "concept": concept})
                    n += 1
            for g, tl in ((f.get("Meaning"), "en"), (f.get("Russian meaning"), "ru")):
                for t in terms(g or ""):
                    out.add("translations", {"src_lang": "trk-pro", "src_lemma": "*" + proto, "tgt_lang": tl,
                                             "tgt_lemma": clean(t), "relation": "equivalent", "direction": "src->tgt",
                                             "evidence": "starling:meaning"})
        out.note("{:,} sets, {:,} reflexes".format(sets, n))


SOURCES = {"straughn-sah-en": straughn, "sozluk1-tuk-en": sozluk1, "ajapsozluk-tuk": ajap, "eng-kaz": engkaz,
           "uighurdictionary": uighurdict, "khakbooks-rus-kjh": khakbooks, "sostik-kjh": sostik,
           "karaim-multidict": karaim, "livingdict-kum": kumyk, "gagauz-online": gagauz, "turk-tili": turktili,
           "starling-turcet": starling}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--source", default="all", help=", ".join(SOURCES) + " or all")
    a = ap.parse_args(argv)
    for s in (list(SOURCES) if a.source == "all" else a.source.split(",")):
        SOURCES[s]()


if __name__ == "__main__":
    sys.exit(main())
