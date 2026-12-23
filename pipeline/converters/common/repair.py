"""Repair words that a source wrote with marks, notation or wrong letters.

    repair(lang, word, layer, cognate) -> (why, repaired word); (why, None): not a word; (None, word): nothing to do

Called by converters.normalize.run after converters.common.clean, for the Turkic side of entries, translations, forms and
cognate lists. Each rule stands for an error type that was found in the finished graph (release 2026-12-23):

    marks       dictionary, markup and software marks on a word (*, %, =, {..}, '', _, w:tr:, homograph numbers)
    notation    cognate lists: "? word", variants "a ~ b", a: for a long vowel
    letters     look-alike letters of another script, broken font encodings, ș for ş
    number      plain numbers
    english     labels and cross-references of an English dictionary on the Kazakh side (pp of shear, = fridge)
    template    unfilled places of inflection templates ({{{15}}}, ?a?lar)
"""
import re

CYR_LANGS = {"kaz", "tat", "kir", "bak", "chv", "sah", "tyv", "kjh", "krc", "kum", "nog", "alt", "cjs", "atv", "dlg"}
LAT, CYR = "A-Za-zÀ-ɏəƏẀ-ỿ", "\u0400-\u052f"
MIXED = re.compile("[{0}][{1}]|[{1}][{0}]".format(LAT, CYR))
AZE_UZBEK = {"hoʻkiz", "qargʻa", "qoʻy", "yoʻlbars", "chiyaboʻri", "oʻrgimchak", "boʻri", "arslon"}
TUK_ENGLISH = {'as in "yes', "long a", "For example", "Usually"}
TAT_FONT = dict(zip("ђљњћџЂЉЊЋЏ", "әөүңһӘӨҮҢҺ"))
ENG_LABEL = re.compile(r"^(pp|pt|pl|past|pres|sing|plural|superlative|comparative|of|abbr)\b|"
                       r"\b(n|adj|adv|abbr|pt|pp|suffix|prefix|combining form)$| abbr |^= ?[A-Za-z(]")
TEMPLATE = re.compile(r"\{\{|\}\}|[?][a-z][?]")
RUSSIAN = re.compile("(ешь|ишь|шься|ать|ять|ить|еть|ться|ый|ий|ая|ое)$")     # a Russian verb or adjective
SOUND = dict(zip("bdfgklmnrstuvzq", "бдфгклмнрстувзқ"))
TO_CYR = dict(zip("AaBCcEeHKkMOoPpTXxyiIəƏ", "АаВСсЕеНКкМОоРрТХхуіІәӘ"))
TO_LAT = {v: k for k, v in TO_CYR.items()} | {"ү": "ü", "Ү": "Ü"}
TO_LAT.update({"а": "a", "е": "e", "о": "o", "с": "c", "р": "p", "х": "x", "у": "y", "к": "k", "і": "i", "Х": "X", "ә": "ə", "Ә": "Ə", "ї": "ï"})


def letters(word, lang):
    """a word with letters of two scripts, all put into one; None when that isn't possible"""
    if not MIXED.search(word):
        return word
    if re.search("[ьƣ]", word) and re.search("[qɵƣçzbnl]", word):        # the Latin alphabets of 1928-1940 use ь
        return word
    c = dict(TO_CYR)
    if lang == "chv":
        c.update(zip("ǎăěĕëçÿǍĂĚĔÇ", "ӑӑӗӗёҫӳӐӐӖӖҪ"))
    else:
        c.update(zip("ÿŸĕ", "ӱӰӗ"))
        c["ë"] = "ё"
        if lang == "kjh":
            c["ç"] = "ӌ"
        if lang == "sah":
            c["h"], c["ҕ"] = "һ", "ҕ"
    la = dict(TO_LAT)
    if lang == "tat":
        la.update({"ә": "ä", "ө": "ö", "Ә": "Ä", "Ө": "Ö"})
    if lang == "chv":
        la.update({"ӑ": "ă", "ӗ": "ĕ"})
    out = []
    for t in re.split(r"([\s\-/]+)", word):
        if MIXED.search(t):
            cyr = "".join(c.get(x, x) for x in t)
            lat = "".join(la.get(x, x) for x in t)
            if lang in CYR_LANGS and len(re.findall("[" + CYR + "]", t)) > 2 * len(re.findall("[" + LAT + "]", t)):
                cyr = "".join(SOUND.get(x, x) for x in cyr)
            ok_c, ok_l = not re.search("[" + LAT + "]", cyr), not re.search("[" + CYR + "]", lat)
            if ok_c and (lang in CYR_LANGS or not ok_l):
                t = cyr
            elif ok_l:
                t = lat
            else:
                return None
        out.append(t)
    return "".join(out)


def repair(lang, lemma, layer="", cognate=False):
    """(why, repaired word or None when it is not a word); (None, word) when nothing is wrong"""
    s = lemma.strip()
    cog = cognate
    if TEMPLATE.search(s):
        return "template", None
    if lang == "kaz" and re.search("[A-Za-z]", s) and not re.search("[" + CYR + "]", s) and ENG_LABEL.search(s):
        return "english", None
    if not re.search(r"[^\W\d_]", s):
        return ("number", None) if re.fullmatch(r"[\d\s.,:/^+()°%–-]*\d[\d\s.,:/^+()°%–-]*", s) else (None, lemma)
    if lang == "aze" and s in AZE_UZBEK or lang == "tuk" and s in TUK_ENGLISH:
        return "marks", None
    if "motion verb" in s or s == "bV(C)":
        return "notation", None
    why = None

    def step(name, t):
        nonlocal s, why
        t = re.sub(r"\s+", " ", t).strip()
        if t != s:
            s, why = t, why or name

    step("marks", re.sub(r"^w:[a-z]{2,3}:|\s+w:[a-z]{2,3}$", "", s))
    if re.match(r"\?", s):
        step("notation", re.sub(r"^(\?+\s*)+", "", s))
    if cog:
        t = re.sub(r"\[[^\]]*\]", "", s)
        t = re.split(r"\s+~\s+|\s+etc\.", t)[0]
        t = t.replace("(:)", "")
        t = re.sub(r"\(([^)]*)\)", r"\1", t)
        t = re.sub(r"(?<=\w):", "ː", t)
        step("notation", re.split(r"\s*,", t)[0] if re.search(r",", t) else t)
    elif lang == "tur" and re.search(r"\w:([A-Z]{2}|\d+)$", s) and layer == "nc":
        step("marks", re.sub(r":([A-Z]{2}|\d+)$", "", s))
    elif lang == "bak" and re.fullmatch(r"(.+):\1", s):
        step("marks", s.split(":")[0])
    elif lang == "tuk" and re.search(r"\w:\w?", s):
        if re.search(r"\d", s):
            return "marks", None
        step("marks", re.sub(r"^tk:", "", s))
        if s == "ýok:ý":
            return "marks", None
        step("marks", s.replace(":", ""))
    # markup
    if "''" in s:
        t = re.sub(r"''[^']*[а-яё][^']*''", " ", s)
        t = re.sub(r"(?<=\w)''(?=\w)", "ʼ", t) if not re.match(r"''", t) and t.count("''") == 1 else t
        t = t.replace("''", " " if re.search(r"'' ''", t) else "").strip(' "\'')
        if not re.search(r"\w", t):
            return "marks", None
        step("marks", t)
    if "{" in s or "}" in s:
        t = re.sub(r"%", "", s)
        t = re.sub(r"\{.*$", "", t) if lang == "uzb" else re.sub(r"\{[^{}]+\}", "", t)
        step("marks", re.sub(r"^[{}.\s]+|[{}\s]+$", "", t))
    if "%" in s:
        if lang == "tur" or s.startswith("%"):
            return "marks", None
        if lang == "kaa" and re.search(r"[{}]%$".format(CYR), s):
            step("marks", s[:-1] + "ў")                                  # % is a misread ў
        else:
            step("marks", s.replace("%", " " if lang == "aze" else ""))
    if "=" in s and s != "=":
        if lang not in ("kaz", "kaa", "kjh", "tyv"):
            return "marks", None
        if lang == "kaz":
            if re.match(r"= ?[A-Za-z(]", s):
                return "english", None
            if re.search("[A-Za-z]", s):
                return "english", None
            step("marks", s.lstrip("= "))
        else:
            step("marks", re.sub(r"^= ?", "-", s).replace("=", "-"))
    if "*" in s and not re.search(r"\d\*\d", s):
        if lang == "tur" or "несов" in s:
            return "marks", None
        step("marks", re.sub(r"\s+Skt\..*", "", s).replace("*", ""))
    if re.search(r"[\w]\s*[,;]+$", s):
        t = re.sub(r"[\s',;]+$", "", s)
        step("marks", t.split(",")[0] if lang in ("ybe", "kum") else t)
    elif re.search(r"\w:$", s):
        step("marks", s.rstrip(":"))
    if "_" in s:
        if lang == "tur" or lang == "sah" and any(len(p) < 4 or not re.search("[аоуыэиөүеёюя]", p) for p in s.split("_")):
            return "marks", None
        step("marks", s.replace("_", " "))
    if "+" in s and lang != "tur" and not re.search(r"C\+\+|\+\+", s):
        if re.match(r"\+\w+$", s):
            step("marks", "-" + s[1:])
        elif layer == "gpl" or re.search(r"[{0}]\+[{0}]".format(CYR), s):
            return "marks", None
    if lang == "kaa" and not re.search(r"^[A-ZА-Я]\w+ [IІ]+$", s):
        t = re.sub(r"^[IІ]+(\.\s*|\s+)(?=\w)|(\.\s*|\s+)[IІ]+$", "", s)
        t = re.sub(r"[.\s]*\bII?$", "", t) if t != s else t
        if s.startswith("//") or t != s and RUSSIAN.search(t):
            return "marks", None                                         # a Russian verb or adjective behind the number
        step("marks", t)
    if lang == "kaz":
        t = re.sub(r"^(n|vt|vi|v|adj|adv|prep) (?=[«{}])".format(CYR), "", s)
        t = re.sub(r"^[AА]\.(adj|exclamation|adv|n|v)\b\s*", "", t)
        if not t.strip():
            return "marks", None
        step("marks", t.strip("«") if t != s else t)
    s2 = s.replace("Fe!emenk", "Felemenk")
    if lang == "tat" and re.search("[ђљњћџ]", s2):
        s2 = "".join(TAT_FONT.get(x, x) for x in s2)
    if re.search("[șțȘȚ]", s2) and not re.search("[ăĂ]|Tepeș", s2):
        s2 = s2.translate(str.maketrans("șțȘȚ", "şţŞŢ"))
    step("letters", s2)
    t = letters(s, lang)
    if t is None:
        return "letters", None
    step("letters", t)
    if not re.search(r"[^\W\d_]", s):
        return why, None
    return why, s
