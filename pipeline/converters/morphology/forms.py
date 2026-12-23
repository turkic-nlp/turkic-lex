"""Inflected forms and usage evidence -> unified tables.

    python3 -m converters.morphology.forms                  # all
    python3 -m converters.morphology.forms --source ud

unimorph   data/raw/unimorph-turkic/ (11 languages) + unimorph-rus/: lemma <TAB> form <TAB> features
unimorph-pivots  data/raw/unimorph-pivots/{eng,deu,fra}.tsv, same format -> data/interim/unimorph-pivots/
           -> data/interim/unimorph/ entries (one per lemma + POS), forms (kind inflected, tags = UniMorph features)
ud         data/raw/ud-turkic/ (23 treebanks, CoNLL-U)
           -> data/interim/ud/ attestations: kind 'lemma' (lemma + UPOS + count) and kind 'form' (word form + count);
              tokens marked Lang=de/en in MISC (code-switching treebanks) are skipped; UD_Turkish-IMST is NC -> eval
wordlists  frequency lists (FrequencyWords tr/kk/ru, Tatar frequency list), word lists (Bashkir, Tatar, Uzbek),
           Hunspell dictionaries (Uzbek Latin + Cyrillic, Turkmen, Turkish)
           -> data/interim/wordlists/ attestations: kind 'form' (with freq where known), 'lemma', 'stem' (Hunspell),
              upos PROPN for name lists
Attestations do not create entries; stage 3/4 uses them as evidence that a lemma or form exists.
"""
import argparse
import collections
import glob
import os
import re
import sys

from ..common.io import Output, raw_path
from ..common.langs import WIKT
from ..common.text import script_of, normalize

UM_POS = {"N": "NOUN", "V": "VERB", "ADJ": "ADJ", "ADV": "ADV", "PRO": "PRON", "NUM": "NUM", "DET": "DET",
          "PROPN": "PROPN", "ADP": "ADP", "V.PTCP": "VERB", "V.CVB": "VERB", "V.MSDR": "VERB", "CONJ": "CCONJ",
          "INTJ": "INTJ", "PART": "PART"}
UD_LANG = {"Turkish": "tur", "Kazakh": "kaz", "Uyghur": "uig", "Tatar": "tat", "Kyrgyz": "kir", "Azerbaijani": "aze",
           "Uzbek": "uzb", "Ottoman_Turkish": "ota", "Turkish_German": "tur", "Turkish_English": "tur", "Yakut": "sah",
           "Bashkir": "bak", "Chuvash": "chv", "Turkmen": "tuk", "Old_Turkish": "otk"}
LETTER = re.compile(r"[^\W\d_]", re.U)


# ---------------------------------------------------------------- UniMorph
PIVOT_CODES = {"eng": "en", "deu": "de", "fra": "fr", "rus": "ru"}


def unimorph():
    files = [p for p in glob.glob(raw_path("unimorph-*", "*_unpacked", "*", "*"))
             if os.path.isfile(p) and re.fullmatch(r"[a-z]{3}", os.path.basename(p))]
    _unimorph("unimorph", files, "UniMorph inflection tables (CC BY-SA 3.0 where stated).")


def unimorph_pivots():
    """English, German and French tables (data/raw/unimorph-pivots/<code>.tsv) as their own source, so the
    lemmatize step can resolve inflected pivot words (cities -> city, Häuser -> Haus, maisons -> maison)."""
    files = sorted(glob.glob(raw_path("unimorph-pivots", "*.tsv")))
    _unimorph("unimorph-pivots", files, "UniMorph inflection tables for English, German, French. CC BY-SA 3.0.")


def _unimorph(name, files, description):
    with Output(name, layer="core", description=description) as out:
        for path in sorted(files):
            code = os.path.basename(path).split(".")[0]
            lang = PIVOT_CODES.get(code) or WIKT.get(code, code)
            out.input(path)
            lemmas = {}
            n = 0
            with open(path, encoding="utf-8", errors="replace") as f:
                for line in f:
                    p = line.rstrip("\n").split("\t")
                    if len(p) < 3 or not p[0] or not p[1]:
                        continue
                    lemma, form, feats = p[0].strip(), p[1].strip(), p[2].strip()
                    pos = feats.split(";")[0]
                    upos = UM_POS.get(pos, UM_POS.get(pos.split(".")[0], "X"))
                    key = (lemma, upos)
                    eid = "unimorph-{}:{}:{}".format(lang, lemma, upos)
                    if key not in lemmas:
                        lemmas[key] = True
                        sc = script_of(lemma)
                        out.add("entries", {"src_entry_id": eid, "lang": lang, "script": sc, "lemma": lemma,
                                            "lemma_norm": normalize(lemma, lang), "upos": upos, "src_pos": pos,
                                            "quality": "silver"})
                        out.add("forms", {"src_entry_id": eid, "form": lemma, "script": sc, "kind": "canonical"})
                    if form != lemma:
                        out.add("forms", {"src_entry_id": eid, "form": form, "script": script_of(form),
                                          "kind": "inflected", "tags": feats})
                    n += 1
            out.note("{}: {:,} lemmas, {:,} form rows".format(lang, len(lemmas), n))


# ---------------------------------------------------------------- UD
def ud():
    with Output("ud", layer="core", description="Universal Dependencies Turkic treebanks (CC BY-SA; IMST is NC -> eval).") as out:
        for tb in sorted(glob.glob(raw_path("ud-turkic", "*_unpacked", "UD_*"))):
            name = os.path.basename(tb).replace("-master", "")
            m = re.match(r"UD_(.+)-([A-Za-z]+)$", name)
            if not m:
                continue
            lang = UD_LANG.get(m.group(1))
            if not lang:
                out.note("{}: language not mapped".format(name))
                continue
            layer = "eval" if m.group(2) == "IMST" else "core"
            lem, frm = collections.Counter(), collections.Counter()
            tokens = 0
            for path in sorted(glob.glob(os.path.join(tb, "*.conllu"))):
                out.input(path)
                with open(path, encoding="utf-8") as f:
                    for line in f:
                        if not line or line[0] in "#\n":
                            continue
                        c = line.rstrip("\n").split("\t")
                        if len(c) < 10 or "-" in c[0] or "." in c[0]:
                            continue
                        if re.search(r"(?:^|\|)Lang=(de|en|deu|eng)\b", c[9]):
                            continue
                        if c[3] in ("PUNCT", "SYM", "X", "NUM") or not LETTER.search(c[1]):
                            continue
                        tokens += 1
                        frm[c[1]] += 1
                        if c[2] and c[2] != "_":
                            lem[(c[2], c[3])] += 1
            for (lemma, upos), n in lem.items():
                out.add("attestations", {"lang": lang, "word": lemma, "word_norm": normalize(lemma, lang), "kind": "lemma",
                                         "upos": upos, "freq": n, "layer": layer, "extra": {"treebank": name}})
            for form, n in frm.items():
                out.add("attestations", {"lang": lang, "word": form, "word_norm": normalize(form, lang), "kind": "form",
                                         "freq": n, "layer": layer, "extra": {"treebank": name}})
            out.note("{}: {:,} tokens, {:,} lemma types, {:,} form types (layer {})".format(name, tokens, len(lem), len(frm), layer))


# ---------------------------------------------------------------- frequency lists, word lists, Hunspell
def _first(pattern):
    hits = glob.glob(raw_path(*pattern.split("/")), recursive=True)
    return sorted(hits)


WORDLISTS = [
    # (glob under data/raw, lang, kind, upos, layer, parser)
    ("frequencywords/tr_full.txt", "tur", "form", "", "core", "freq_space"),
    ("frequencywords/kk_full.txt", "kaz", "form", "", "core", "freq_space"),
    ("frequencywords-ru/ru_full.txt", "ru", "form", "", "core", "freq_space"),
    ("wordlists-gpl/bashkort*_unpacked/*/tt/tt-dic-frequency.txt", "tat", "form", "", "gpl", "freq_paren"),
    ("wordlists-gpl/bashkort*_unpacked/*/tt/tt.txt", "tat", "lemma", "", "gpl", "plain"),
    ("wordlists-gpl/bashkort*_unpacked/*/ba/ba-all-words.txt", "bak", "form", "", "gpl", "plain"),
    ("wordlists-gpl/bashkort*_unpacked/*/ba/ba-names.txt", "bak", "lemma", "PROPN", "gpl", "plain"),
    ("wordlists-gpl/bashkort*_unpacked/*/ba/ba-geo-names.txt", "bak", "lemma", "PROPN", "gpl", "plain"),
    ("wordlists-gpl/kmashrab*_unpacked/*/*.wordlist", "uzb", "form", "", "gpl", "plain"),
    ("wordlists-gpl/kmashrab*_unpacked/*/*.root", "uzb", "stem", "", "gpl", "plain"),
    ("wordlists-gpl/kaharjan*_unpacked/*/words_list.txt", "uzb", "lemma", "", "gpl", "plain"),
    ("wordlists-gpl/u2b3k*_unpacked/*/*.dic", "uzb", "stem", "", "gpl", "hunspell"),
    ("spelling-permissive/nazartm*_unpacked/**/*.dic", "tuk", "stem", "", "core", "hunspell"),
    ("spelling-permissive/harunzafer*_unpacked/**/*.dic", "tur", "stem", "", "core", "hunspell"),
]


def _parse(path, how):
    with open(path, encoding="utf-8", errors="replace") as f:
        for i, line in enumerate(f):
            s = line.strip()
            if not s or s.startswith("#"):
                continue
            if how == "freq_space":
                p = s.rsplit(" ", 1)
                if len(p) == 2 and p[1].isdigit():
                    yield p[0], int(p[1])
            elif how == "freq_paren":
                m = re.match(r"^(.*?)\s*\((\d+)\)$", s)
                if m:
                    yield m.group(1), int(m.group(2))
            elif how == "hunspell":
                if i == 0 and s.isdigit():
                    continue
                yield s.split("/")[0].split("\t")[0].strip(), None
            else:
                yield s.split()[0] if "\t" in s else s, None


def wordlists():
    with Output("wordlists", layer="core", description="Frequency lists, word lists and Hunspell dictionaries (usage evidence).") as out:
        for pattern, lang, kind, upos, layer, how in WORDLISTS:
            files = _first(pattern)
            if not files:
                out.note("not found: " + pattern)
                continue
            for path in files:
                if os.path.basename(path) in ("blacklist.wordlist", "todo.wordlist"):
                    continue   # rejected / unreviewed words: not evidence of use
                out.input(path)
                seen, n = set(), 0
                for word, freq in _parse(path, how):
                    if not word or word in seen or not LETTER.search(word) or len(word) > 60:
                        continue
                    seen.add(word)
                    out.add("attestations", {"lang": lang, "word": word, "word_norm": normalize(word, lang), "kind": kind,
                                             "upos": upos, "freq": freq if freq is not None else "", "layer": layer,
                                             "extra": {"file": os.path.basename(path)}})
                    n += 1
                out.note("{} ({}, {}): {:,} {}s".format(os.path.basename(path), lang, layer, n, kind))


SOURCES = {"unimorph": unimorph, "unimorph-pivots": unimorph_pivots, "ud": ud, "wordlists": wordlists}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--source", default="all", help="unimorph, unimorph-pivots, ud, wordlists or all")
    a = ap.parse_args(argv)
    for s in (list(SOURCES) if a.source == "all" else a.source.split(",")):
        SOURCES[s]()


if __name__ == "__main__":
    sys.exit(main())
