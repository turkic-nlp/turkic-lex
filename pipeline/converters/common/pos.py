"""Source POS tags -> UPOS. The source tag is always kept in src_pos."""
import re

# wiktextract `pos` values (all editions use English-like names)
WIKTEXTRACT = {
    "noun": "NOUN", "verb": "VERB", "adj": "ADJ", "adv": "ADV", "name": "PROPN", "proper noun": "PROPN",
    "pron": "PRON", "num": "NUM", "numeral": "NUM", "postp": "ADP", "prep": "ADP", "conj": "CCONJ",
    "intj": "INTJ", "interj": "INTJ", "particle": "PART", "det": "DET", "article": "DET", "aux": "AUX",
    "phrase": "X", "proverb": "X", "prep_phrase": "X", "suffix": "X", "prefix": "X", "affix": "X",
    "infix": "X", "interfix": "X", "character": "SYM", "symbol": "SYM", "punct": "PUNCT", "abbrev": "X",
    "contraction": "X", "adv_phrase": "ADV", "noun phrase": "NOUN", "verb phrase": "VERB",
    "postposition": "ADP", "preposition": "ADP", "conjunction": "CCONJ", "pronoun": "PRON",
    "adjective": "ADJ", "adverb": "ADV", "interjection": "INTJ", "determiner": "DET", "root": "X",
    "onomatopoeia": "INTJ", "classifier": "NOUN", "counter": "NOUN", "participle": "VERB", "gerund": "VERB",
    "romanization": "X", "unknown": "X", "other": "X",
}

# GWA-LMF / wordnet partOfSpeech
WORDNET = {"n": "NOUN", "v": "VERB", "a": "ADJ", "s": "ADJ", "r": "ADV", "x": "X", "u": "X", "c": "CCONJ",
           "p": "ADP"}

# Wikidata lexical-category items
WIKIDATA = {
    "Q1084": "NOUN", "Q24905": "VERB", "Q34698": "ADJ", "Q380057": "ADV", "Q36224": "PRON",
    "Q147276": "PROPN", "Q63116": "NUM", "Q36484": "CCONJ", "Q83034": "INTJ", "Q161873": "ADP",
    "Q4833830": "ADP", "Q184943": "PART", "Q576271": "DET", "Q187931": "X", "Q184511": "X",
    "Q62155": "X", "Q102047": "X", "Q134830": "X", "Q1153504": "VERB", "Q10319520": "NUM",
}

# Apertium bidix/monodix first tag
APERTIUM_TAG = {
    "n": "NOUN", "np": "PROPN", "v": "VERB", "vblex": "VERB", "vbser": "AUX", "vbhaver": "AUX",
    "vbmod": "AUX", "vaux": "AUX", "adj": "ADJ", "adv": "ADV", "post": "ADP", "pr": "ADP", "prn": "PRON",
    "num": "NUM", "cnjcoo": "CCONJ", "cnjsub": "SCONJ", "cnjadv": "SCONJ", "ij": "INTJ", "det": "DET",
    "qst": "PART", "part": "PART", "mod": "PART", "abbr": "X", "postadv": "ADV", "ideo": "X",
    "cop": "AUX", "emph": "PART", "guio": "PUNCT", "sym": "SYM", "punct": "PUNCT",
    "postp": "ADP", "prep": "ADP", "cc": "CCONJ", "predet": "DET", "rel": "PRON", "pers": "PRON", "dem": "DET",
    "preadv": "ADV", "mod_ass": "PART", "mod_ind": "PART", "q": "PART", "exist": "VERB", "nexist": "VERB",
    "not": "PART", "ant": "PROPN", "top": "PROPN", "cog": "PROPN", "pnct": "PUNCT", "sent": "PUNCT", "cm": "PUNCT",
    "quot": "PUNCT", "lquot": "PUNCT", "rquot": "PUNCT", "lpar": "PUNCT", "rpar": "PUNCT", "apos": "PUNCT",
    "paren": "PUNCT",
}

# Apertium Turkic lexc continuation classes (by prefix; checked against the 20 lexicons)
_LEXC = [
    (re.compile(r"^NP"), "PROPN"),
    (re.compile(r"^NUM"), "NUM"),
    (re.compile(r"^N(\d|-|$)|^N[A-Z]"), "NOUN"),
    (re.compile(r"^(V-|VERB|V\d|V$)"), "VERB"),
    (re.compile(r"^A(\d|-|$)"), "ADJ"),
    (re.compile(r"^ADV"), "ADV"),
    (re.compile(r"^POST($|-|\d)"), "ADP"),
    (re.compile(r"^(INTERJ|IJ)"), "INTJ"),
    (re.compile(r"^(CC|CNJCOO)($|-|\d)"), "CCONJ"),
    (re.compile(r"^(CS|CNJSUB)($|-|\d)"), "SCONJ"),
    (re.compile(r"^(PRON|PRN)"), "PRON"),
    (re.compile(r"^DET"), "DET"),
    (re.compile(r"^(MOD|PART|QST)($|-|\d)"), "PART"),
    (re.compile(r"^(ABBR|IDEO)|^CA$|^AX$"), "X"),
]


def lexc_class(cls):
    for rx, u in _LEXC:
        if rx.search(cls):
            return u
    return None


def apertium_monodix_par(par):
    """'стол__n' / '/бы__part' -> UPOS via the tag after '__'."""
    tag = par.rsplit("__", 1)[-1].split("_")[0] if "__" in par else ""
    return APERTIUM_TAG.get(tag, "X"), tag
