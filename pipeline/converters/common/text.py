"""Text helpers: script detection, lemma normalisation (the matching key), gloss splitting.

normalize(lemma, lang) builds the matching key:
  - NFC (NFKC for Arabic-script languages: uig, ota, azb, chg, so presentation forms fold)
  - language-aware lowercasing: Turkish-type languages map I -> ı and İ -> i
  - apostrophe variants unified to U+02BC (Uzbek oʻ/gʻ, Crimean Tatar, Turkmen)
  - Arabic tatweel and zero-width characters removed; whitespace collapsed
Stage 3 (normalize.py) will extend this with per-language tests; converters only need a stable key.
"""
import re
import unicodedata

_TURKIC_I = {"tur", "aze", "crh", "gag", "kaa"}   # dotted/dotless i in Latin script (Turkmen has no ı: I -> i)
_ARABIC_NFKC = {"uig", "ota", "azb", "chg", "klj"}
_APOS = dict.fromkeys(map(ord, "'’‘ʻʼ`´ʹ"), "ʼ")
_ZW = dict.fromkeys(map(ord, "​‌‍⁠﻿ـ"), None)
_WS = re.compile(r"\s+")


def script_of(s):
    """Dominant script of a string by Unicode character names: Latn, Cyrl, Arab, Grek, Hebr, Hani, Orkh, ... or ''."""
    counts = {}
    for ch in s:
        if not ch.isalpha():
            continue
        try:
            name = unicodedata.name(ch)
        except ValueError:
            continue
        if name.startswith("LATIN"):
            k = "Latn"
        elif name.startswith("CYRILLIC"):
            k = "Cyrl"
        elif name.startswith("ARABIC"):
            k = "Arab"
        elif name.startswith("GREEK"):
            k = "Grek"
        elif name.startswith("HEBREW"):
            k = "Hebr"
        elif name.startswith("CJK"):
            k = "Hani"
        elif name.startswith("OLD TURKIC"):
            k = "Orkh"
        elif name.startswith("MONGOLIAN"):
            k = "Mong"
        elif name.startswith("OLD UYGHUR") or name.startswith("SOGDIAN"):
            k = "Ougr"
        else:
            k = name.split(" ")[0].title()
        counts[k] = counts.get(k, 0) + 1
    return max(counts, key=counts.get) if counts else ""


# matching-key folds (the shown lemma keeps its spelling):
#   hyphen / en dash between letters = space (iç-güdü = iç güdü)                       audit DUP-HYPHEN-SPACE
#   ё = е in Turkic Cyrillic orthographies (ё is optional there, as in Russian)      audit DUP-YO
#   Uzbek Latin: Turkish-style ş ç ñ ğ = sh ch ng gʻ                                  audit DUP-DIGRAPH
_HYPHEN = re.compile(r"(?<=[^\W\d_])\s*[-‐‑–]\s*(?=[^\W\d_])", re.U)
_YO_LANGS = {"kaz", "kir", "tat", "bak", "chv", "sah", "tyv", "kjh", "alt", "atv", "kum", "nog", "krc", "cjs", "dlg",
             "uzb", "tuk", "aze", "crh", "kaa", "gag", "uig"}
_UZ_FOLD = [("ş", "sh"), ("ç", "ch"), ("ñ", "ng"), ("ğ", "gʼ")]


def normalize(s, lang=""):
    if not s:
        return ""
    s = unicodedata.normalize("NFKC" if lang in _ARABIC_NFKC else "NFC", s)
    s = s.translate(_ZW).translate(_APOS)
    if lang in _TURKIC_I:
        s = s.replace("I", "ı").replace("İ", "i")
    s = s.lower()
    s = unicodedata.normalize("NFC", s)
    if "-" in s or "‐" in s or "‑" in s or "–" in s:
        s = _HYPHEN.sub(" ", s)
    if lang in _YO_LANGS and "ё" in s:
        s = s.replace("ё", "е")
    if lang == "uzb":
        for x, y in _UZ_FOLD:
            s = s.replace(x, y)
    return _WS.sub(" ", s).strip()


_PAREN = re.compile(r"\([^)]*\)|\[[^\]]*\]")
_SPLIT = re.compile(r"\s*[;,]\s*")


def short_gloss_terms(gloss, max_words=3, max_terms=6):
    """Split a gloss like 'и, тоже, также' or 'eye; sight' into translation candidates.
    Returns [] when the gloss looks like a definition (long, a sentence, 'form of ...')."""
    if not gloss or len(gloss) > 80:
        return []
    g = _PAREN.sub(" ", gloss).strip().rstrip(".").strip()
    if not g or g.endswith(":"):
        return []
    terms = [t.strip(" .!?\"'«»“”") for t in _SPLIT.split(g)]
    terms = [t for t in terms if t]
    if not terms or len(terms) > max_terms:
        return []
    if any(len(t.split()) > max_words for t in terms):
        return []
    return terms
