"""Turkic-language Wiktionaries (raw wikitext dumps) -> unified tables.

    python3 -m converters.wiktionary.native            # az, uz, ky, kk, tt, tk, ug, kaa
    python3 -m converters.wiktionary.native --wiki uz

Input:  data/raw/wiktionary-native/<w>wiktionary/<w>wiktionary-latest-pages-articles.xml.bz2
Output: data/interim/wiktionary-native/ entries, senses, translations      layer core, quality bronze

wiktextract has no parsers for these editions, so this converter is deliberately simple and generic:
  headwords      main-namespace pages that carry the edition's own-language marker or a translation section
  POS            from the edition's POS headers/templates where known (kk, tk, tt, ug), else X
  definitions    lines starting with '#' (markup stripped) -> senses in the edition's language
  translations   three template patterns found in these editions:
                   positional   {{t|en|water}} {{t+|..}} {{trad|..}} {{çevir|..}} {{ter|..}} {{перевод|..}}
                   named        {{Tarjimalar|ru=..}} {{Тәрҗемәләр|sense|en=[[..]]}} {{кот-блок|sense|de=..}}
                   list lines   *{{en}}: [[water]], [[aqua]]
                 Targets: Turkic languages + en, ru, de, fr. Turkic targets on the same page are also paired
                 with each other (evidence 'native-pivot'; page level, so noisier than Wiktionary boxes).
Check REPORT.md per wiki before relying on an edition: coverage differs a lot between them.
"""
import argparse
import bz2
import html
import itertools
import os
import re
import sys
import xml.etree.ElementTree as ET

from ..common.io import Output, raw_path
import collections

from ..common.langs import WIKT, TURKIC, BY_CODE
from ..common.text import script_of, normalize

WIKIS = ["az", "uz", "ky", "kk", "tt", "tk", "ug", "kaa"]
PIVOTS = {"en", "ru", "de", "fr"}
OWN_MARKERS = {
    "uz": ["{{-uz-}}", "Maʼnoviy xususiyatlari", "Morfologik va sintaktik"],
    "az": ["{{Dil|az", "{{Dil|Azərbaycan", "{{-az-}}", "==Azərbaycan dili==", "|Azərbaycan dili}}"],
    "ky": ["{{-ky-}}"],
    "kk": ["{{Зат есім", "{{Сын есім", "Қазақша", "===Зат есім", "===Zat esim", "===Етістік", "===Etistik"],
    "tt": ["{{АК", "Субстантив", "{{tt-", "Төрләнеш"],
    "tk": ["Türkmençe"],
    "ug": ["{{-ug-}}", "سۆز|ug"],
    "kaa": ["{{-kaa-}}", "Leksikalıq mánileri"],
}
POS_MARKERS = {
    "az": [("Söztipi|İsim|", "NOUN"), ("Söztipi|Fel|", "VERB"), ("Söztipi|Sifət|", "ADJ"), ("Söztipi|Zərf|", "ADV"),
           ("Söztipi|Say|", "NUM"), ("===İsim===", "NOUN"), ("===Fel===", "VERB"), ("===Sifət===", "ADJ")],
    "kk": [("Зат есім", "NOUN"), ("Zat esim", "NOUN"), ("Сын есім", "ADJ"), ("Sın esim", "ADJ"),
           ("Етістік", "VERB"), ("Etistik", "VERB"), ("Үстеу", "ADV"), ("Üstew", "ADV"), ("Сан есім", "NUM")],
    "tk": [("Söztopary|At|Türkmençe", "NOUN"), ("Söztopary|Işlik|Türkmençe", "VERB"),
           ("Söztopary|Sypat|Türkmençe", "ADJ"), ("Söztopary|Hal|Türkmençe", "ADV"), ("Söztopary|San|Türkmençe", "NUM")],
    "tt": [("Субстантив", "NOUN"), ("Фигыль", "VERB"), ("Сыйфат", "ADJ"), ("Рәвеш", "ADV")],
    "ug": [("سۆز|ug|ئىسىم", "NOUN"), ("سۆز|ug|پېئىل", "VERB"), ("سۆز|ug|سۈپەت", "ADJ")],
}
POSITIONAL = {"t", "t+", "t-", "trad", "trad-", "çevir", "ter", "перевод", "tr", "trans"}
NAMED = {"Tarjimalar", "Тәрҗемәләр", "кот-блок", "Терджимелер", "Аудармасы", "перев-блок"}
LANG_KEY = re.compile(r"^[a-z]{2,3}(-[a-z]{2,4})?$")
TEMPLATE = re.compile(r"\{\{([^{}|]+)\|([^{}]*)\}\}")
LIST_LINE = re.compile(r"^\*+\s*\{\{([a-z]{2,3})\}\}\s*:\s*(.+)$")
LINK = re.compile(r"\[\[([^\]|#]+)(?:[|#][^\]]*)?\]\]")
MARKUP = re.compile(r"\{\{[^{}]*\}\}|'''?|<[^>]+>|\[\[(?:[^\]|]*\|)?([^\]]*)\]\]")
NS = "{http://www.mediawiki.org/xml/export-0.11/}"
# language-section markers: {{-uz-}}, {{Dil|fr}}, {{Dil|Türkmençe}}, =={{ru}}==, {{тіл|..}}
LANG_MARK = [re.compile(r"\{\{-([a-z]{2,3})-\}\}"), re.compile(r"\{\{Dil\|([^}|]+)"),
             re.compile(r"^==\s*\{\{([a-z]{2,3})\}\}\s*==", re.M), re.compile(r"\{\{(?:тіл|тил)\|([a-z]{2,3})")]
OWN_NAMES = {"tk": {"tk", "Türkmençe", "türkmençe"},
             "az": {"az", "Azərbaycan", "Azərbaycan dili", "azərbaycanca", "Azərbaycanca"}}
PIVOT_SCRIPT = {"en": "Latn", "de": "Latn", "fr": "Latn", "ru": "Cyrl"}
# Kazakh Wiktionary also describes words of other languages without saying so: titles in Latin script, and a few in
# Cyrillic, which are Russian unless they are in KAZ_CYR_KEEP
KAZ_CYR_FOREIGN_LOWER = set("""атомный|близкий|вода|воскресенье|заглавная страница|лицо|новый|нав|подсластитель|преимущества|преференции|
разум|свекла сахарная|сильфонные|слово|соловей|трубкозуб|трусливость|трусость|ускорение|хороший|хүрм|чуулган|якшанбе|халвһ""".replace("\n", "").split("|"))
KAZ_CYR_KEEP = set("""Абхазия Республикасы|Ағзалардың бейімделгіштігі|Асхаб Махмұд әл-Қадр|Махмұд әл-Қадір|Дүйсенбі|Жіңішке|
Географиялық түр түзілу|Бұл|Керіш|Макроэволюция|Микроэволюция|Органикалық бейімделушілік|Оңтүстік-Батыс Азия|Солтүстік Азия|Солтүстік Кипр|
Табиғи сұрыпталу|Тіршілік үшін күрес|Түр түзілу|Түрлердің көптүрлілігі|Экологиялық түр түзілу|Элементарлы эволюция факторлары|
Элементарлы эволюциялық құбылыс|Төмен|Жибути|Хондурас""".replace("\n", "").split("|"))
BOILERPLATE_MIN_TITLES = 30   # same (lang, word) as translation of >= 30 different pages = template default


def foreign_title(title, script):
    if script == "Latn":
        return not (re.search("['ʼ’]", title) and not re.search("^[A-ZÉ]|[dD]['ʼ’]", title))
    return title in KAZ_CYR_FOREIGN_LOWER or bool(re.match("[А-ЯӘІҢҒҮҰҚӨҺҶҲЁ]", title)) and title not in KAZ_CYR_KEEP


def clean_word(s):
    s = LINK.sub(r"\1", s)
    s = re.sub(r"\{\{[^{}]*\}\}|'''?|<[^>]+>", "", s)
    s = s.split(",")[0].split(";")[0].strip(" *:[]")
    return s if 0 < len(s) <= 60 else ""


def strip_markup(s):
    prev = None
    while prev != s:
        prev, s = s, MARKUP.sub(lambda m: m.group(1) or "", s)
    return re.sub(r"\s+", " ", s).strip(" #:*")


def translations_in(text):
    out = []
    for m in TEMPLATE.finditer(text):
        name, args = m.group(1).strip(), m.group(2)
        parts = [a.strip() for a in args.split("|")]
        if name in POSITIONAL and len(parts) >= 2 and LANG_KEY.match(parts[0]):
            w = clean_word(parts[1])
            if w:
                out.append((parts[0], w))
    for m in re.finditer(r"\{\{(" + "|".join(map(re.escape, NAMED)) + r")\b(.*?)\n\}\}", text, re.S):
        for line in m.group(2).split("\n"):
            kv = re.match(r"^\s*\|\s*([a-z]{2,3})\s*=\s*(.+)$", line)
            if kv:
                inner = re.findall(r"\{\{t\+?\|[a-z-]+\|([^|}]+)", kv.group(2))
                words = inner or LINK.findall(kv.group(2)) or [kv.group(2)]
                for w in words[:4]:
                    w = clean_word(w)
                    if w:
                        out.append((kv.group(1), w))
    for line in text.split("\n"):
        lm = LIST_LINE.match(line.strip())
        if lm:
            for w in (LINK.findall(lm.group(2)) or [])[:4]:
                w = clean_word(w)
                if w:
                    out.append((lm.group(1), w))
    return out


def pages(path):
    with bz2.open(path, "rb") as fh:
        title = ns = None
        for ev, el in ET.iterparse(fh, events=("end",)):
            tag = el.tag.split("}")[-1]
            if tag == "title":
                title = el.text
            elif tag == "ns":
                ns = el.text
            elif tag == "page":
                rev = el.find(NS + "revision")
                txt = rev.find(NS + "text").text if rev is not None and rev.find(NS + "text") is not None else ""
                redirect = el.find(NS + "redirect") is not None
                yield title, ns, redirect, html.unescape(txt or "")
                el.clear()


def convert_wiki(out, w):
    path = raw_path("wiktionary-native", "{0}wiktionary".format(w), "{0}wiktionary-latest-pages-articles.xml.bz2".format(w))
    if not os.path.exists(path):
        out.note("{}: dump not found".format(w))
        return
    out.input(path)
    lang = WIKT.get(w, w)
    scripts = set((BY_CODE.get(lang) or {}).get("scripts") or [])
    own_names = OWN_NAMES.get(w, {w})
    n_head = n_tr = 0
    buffered = []
    for title, ns, redirect, text in pages(path):
        if ns != "0" or redirect or not title or not text:
            continue
        marks = {m for rx in LANG_MARK for m in rx.findall(text)}
        if marks and not (marks & own_names):
            out.drop("{}: page about a word of another language".format(w))
            continue
        script = script_of(title)
        if script and scripts and script not in scripts:
            out.drop("{}: title in a script the language does not use".format(w))
            continue
        if w == "kk" and foreign_title(title, script):
            out.drop("kk: title of another language")
            continue
        trs = [(WIKT.get(c, c), word) for c, word in translations_in(text)]
        trs = [(l, wd) for l, wd in trs if (l in TURKIC or l in PIVOTS) and wd != title
               and (l not in PIVOT_SCRIPT or script_of(wd) == PIVOT_SCRIPT[l])
               and (l not in TURKIC or not BY_CODE[l].get("scripts") or script_of(wd) in BY_CODE[l]["scripts"])]
        own = bool(marks & own_names) or any(mk in text for mk in OWN_MARKERS.get(w, []))
        if not own and not trs:
            out.drop("{}: page without own-language marker or translations".format(w))
            continue
        upos = "X"
        for mk, u in POS_MARKERS.get(w, []):
            if mk in text:
                upos = u
                break
        eid = "native-{}:{}".format(w, title)
        out.add("entries", {"src_entry_id": eid, "lang": lang, "script": script, "lemma": title,
                            "lemma_norm": normalize(title, lang), "upos": upos, "quality": "bronze",
                            "extra": {"wiki": w + "wiktionary"}})
        n_head += 1
        k = 0
        for line in text.split("\n"):
            if line.startswith("#") and not line.startswith(("#:", "#*", "##:", "#REDIRECT", "#перенаправление")):
                g = strip_markup(line)
                if len(g) > 1:
                    k += 1
                    out.add("senses", {"src_sense_id": "{}#s{}".format(eid, k), "src_entry_id": eid, "gloss": g[:500],
                                       "gloss_lang": lang})
        buffered.append((title, upos, eid, sorted(set(trs))))
    # drop template defaults: the same target word given for many unrelated pages
    freq = collections.Counter(t for _, _, _, trs in buffered for t in trs)
    boiler = {t for t, c in freq.items() if c >= BOILERPLATE_MIN_TITLES}
    if boiler:
        out.note("{}: {} target words dropped as template boilerplate, e.g. {}".format(
            w, len(boiler), ", ".join("{}:{}".format(*t) for t in sorted(boiler, key=lambda t: -freq[t])[:8])))
    for title, upos, eid, trs in buffered:
        good = [t for t in trs if t not in boiler]
        out.drop("{}: boilerplate translation".format(w), len(trs) - len(good))
        for tl, tw in good:
            out.add("translations", {"src_lang": lang, "src_lemma": title, "src_upos": upos, "tgt_lang": tl,
                                     "tgt_lemma": tw, "relation": "equivalent", "direction": "both",
                                     "pivot": eid, "evidence": "native:{}wiktionary".format(w)})
            n_tr += 1
        tk = sorted({(l, wd) for l, wd in good if l in TURKIC and l != lang})
        for (l1, w1), (l2, w2) in itertools.combinations(tk, 2):
            if l1 != l2:
                out.add("translations", {"src_lang": l1, "src_lemma": w1, "tgt_lang": l2, "tgt_lemma": w2,
                                         "relation": "equivalent", "direction": "both", "pivot": eid,
                                         "evidence": "native-pivot:{}wiktionary".format(w)})
    out.note("{}wiktionary: {:,} headwords, {:,} translations".format(w, n_head, n_tr))


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--wiki", default="all", help=", ".join(WIKIS) + " or all")
    a = ap.parse_args(argv)
    todo = WIKIS if a.wiki == "all" else a.wiki.split(",")
    desc = "Turkic-language Wiktionaries ({}), generic wikitext extraction. CC BY-SA 4.0. Quality bronze.".format(
        ", ".join(todo))
    with Output("wiktionary-native", layer="core", description=desc) as out:
        for w in todo:
            convert_wiki(out, w)


if __name__ == "__main__":
    sys.exit(main())
