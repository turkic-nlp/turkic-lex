"""Small open dictionaries -> unified tables.

    python3 -m converters.dictionaries.open_dicts                # all
    python3 -m converters.dictionaries.open_dicts --source freedict-tur

Sources (data/raw/):
  freedict-tur          FreeDict eng-tur (36,589 headwords) + tur-eng, TEI          -> translations   gpl
  uyghur-headwords      headwords of three printed Uyghur dictionaries (latest version of each list)
                                                                                     -> entries (gold)  core
  kazakh-dict-anmitali  Kazakh dictionary (YAML): definitions, ru/en translations, Latin spellings, examples
                                                                                     -> entries, forms, senses, translations  cc0
  eng-kk-tech           English-Kazakh IT terms (markdown tables)                   -> translations   core
  kuriyozov-dicts       Kuriyozov et al. 2020: tr/az/kk/ky/uz -> en (Google Translate), tr-en (MUSE), uz-en (Uzbek Glossary)
                                                                                     -> translations (bronze)  eval
  turkicnlp-lexicons    closed-class word lists of TurkicNLP (pronouns, postpositions ...) with UPOS + features
                                                                                     -> entries (gold)  core
Each source gets its own output folder data/interim/<source>/.
"""
import argparse
import glob
import json
import os
import re
import sys
import xml.etree.ElementTree as ET

from ..common.clean import tidy, junk_kind
from ..common.io import Output, raw_path
from ..common.langs import WIKT, TURKIC
from ..common.pos import WIKTEXTRACT
from ..common.text import script_of, normalize, short_gloss_terms

TEI = "{http://www.tei-c.org/ns/1.0}"
FD_POS = {"n": "NOUN", "v": "VERB", "adj": "ADJ", "adv": "ADV", "pron": "PRON", "prep": "ADP", "conj": "CCONJ",
          "int": "INTJ", "num": "NUM", "pn": "PROPN", "art": "DET", "postp": "ADP"}


def entry_row(out, eid, lang, word, upos="X", src_pos="", quality="silver", extra=None):
    script = script_of(word)
    out.add("entries", {"src_entry_id": eid, "lang": lang, "script": script, "lemma": word,
                        "lemma_norm": normalize(word, lang), "upos": upos, "src_pos": src_pos, "quality": quality,
                        "extra": extra or ""})
    out.add("forms", {"src_entry_id": eid, "form": word, "script": script, "kind": "canonical"})


# ---------------------------------------------------------------- FreeDict
def freedict_terms(quote):
    """FreeDict eng-tur 'quotes' are often whole dictionary paragraphs (OCR of an old printed dictionary):
    '(bot.) Quercus infectoria. East Indian oak sac ağacı', 'boşaltıp temizlemek. clear the air işleri düzeltmek'.
    Keep the first sentence, drop cross-references and labels, split ';' / ',' lists, keep items of <= 4 words."""
    if XREF.search(quote):
        return []
    first = re.split(r"(?<=[^\W\d_]{4})\.\s+|\s+\.(?=[^\W\d_])", quote.strip())[0]
    out = []
    for part in re.split(r"\s*;\s*", first):
        for t in short_gloss_terms(part, max_words=4):
            t = tidy(t)
            if t and not junk_kind(t):
                out.append(t)
    return out


XREF = re.compile(r"\((?:bak|bkz)\.?\)", re.I)


def freedict():
    with Output("freedict-tur", layer="gpl", description="FreeDict English-Turkish and Turkish-English (TEI). GPL.") as out:
        for name, (l1, l2) in (("eng-tur.tei", ("en", "tur")), ("tur-eng.tei", ("tur", "en"))):
            path = raw_path("freedict-tur", name)
            if not os.path.exists(path):
                out.note(name + " not found")
                continue
            out.input(path)
            n = 0
            for ev, el in ET.iterparse(path, events=("end",)):
                if el.tag != TEI + "entry":
                    continue
                orth = [o.text.strip() for o in el.iter(TEI + "orth") if o.text and o.text.strip()]
                pos = [p.text.strip() for p in el.iter(TEI + "pos") if p.text]
                upos = FD_POS.get(pos[0].lower().rstrip("."), "X") if pos else "X"
                quotes = []
                for cit in el.iter(TEI + "cit"):
                    if cit.get("type") in ("trans", "translation", None):
                        quotes += [q.text.strip() for q in cit.iter(TEI + "quote") if q.text and q.text.strip()]
                terms = []
                for q in quotes:
                    terms += freedict_terms(q)
                for w in orth[:1]:
                    for q in dict.fromkeys(terms):
                        out.add("translations", {"src_lang": l1, "src_lemma": w, "src_upos": upos, "tgt_lang": l2,
                                                 "tgt_lemma": q, "tgt_upos": upos, "relation": "equivalent",
                                                 "direction": "src->tgt", "evidence": "freedict:" + name})
                        n += 1
                el.clear()
            out.note("{}: {:,} translation pairs".format(name, n))


# ---------------------------------------------------------------- Uyghur headwords
def uyghur():
    base = glob.glob(raw_path("uyghur-headwords", "*_unpacked", "*", "data"))
    with Output("uyghur-headwords", layer="core", description="Uyghur headword lists (3 printed dictionaries). CC BY 4.0.") as out:
        if not base:
            out.note("not unpacked")
            return
        for d in sorted(glob.glob(os.path.join(base[0], "*"))):
            files = sorted(glob.glob(os.path.join(d, "*_headwords.tsv")))
            if not files:
                continue
            latest = max(files, key=lambda p: int(re.search(r"_v(\d+)_", p).group(1)) if re.search(r"_v(\d+)_", p) else 0)
            out.input(latest)
            dic = os.path.basename(d)
            seen = set()
            with open(latest, encoding="utf-8") as f:
                header = f.readline().rstrip("\n").split("\t")
                for line in f:
                    r = dict(zip(header, line.rstrip("\n").split("\t")))
                    w = (r.get("entry") or "").strip()
                    if not w or w in seen or len(w) < 2:
                        continue
                    seen.add(w)
                    status = next((v for k, v in r.items() if k.startswith("status")), "")
                    entry_row(out, "uyghur-hw:{}:{}".format(dic, r.get("row_id", w)), "uig", w,
                              quality="gold" if status == "verified" else "silver",
                              extra={"dictionary": dic, "status": status, "page": r.get("source_page", "")})
            out.note("{}: {:,} headwords ({})".format(dic, len(seen), os.path.basename(latest)))


# ---------------------------------------------------------------- Kazakh YAML
def _yaml_entries(text):
    """Minimal reader for this repository's YAML files (no PyYAML needed)."""
    entries, cur, defn = [], None, None
    for line in text.split("\n"):
        m = re.match(r'^(\s*)(-\s+)?([A-Za-z_0-9]+):\s*(.*)$', line)
        if not m:
            continue
        ind, dash, key, val = len(m.group(1)), m.group(2), m.group(3), m.group(4).strip().strip('"')
        if ind == 0 and dash:
            cur = {"definitions": [], "writing_systems": {}}
            entries.append(cur)
            defn = None
        if cur is None:
            continue
        if key == "meaning" and dash:
            defn = {}
            cur["definitions"].append(defn)
        if defn is not None and key in ("meaning", "translation_ru", "translation_en"):
            defn[key] = val
        elif key in ("latin_2017", "latin_2021", "latin_my"):
            cur["writing_systems"][key] = val
        elif ind <= 2 and key in ("id", "word", "type", "transcription", "root_word"):
            cur[key] = val
    return entries


def kazakh():
    files = glob.glob(raw_path("kazakh-dict-anmitali", "*_unpacked", "*", "dictionary", "**", "*.yaml"), recursive=True)
    with Output("kazakh-dict-anmitali", layer="cc0", description="AnmiTaliDev Kazakh dictionary (YAML). CC0.") as out:
        n = 0
        for path in sorted(files):
            with open(path, encoding="utf-8") as f:
                for e in _yaml_entries(f.read()):
                    w = e.get("word")
                    if not w:
                        continue
                    upos = WIKTEXTRACT.get((e.get("type") or "").lower(), "X")
                    eid = "anmitali:{}".format(e.get("id") or w)
                    entry_row(out, eid, "kaz", w, upos, e.get("type", ""), "gold",
                              {"ipa": e.get("transcription", ""), "root": e.get("root_word", "")})
                    for k, v in e["writing_systems"].items():
                        if v and v != w:
                            out.add("forms", {"src_entry_id": eid, "form": v, "script": "Latn", "kind": "variant",
                                              "tags": [k]})
                    for i, d in enumerate(e["definitions"], 1):
                        sid = "{}#s{}".format(eid, i)
                        out.add("senses", {"src_sense_id": sid, "src_entry_id": eid, "gloss": d.get("meaning", ""),
                                           "gloss_lang": "kaz", "extra": {k: d[k] for k in ("translation_ru", "translation_en") if d.get(k)}})
                        for tl, key in (("ru", "translation_ru"), ("en", "translation_en")):
                            for t in short_gloss_terms(d.get(key, "")):
                                out.add("translations", {"src_lang": "kaz", "src_lemma": w, "src_upos": upos,
                                                         "src_sense_id": sid, "tgt_lang": tl, "tgt_lemma": t,
                                                         "relation": "equivalent", "direction": "both",
                                                         "evidence": "anmitali"})
                    n += 1
        out.note("{:,} entries from {:,} files".format(n, len(files)))


# ---------------------------------------------------------------- English-Kazakh IT
def engkk():
    files = glob.glob(raw_path("eng-kk-tech", "*_unpacked", "*", "dictionary.md"))
    with Output("eng-kk-tech", layer="core", description="English-Kazakh IT terminology. CC BY 4.0.") as out:
        section = ""
        for path in files:
            out.input(path)
            with open(path, encoding="utf-8") as f:
                for line in f:
                    if line.startswith("#"):
                        section = line.strip("# \n")
                        continue
                    cells = [c.strip() for c in line.strip().strip("|").split("|")]
                    if len(cells) < 2 or set(cells[0]) <= set("-: ") or cells[0] in ("ағылшынша", "English"):
                        continue
                    en_terms = [t.strip() for t in cells[0].split(",") if t.strip()]
                    kk_terms = [re.sub(r"\s*\(\?\)", "", t).strip() for t in re.split(r"\s*/\s*", cells[1]) if t.strip()]
                    for e in en_terms[:1]:
                        for k in kk_terms:
                            out.add("translations", {"src_lang": "en", "src_lemma": e, "tgt_lang": "kaz", "tgt_lemma": k,
                                                     "relation": "equivalent", "direction": "both",
                                                     "evidence": "eng-kk-tech", "extra": {"domain": section,
                                                                                         "uncertain": "(?)" in cells[1]}})


# ---------------------------------------------------------------- TurkicNLP closed classes
def turkicnlp():
    with Output("turkicnlp-lexicons", layer="core", description="TurkicNLP closed-class lexicons. Apache-2.0.") as out:
        for path in sorted(glob.glob(raw_path("turkicnlp-lexicons", "*.json"))):
            code = os.path.basename(path)[:-5]
            lang = WIKT.get(code, code)
            out.input(path)
            with open(path, encoding="utf-8") as f:
                data = json.load(f)
            for grp in data.get("entries", []):
                for w in grp.get("forms", []):
                    entry_row(out, "turkicnlp:{}:{}:{}".format(lang, grp.get("type", ""), w), lang, w,
                              grp.get("upos", "X"), grp.get("type", ""), "gold", {"feats": grp.get("feats", "")})


# ---------------------------------------------------------------- Kuriyozov et al. 2020
KURIYOZOV = [("tr-en.full", "tur", "google-translate"), ("az-en.full", "aze", "google-translate"),
             ("kk-en.full", "kaz", "google-translate"), ("ky-en.full", "kir", "google-translate"),
             ("uz-en.full", "uzb", "google-translate"), ("turkish-english.txt", "tur", "muse"),
             ("uzbek-english.txt", "uzb", "uzbek-glossary")]


def kuriyozov():
    with Output("kuriyozov-dicts", layer="eval", description="Kuriyozov et al. 2020 Turkic-English dictionaries "
                "(Google Translate; MUSE; Uzbek Glossary). No licence stated -> eval/internal. Quality bronze.") as out:
        for name, lang, how in KURIYOZOV:
            path = raw_path("kuriyozov-dicts", name)
            if not os.path.exists(path):
                out.note(name + " not found")
                continue
            out.input(path)
            n = 0
            with open(path, encoding="utf-8", errors="replace") as f:
                for line in f:
                    p = line.rstrip("\n").split("\t")
                    if len(p) < 2 or not p[0].strip() or not p[1].strip() or p[0].strip() == p[1].strip():
                        continue
                    out.add("translations", {"src_lang": lang, "src_lemma": p[0].strip(), "tgt_lang": "en",
                                             "tgt_lemma": p[1].strip(), "relation": "equivalent", "direction": "both",
                                             "evidence": "kuriyozov:" + how})
                    n += 1
            out.note("{} ({}, {}): {:,} pairs".format(name, lang, how, n))


SOURCES = {"freedict-tur": freedict, "kuriyozov-dicts": kuriyozov, "uyghur-headwords": uyghur, "kazakh-dict-anmitali": kazakh,
           "eng-kk-tech": engkk, "turkicnlp-lexicons": turkicnlp}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--source", default="all", help=", ".join(SOURCES) + " or all")
    a = ap.parse_args(argv)
    for s in (list(SOURCES) if a.source == "all" else a.source.split(",")):
        SOURCES[s]()


if __name__ == "__main__":
    sys.exit(main())
