"""Dictionaries found in GitHub repositories (data/raw/dict-eval-github/<owner>__<repo>_unpacked/) -> unified tables.

    python3 -m converters.dictionaries.github_dicts                  # all repositories on disk
    python3 -m converters.dictionaries.github_dicts --source gh-tyv-rus

One output folder per repository (data/interim/<id>/):
  gh-tyv-rus          Agisight/tyv-rus             Tuvan-Russian (SQLite, HTML articles)        tyv->ru
  gh-lugat-crh        Leonidius20/Lugat            Crimean Tatar <-> Russian (SQLite FTS)       crh<->ru
  gh-izohli-uzb       jasurshukurov/izohli_lugat   Uzbek explanatory dictionary (O'TIL)          uzb senses
  gh-uyghur-chinese   gheyret/Uyghur-ChineseDictionary  Uyghur-Chinese (370k lines)             uig->zh
  gh-karakalpak       uz-itlife/karakalpak-dict    Karakalpak: kaa->en (sozlik), ru->kaa (sozlik, Turabaev),
                                                   kaa->ru (Baskakov 1958), core vocabulary, frequency list
  gh-kkru             yusdesign/kkru-dictionary    Kazakh-Russian phrasebook                     kaz<->ru
  gh-cagatay          wwardaww/cagatay-translation Chagatai / Old Turkic / Ottoman -> Turkish     CC BY-NC-SA -> nc
  gh-tonga-starling   ulughann/tonga               full StarLing Turkic etymology (2,017 sets)  cognates
  gh-wordlists        mirontoli/chuvash-dict, Agisight/tyv-rus   Chuvash and Tuvan headword lists -> attestations

Not converted: IncorexLLC/Tilchi (Kyrgyz-Russian; dictionary files are encrypted .tdb),
mirontoli/sv-cv (no word data in the repository).
The repositories' own licences cover their code; the word data mostly comes from printed dictionaries,
so everything stays in the eval (internal) layer except Chagatai (CC BY-NC-SA 4.0 -> nc).
"""
import argparse
import glob
import html
import json
import os
import re
import sqlite3
import sys

from ..common.io import Output, raw_path
from ..common.text import script_of, normalize
from .web_dicts import Dict, clean, terms, pos_of, POS_EN, POS_RU, STARLING_LANG

LAYER = "nc"   # no licence / unclear: NC add-on
TAG = re.compile(r"<[^>]+>")


def repo(name):
    """Path of the unpacked repository folder (<owner>__<repo>_unpacked/<repo>-<sha>/)."""
    hits = glob.glob(raw_path("dict-eval-github", name + "_unpacked", "*"))
    hits = [h for h in hits if os.path.isdir(h)]
    return hits[0] if hits else None


def strip_tags(s):
    return re.sub(r"\s+", " ", html.unescape(TAG.sub(" ", s or ""))).strip()


def decap(w, lang=""):
    """'Boyacı' -> 'boyacı', 'Isınmak' -> 'ısınmak' (Turkish I); keeps names and acronyms ('ООН', 'Ankara')."""
    if len(w) > 1 and w[0].isupper() and w[1:] == w[1:].lower() and " " not in w.strip() or (
            len(w) > 1 and w[0].isupper() and w[1:].islower() and len(w.split()) > 1):
        first = w[0]
        if lang in ("tur", "aze", "crh", "gag", "tuk", "kaa"):
            first = {"I": "ı", "İ": "i"}.get(first, first.lower())
        else:
            first = first.lower()
        return first + w[1:]
    return w


def sqlite_ro(path):
    return sqlite3.connect("file:{}?mode=ro".format(path), uri=True)


def attest(out, lang, word, kind="lemma", freq="", upos="", extra=""):
    out.add("attestations", {"lang": lang, "word": word, "word_norm": normalize(word, lang), "kind": kind,
                             "upos": upos, "freq": freq, "extra": extra})


# ---------------------------------------------------------------- Tuvan-Russian
TYV_EXAMPLE = re.compile(r'<font color="#8A2BE2">(.*?)</font>\s*<font color="#808080">(.*?)</font>', re.S)
TYV_XREF = re.compile(r'<font color="#808080"><font color="#FF6347">.*?</font></font>\s*'
                      r'(?:\S*\s*\(?\s*<font color="#808080"><font color="#FF6347">.*?</font></font>\s*)?'
                      r'(?:<i><font color="#0099BB">.*?</font></i>\)?)?', re.S)
TYV_POS = re.compile(r'<i><font color="#00FF99">(.*?)</font></i>|<font color="#4682B4"><i>(.*?)</i></font>', re.S)
TYV_STEM = re.compile(r'<font color="#A52A2A">.*?</font>', re.S)


def tyv_rus():
    path = None
    r = repo("Agisight__tyv-rus")
    if r:
        hits = glob.glob(os.path.join(r, "**", "tyv_rus_dict.db"), recursive=True)
        path = hits[0] if hits else None
    with Output("gh-tyv-rus", layer=LAYER, description="Tuvan-Russian dictionary from github.com/Agisight/tyv-rus "
                "(MIT for the app; word data from a printed dictionary -> nc).") as out:
        if not path:
            return out.note("not on disk")
        out.input(path)
        d = Dict(out, "tyv", "ru", "gh:tyv-rus")
        nex = 0
        for word, art in sqlite_ro(path).execute("select word_phrase, html_text from dictionary"):
            word = clean(word)
            if not word or not art:
                continue
            examples = [(strip_tags(a), strip_tags(b)) for a, b in TYV_EXAMPLE.findall(art)]
            body = TYV_EXAMPLE.sub(" ", art)
            pos = [strip_tags(a or b) for a, b in TYV_POS.findall(body)]
            body = TYV_STEM.sub(" ", TYV_XREF.sub(" ", body))
            body = TYV_POS.sub(" ", body)
            upos = pos_of(pos[0], POS_RU) if pos else "X"
            eid = "tyv-rus:" + word
            d.entry("tyv", word, upos, src_pos=", ".join(pos), eid=eid)
            k = 0
            for line in re.split(r"</br>|<br\s*/?>", body):
                line = strip_tags(line).replace("||", ";")
                line = re.sub(r"^(?:[ⅠⅡⅢⅣⅤⅥ]+\s*)?(?:\d+[.)]\s*)?", "", line).strip()
                if not line or re.fullmatch(r"[ⅠⅡⅢⅣⅤⅥIVX\s]+", line):
                    continue
                k += 1
                d.sense("{}:{}".format(eid, k), eid, line, "ru",
                        examples=" | ".join("{} = {}".format(a, b) for a, b in examples[:5]) if k == 1 else "")
                for t in terms(re.sub(r"\([^)]*\)", " ", line)):
                    d.pair(word, t, upos, sense_id="{}:{}".format(eid, k), extra=line)
            nex += len(examples)
        out.note("{:,} pairs; {:,} example sentence pairs kept in senses.examples".format(d.n, nex))


# ---------------------------------------------------------------- Crimean Tatar <-> Russian (Lugat)
def lugat():
    r = repo("Leonidius20__Lugat")
    path = os.path.join(r, "app", "src", "main", "assets", "dictionary.db") if r else ""
    with Output("gh-lugat-crh", layer=LAYER, description="Crimean Tatar-Russian and Russian-Crimean Tatar dictionaries "
                "from github.com/Leonidius20/Lugat (GPL-3.0 app; printed-dictionary data -> nc).") as out:
        if not os.path.exists(path):
            return out.note("not on disk")
        out.input(path)
        d = Dict(out, "crh", "ru", "gh:lugat")
        for cyr, lat, tr, lang in sqlite_ro(path).execute(
                "select c0word_cyrillic, c1word_latin, c2translation, c3language from words_content"):
            if not cyr or not tr:
                continue
            senses = []
            for seg in re.split(r"<br\s*/?>", tr):
                if " - " in seg or " – " in seg:        # example 'phrase - translation'
                    continue
                seg = re.sub(r"<i>.*?</i>", " ", seg)   # labels (прот., см., ср. ...)
                seg = strip_tags(re.sub(r"^\s*\d+\)\s*", "", seg))
                if seg:
                    senses.append(seg)
            if lang == 0:            # crh (Cyrillic + Latin) -> ru
                head_lat, head_cyr = clean(lat), clean(cyr)
                head = head_lat or head_cyr
                eid = "lugat:crh:" + head
                d.entry("crh", head, eid=eid)
                if head_lat and head_cyr:
                    out.add("forms", {"src_entry_id": eid, "form": head_cyr, "script": "Cyrl", "kind": "alternative"})
                if "см." in tr[:40] and not senses:
                    continue
                for s in senses:
                    for t in terms(re.sub(r"\([^)]*\)", " ", s)):
                        d.pair(head, t, extra=s)
            else:                    # ru -> crh (Latin)
                for s in senses:
                    for t in terms(re.sub(r"\([^)]*\)", " ", s)):
                        d.pair(clean(cyr), t, reverse=True, extra=s)
        out.note("{:,} pairs (crh in Latin script, Cyrillic spellings as forms)".format(d.n))


# ---------------------------------------------------------------- Uzbek explanatory dictionary
UZ_POS = {"ot": "NOUN", "sft": "ADJ", "f": "VERB", "rvsh": "ADV", "rv": "ADV", "son": "NUM", "olm": "PRON",
          "bog'": "CCONJ", "yukl": "PART", "ko'm": "ADP", "und": "INTJ", "mod": "X", "s.t": "X"}


def izohli():
    r = repo("jasurshukurov__izohli_lugat")
    path = os.path.join(r, "app", "src", "main", "assets", "dictionary.sqlite") if r else ""
    with Output("gh-izohli-uzb", layer=LAYER, description="Uzbek explanatory dictionary (O'zbek tilining izohli "
                "lug'ati, OCR) from github.com/jasurshukurov/izohli_lugat. Copyrighted print, no licence stated -> nc.") as out:
        if not os.path.exists(path):
            return out.note("not on disk")
        out.input(path)
        n = 0
        for i, word, text in sqlite_ro(path).execute("select id, latin, latin_def from izohli"):
            word = clean(word)
            if i == 1 or not word or not text:
                continue
            text = re.sub(r"\x0c.*?\n\s*\n", " ", text, flags=re.S)     # page headers from the OCR
            text = re.sub(r"\s+", " ", text).strip()
            m = re.match(r"^(\d+\s+)?([a-z'.]{1,6})\.\s", text)
            upos = UZ_POS.get(m.group(2).rstrip("."), "X") if m else "X"
            eid = "izohli:{}".format(i)
            out.add("entries", {"src_entry_id": eid, "lang": "uzb", "script": "Latn", "lemma": word,
                                "lemma_norm": normalize(word, "uzb"), "upos": upos,
                                "src_pos": m.group(2) if m else "", "quality": "silver"})
            out.add("forms", {"src_entry_id": eid, "form": word, "script": "Latn", "kind": "canonical"})
            for k, s in enumerate([x for x in re.split(r"(?:^|\s)\d{1,2}\s(?=[A-ZО'O‘])", text) if x.strip()][:12], 1):
                out.add("senses", {"src_sense_id": "{}:{}".format(eid, k), "src_entry_id": eid, "gloss": s[:1500],
                                   "gloss_lang": "uzb"})
            n += 1
        out.note("{:,} Uzbek headwords with definitions".format(n))


# ---------------------------------------------------------------- Uyghur-Chinese
HAN = re.compile(r"[㐀-鿿豈-﫿]+(?:[㐀-鿿豈-﫿·]*)")


def uyghur_chinese():
    r = repo("gheyret__Uyghur-ChineseDictionary")
    with Output("gh-uyghur-chinese", layer=LAYER, description="Uyghur-Chinese dictionary (370k entries) from "
                "github.com/gheyret/Uyghur-ChineseDictionary. No licence -> nc.") as out:
        if not r:
            return out.note("not on disk")
        d = Dict(out, "uig", "zh", "gh:uyghur-chinese")
        for path in sorted(glob.glob(os.path.join(r, "*"))):
            if path.endswith(".md") or os.path.isdir(path):
                continue
            out.input(path)
            with open(path, encoding="utf-8-sig", errors="replace") as f:
                for line in f:
                    p = line.rstrip("\n").split("\t")
                    if len(p) < 2 or script_of(p[0]) != "Arab":
                        continue
                    ugs = [clean(x) for x in re.split(r"[،,]", re.sub(r"\([^)]*\)", " ", p[0])) if clean(x)]
                    zh = p[1].replace("\\n", " ")
                    zh = re.sub(r"[（(【\[][^）)】\]]*[）)】\]]", " ", zh)
                    for seg in re.split(r"[；;，,]", zh):
                        m = HAN.search(seg)
                        if m and len(m.group(0)) <= 8:
                            for ug in ugs:
                                d.pair(ug, m.group(0), extra=p[1][:200])
        out.note("{:,} Uyghur-Chinese pairs (Chinese headwords only, pinyin dropped)".format(d.n))


# ---------------------------------------------------------------- Karakalpak
def _first_clause_terms(text):
    """Terms from the start of an article, before the first example (<b>...</b>) or ';' with a sentence."""
    text = re.sub(r"<i>.*?</i>", " ", text)
    text = text.split("<b>")[0] if not text.lstrip().startswith("<b>") else re.sub(r"<b>\s*\d+\.\s*</b>", " ", text).split("<b>")[0]
    text = strip_tags(re.sub(r"\([^)]*\)", " ", text))
    text = re.sub(r"^\s*(?:[IVX]+\s+)?\d+[.)]?\s*", "", text)
    return terms(text)


def karakalpak():
    r = repo("uz-itlife__karakalpak-dict")
    with Output("gh-karakalpak", layer=LAYER, description="Karakalpak dictionaries from "
                "github.com/uz-itlife/karakalpak-dict (MIT app): sozlik.com kaa-en and ru-kaa, Baskakov 1958 "
                "kaa-ru, Turabaev 2010 ru-kaa (OCR, noisy), core vocabulary, frequency list. Print sources, no licence stated -> nc.") as out:
        if not r:
            return out.note("not on disk")
        pub = os.path.join(r, "public")
        en = Dict(out, "kaa", "en", "gh:karakalpak:sozlik-en")
        ru = Dict(out, "kaa", "ru", "gh:karakalpak:sozlik-ru")
        bas = Dict(out, "kaa", "ru", "gh:karakalpak:baskakov")
        tur = Dict(out, "kaa", "ru", "gh:karakalpak:turabaev")
        base = Dict(out, "kaa", "ru", "gh:karakalpak:core")
        db = os.path.join(pub, "sozlik.db")
        if os.path.exists(db):
            out.input(db)
            for typ, word, tr in sqlite_ro(db).execute("select type, word, translation from dictionary"):
                if not word or not tr:
                    continue
                m = re.match(r"\s*<i>([^<]*)</i>", tr)
                if typ == 1:
                    upos = pos_of(m.group(1)) if m else "X"
                    for t in _first_clause_terms(tr):
                        en.pair(clean(word), t, upos, extra=strip_tags(tr)[:300])
                else:
                    upos = pos_of(m.group(1), POS_RU) if m else "X"
                    for chunk in re.split(r"<b>\d+\.</b>", tr)[:8]:
                        for t in _first_clause_terms(chunk):
                            ru.pair(clean(word).lower(), t, upos, reverse=True, extra=strip_tags(chunk)[:300])
        p = os.path.join(pub, "kk_baskakov_clean.json")
        if os.path.exists(p):
            out.input(p)
            for e in json.load(open(p, encoding="utf-8")):
                for t in terms(re.sub(r"\([^)]*\)", " ", (e.get("ru") or "").split(";")[0])):
                    bas.pair(clean(e.get("kk")), t, extra=e.get("ru", "")[:300])
        p = os.path.join(pub, "turabaev_full_ru_kk.json")
        if os.path.exists(p):
            out.input(p)
            for e in json.load(open(p, encoding="utf-8")).get("words", []):
                head = clean(e.get("ru") or "").lower()
                kk = (e.get("kk") or "").strip()
                if not re.fullmatch(r"[а-яё\- ]{2,40}", head) or not kk or kk.startswith("-"):
                    continue
                kk = re.sub(r"\([^)]*\)", " ", kk.split(";")[0])
                kk = re.sub(r"^\s*\d+\.\s*", "", kk)
                if re.search(r"\b(сущ|прил|глаг|нареч)\b", kk):
                    continue
                for t in terms(kk):
                    tur.pair(head, t, reverse=True, extra=e.get("kk", "")[:300])
        p = os.path.join(pub, "kk_base.json")
        if os.path.exists(p):
            out.input(p)
            for e in json.load(open(p, encoding="utf-8")).get("words", []):
                head = clean(e.get("kk") or "").lower()
                upos = {"существительное": "NOUN", "глагол": "VERB", "прилагательное": "ADJ",
                        "наречие": "ADV", "числительное": "NUM", "местоимение": "PRON"}.get(e.get("pos_ru"), "X")
                eid = "kaa-core:{}".format(e.get("id"))
                base.entry("kaa", head, upos, eid=eid)
                if e.get("lat"):
                    out.add("forms", {"src_entry_id": eid, "form": e["lat"], "script": "Latn", "kind": "alternative"})
                base.sense(eid + ":1", eid, e.get("definition_kk", ""), "kaa",
                           examples=" | ".join("{} = {}".format(x.get("kk"), x.get("ru")) for x in e.get("examples") or []))
                for t in terms(e.get("ru", "")) or [e.get("ru", "")]:
                    base.pair(head, t, upos)
                for s in e.get("synonyms_kk") or []:
                    out.add("relations", {"src_id": "kaa:" + head, "relation": "synonym", "tgt_id": "kaa:" + s})
                for s in e.get("antonyms_kk") or []:
                    out.add("relations", {"src_id": "kaa:" + head, "relation": "antonym", "tgt_id": "kaa:" + s})
        p = os.path.join(r, "api", "_lib", "qq", "data", "words.txt")
        n_att = 0
        if os.path.exists(p):
            out.input(p)
            with open(p, encoding="utf-8") as f:
                for line in f:
                    w, _, c = line.rstrip("\n").partition("\t")
                    if w:
                        attest(out, "kaa", w, kind="form", freq=c)
                        n_att += 1
        out.note("pairs: kaa-en {:,}, ru-kaa (sozlik) {:,}, kaa-ru Baskakov {:,}, ru-kaa Turabaev (OCR, bronze) {:,}, "
                 "core {:,}; {:,} frequency-list forms (Latin script)".format(en.n, ru.n, bas.n, tur.n, base.n, n_att))


# ---------------------------------------------------------------- Kazakh-Russian phrasebook
def kkru():
    r = repo("yusdesign__kkru-dictionary")
    path = os.path.join(r, "data", "dictionary.json") if r else ""
    with Output("gh-kkru", layer=LAYER, description="Kazakh-Russian phrasebook from github.com/yusdesign/kkru-dictionary "
                "(MIT).") as out:
        if not os.path.exists(path):
            return out.note("not on disk")
        out.input(path)
        d = Dict(out, "kaz", "ru", "gh:kkru")
        for e in json.load(open(path, encoding="utf-8")).get("entries", []):
            kk, ru = clean(e.get("kk")), clean(e.get("ru"))
            if kk and ru and len(kk.split()) <= 4 and len(ru.split()) <= 4:
                d.pair(decap(kk, "kaz"), decap(ru, "ru"), extra=e.get("category", ""))
        out.note("{:,} pairs (phrases of up to 4 words)".format(d.n))


# ---------------------------------------------------------------- Chagatai / Old Turkic / Ottoman -> Turkish
CAG_FILES = (("lexicon-tr-chg.min.json", "chg"), ("lexicon-tr-otk.min.json", "otk"), ("lexicon-tr-ota.min.json", "ota"))
CAG_POS = {"n": "NOUN", "v": "VERB", "adj": "ADJ", "adv": "ADV", "pron": "PRON", "num": "NUM", "postp": "ADP",
           "conj": "CCONJ", "intj": "INTJ", "part": "PART", "pn": "PROPN", "u": "X"}


def cagatay():
    r = repo("wwardaww__cagatay-translation")
    with Output("gh-cagatay", layer="nc", description="Chagatai, Old Turkic and Ottoman lexicons with Turkish glosses "
                "from github.com/wwardaww/cagatay-translation. Data licence CC BY-NC-SA 4.0 -> nc layer.") as out:
        if not r:
            return out.note("not on disk")
        for name, lang in CAG_FILES:
            path = os.path.join(r, "data", name)
            if not os.path.exists(path):
                continue
            out.input(path)
            data = json.load(open(path, encoding="utf-8"))
            d = Dict(out, lang, "tur", "gh:cagatay:" + lang)
            for i, e in enumerate(data.get("e", [])):
                if len(e) < 4:
                    continue
                lat, orig, pos, gloss = e[0], e[1], e[2], e[3]
                freq = e[4] if len(e) > 4 else ""
                upos = CAG_POS.get(pos, "X")
                eid = "cagatay:{}:{}".format(lang, i)
                d.entry(lang, clean(lat), upos, src_pos=pos, eid=eid, extra={"attestations": freq})
                if orig:
                    out.add("forms", {"src_entry_id": eid, "form": orig, "script": script_of(orig), "kind": "variant"})
                d.sense(eid + ":1", eid, gloss, "tur")
                for t in terms(re.sub(r"\([^)]*\)", " ", gloss.rstrip("…"))):
                    d.pair(clean(lat), decap(t, "tur"), upos, sense_id=eid + ":1")
            out.note("{} ({}): {:,} entries, {:,} pairs to Turkish".format(name, lang, len(data.get("e", [])), d.n))


# ---------------------------------------------------------------- full StarLing Turkic etymology (tonga)
def _reflexes(raw):
    """'ab (Orkh.), av (OUygh.)' / 'aw, dial. ō' -> ['ab', 'av'] / ['aw', 'ō']"""
    raw = re.sub(r"\([^)]*\)", " ", raw or "")
    out = []
    for p in re.split(r"[,;/~]", raw):
        p = re.sub(r"\b(?:dial|arch|obs|lit|cf|also|rare|poet)\.\s*", "", p).strip(" .?*")
        p = re.sub(r"\s+\d+$", "", p)
        if p and len(p) <= 40 and not re.search(r"[A-Z]{2,}|\d{2,}", p):
            out.append(p)
    return out


def tonga_starling():
    r = repo("ulughann__tonga")
    path = os.path.join(r, "generators", "starling", "data.json") if r else ""
    with Output("gh-tonga-starling", layer=LAYER, description="StarLing Turkic etymological database (turcet, 2,017 "
                "Proto-Turkic sets with reflexes in ~30 languages), as bundled in github.com/ulughann/tonga. "
                "StarLing gives no licence -> nc.") as out:
        if not os.path.exists(path):
            return out.note("not on disk")
        out.input(path)
        n = 0
        data = json.load(open(path, encoding="utf-8"))
        for i, rec in enumerate(data, 1):
            rec = {k.strip(): (v or "").strip() for k, v in rec.items() if isinstance(v, str)}
            proto = rec.get("Proto-Turkic", "").lstrip("*").strip()
            if not proto:
                continue
            sid = "starling:turcet:{}".format(i)
            meaning = rec.get("Meaning", "")
            out.add("cognates", {"set_id": sid, "lang": "trk-pro", "form": "*" + proto, "concept": meaning})
            for name, raw in rec.items():
                lang = STARLING_LANG.get(name)
                if not lang or lang == "trk-pro":
                    continue
                for form in _reflexes(raw):
                    out.add("cognates", {"set_id": sid, "lang": lang, "form": form, "concept": meaning})
                    n += 1
            for g, tl in ((meaning, "en"), (rec.get("Russian meaning", ""), "ru")):
                for t in terms(re.sub(r"\b\d+\s*", "; ", g)):
                    out.add("translations", {"src_lang": "trk-pro", "src_lemma": "*" + proto, "tgt_lang": tl,
                                             "tgt_lemma": clean(t), "relation": "equivalent",
                                             "direction": "src->tgt", "evidence": "starling:meaning"})
        out.note("{:,} sets, {:,} reflexes".format(len(data), n))


# ---------------------------------------------------------------- headword lists -> attestations
def wordlists():
    with Output("gh-wordlists", layer=LAYER, description="Headword lists from GitHub dictionary apps: Chuvash "
                "(mirontoli/chuvash-dict) and Tuvan (Agisight/tyv-rus) -> attestations.") as out:
        for name, lang, rel in (("mirontoli__chuvash-dict", "chv", "WindowsStore/ChuvashDict/words/words.csv"),
                                ("Agisight__tyv-rus", "tyv", "words.txt")):
            r = repo(name)
            path = os.path.join(r, rel) if r else ""
            if not os.path.exists(path):
                out.note(name + ": not on disk")
                continue
            out.input(path)
            seen = set()
            with open(path, encoding="utf-8-sig", errors="replace") as f:
                for line in f:
                    w = line.strip().split(";")[0].split(",")[0].strip()
                    if w and w not in seen and re.search(r"[^\W\d_]", w):
                        seen.add(w)
                        attest(out, lang, w, extra=name)
            out.note("{}: {:,} headwords".format(name, len(seen)))


SOURCES = {"gh-tyv-rus": tyv_rus, "gh-lugat-crh": lugat, "gh-izohli-uzb": izohli, "gh-uyghur-chinese": uyghur_chinese,
           "gh-karakalpak": karakalpak, "gh-kkru": kkru, "gh-cagatay": cagatay, "gh-tonga-starling": tonga_starling,
           "gh-wordlists": wordlists}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--source", default="all", help=", ".join(SOURCES) + " or all")
    a = ap.parse_args(argv)
    for s in (list(SOURCES) if a.source == "all" else a.source.split(",")):
        SOURCES[s]()


if __name__ == "__main__":
    sys.exit(main())
