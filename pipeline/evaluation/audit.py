"""Data-quality audit of the merged lexicon: what kinds of errors are there, how often, in which languages.

    python3 -m evaluation.audit                  # data/merged/* -> data/eval/AUDIT.md + data/eval/audit_flags.parquet
    python3 -m evaluation.audit --examples 15    # more examples per check and language

The ERROR TYPES list below is the full catalogue of what can go wrong (also printed at the top of AUDIT.md);
every entry marked `auto` is checked here, the others need people or other data (they are listed so they are
not forgotten). Checks only report: nothing in the data is changed.
"""
import argparse
import collections
import os
import re
import sys
import time
import unicodedata

from converters.common.io import ROOT
from converters.merge.build import MERGED, q

EVAL = os.environ.get("TURKICLEX_EVAL") or os.path.join(ROOT, "data", "eval")

# ------------------------------------------------------------------------------------------------ catalogue
# (id, group, auto?, description)
ERROR_TYPES = [
    # A. one word split into several lexemes (duplicates)
    ("DUP-X-POS", "duplicates", True, "a lexeme without POS (X) next to a POS lexeme with the same key (the merge "
                                      "should join them; expected 0)"),
    ("DUP-CAP-I", "duplicates", True, "capital I lower-cased to dotless ı (Turkish rule) in a language without ı, "
                                      "e.g. Turkmen It -> ıt instead of it"),
    ("DUP-CAP-I-TWIN", "duplicates", True, "in languages with ı: a lexeme seen only with a capital I (Ibranice, IDE) "
                                           "next to the same word with i (ibranice): İ written as I"),
    ("DUP-DOTLESS", "duplicates", True, "two lexemes that differ only in ı/i written in lower case (often real "
                                        "pairs: kır/kir, ılık/ilik; listed for review)"),
    ("DUP-DIACRITIC", "duplicates", True, "Latin: same letters apart from diacritics (bâdâmî/badami, ilân/ilan; "
                                          "ASCII-fied spellings ýok/yok, duş/dus; scholarly ȫ, ā). Real letter "
                                          "contrasts can also land here (Turkmen ý/y): review per language"),
    ("DUP-APOSTROPHE", "duplicates", True, "differ only in apostrophes / modifier letters (Uzbek oʻ/o', Karakalpak "
                                           "old Latin a'/á, Turkish 'nin ...)"),
    ("DUP-HYPHEN-SPACE", "duplicates", True, "differ only in hyphen vs space vs nothing (iç güdü / içgüdü / iç-güdü)"),
    ("DUP-YO", "duplicates", True, "Cyrillic ё vs е (and ӗ/е in Chuvash typing)"),
    ("DUP-SOFT-HARD", "duplicates", True, "Cyrillic soft/hard sign present vs absent (апрель / апрел / апрелъ)"),
    ("DUP-CYR-LETTER", "duplicates", True, "language-specific Cyrillic letter typed as its Russian look-alike "
                                           "(Kazakh ұ/у, қ/к, ң/н, ғ/г, ө/о, ү/у, і/и, һ/х; Kyrgyz, Tatar, Bashkir "
                                           "...)"),
    ("DUP-DIGRAPH", "duplicates", True, "Latin digraph vs single letter (Uzbek sh/ş, ch/ç, ng/ñ; Uyghur gh/ğ, zh/j)"),
    ("DUP-CTS-SAME-SCRIPT", "duplicates", True, "same CTS spelling, same script, different key (spelling variants "
                                                "the normaliser did not unify)"),
    ("DUP-CTS-CROSS-SCRIPT", "duplicates", True, "same word in two scripts (Cyrillic/Latin, Arabic/Latin) not joined: "
                                                 "same CTS, different key"),
    ("DUP-POS-SPLIT", "duplicates", True, "one spelling with several POS: NOUN vs PROPN (capitalised sources), "
                                          "or 3+ POS (often noise from POS-less dictionaries)"),
    # B. junk in a lemma
    ("JUNK-MARKUP", "junk", True, "wiki / HTML markup: [[ ]] {{ }} | <tag> &amp; http"),
    ("JUNK-DIGIT", "junk", True, "digits in a lemma (often fine for names; numbers, years, '1)' numbering)"),
    ("JUNK-PUNCT", "junk", True, "punctuation inside: brackets ( ) [ ], slash, comma, semicolon, quotes, ?, !"),
    ("JUNK-ABBR", "junk", True, "ends with a period / looks like a label or abbreviation (адъектив., см.)"),
    ("JUNK-AFFIX", "junk", True, "affix or bound morpheme as a word (-lar, -ли, ...-)"),
    ("JUNK-RECONSTRUCTED", "junk", True, "reconstructed form marker * outside Proto-Turkic"),
    ("JUNK-LONG", "junk", True, "longer than 40 characters or more than 5 words (a definition or a sentence)"),
    ("JUNK-SPACE", "junk", True, "leading/trailing/double spaces, tabs, line breaks"),
    ("JUNK-INVISIBLE", "junk", True, "zero-width or control characters, BOM, soft hyphen"),
    ("JUNK-COMBINING", "junk", True, "combining marks left in the text (stress U+0301, macron, dot) instead of "
                                     "precomposed letters"),
    ("JUNK-SINGLE", "junk", True, "a single letter as a word (except real one-letter words)"),
    ("JUNK-REPEAT", "junk", True, "a letter repeated 3+ times (ааа, хххх): OCR or typing noise"),
    ("JUNK-UPPER", "junk", True, "all-capitals lemma of 3+ letters: acronyms, headings, OCR"),
    # C. wrong script / language
    ("SCRIPT-UNUSED", "script", True, "lemma in a script the language does not use (config/languages.json)"),
    ("SCRIPT-MIXED", "script", True, "letters of two scripts in one word (Latin a/o/e/p/c/x inside Cyrillic, or "
                                     "the reverse): homoglyph typing or OCR"),
    ("ALPHA-FOREIGN", "script", True, "letters outside the language's alphabet (Turkish ı/ğ in Uzbek, Kazakh "
                                      "і/ұ in Kyrgyz, Avar/Lezgian palochka in Kumyk ...): wrong language or typing; "
                                      "the detail says which other alphabets fit the word"),
    ("ARABIC-LATIN-MIX", "script", True, "Arabic-script word with Latin letters (half-converted ULY -> UEY, e.g. "
                                         "تۇرğۇز)"),
    ("LANG-RUSSIAN-ONLY", "script", True, "Cyrillic word identical to a Russian lexeme, from one source only: "
                                          "usually a shared loan (чемпион), sometimes a Russian word or name filed "
                                          "under a Turkic language (informational)"),
    ("LANG-ENGLISH-ONLY", "script", True, "Latin word identical to an English lexeme in a Cyrillic-script language"),
    # D. lemma / form confusion
    ("FORM-AS-LEMMA", "forms", True, "a lexeme whose spelling is listed as an inflected form of another lexeme of "
                                     "the language (суы next to су): a form became an entry"),
    ("FORM-SHARED", "forms", True, "one inflected form attached to 20+ lexemes (bad paradigm or generator noise)"),
    ("FORM-SCRIPT", "forms", True, "a form in a script other than its lexeme's lemma and not marked as a "
                                   "spelling variant"),
    # E. translations
    ("TR-POS-MISMATCH", "translations", True, "translation between a NOUN and a VERB (both with known POS)"),
    ("TR-HUB", "translations", True, "a lexeme with 60+ translations into one language (a hub: very general or "
                                     "a parsing error that glued many words to one)"),
    ("TR-PHRASE", "translations", True, "a translation whose other side has 5+ words (a definition, not a word)"),
    ("TR-SAME-LANG", "translations", True, "a translation within one language (synonym stored as translation)"),
    ("TR-IDENTICAL-RU", "translations", True, "a Turkic word 'translated' by the identical Russian spelling with "
                                              "nothing else: loans fine, transliteration artefacts not"),
    # F. concepts
    ("CONCEPT-MANY", "concepts", True, "a lexeme with 30+ concepts (polysemy noise from automatic wordnets)"),
    ("CONCEPT-POS", "concepts", True, "concept POS (from its WordNet offset) differs from the lexeme POS"),
    # G. not checkable automatically (listed for completeness)
    ("WRONG-TRANSLATION", "manual", False, "plain wrong translation pairs (needs judges)"),
    ("WRONG-SENSE", "manual", False, "right word, wrong sense/concept (needs judges)"),
    ("FALSE-FRIEND", "manual", False, "cognate-looking words with different meanings across languages"),
    ("DIALECT-VS-STANDARD", "manual", False, "dialect or archaic spelling filed as the standard language"),
    ("OCR-SUBSTITUTION", "manual", False, "OCR letter confusions that still produce valid letters (rn/m, 0/о, l/I)"),
    ("WRONG-LEMMA-CHOICE", "manual", False, "the citation form chosen differs between sources (verb infinitive vs "
                                            "stem, Kazakh оқу vs оқ); partly handled by step-1 verb links"),
]

# ------------------------------------------------------------------------------------------------ alphabets
RU = set("абвгдеёжзийклмнопрстуфхцчшщъыьэюя")
CYR = {
    "kaz": RU | set("әғқңөұүһі"), "kir": RU | set("ңөү"), "tat": RU | set("әөүҗңһ"),
    "bak": RU | set("әөүғҡңҙҫһ"), "chv": RU | set("ӑӗҫӳ"), "sah": RU | set("ҕҥөһү"), "kum": RU, "krc": RU,
    "nog": RU, "tyv": RU | set("ңөү"), "kjh": RU | set("ғіңӧӱӌ"), "alt": RU | set("јҥӧӱ"), "atv": RU | set("јҥӧӱ"),
    "cjs": RU | set("ғіңӧӱ"), "dlg": RU | set("ҕҥөһү"), "uzb": RU | set("ўқғҳ"), "tuk": RU | set("җңөүә"),
    "kaa": RU | set("әғқңөүўҳ"), "aze": RU | set("ғәјһөүҹҝ"), "crh": RU | set("ӧӱ"), "gag": RU | set("ӧӱӓ"),
    "uig": RU | set("әғқңөүҗһ"), "ru": RU,
}
LAT = {
    "tur": set("abcçdefgğhıijklmnoöprsştuüvyzâîû"), "aze": set("abcçdeəfgğhxıijkqlmnoöprsştuüvyz"),
    "tuk": set("abçdeäfghijžklmnňoöprsştuüwyýz"), "uzb": set("abcdefghijklmnopqrstuvxyzʼ"),       # c only in the digraph ch
    "kaa": set("aábdefgǵhxıijkqlmnńoópqrstuúvwyzʼ"), "crh": set("abcçdefgğhıijklmnñoöpqrsştuüvyz"),
    "gag": set("aäbcçdeêfgğhıijklmnoöprsşţtuüvyz"), "kaz": set("aäbdefgğhıijkqlmnñoöprsştuūüvyz"),
    "tat": set("aəbcçdefgğhıijkqlmnñoɵprsştuüvwxyz"), "uig": set("abdeéfghijklmnoöpqrstuüvwxyz"),
    "slr": set("abcçdefgğhıijklmnoöprsştuüvwxyz"), "klj": set("abcçdefgğhıijklmnñoöprsştuüvwxyzä"),
    "ybe": set("abcdefghijklmnopqrstuvwxyzäöüıšžčŋ"), "kdr": set("abcçdefgğhıijklmnñoöprsştuüvyzʼś"),
    "en": set("abcdefghijklmnopqrstuvwxyz"),
}
I_LANGS = {"tur", "aze", "crh", "gag", "kaa", "kaz", "tat", "slr", "klj", "kdr"}     # Latin alphabets with ı
CYR_LOOKALIKE = {"kaz": "ұу қк ңн ғг өо үу іи һх әа", "kir": "ңн өо үу", "tat": "әа өо үу җж ңн һх",
                 "bak": "әа өо үу ғг ҡк ңн ҙз ҫс һх", "chv": "ӑа ӗе ҫс ӳу", "sah": "ҕг ҥн өо һх үу",
                 "tyv": "ңн өо үу", "kjh": "ғг іи ңн ӧо ӱу ӌч", "alt": "јй ҥн ӧо ӱу", "uzb": "ўу қк ғг ҳх",
                 "kaa": "әа ғг қк ңн өо үу ўу ҳх", "tuk": "җж ңн өо үу әа"}
LATIN_HOMO = set("aceopxyiABCEHKMOPTXy")         # Latin letters that look Cyrillic
DIGRAPHS = {"uzb": [("sh", "ş"), ("ch", "ç"), ("ng", "ñ"), ("gʼ", "ğ"), ("oʼ", "ö")],
            "uig": [("gh", "ğ"), ("zh", "j"), ("sh", "ş"), ("ch", "ç"), ("ng", "ñ")],
            "kaa": [("sh", "ş"), ("ch", "ç")]}
MARKUP = re.compile(r"\[\[|\]\]|\{\{|\}\}|\||<[a-z/][^>]*>|&[a-z]+;|&#\d+;|https?:|www\.", re.I)
PUNCT = re.compile(r"[()\[\]/\\,;:?!\"“”«»„]")
REPEAT = re.compile(r"(\w)\1\1", re.U)
INVISIBLE = re.compile("[​-‏ -‮⁠-⁤﻿­\x00-\x1f\x7f]")


def script_of_char(ch):
    try:
        n = unicodedata.name(ch)
    except ValueError:
        return ""
    for k, s in (("LATIN", "Latn"), ("CYRILLIC", "Cyrl"), ("ARABIC", "Arab"), ("GREEK", "Grek"), ("HEBREW", "Hebr"),
                 ("CJK", "Hani"), ("OLD TURKIC", "Orkh")):
        if n.startswith(k):
            return s
    return "other"


def strip_marks(s):
    return unicodedata.normalize("NFC", "".join(c for c in unicodedata.normalize("NFD", s)
                                                if unicodedata.category(c) != "Mn"))


class Audit:
    def __init__(self, memory, examples, langs=None):
        import duckdb
        self.db = duckdb.connect()
        self.db.execute("SET memory_limit='{}'".format(memory))
        self.db.execute("SET preserve_insertion_order=false")
        self.tmp = os.path.join(EVAL, "_audit_tmp")
        os.makedirs(self.tmp, exist_ok=True)
        self.db.execute("SET temp_directory={}".format(q(self.tmp)))
        self.n_ex = examples
        self.langs = langs
        self.t0 = time.time()
        keep = ""
        if langs:   # a quick run on some languages (+ the pivots the checks compare with)
            keep = "('{}')".format("', '".join(sorted(set(langs) | {"ru", "en"})))
        for t, col in (("lexemes", "lang"), ("forms", "split_part(lexeme_id, ':', 1)"),
                       ("translations", "split_part(lexeme_a, ':', 1)"), ("senses", "split_part(lexeme_id, ':', 1)"),
                       ("concepts", None)):
            w = " WHERE {} IN {}".format(col, keep) if keep and col else ""
            self.db.execute("CREATE VIEW {} AS SELECT * FROM read_parquet({}){}".format(
                t, q(os.path.join(MERGED, t + ".parquet")), w))
        import json
        with open(os.path.join(ROOT, "config", "languages.json"), encoding="utf-8") as fh:
            self.scripts = {l["code"]: set(l["scripts"]) for l in json.load(fh)["languages"]}
        self.scripts.update({"ru": {"Cyrl"}, "en": {"Latn"}, "de": {"Latn"}, "fr": {"Latn"}})
        self.flags = []                           # (lexeme_id, lang, check, detail)
        self.foreign_chars = collections.defaultdict(collections.Counter)

    def log(self, m):
        print("  {} ({:.0f} s)".format(m, time.time() - self.t0), file=sys.stderr, flush=True)

    def flag(self, lid, lang, check, detail=""):
        self.flags.append((lid, lang, check, detail))

    # ---------------------------------------------------------------------------------------- per-lexeme pass
    def lexeme_pass(self):
        import pyarrow as pa
        import pyarrow.parquet as pq
        cur = self.db.execute("""SELECT lexeme_id, lang, key, upos, lemma, cts, spellings, n_sources FROM lexemes
                                 WHERE lang NOT IN ('zh')""")
        aux_path = os.path.join(self.tmp, "aux.parquet")
        writer = None
        n = 0
        cols = ["lexeme_id", "lang", "key", "upos", "script", "n_sources", "lemma", "cts_low", "s_diac", "s_apos",
                "s_hyph", "s_yo", "s_soft", "s_cyr", "s_digr", "s_dotless", "cap_i_only"]
        while True:
            rows = cur.fetchmany(200_000)
            if not rows:
                break
            out = {c: [] for c in cols}
            for lid, lang, key, upos, lemma, cts, spellings, nsrc in rows:
                lemma = lemma or ""
                k = re.sub(r"^(cts|norm):", "", key or "")
                scr = collections.Counter(script_of_char(c) for c in lemma if c.isalpha())
                main = scr.most_common(1)[0][0] if scr else ""
                self.char_checks(lid, lang, lemma, k, scr, main, upos)
                forms = [s["form"] for s in (spellings or []) if s.get("form")]
                cap_i_only = bool(forms) and all("I" in f for f in forms) and "ı" in k
                letters = k
                out["lexeme_id"].append(lid)
                out["lang"].append(lang)
                out["key"].append(key)
                out["upos"].append(upos)
                out["script"].append(main)
                out["n_sources"].append(nsrc)
                out["lemma"].append(lemma)
                out["cts_low"].append((cts or "").lower())
                out["s_diac"].append(strip_marks(letters).replace("ı", "ı"))
                out["s_apos"].append(re.sub(r"[ʼ'’‘`´ʹ]", "", letters))
                out["s_hyph"].append(re.sub(r"[\s\-‐–]+", "", letters))
                out["s_yo"].append(letters.replace("ё", "е") if main == "Cyrl" else letters)
                out["s_soft"].append(letters.replace("ь", "").replace("ъ", "") if main == "Cyrl" else letters)
                cy = letters
                if main == "Cyrl" and lang in CYR_LOOKALIKE:
                    for pair in CYR_LOOKALIKE[lang].split():
                        cy = cy.replace(pair[0], pair[1])
                out["s_cyr"].append(cy)
                dg = letters
                for a, b in DIGRAPHS.get(lang, []):
                    dg = dg.replace(b, a)
                out["s_digr"].append(dg)
                out["s_dotless"].append(letters.replace("ı", "i") if main == "Latn" else letters)
                out["cap_i_only"].append(cap_i_only)
            t = pa.table(out)
            if writer is None:
                writer = pq.ParquetWriter(aux_path, t.schema)
            writer.write_table(t)
            n += len(rows)
        writer.close()
        self.db.execute("CREATE TABLE aux AS SELECT * FROM read_parquet({})".format(q(aux_path)))
        self.log("lexeme pass: {:,} lexemes".format(n))

    def char_checks(self, lid, lang, lemma, k, scr, main, upos):
        if MARKUP.search(lemma):
            self.flag(lid, lang, "JUNK-MARKUP", lemma)
        if any(c.isdigit() for c in lemma):
            self.flag(lid, lang, "JUNK-DIGIT", lemma)
        if PUNCT.search(lemma):
            self.flag(lid, lang, "JUNK-PUNCT", lemma)
        if lemma.endswith(".") and len(lemma) > 1:
            self.flag(lid, lang, "JUNK-ABBR", lemma)
        if (lemma.startswith("-") or lemma.endswith("-")) and len(lemma) > 1:
            self.flag(lid, lang, "JUNK-AFFIX", lemma)
        if "*" in lemma and lang != "trk-pro":
            self.flag(lid, lang, "JUNK-RECONSTRUCTED", lemma)
        if len(lemma) > 40 or len(lemma.split()) > 5:
            self.flag(lid, lang, "JUNK-LONG", lemma[:80])
        if lemma != lemma.strip() or "  " in lemma or "\t" in lemma or "\n" in lemma:
            self.flag(lid, lang, "JUNK-SPACE", repr(lemma))
        if INVISIBLE.search(lemma.replace("\u200c", "") if main == "Arab" else lemma):   # ZWNJ is Persian-Arabic spelling
            self.flag(lid, lang, "JUNK-INVISIBLE", repr(lemma))
        if any(unicodedata.category(c) == "Mn" for c in unicodedata.normalize("NFC", lemma)) and main != "Arab":
            self.flag(lid, lang, "JUNK-COMBINING", lemma)
        letters = [c for c in lemma if c.isalpha()]
        if len(letters) == 1 and len(lemma.strip()) == 1:
            self.flag(lid, lang, "JUNK-SINGLE", lemma)
        if REPEAT.search(lemma.lower()) and not lemma.isupper():
            self.flag(lid, lang, "JUNK-REPEAT", lemma)
        if len(letters) >= 3 and lemma.isupper() and upos != "PROPN":
            self.flag(lid, lang, "JUNK-UPPER", lemma)
        allowed = self.scripts.get(lang)
        if main and allowed and main not in allowed:
            self.flag(lid, lang, "SCRIPT-UNUSED", "{} ({})".format(lemma, main))
        real = {s for s in scr if s not in ("other", "")}
        if len(real) > 1:
            if main == "Arab" and "Latn" in real:
                self.flag(lid, lang, "ARABIC-LATIN-MIX", lemma)
            else:
                odd = "".join(c for c in lemma if c.isalpha() and script_of_char(c) != main)
                self.flag(lid, lang, "SCRIPT-MIXED", "{} [{}]".format(lemma, odd))
        alpha = (CYR if main == "Cyrl" else LAT if main == "Latn" else {}).get(lang)
        if alpha:
            bad = {c for c in k if c.isalpha() and c not in alpha and script_of_char(c) == main}
            if bad:
                for c in bad:
                    self.foreign_chars[lang][c] += 1
                table = CYR if main == "Cyrl" else LAT
                letters_k = {c for c in k if c.isalpha()}
                fits = [l for l, al in table.items() if l not in (lang, "ru", "en") and letters_k <= al]
                self.flag(lid, lang, "ALPHA-FOREIGN", "{} [{}]{}".format(
                    lemma, "".join(sorted(bad)), " fits " + ",".join(sorted(fits)[:6]) if fits else ""))
        if main == "Latn" and lang not in I_LANGS and lang not in LAT.keys() - I_LANGS - {"tuk", "uzb", "uig"}:
            pass
        if main == "Latn" and "ı" in k and lang not in I_LANGS and "I" in lemma:
            self.flag(lid, lang, "DUP-CAP-I", lemma)

    # ---------------------------------------------------------------------------------------- relational checks
    def dup_groups(self, check, col, where="", extra=""):
        """lexemes of one language that share col but differ in key"""
        rows = self.db.execute("""
            WITH g AS (SELECT lang, {c} AS s, list(DISTINCT lemma)[1:4] AS spellings FROM aux
                       WHERE coalesce({c}, '') <> '' {w} GROUP BY 1, 2 HAVING count(DISTINCT key) > 1 {x})
            SELECT a.lexeme_id, a.lang, a.lemma, g.spellings FROM aux a JOIN g ON g.lang = a.lang AND g.s = a.{c}
            {w2}""".format(c=col, w=where, x=extra, w2=("WHERE " + where[4:].replace("script", "a.script")
                                                         .replace("lang IN", "a.lang IN")) if where else "")).fetchall()
        for lid, lang, lemma, sp in rows:
            self.flag(lid, lang, check, " ~ ".join(sp))
        self.log("{}: {:,}".format(check, len(rows)))

    def relational(self):
        self.dup_groups("DUP-DIACRITIC", "s_diac", "AND script = 'Latn'")
        self.dup_groups("DUP-APOSTROPHE", "s_apos")
        self.dup_groups("DUP-HYPHEN-SPACE", "s_hyph")
        self.dup_groups("DUP-YO", "s_yo", "AND script = 'Cyrl'")
        self.dup_groups("DUP-SOFT-HARD", "s_soft", "AND script = 'Cyrl'")
        self.dup_groups("DUP-CYR-LETTER", "s_cyr", "AND script = 'Cyrl'")
        self.dup_groups("DUP-DIGRAPH", "s_digr", "AND lang IN ('uzb', 'uig', 'kaa') AND script = 'Latn'")
        # dotless pairs (lower-case on both sides) vs capital-I twins
        rows = self.db.execute("""
            SELECT a.lexeme_id, a.lang, a.lemma, b.lemma, a.cap_i_only FROM aux a JOIN aux b
              ON b.lang = a.lang AND b.key = replace(a.key, 'ı', 'i') AND b.key <> a.key
            WHERE a.script = 'Latn' AND position('ı' IN a.key) > 0""").fetchall()
        for lid, lang, la, lb, cap in rows:
            self.flag(lid, lang, "DUP-CAP-I-TWIN" if cap else "DUP-DOTLESS", "{} ~ {}".format(la, lb))
        self.log("dotless pairs: {:,}".format(len(rows)))
        # same CTS, different key: within one script / across scripts
        rows = self.db.execute("""
            WITH g AS (SELECT lang, cts_low, count(DISTINCT key) AS nk, count(DISTINCT script) AS ns FROM aux
                       WHERE cts_low <> '' AND lang NOT IN ('en', 'ru', 'de', 'fr') GROUP BY 1, 2 HAVING count(DISTINCT key) > 1)
            SELECT a.lexeme_id, a.lang, a.lemma, a.script, g.ns, g.cts_low FROM aux a JOIN g USING (lang, cts_low)""").fetchall()
        for lid, lang, lemma, scr, ns, c in rows:
            self.flag(lid, lang, "DUP-CTS-CROSS-SCRIPT" if ns > 1 else "DUP-CTS-SAME-SCRIPT",
                      "{} ({}) ~ {}".format(lemma, scr, c))
        self.log("same CTS: {:,}".format(len(rows)))
        rows = self.db.execute("""SELECT x.lexeme_id, x.lang, x.lemma FROM aux x WHERE x.upos = 'X' AND EXISTS (
                                     SELECT 1 FROM aux y WHERE y.lang = x.lang AND y.key = x.key AND y.upos <> 'X')""").fetchall()
        for lid, lang, lemma in rows:
            self.flag(lid, lang, "DUP-X-POS", lemma)
        rows = self.db.execute("""
            WITH g AS (SELECT lang, key, list(DISTINCT upos) AS ps FROM aux WHERE upos <> 'X' GROUP BY 1, 2
                       HAVING (list_contains(list(upos), 'PROPN') AND list_contains(list(upos), 'NOUN'))
                           OR count(DISTINCT upos) >= 3)
            SELECT a.lexeme_id, a.lang, a.lemma, g.ps FROM aux a JOIN g USING (lang, key) WHERE a.upos <> 'X'""").fetchall()
        for lid, lang, lemma, ps in rows:
            self.flag(lid, lang, "DUP-POS-SPLIT", "{} {}".format(lemma, "/".join(sorted(ps))))
        self.log("POS splits: {:,}".format(len(rows)))
        # language identity
        rows = self.db.execute("""
            SELECT a.lexeme_id, a.lang, a.lemma FROM aux a JOIN aux r ON r.lang = 'ru' AND r.key = a.key
            WHERE a.script = 'Cyrl' AND a.lang NOT IN ('ru') AND a.n_sources <= 1""").fetchall()
        for lid, lang, lemma in rows:
            self.flag(lid, lang, "LANG-RUSSIAN-ONLY", lemma)
        rows = self.db.execute("""
            SELECT a.lexeme_id, a.lang, a.lemma FROM aux a JOIN aux e ON e.lang = 'en' AND e.key = a.key
            WHERE a.script = 'Latn' AND a.lang IN ('kir', 'bak', 'chv', 'sah', 'kum', 'krc', 'nog', 'tyv', 'kjh', 'alt')
            """).fetchall()
        for lid, lang, lemma in rows:
            self.flag(lid, lang, "LANG-ENGLISH-ONLY", lemma)
        self.log("language identity")
        # forms
        rows = self.db.execute("""
            SELECT l.lexeme_id, l.lang, l.lemma, f.lexeme_id FROM aux l
            JOIN forms f ON f.form_norm = l.key AND split_part(f.lexeme_id, ':', 1) = l.lang AND f.lexeme_id <> l.lexeme_id
                 AND list_contains(f.kinds, 'inflected')
            WHERE l.n_sources <= 1 AND l.lang NOT IN ('en', 'ru', 'de', 'fr')""").fetchall()
        seen = set()
        for lid, lang, lemma, other in rows:
            if lid not in seen:
                seen.add(lid)
                self.flag(lid, lang, "FORM-AS-LEMMA", "{} = form of {}".format(lemma, other))
        rows = self.db.execute("""
            SELECT split_part(lexeme_id, ':', 1) AS lang, form_norm, count(DISTINCT lexeme_id) AS n FROM forms
            WHERE list_contains(kinds, 'inflected') GROUP BY 1, 2 HAVING count(DISTINCT lexeme_id) >= 20""").fetchall()
        for lang, f, n in rows:
            self.flag("form:" + f, lang, "FORM-SHARED", "{} on {} lexemes".format(f, n))
        rows = self.db.execute("""
            SELECT f.lexeme_id, a.lang, a.lemma, f.form, f.script FROM forms f JOIN aux a USING (lexeme_id)
            WHERE f.script IS NOT NULL AND f.script <> '' AND a.script <> '' AND f.script <> a.script
              AND NOT list_has_any(f.kinds, ['variant', 'romanization', 'alternative', 'canonical', 'transliteration'])
              AND a.lang NOT IN ('en', 'ru', 'de', 'fr')""").fetchall()
        for lid, lang, lemma, form, s in rows:
            self.flag(lid, lang, "FORM-SCRIPT", "{} has form {} ({})".format(lemma, form, s))
        self.log("forms")
        # translations
        rows = self.db.execute("""
            SELECT t.lexeme_a, t.lexeme_b FROM translations t
            WHERE (t.lexeme_a LIKE '%#NOUN' AND t.lexeme_b LIKE '%#VERB') OR (t.lexeme_a LIKE '%#VERB' AND t.lexeme_b LIKE '%#NOUN')""").fetchall()
        for a, b in rows:
            self.flag(a, a.split(":")[0], "TR-POS-MISMATCH", "{} = {}".format(a, b))
        rows = self.db.execute("""
            WITH e AS (SELECT lexeme_a AS x, lexeme_b AS y FROM translations UNION ALL SELECT lexeme_b, lexeme_a FROM translations)
            SELECT x, split_part(y, ':', 1), count(*) FROM e GROUP BY 1, 2 HAVING count(*) >= 60""").fetchall()
        for x, l2, n in rows:
            self.flag(x, x.split(":")[0], "TR-HUB", "{} translations into {}".format(n, l2))
        rows = self.db.execute("""
            SELECT lexeme_a, lexeme_b FROM translations
            WHERE len(string_split(split_part(split_part(lexeme_b, '#', 1), ':', -1), ' ')) >= 5
               OR len(string_split(split_part(split_part(lexeme_a, '#', 1), ':', -1), ' ')) >= 5""").fetchall()
        for a, b in rows:
            self.flag(a, a.split(":")[0], "TR-PHRASE", "{} = {}".format(a, b))
        rows = self.db.execute("""SELECT lexeme_a, lexeme_b FROM translations
                                  WHERE split_part(lexeme_a, ':', 1) = split_part(lexeme_b, ':', 1)""").fetchall()
        for a, b in rows:
            self.flag(a, a.split(":")[0], "TR-SAME-LANG", "{} = {}".format(a, b))
        rows = self.db.execute("""
            WITH t AS (SELECT lexeme_a AS x, lexeme_b AS y FROM translations UNION ALL SELECT lexeme_b, lexeme_a FROM translations),
                 c AS (SELECT x, count(*) AS n FROM t GROUP BY 1)
            SELECT t.x, t.y FROM t JOIN c USING (x)
            WHERE c.n = 1 AND split_part(t.y, ':', 1) = 'ru' AND split_part(t.x, ':', 1) <> 'ru'
              AND split_part(split_part(t.x, '#', 1), ':', -1) = split_part(split_part(t.y, '#', 1), ':', -1)""").fetchall()
        for x, y in rows:
            self.flag(x, x.split(":")[0], "TR-IDENTICAL-RU", "{} = {}".format(x, y))
        self.log("translations")
        # concepts
        rows = self.db.execute("""SELECT lexeme_id, count(DISTINCT concept_id) FROM senses WHERE concept_id IS NOT NULL
                                  GROUP BY 1 HAVING count(DISTINCT concept_id) >= 30""").fetchall()
        for lid, n in rows:
            self.flag(lid, lid.split(":")[0], "CONCEPT-MANY", "{} concepts".format(n))
        rows = self.db.execute("""
            SELECT s.lexeme_id, s.concept_id, c.pwn30 FROM senses s JOIN concepts c USING (concept_id)
            WHERE c.pwn30 IS NOT NULL AND s.lexeme_id NOT LIKE '%#X' AND s.lexeme_id NOT LIKE '%#PROPN'
              AND ((s.lexeme_id LIKE '%#NOUN' AND right(c.pwn30, 1) <> 'n') OR (s.lexeme_id LIKE '%#VERB' AND right(c.pwn30, 1) <> 'v')
                   OR (s.lexeme_id LIKE '%#ADJ' AND right(c.pwn30, 1) NOT IN ('a', 's'))
                   OR (s.lexeme_id LIKE '%#ADV' AND right(c.pwn30, 1) <> 'r'))""").fetchall()
        for lid, cid, off in rows:
            self.flag(lid, lid.split(":")[0], "CONCEPT-POS", "{} {}".format(cid, off))
        self.log("concepts")

    # ---------------------------------------------------------------------------------------- report
    def report(self):
        import pyarrow as pa
        import pyarrow.parquet as pq
        os.makedirs(EVAL, exist_ok=True)
        if not self.flags:
            self.flags.append(("", "", "none", ""))
        tab = pa.table({"lexeme_id": [f[0] for f in self.flags], "lang": [f[1] for f in self.flags],
                        "chk": [f[2] for f in self.flags], "detail": [str(f[3]) for f in self.flags]})
        out = os.path.join(EVAL, "audit_flags.parquet")
        pq.write_table(tab, out)
        self.db.execute("CREATE TABLE flags AS SELECT * FROM read_parquet({})".format(q(out)))
        n_lex = dict(self.db.execute("SELECT lang, count(*) FROM lexemes GROUP BY 1").fetchall())
        langs = [r[0] for r in self.db.execute("""SELECT lang FROM lexemes WHERE lang NOT IN ('zh', 'en', 'ru', 'de', 'fr')
                                                   GROUP BY 1 HAVING count(*) >= 2000 ORDER BY count(*) DESC""").fetchall()]
        L = ["# Data-quality audit of the merged lexicon", "",
             "_{} in {:.1f} min; flags in data/eval/audit_flags.parquet (lexeme_id, lang, chk, detail)_".format(
                 time.strftime("%Y-%m-%d %H:%M"), (time.time() - self.t0) / 60), "",
             "## Catalogue of error types", "", "| id | group | checked | what |", "|---|---|---|---|"]
        for i, g, auto, d in ERROR_TYPES:
            L.append("| {} | {} | {} | {} |".format(i, g, "auto" if auto else "manual", d))
        km = os.path.join(MERGED, "keymap.parquet")
        if os.path.exists(km):
            rows = self.db.execute("SELECT rule, lang, count(*) FROM read_parquet({}) GROUP BY ALL ORDER BY 1, 3 DESC"
                                   .format(q(km))).fetchall()
            L += ["", "## Repaired in the merge (spelling variants joined; data/merged/keymap.parquet)", "",
                  "| rule | lang | spellings joined |", "|---|---|---:|"]
            L += ["| {} | {} | {:,} |".format(*r) for r in rows]
        totals = dict(self.db.execute("SELECT chk, count(DISTINCT lexeme_id) FROM flags GROUP BY 1").fetchall())
        L += ["", "## Totals (distinct lexemes flagged)", "", "| check | lexemes | share of all lexemes |", "|---|---:|---:|"]
        alln = sum(n_lex.values())
        for i, g, auto, d in ERROR_TYPES:
            if auto:
                L.append("| {} | {:,} | {:.2%} |".format(i, totals.get(i, 0), totals.get(i, 0) / max(alln, 1)))
        L += ["", "## Per language (distinct lexemes flagged; share of the language's lexemes in brackets)", "",
              "| check | " + " | ".join(langs) + " |", "|---|" + "---:|" * len(langs)]
        per = collections.defaultdict(dict)
        for chk, lang, n in self.db.execute("SELECT chk, lang, count(DISTINCT lexeme_id) FROM flags GROUP BY 1, 2").fetchall():
            per[chk][lang] = n
        for i, g, auto, d in ERROR_TYPES:
            if not auto:
                continue
            cells = []
            for l in langs:
                n = per[i].get(l, 0)
                cells.append("{:,} ({:.1%})".format(n, n / n_lex[l]) if n else "")
            L.append("| {} | ".format(i) + " | ".join(cells) + " |")
        L += ["", "## Letters outside the alphabet, per language (top 15)", ""]
        for lang, cnt in sorted(self.foreign_chars.items(), key=lambda kv: -sum(kv[1].values())):
            L.append("- {}: {}".format(lang, ", ".join("{} {:,}".format(c, n) for c, n in cnt.most_common(15))))
        L += ["", "## Examples (random, per check; languages with most flags first)", ""]
        for i, g, auto, d in ERROR_TYPES:
            if not auto or not totals.get(i):
                continue
            L += ["### {} ({:,})".format(i, totals[i]), "", d, ""]
            for lang, in self.db.execute("""SELECT lang FROM flags WHERE chk = ? GROUP BY 1 ORDER BY count(*) DESC
                                            LIMIT 6""", [i]).fetchall():
                ex = self.db.execute("""SELECT lexeme_id, detail FROM flags WHERE chk = ? AND lang = ?
                                        ORDER BY hash(lexeme_id || detail) LIMIT ?""", [i, lang, self.n_ex]).fetchall()
                L.append("- **{}**: ".format(lang) + "; ".join("`{}`".format(e[1][:70]) for e in ex))
            L.append("")
        path = os.path.join(EVAL, "AUDIT.md")
        with open(path, "w", encoding="utf-8") as fh:
            fh.write("\n".join(L) + "\n")
        print("report: " + path, file=sys.stderr)

    def run(self):
        self.lexeme_pass()
        self.relational()
        self.report()


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--memory", default="6GB")
    ap.add_argument("--examples", type=int, default=8)
    ap.add_argument("--langs", default="", help="only these languages (quick run), e.g. tuk,kum")
    a = ap.parse_args(argv)
    au = Audit(a.memory, a.examples, [l for l in a.langs.split(",") if l])
    import shutil
    try:
        au.run()
    finally:
        shutil.rmtree(au.tmp, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
