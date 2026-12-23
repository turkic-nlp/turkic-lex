"""Language maps built from config/languages.json.

Internal language code = ISO 639-3 (`code` in languages.json). Wiktionary and Wikidata use BCP-47-ish
codes (kk, tt, uz-cyrl, kk-latn, crh-latn ...). Non-Turkic pivot languages keep their own code
(en, ru, de, fr ...) in translation rows.
"""
import json
import os

from .io import ROOT

with open(os.path.join(ROOT, "config", "languages.json"), encoding="utf-8") as _f:
    LANGUAGES = json.load(_f)["languages"]

BY_CODE = {l["code"]: l for l in LANGUAGES}

# BCP-47 / Wiktionary code -> ISO 639-3
WIKT = {}
for _l in LANGUAGES:
    WIKT[_l["code"]] = _l["code"]
    WIKT[_l["bcp47"].split("-")[0]] = _l["code"]
WIKT["trk-pro"] = "trk-pro"
WIKT.pop("trk", None)

# 2-letter codes that appear in old Apertium file names (apertium-tt-ky)
APERTIUM_OLD = {"tt": "tat", "ky": "kir", "kk": "kaz", "tr": "tur", "az": "aze", "uz": "uzb", "ba": "bak",
                "cv": "chv", "ug": "uig", "tk": "tuk", "en": "eng", "ru": "rus"}

TURKIC = set(BY_CODE)

# individual ISO 639-3 codes used by comparative datasets -> the TurkicLex language code
INDIVIDUAL = {"azj": "aze", "uzn": "uzb", "atv": "alt", "kmz": "kmz", "tat": "tat", "kaz": "kaz"}

# script subtags that Wikidata/Wiktionary use inside language codes
_SCRIPT_SUBTAG = {"latn": "Latn", "cyrl": "Cyrl", "arab": "Arab"}
# regional Kazakh variants used by MediaWiki's language converter
_REGION_SCRIPT = {"kk-kz": "Cyrl", "kk-tr": "Latn", "kk-cn": "Arab"}


def from_wiki_code(code):
    """'kk-latn' -> ('kaz', 'Latn'); 'tt' -> ('tat', None); 'mul' -> ('mul', None); unknown -> (None, None)."""
    if not code:
        return None, None
    c = code.lower()
    if c == "mul":
        return "mul", None
    if c in _REGION_SCRIPT:
        return WIKT.get("kk"), _REGION_SCRIPT[c]
    parts = c.split("-")
    lang = WIKT.get(c) or WIKT.get(parts[0])
    script = None
    for p in parts[1:]:
        if p in _SCRIPT_SUBTAG:
            script = _SCRIPT_SUBTAG[p]
    return lang, script


def site_lang(site):
    """'kkwiki' / 'kkwiktionary' -> 'kaz'."""
    for suffix in ("wiktionary", "wiki"):
        if site.endswith(suffix):
            return WIKT.get(site[: -len(suffix)])
    return None
