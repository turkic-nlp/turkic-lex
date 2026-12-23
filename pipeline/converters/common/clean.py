"""Lemma cleaning: repair what can be repaired, classify what cannot be a lemma.

    tidy(word, lang)       -> repaired word (same word, with dictionary noise removed)
    junk_kind(word, lang)  -> '' or the reason it is not a lemma ('sentence', 'long', 'markup', ...)

Used by converters.normalize.run for entries, translations, forms and cognates (not for entity names or corpus
counts), so every source, also those whose raw files are gone, is cleaned the same way. A word with a junk kind
gets X_flag = 'junk:<kind>' and stage 0 (merge) leaves it out of lexemes and translations.

What tidy() repairs (each is an error type of evaluation/audit.py):
  JUNK-MARKUP       HTML entities (&amp;) and inline tags (<i>, <u>, <sup>) removed, text kept
  JUNK-ABBR         a trailing period after a word or a short phrase (kevgir. -> kevgir); abbreviations (жекш.) keep it
  JUNK-PUNCT        leading usage labels '(bot.) ', '(huk.) ', '(bazı kiliselerde) ', 'gram. ', numbering '1) ', '..',
                    empty brackets '( )', a trailing qualifier ' (Norveç)'
  JUNK-PUNCT/list   'къатун, алгъан' (a list of variants or synonyms) -> the first item; when every item is at most
                    two words. Longer lists are junk.
What junk_kind() rejects:
  xref        a cross-reference ('(bak.) vial', 'см. ...', 'see ...')
  markup      wiki/HTML markup left: [[ ]] {{ }} | < >
  sentence    a sentence or a definition: '. ' / '? ' / '! ' inside, or a final period after 3+ words
  long        more than 5 words or more than 60 characters
  label       'word: word' (a label or a definition after a colon)
  mixed       a lower-case Latin word next to a Cyrillic word ('diamond алмаз', 'нарумянить pf transitive')
  list        ';' or a list with items longer than two words
  alt         'a/b' alternatives
  bracket     brackets left after tidying (unbalanced, inside a word: 'törö)')
  placeholder '∼ smth', '~'
  reconstructed  '*form' outside Proto-Turkic
"""
import html
import re

LABEL = re.compile(r"^\s*(?:\((?:[^()]{1,30})\)\s*)+")
XREF_LABEL = re.compile(r"^\s*\(\s*(?:bak|bkz|bk|see|cf|см|ср|қар|кар|qarang|qara)\.?\s*\)", re.I)
XREF_WORD = re.compile(r"^(?:see|cf\.|см\.|ср\.|bkz\.|bak\.)\s", re.I)
NUMBERING = re.compile(r"^\s*(?:\d{1,2}[.)]|[a-zа-я]\))\s+")
TAGS = re.compile(r"</?(?:i|b|u|em|strong|sup|sub|span|small|br|font)\b[^>]*>", re.I)
EMPTY_BR = re.compile(r"\(\s*\)|\[\s*\]")
TRAIL_QUAL = re.compile(r"\s+\([^()]{1,40}\)\s*$")
VOWELS = set("aeiouyıöüəäâîûáéíóúàèìòùýаеёиоуыэюяәөүіұӧӱӑӗӳ")
SENT = re.compile(r"[.?!]\s+\S")
LEAD_ABBR = re.compile(r"^[a-zа-яё]{2,6}\.\s+(?=\S)")          # a lower-case usage label without brackets
TURKIC_PROTO = ("trk-pro",)
LETTER = re.compile(r"[^\W\d_]", re.U)


def _words(w):
    return [t for t in w.split() if LETTER.search(t)]


def tidy(word, lang=""):
    if not word:
        return word
    w = word
    if "&" in w and ";" in w:
        w = html.unescape(w)
    if "<" in w:
        w = TAGS.sub("", w)
    w = " ".join(w.split())
    if XREF_LABEL.match(w):
        return w                                            # junk_kind says xref
    w = NUMBERING.sub("", w)
    w = w.lstrip(".…").strip()
    m = LEAD_ABBR.match(w)                     # 'gram. passive voice', 'comp. wisdom tooth', 'anat. nasopharynx'
    if m and LETTER.search(w[m.end():]):
        w = w[m.end():]
    if w.startswith("(") and LABEL.match(w):
        rest = LABEL.sub("", w).strip()
        if LETTER.search(rest):
            w = rest
    w = EMPTY_BR.sub(" ", w)
    w = " ".join(w.split())
    if w.endswith(")") and TRAIL_QUAL.search(w):
        rest = TRAIL_QUAL.sub("", w).strip()
        if LETTER.search(rest):
            w = rest
    # a list of variants: 'къатун, алгъан' -> first item (all items short)
    if (", " in w or "، " in w) and ";" not in w and "؛" not in w and "." not in w:
        items = [x.strip() for x in re.split(r"[,،]", w)]
        if 2 <= len(items) <= 6 and all(x and len(x.split()) <= 2 for x in items):
            w = items[0]
    # trailing period after a full word: 'kevgir.' -> 'kevgir'; keep 'жекш.' 'Ş.' 'т.е.' 'Best.-Nr.'
    if w.endswith(".") and w.count(".") == 1:
        last = w[:-1].split()[-1] if w[:-1].split() else ""
        if (len(last) >= 5 or (len(last) >= 3 and set(last[-2:].lower()) & VOWELS)) and len(_words(w)) <= 4 \
                and not last.isupper():
            w = w[:-1].rstrip()
    return w


def junk_kind(w, lang=""):
    if not w:
        return ""
    if XREF_LABEL.match(w) or XREF_WORD.match(w):
        return "xref"
    if "[[" in w or "]]" in w or "{{" in w or "}}" in w or "|" in w or "<" in w or ">" in w:
        return "markup"
    if w.startswith("*") and lang not in TURKIC_PROTO and not lang.endswith("-pro"):
        return "reconstructed"
    if "∼" in w or "~" in w:
        return "placeholder"
    n = len(_words(w))
    if n > 5 or len(w) > 60:
        return "long"
    if SENT.search(w) and n >= 2 and not re.search(r"\b\w{1,3}\.\s", w):
        return "sentence"
    if w.endswith(".") and n >= 3:
        return "sentence"
    if ";" in w or "؛" in w:
        return "list"
    if (", " in w or "، " in w) and n >= 3:
        return "list"
    if re.search(r"[^\W\d_]\s*/\s*[^\W\d_]", w):
        return "alt"
    if re.search(r"[()\[\]]", w):
        return "bracket"
    if re.search(r"[^\W\d_]: ", w):                 # 'tertip: hile', 'Hauptstadt: Winnipeg' (label: word)
        return "label"
    if mixed_script(w):
        return "mixed"
    return ""


CYR_TOKEN = re.compile(r"^[Ѐ-ӿ\-]{2,}$")
LAT_TOKEN = re.compile(r"^[a-zà-ɏ\-]{3,}$")


def mixed_script(w):
    """A lower-case Latin word next to a Cyrillic word: two glued entries or Wiktionary tags ('diamond алмаз',
    'нарумянить pf transitive'). Brand names and acronyms in Russian terms ('клавиша Delete', 'скорость PCR') stay."""
    toks = w.split()
    return len(toks) >= 2 and any(CYR_TOKEN.match(t.lower()) for t in toks) and \
        any(LAT_TOKEN.match(t) for t in toks)
