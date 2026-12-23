"""Spelling repair and transliteration into the Common Turkic Alphabet (CTS).

CTS = the 34-letter Latin Common Turkic Alphabet agreed by the Organization of Turkic States (Baku, Sept. 2024):
    a b c ç d e ə f g ğ h x ı i j k q l m n ñ o ö p r s ş t u ū ü v y z
(ä is an accepted variant of ə; we write ə. There is no w: /w/ is written v or u.)
Sound values: c = dʒ, j = ʒ, ç = tʃ, ş = ʃ, ğ = ɣ/ʁ, q = q, x = χ, ñ = ŋ, ı = ɯ/ɨ, ə = æ, ū = ʊ (Kazakh ұ).

CTS here is a deterministic, letter-based transliteration of each language's own orthography (not a phonetic
transcription and not an official per-language standard). It is meant as a common search/matching key across
Cyrillic, Latin and Arabic writing: kaz су, tuk suw, uzb suv, uig سۇ, sah уу -> su, suv, suv, su, uu.
Known lossy points (documented in converters/README.md): Cyrillic и/і both -> i, Chuvash ӑ/ӗ -> a/e,
Sakha нь -> ny, Bashkir ҙ/ҫ -> z/s, Tatar and Kyrgyz к/г -> q/ğ only by a back-vowel rule.

Functions
  fix(word, lang)        spelling repair: NFC, zero-width, stress marks, homoglyphs in mixed-script words,
                         apostrophe variants (Uzbek oʻ gʻ), 1990s Turkmen Latin (ÿ ñ), Khakas Latin i -> і
  cts(word, lang)        Common Turkic Alphabet transliteration (Turkic languages only, else '')
  uyghur_uly(word)       Uyghur Arabic script (UEY) -> Uyghur Latin script (ULY, official 2006 Latin)
  uyghur_uey(word)       Uyghur Latin (ULY) -> Arabic script (UEY)
  variants(word, lang)   dict with all of the above for one word
"""
import re
import unicodedata

from .text import script_of

TURKIC = {"tur", "aze", "azb", "uzb", "kaz", "kir", "tuk", "tat", "bak", "uig", "crh", "chv", "sah", "kaa", "gag",
          "krc", "kum", "nog", "tyv", "kjh", "alt", "atv", "cjs", "dlg", "kdr", "klj", "slr", "ybe", "ota", "chg", "otk",
          "trk-pro", "kim", "xqa"}

_ZW = dict.fromkeys(map(ord, "​‌‍⁠﻿­‎‏‪‫‬‭‮⁦⁧⁨⁩"), None)   # + LRM/RLM and bidi controls
_STRESS = dict.fromkeys(map(ord, "́̀"), None)          # combining acute/grave (Russian Wiktionary stress)

# ---------------------------------------------------------------------------------------------- spelling repair
CYRILLIC_ONLY = {"kir", "bak", "chv", "sah", "tyv", "kjh", "alt", "atv", "kum", "nog", "krc", "cjs", "dlg"}
_LAT2CYR = str.maketrans("aceopxyACEHKMOPTXYB", "асеорхуАСЕНКМОРТХУВ")
_CYR2LAT = str.maketrans("асеорхуАСЕНКМОРТХУВіјһ", "aceopxyACEHKMOPTXYBijh")
_UZ_APOS = re.compile(r"([oOgG])[\'‘’`´ʼʹ]")      # o' g' -> oʻ gʻ (U+02BB)
_OTHER_APOS = re.compile(r"[’‘`´ʹ]")


_ZW_KEEP_ZWNJ = dict.fromkeys(map(ord, "​‍⁠﻿­‎‏‪‫‬‭‮⁦⁧⁨⁩"), None)
# Latin letters with diacritics typed inside Cyrillic words, per language (Chuvash ă ĕ ç ÿ, Altai/Shor/Khakas ö ü)
_LAT_DIA2CYR = {
    "chv": str.maketrans("ăĕçÿĂĔÇŸ", "ӑӗҫӳӐӖҪӲ"),
    "alt": str.maketrans("öüÖÜ", "ӧӱӦӰ"), "cjs": str.maketrans("öüÖÜ", "ӧӱӦӰ"), "kjh": str.maketrans("öüÖÜ", "ӧӱӦӰ"),
    "atv": str.maketrans("öüÖÜ", "ӧӱӦӰ"),
    "tat": str.maketrans("öüÖÜ", "өүӨҮ"), "bak": str.maketrans("öüÖÜ", "өүӨҮ"), "kaz": str.maketrans("öüÖÜ", "өүӨҮ"),
    "kir": str.maketrans("öüÖÜ", "өүӨҮ"), "tyv": str.maketrans("öüÖÜ", "өүӨҮ"),
}
# letter variants of one language's alphabet (font / keyboard variants) -> the standard letter
_CYR_VARIANT = {
    "kjh": str.maketrans("ӊӉҷҶ", "ңҢӌӋ"),
    "aze": str.maketrans("ѳѲ", "өӨ"), "tat": str.maketrans("ѳѲ", "өӨ"), "bak": str.maketrans("ѳѲ", "өӨ"),
}
_MIXED_TOKEN = re.compile(r"[^\W\d_]+", re.U)
_TOKEN = _MIXED_TOKEN


_LAT_LOOK = "aceopxyiACEHKMOPTXYBI"
# Latin letters with no Cyrillic look-alike -> the Cyrillic letter for the same sound (mixed tokens only)
_LAT_REAL2CYR = {"b": "б", "d": "д", "f": "ф", "g": "г", "h": "х", "k": "к", "l": "л", "m": "м", "n": "н", "r": "р",
                 "s": "с", "t": "т", "u": "у", "v": "в", "z": "з", "q": "қ"}
_CYR_LOOK = "асеорхуАСЕНКМОРТХУВіјһ"


def _fix_token(tok, lang, word_cyr=False):
    """A token mixing Cyrillic and Latin letters: convert the look-alike letters to the other script.
    A letter that exists only in one script decides (еcеpcoқ: қ is Cyrillic, c p o are look-alikes -> есеросқ);
    otherwise the majority of the token, or of the whole word when it is mostly Cyrillic ('үнді iнжipi')."""
    cyr = len(re.findall(r"[Ѐ-ӿ]", tok))
    lat = len(re.findall(r"[A-Za-zÀ-ɏ]", tok))
    if not cyr or not lat:
        return tok
    cyr_real = re.sub("[" + _CYR_LOOK + "]", "", "".join(re.findall(r"[Ѐ-ӿ]", tok)))
    lat_real = re.sub("[" + _LAT_LOOK + "]", "", "".join(re.findall(r"[A-Za-zÀ-ɏ]", tok)))
    if lang in _LAT_DIA2CYR:
        lat_real = re.sub(r"[ăĕçÿĂĔÇŸöüÖÜ]", "", lat_real)
    if cyr_real and not lat_real:
        word_cyr = True
    elif lat_real and not cyr_real:
        cyr, word_cyr = 0, False
        if lang not in CYRILLIC_ONLY:
            return tok.translate(_CYR2LAT)
    if cyr >= lat or lang in CYRILLIC_ONLY or word_cyr:
        if lang in _LAT_DIA2CYR:
            tok = tok.translate(_LAT_DIA2CYR[lang])
            if not re.search(r"[A-Za-zÀ-ɏ]", tok):
                return tok
        real = re.sub(r"[aceopxyiACEHKMOPTXYBI]", "", re.sub(r"[^A-Za-z]", "", tok))
        if real:
            # one or two real Latin letters inside a clearly Cyrillic word: a mixed keyboard or a half-converted
            # text (Uzbek kуни, униng, kўп; Altai jе for је): convert them; otherwise leave the token alone
            if (len(real) <= 2 and lat <= 2 and cyr > lat and cyr >= 2) or (lang in ("alt", "atv") and
                                                                            set(real) <= {"j", "J"}):
                if lang == "uzb":
                    tok = tok.replace("ng", "нг").replace("h", "ҳ")
                tbl = dict(_LAT_REAL2CYR, j="ј" if lang in ("alt", "atv") else "ж")
                tok = "".join(tbl.get(ch, tbl.get(ch.lower(), ch).upper() if ch.isupper() else ch) for ch in tok)
                tok = tok.replace("i", "і").replace("I", "І")
                return tok.translate(_LAT2CYR)
            return tok                        # a real Latin letter (not a look-alike): leave the token alone
        tok = tok.replace("i", "і").replace("I", "І")          # Latin i inside a Cyrillic word: Kazakh-type і
        return tok.translate(_LAT2CYR)
    if re.sub(r"[асеорхуАСЕНКМОРТХУВіјһ]", "", re.sub(r"[^Ѐ-ӿ]", "", tok)):
        return tok
    return tok.translate(_CYR2LAT)


def fix(word, lang=""):
    """Repair spelling noise without changing the orthography. Returns the repaired surface form."""
    if not word:
        return word
    w = unicodedata.normalize("NFC", word)
    if re.search("[\ufb50-\ufdff\ufe70-\ufeff\u0640]", w):
        # Arabic presentation forms (ﺋﺎﻣﺎﺯﻭﻥ, from PDF/web text) -> the letters; tatweel (ھۆكۆمـەت) is only a stretch
        w = unicodedata.normalize("NFKC", re.sub("[\ufb50-\ufdff\ufe70-\ufefe]+",
                                                 lambda m: m.group(0), w)).replace("\u0640", "")
    sc = script_of(w)
    # zero-width characters: the zero-width non-joiner is part of Persian-Arabic spelling (ویکی‌پدیا), keep it there
    w = w.translate(_ZW_KEEP_ZWNJ if sc == "Arab" else _ZW)
    w = re.sub(r"\s+", " ", w).strip()
    if sc == "Latn" and "̇" in w:
        # 'i̇' = i + combining dot above: a Turkish İ lower-cased by a tool without the Turkish rule
        w = unicodedata.normalize("NFC", w.replace("i̇", "i").replace("İ", "İ"))
    if sc == "Cyrl" and lang in _CYR_VARIANT:
        w = w.translate(_CYR_VARIANT[lang])
    if sc != "Arab" and re.search("[\u064b-\u065f\u0670]", w):
        w = re.sub("[\u064b-\u065f\u0670]", "", w)          # stray Arabic vowel signs in non-Arabic words
    if sc != "Cyrl" and re.search("[Ѐ-ӿ][\u0301\u0300]", unicodedata.normalize("NFD", w)):
        # stress marks on Cyrillic letters inside a mostly Latin string ('нарумя́нить pf transitive')
        w = unicodedata.normalize("NFC", re.sub("(?<=[Ѐ-ӿ])[\u0301\u0300]", "", unicodedata.normalize("NFD", w)))
    if sc == "Cyrl":
        # stress marks (Russian Wiktionary): only in Cyrillic, where no letter is written with a combining accent
        d = unicodedata.normalize("NFD", w)
        if "́" in d or "̀" in d:
            w = unicodedata.normalize("NFC", d.translate(_STRESS))
    # homoglyphs: only inside a single token that mixes Cyrillic and Latin letters (кoмпьютeр, iкi);
    # a Latin word inside a Cyrillic title ('Үлекер:Taxonomy/...') is left alone
    if re.search(r"[Ѐ-ӿ]", w) and re.search(r"[A-Za-zÀ-ɏ]", w):
        word_cyr = len(re.findall(r"[Ѐ-ӿ]", w)) >= 1.5 * len(re.findall(r"[A-Za-zÀ-ɏ]", w))
        w = _MIXED_TOKEN.sub(lambda m: _fix_token(m.group(0), lang, word_cyr), w)
    if lang == "uzb" and sc == "Latn":
        w = _UZ_APOS.sub(lambda m: m.group(1) + "ʻ", w)
        w = _OTHER_APOS.sub("ʼ", w)
    elif lang == "tuk" and sc == "Latn":
        w = w.replace("ÿ", "ý").replace("Ÿ", "Ý").replace("ñ", "ň").replace("Ñ", "Ň").replace("¥", "Ý")
        w = w.replace("$", "ş").replace("¢", "ç").replace("£", "Ž") if re.search(r"[$¢£]", w) else w
    elif lang in ("crh", "kaa", "tur", "aze", "gag") and sc == "Latn":
        w = _OTHER_APOS.sub("ʼ", w)
    return w


# ---------------------------------------------------------------------------------------------- CTS: Cyrillic
_CYR_BASE = {
    "а": "a", "б": "b", "в": "v", "г": "g", "д": "d", "е": "e", "ё": "yo", "ж": "j", "з": "z", "и": "i", "й": "y",
    "к": "k", "л": "l", "м": "m", "н": "n", "о": "o", "п": "p", "р": "r", "с": "s", "т": "t", "у": "u", "ф": "f",
    "х": "x", "ц": "ts", "ч": "ç", "ш": "ş", "щ": "şç", "ъ": "", "ы": "ı", "ь": "", "э": "e", "ю": "yu", "я": "ya",
    "ә": "ə", "ӛ": "ə", "ө": "ö", "ӧ": "ö", "ү": "ü", "ӱ": "ü", "ұ": "ū", "ғ": "ğ", "ҕ": "ğ", "қ": "q", "ҡ": "q",
    "ң": "ñ", "ҥ": "ñ", "ӊ": "ñ", "һ": "h", "ҳ": "h", "і": "i", "ї": "i", "ј": "c", "җ": "c", "ӌ": "c", "ҷ": "c",
    "ҙ": "z", "ҫ": "s", "ӑ": "a", "ӗ": "e", "ӳ": "ü", "ў": "ö", "ҝ": "g", "ҹ": "c", "ӂ": "j", "ӹ": "ı",
}
# per-language deviations from the base table
_CYR_LANG = {
    "kir": {"ж": "c"},
    "kum": {"ж": "c"},
    "krc": {"ж": "c"},
    "alt": {"ј": "c"},
    "atv": {"ј": "c"},
    "chv": {"ҫ": "ş"},
    "kaz": {"х": "h", "у": "u", "и": "i"},
    "uzb": {"ў": "ö", "х": "x", "ҳ": "h", "ж": "c"},     # Uzbek ж = Latin j (CTS c), like Kyrgyz
    "uig": {"е": "ə", "ж": "j", "җ": "c", "в": "v"},
    "sah": {"һ": "h"},
    "kaa": {"ў": "v"},                                     # Cyrillic ў is Latin w: аўыр = awır
}
# digraphs, applied before the letter table (order matters)
_CYR_DIGRAPH = {
    "kum": [("гъ", "ğ"), ("къ", "q"), ("нг", "ñ"), ("гь", "h"), ("оь", "ö"), ("уь", "ü")],
    "krc": [("гъ", "ğ"), ("къ", "q"), ("нг", "ñ")],
    "nog": [("аь", "ə"), ("оь", "ö"), ("уь", "ü"), ("нъ", "ñ"), ("къ", "q"), ("гъ", "ğ")],
    "crh": [("дж", "c"), ("гъ", "ğ"), ("къ", "q"), ("нъ", "ñ"), ("ё", "ö"), ("ю", "ü")],
    "sah": [("дь", "c"), ("нь", "ny")],
    "tyv": [],
    "uzb": [("нг", "ñ")],                                  # Latin ng -> ñ: шунингдек = shuningdek
}
_BACK = set("аоуыё")
_FRONT = set("әөүиеэіӧӱ")


def _cyr_token(low, lang):
    for a, b in _CYR_DIGRAPH.get(lang, []):
        low = low.replace(a, b)
    if lang in ("tat", "kir") and not (_FRONT & set(low)) and (_BACK & set(low)):
        low = low.replace("к", "q").replace("г", "ğ")            # back-vowel words: к/г are uvular
    table = _CYR_LANG.get(lang)
    return "".join((table[ch] if table and ch in table else _CYR_BASE.get(ch, ch)) for ch in low)


def _case_like(src, out):
    if not out:
        return out
    letters = [c for c in src if c.isalpha()]
    if len(letters) > 1 and all(c.isupper() for c in letters):
        return out.replace("i", "İ").replace("ı", "I").upper()
    if src[:1].isupper():
        return {"i": "İ", "ı": "I"}.get(out[0], out[0].upper()) + out[1:]
    return out


def _cyr_cts(w, lang):
    """Transliterate the Cyrillic tokens of w; Latin or other tokens inside the string are kept as they are."""
    def tok(m):
        t = m.group(0)
        if not re.search(r"[\u0400-\u04ff]", t):
            return t
        return _case_like(t, _cyr_token(t.lower(), lang))
    return _TOKEN.sub(tok, w)


# ---------------------------------------------------------------------------------------------- CTS: Latin
_LAT_DIACRITIC = {    # scholarly / other Latin letters -> CTS
    "ä": "ə", "â": "a", "î": "i", "û": "u", "ê": "e", "ô": "o", "ā": "a", "ē": "e", "ī": "i", "ō": "o",
    "ŋ": "ñ", "ň": "ñ", "ń": "ñ", "ḳ": "q", "ġ": "ğ", "γ": "ğ", "ɣ": "ğ", "š": "ş", "č": "ç", "ǰ": "c", "ž": "j",
    "ẓ": "z", "ż": "z", "ṣ": "s", "ṭ": "t", "ḥ": "h", "ḫ": "x", "ẖ": "h", "ɨ": "ı", "ɯ": "ı", "ɔ": "o", "ɛ": "e",
    "ε": "e", "ǝ": "ə", "ɵ": "ö", "ɒ": "o", "ʊ": "ū", "ǵ": "ğ", "á": "ə", "ó": "ö", "ú": "ü", "ý": "y",
    "ţ": "ts", "w": "v", "ʿ": "", "ʾ": "", "ʼ": "", "'": "", "’": "", "ʻ": "", "ʹ": "", "ˀ": "",
}
_SCHOLARLY = {"otk", "chg", "ota", "trk-pro", "xqa", "kdr", "krc", "klj", "slr", "ybe"}
_CTS_LETTERS = set("abcçdeəfgğhxıijkqlmnñoöprsştuūüvyz")


def _lat_cts(w, lang):
    low = w.lower() if lang not in ("tur", "aze", "crh", "gag", "kaa") else \
        w.replace("I", "ı").replace("İ", "i").lower()
    if lang == "uzb":
        low = re.sub(r"o[ʻ'‘’`]", "ö", low)
        low = re.sub(r"g[ʻ'‘’`]", "ğ", low)
        low = low.replace("sh", "ş").replace("ch", "ç").replace("ng", "ñ").replace("j", "c").replace("ʼ", "")
    elif lang == "tuk":
        low = low.replace("y", "ı").replace("ý", "y").replace("j", "c").replace("ž", "j").replace("ä", "ə") \
            .replace("ň", "ñ").replace("w", "v")
    elif lang == "kaa":
        low = low.replace("sh", "ş").replace("ch", "ç").replace("ǵ", "ğ").replace("ń", "ñ").replace("á", "ə") \
            .replace("ó", "ö").replace("ú", "ü").replace("j", "j")
    elif lang == "kaz":                                            # Kazakh Latin (2021)
        low = low.replace("ä", "ə").replace("ū", "ū").replace("ñ", "ñ")
    elif lang in ("uig",):                                         # ULY input
        return _uly_cts(low)
    if lang in _SCHOLARLY:
        low = unicodedata.normalize("NFC", low)
    out = []
    for ch in low:
        if ch in _CTS_LETTERS or not ch.isalpha():
            out.append(ch)
        elif ch in _LAT_DIACRITIC:
            out.append(_LAT_DIACRITIC[ch])
        else:
            base = unicodedata.normalize("NFD", ch)[0]               # drop any other diacritic
            out.append(base if base.isascii() else ch)
    return "".join(out)


# ---------------------------------------------------------------------------------------------- Uyghur
_UEY = {"ا": "a", "ە": "e", "ب": "b", "پ": "p", "ت": "t", "ج": "j", "چ": "ch", "خ": "x", "د": "d", "ر": "r",
        "ز": "z", "ژ": "zh", "س": "s", "ش": "sh", "غ": "gh", "ف": "f", "ق": "q", "ك": "k", "گ": "g", "ڭ": "ng",
        "ل": "l", "م": "m", "ن": "n", "ھ": "h", "ه": "h", "و": "o", "ۇ": "u", "ۆ": "ö", "ۈ": "ü", "ۋ": "w", "ې": "é",
        "ى": "i", "ي": "y", "ی": "y", "ک": "k", "؟": "?", "،": ",", "؛": ";"}
_UEY_VOWELS = set("اەوۇۆۈېى")
_ULY_VOWELS = set("aeéiouöü")


def uyghur_uly(word):
    """Uyghur Arabic script -> ULY (Uyghur Latin Yéziqi). Hamza (ئ) marks a vowel at the start of a syllable:
    dropped at the start of a word, written as an apostrophe between vowels."""
    w = unicodedata.normalize("NFKC", word or "")
    out, prev_vowel = [], False
    for i, ch in enumerate(w):
        if ch == "ئ":
            if i > 0 and out and out[-1][-1:].isalpha():
                out.append("'")               # syllable boundary inside a word: mes'ul, qur'an
            continue
        lat = _UEY.get(ch)
        if lat is None:
            out.append(ch)
            prev_vowel = False
            continue
        # n+g and s+h etc. written with an apostrophe in ULY so they are not read as digraphs
        if out and lat in ("g", "h") and out[-1] and (out[-1][-1] + lat) in ("ng", "sh", "ch", "zh", "gh"):
            out.append("'")
        out.append(lat)
        prev_vowel = ch in _UEY_VOWELS
    return "".join(out)


_ULY_TOKENS = re.compile(r"ch|sh|gh|ng|zh|[a-zéöü']|.", re.I)
_ULY2UEY = {"a": "ا", "e": "ە", "é": "ې", "i": "ى", "o": "و", "u": "ۇ", "ö": "ۆ", "ü": "ۈ", "b": "ب", "p": "پ",
            "t": "ت", "j": "ج", "ch": "چ", "x": "خ", "d": "د", "r": "ر", "z": "ز", "zh": "ژ", "s": "س", "sh": "ش",
            "gh": "غ", "f": "ف", "q": "ق", "k": "ك", "g": "گ", "ng": "ڭ", "l": "ل", "m": "م", "n": "ن", "h": "ھ",
            "w": "ۋ", "y": "ي", "v": "ۋ"}


def uyghur_uey(word):
    """ULY (Latin) -> Uyghur Arabic script; a vowel that starts a syllable gets ئ."""
    out, prev = [], None            # prev: None at word start, True after a vowel, False after a consonant
    for tok in _ULY_TOKENS.findall((word or "").lower()):
        if tok == "'":
            prev = True if prev is not None else None
            continue
        if not tok.strip() or not tok.isalpha():
            out.append(tok)
            prev = None
            continue
        ar = _ULY2UEY.get(tok)
        if ar is None:
            out.append(tok)
            prev = False
            continue
        if tok in _ULY_VOWELS and (prev is None or prev is True):
            out.append("ئ")
        out.append(ar)
        prev = tok in _ULY_VOWELS
    return "".join(out)


def _uly_cts(uly):
    w = uly.lower().replace("'", "").replace("’", "")
    w = w.replace("zh", "\x01").replace("ch", "ç").replace("sh", "ş").replace("gh", "ğ").replace("ng", "ñ")
    w = w.replace("j", "c").replace("\x01", "j")                    # ULY j = dʒ -> c, zh = ʒ -> j
    return "".join({"e": "ə", "é": "e", "w": "v"}.get(ch, ch) for ch in w)


def _restore_case(src, out):
    """Copy capitalisation word by word: 'Тӱндӱк Ирландия' -> 'Tündük İrlandiya', 'ТҮРКІСТАН' -> 'TÜRKİSTAN'."""
    if not out or not src:
        return out
    s_parts, o_parts = src.split(" "), out.split(" ")
    if len(s_parts) != len(o_parts):
        s_parts, o_parts = [src], [out]
    res = []
    for sp, op in zip(s_parts, o_parts):
        letters = [c for c in sp if c.isalpha()]
        if len(letters) > 1 and all(c.isupper() for c in letters):
            op = op.replace("i", "İ").replace("ı", "I").upper()
        elif sp[:1].isupper() and op:
            op = {"i": "İ", "ı": "I"}.get(op[0], op[0].upper()) + op[1:]
        res.append(op)
    return " ".join(res)


def cts(word, lang):
    """Common Turkic Alphabet form of a Turkic word ('' for other languages and unsupported scripts)."""
    if not word or lang not in TURKIC:
        return ""
    sc = "Cyrl" if lang in CYRILLIC_ONLY and re.search(r"[Ѐ-ӿ]", word) else script_of(word)
    if sc == "Cyrl":
        out = _cyr_cts(word, lang)
    elif sc == "Latn":
        out = _lat_cts(word, lang)
    elif sc == "Arab" and lang == "uig":
        out = _uly_cts(uyghur_uly(word))
    else:
        return ""           # Arabic-script Ottoman/Chagatai/South Azerbaijani (vowels unwritten), runic, Hani ...
    out = unicodedata.normalize("NFC", out)
    return out if sc == "Cyrl" else _restore_case(word, out)


def variants(word, lang):
    """All spellings stored for one word: original, fixed, script, CTS, (Uyghur) ULY and UEY."""
    f = fix(word, lang)
    sc = "Cyrl" if lang in CYRILLIC_ONLY and re.search(r"[Ѐ-ӿ]", f) else script_of(f)
    v = {"orig": word, "fixed": f, "script": sc, "cts": cts(f, lang)}
    if lang == "uig":
        if sc == "Arab":
            v["uly"], v["uey"] = uyghur_uly(f), f
        elif sc == "Latn":
            v["uly"], v["uey"] = f, uyghur_uey(f)
    return v
