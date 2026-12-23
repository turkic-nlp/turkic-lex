"""New lexemes (and new forms of known lexemes) from open corpora, analysed with TurkicNLP.

    python3 -m converters.corpora.corpus_lexemes --lang tuk                 # needs turkicnlp[hfst,transformers,lid]
    python3 -m converters.corpora.corpus_lexemes --lang tuk --min-freq 20 --no-neural

Run it with a Python that has turkicnlp installed (pip install "turkicnlp[hfst,transformers,lid]"). Inputs:
  data/interim/mono-*/attestations, news-corpus/attestations   word-form counts (converters.corpora.mono, ideally --lid)
  data/merged/lexemes, forms, form_lemma                       what the lexicon already knows
For each language:
  1. unknown forms: seen >= --min-freq times in >= --min-docs documents, not a lemma, form or step-1 form of the language
  2. filters (each counted in the report):
       alphabet   a letter outside the language's alphabet in that script (evaluation.audit LAT / CYR; Turkmen also
                  'sh'/'ch' digraphs = Kazakh/Uzbek Latin), unless the Apertium FST analyses the word
       english    an English lexeme that the FST does not analyse (seo, windows)
       lid        GlotLID (word-level, Turkic + en + ru labels) puts another language first with p >= --lid-reject and the
                  FST does not analyse it; word-level LID is weak, so it only rejects confident cases
  3. analysis: TurkicNLP Apertium FST readings (lemma + POS via the TurkicNLP tag maps) and the Glot500 neural
     lemmatizer/POS. The FST reading that agrees with the neural lemma wins, else the first FST reading, else the
     neural analysis.
     Neural lemmas must be a stem of the form (the form starts with the lemma minus its last two letters), have
     >= 3 letters; 'VERB' without any verb ending in the form becomes X; Turkmen verbs get their dictionary form
     (stem + -mak/-mek: görkez -> görkezmek), so they join the existing verb lexemes.
     Also skipped: words written with a capital letter in >= --name-share of occurrences (names; needs counts from
     converters.corpora.mono with the 'cap' field), words in another script, and words without a letter of the
     language's own (Turkmen ý ň ä ž w) whose CTS spelling is a Kazakh / Kyrgyz / Uzbek / Turkish ... lexeme.
  4. lemmas:
       known lemma (a lexeme of the language)      -> its new forms are added to it (no new lexeme)
       new lemma from the FST                       -> accepted
       known lemma                                  -> needs 2+ forms (or an FST reading)
       new lemma from the neural model only         -> accepted when >= --min-forms different forms point to it and
                                                       the lemma itself is in the corpus (>= --min-lemma-freq; verbs
                                                       in their -mak/-mek form >= a quarter of it)
Output: data/interim/corpus-lexemes-<lang>/ entries (quality bronze, extra: method, freq, forms) + forms (kind corpus),
layer core (word counts and analyses, no text); data/eval/corpus_lexemes_<lang>_review.tsv for judging a sample in
a spreadsheet. The next build (run.sh) turns them into lexemes; parallel
pairs held back for lack of a lexeme (corpus_pairs) then link on their own.
"""
import argparse
import collections
import glob
import json
import os
import random
import re
import sys

from ..common.io import Output, INTERIM, ROOT
from ..common.text import normalize, script_of

MERGED = os.environ.get("TURKICLEX_MERGED") or os.path.join(ROOT, "data", "merged")
EVAL = os.environ.get("TURKICLEX_EVAL") or os.path.join(ROOT, "data", "eval")
# ---------------------------------------------------------------------------------------------- rules
# Per-language rules live in config/corpus_rules.json ('_default' + the language's entry); see its _comment.
RULES_FILE = os.environ.get("TURKICLEX_CORPUS_RULES") or os.path.join(ROOT, "config", "corpus_rules.json")
_RULES_CACHE = {}


def rules(lang):
    """The language's step-1b rules, regular expressions compiled, neighbours filled in by script."""
    if lang in _RULES_CACHE:
        return _RULES_CACHE[lang]
    try:
        with open(RULES_FILE, encoding="utf-8") as f:
            cfg = json.load(f)
    except (OSError, ValueError):
        cfg = {}
    r = dict(cfg.get("_default", {}))
    r.update(cfg.get(lang, {}))
    for k in ("foreign_pattern", "foreign_inflection", "foreign_lemma", "verb_morph"):
        r[k] = re.compile(r[k]) if r.get(k) else None
    r["own_letters"] = set(r.get("own_letters") or "")
    r["scripts"] = set(r["scripts"]) if r.get("scripts") else None
    if r.get("neighbours") is None:
        by = cfg.get("_neighbours_by_script", {})
        sc = next(iter(r["scripts"])) if r["scripts"] else "Latn"
        r["neighbours"] = [x for x in by.get(sc, []) if x != lang]
    r.setdefault("analyser", True)
    _RULES_CACHE[lang] = r
    return r


def languages_with_rules():
    """Codes with an entry in config/corpus_rules.json and a TurkicNLP analyser."""
    with open(RULES_FILE, encoding="utf-8") as f:
        cfg = json.load(f)
    return [k for k in cfg if not k.startswith("_") and cfg[k].get("analyser", True)]


# kept for older callers: the Turkmen tables as before
FOREIGN_PATTERNS = {"tuk": rules("tuk")["foreign_pattern"]} if rules("tuk")["foreign_pattern"] else {}
VERB_MORPH = {"tuk": rules("tuk")["verb_morph"]} if rules("tuk")["verb_morph"] else {}

# vowels for harmony (Latin / Cyrillic Turkic); y counts as a back vowel only where the language uses it as one
BACK = set("aouıаоуыұяё") | set("اوۇ")              # + Uyghur Arabic a o u
FRONT = set("eäöüiəеәөүіиэӧӱӑӗӳюê") | set("ەۆۈې")    # + Uyghur Arabic e ö ü é
VOWELS = BACK | FRONT | set("yáóúíéɵ")


def _harmony(stem, endings):
    """The ending whose vowels match the stem's last vowel (back / front), else the first."""
    last = next((ch for ch in reversed(stem.lower()) if ch in BACK or ch in FRONT), "")
    if last:
        cls = BACK if last in BACK else FRONT
        for e in endings:
            ev = [ch for ch in e if ch in BACK or ch in FRONT]
            if ev and ev[0] in cls:
                return e
    return endings[0]


def turkmen_infinitive(stem):
    """Turkmen dictionaries cite verbs with -mak / -mek (görkez -> görkezmek)."""
    return _harmony(stem, ["mak", "mek"])


def learn_verb_citation(verb_lemmas, min_verbs=50, max_endings=4, coverage=0.7):
    """The endings of the dictionary form of verbs, learned from the verb lexemes already in the graph.
    For each ending length k: the most common endings (at most max_endings, each >= 2% of verbs and with a vowel)
    must cover >= coverage of the verbs. Among those lengths, the morpheme boundary is where the letter before
    the ending varies most (stems differ there; inside a suffix it does not): the shortest k whose weighted
    entropy of that letter is >= 80% of the best.
    Kazakh бару, ойнау -> ['у']; Turkish gelmek, yazmak -> ['mak', 'mek'] (before -k: only a/e; before -mak: any
    letter); Kyrgyz баруу, келүү -> ['уу', 'үү', ...]; a language citing bare stems -> []."""
    import math
    ls = [w.lower() for w in verb_lemmas if w and len(w) >= 3]
    if len(ls) < min_verbs:
        return []
    scored = []
    for k in (1, 2, 3, 4):
        c = collections.Counter(w[-k:] for w in ls if len(w) > k + 1)
        top = [e for e, n in c.most_common(max_endings) if n >= 0.02 * len(ls)]
        if not top or sum(c[e] for e in top) < coverage * len(ls) or not all(any(ch in VOWELS for ch in e) for e in top):
            continue
        h = 0.0
        for e in top:
            prev = collections.Counter(w[-k - 1] for w in ls if w.endswith(e) and len(w) > k + 1)
            n = sum(prev.values())
            h += c[e] * -sum(v / n * math.log(v / n, 2) for v in prev.values())
        scored.append((k, h / sum(c[e] for e in top), top))
    if not scored:
        return []
    best = max(h for _, h, _ in scored)
    return next(top for k, h, top in scored if h >= 0.8 * best)


HIGH_VOWELS = set("ыіеиıiuüуү")


# a stem-final voiceless stop is voiced before a vowel (Kazakh шық -> шығу, тап -> табу; Karakalpak shıq -> shıǵıw)
VOICE = {"қ": "ғ", "к": "г", "п": "б", "ҡ": "ғ", "q": "ǵ", "k": "g", "p": "b"}


def citation_candidates(stem, endings, voice=False):
    """Dictionary-form candidates of a verb stem; the corpus / the graph picks among them (cite_verb).
    stem + ending; after a vowel-final stem and a vowel-initial ending also the ending without its vowel
    (Bashkir эшлә + еү -> эшләү, Karakalpak isle + iw -> islew) and the stem without its vowel (Kyrgyz кара + оо ->
    кароо, Tatar укы + у -> уку); after a consonant and a one-vowel ending, a linking vowel (Bashkir бар + ы + у)."""
    out = []
    stems = [stem] + ([stem[:-1] + VOICE[stem[-1]]] if voice and stem[-1:] in VOICE else [])
    for e in endings:
        for st in stems[1:]:
            if e[:1] in VOWELS:
                out.append(st + e)
                if len(e) == 1:
                    out.extend(st + v + e for v in ("ыеі" if script_of(st) == "Cyrl" else "ıiuü"))
        out.append(stem + e)
        if not stem or not e:
            continue
        if stem[-1] in VOWELS and e[0] in VOWELS:
            if len(e) >= 2:
                out.append(stem + e[1:])
            out.append(stem[:-1] + e)
        elif stem[-1] not in VOWELS and len(e) == 1 and e in VOWELS:
            for v in ("ыеі" if script_of(stem) == "Cyrl" else "ıiuü"):
                out.append(stem + v + e)
    return list(dict.fromkeys(out))


def cite_verb(stem, endings, lemma_ids, counts, lang):
    """The verb's dictionary form: the stem itself when the graph already has it as a verb; else a candidate that is
    a lexeme; else the candidate most frequent in the corpus; else stem + the vowel-harmony ending (its vowel
    dropped after a vowel-final stem; a final high vowel dropped before a one-vowel ending: укы -> уку)."""
    if not endings or any(stem.endswith(e) for e in endings):
        return stem
    out = _cite_verb(stem, endings, lemma_ids, counts, lang)
    for x, y in (rules(lang).get("cite_replace") or {}).items():     # Kazakh көбей + у -> көбею
        out = out[:-len(x)] + y if out.endswith(x) else out
    return out


def _cite_verb(stem, endings, lemma_ids, counts, lang):
    if str(lemma_ids.get(normalize(stem, lang), "")).endswith("#VERB"):
        return stem                                 # the graph already cites this verb by its stem (mixed sources)
    voice = bool(rules(lang).get("voice_before_vowel"))
    cands = citation_candidates(stem, endings, voice)
    if stem[-1:] in VOWELS:
        # the aorist -r taken for an inflection: Azerbaijani göndə(r)-mək, Turkmen dolandyry(r)? artdy(r)-mak
        r = "р" if script_of(stem) == "Cyrl" else "r"
        cands += [stem + r + e for e in endings if e[:1] not in VOWELS]
    for c in cands:
        if normalize(c, lang) in lemma_ids:
            return c
    f, c = max((counts.get(normalize(c, lang), [0])[0], c) for c in cands)
    if f > 0:
        return c
    e = _harmony(stem, endings)
    if voice and stem[-1:] in VOICE and e[:1] in VOWELS:
        stem = stem[:-1] + VOICE[stem[-1]]
    if stem[-1:] in VOWELS and e[:1] in VOWELS:
        return stem[:-1] + e if len(e) == 1 and stem[-1] in HIGH_VOWELS else stem + (e[1:] or e)
    return stem + e


# Uzbek Cyrillic -> Latin (the 1995 alphabet as the graph writes it: oʻ gʻ with U+02BB, tutuq belgisi U+02BC)
_UZ_C2L = {"а": "a", "б": "b", "в": "v", "г": "g", "д": "d", "ж": "j", "з": "z", "и": "i", "й": "y", "к": "k",
           "л": "l", "м": "m", "н": "n", "о": "o", "п": "p", "р": "r", "с": "s", "т": "t", "у": "u", "ф": "f",
           "х": "x", "ч": "ch", "ш": "sh", "ъ": "ʼ", "ь": "", "э": "e", "ё": "yo", "ю": "yu", "я": "ya",
           "ў": "oʻ", "қ": "q", "ғ": "gʻ", "ҳ": "h", "щ": "sh"}


def uzb_cyr_lat(word):
    out, prev = [], ""
    for ch in word.lower():
        if ch == "е":
            out.append("ye" if not prev or prev in "аеёиоуўэюяъь" else "e")
        elif ch == "ц":
            out.append("ts" if prev and prev in "аеёиоуўэюя" else "s")
        else:
            out.append(_UZ_C2L.get(ch, ch))
        prev = ch
    return "".join(out)


TRANSLIT = {"uzb_cyr_lat": uzb_cyr_lat}
LETTER = re.compile(r"[^\W\d_]", re.U)


# ---------------------------------------------------------------------------------------------- inputs
def attestation_counts(lang):
    """(word_norm -> [freq, docs, n_corpora, capitalised]) summed over the monolingual corpora."""
    import pyarrow.parquet as pq
    out = collections.defaultdict(lambda: [0, 0, 0, 0])
    paths = sorted(glob.glob(os.path.join(INTERIM, "mono-*", "attestations.parquet")) +
                   glob.glob(os.path.join(INTERIM, "news-corpus", "attestations.parquet")))
    tl = {sc: TRANSLIT[fn] for sc, fn in (rules(lang).get("translit") or {}).items() if fn in TRANSLIT}
    wiki = set()                                       # words seen in the language's own Wikipedia
    attestation_counts.wiki = wiki
    surface = {}                                       # matching key -> (most frequent written form, its count)
    attestation_counts.surface = surface
    used = []
    skip = set(rules(lang).get("exclude_corpora") or [])
    for path in paths:
        if os.path.basename(os.path.dirname(path)) in skip:
            continue
        try:
            t = pq.read_table(path, columns=["lang", "word", "freq", "extra"], filters=[("lang", "=", lang)]).to_pydict()
        except Exception:                                   # an empty or odd file: read it whole
            t = pq.read_table(path, columns=["lang", "word", "freq", "extra"]).to_pydict()
        if not any(l == lang for l in t["lang"]):
            continue
        used.append(path)
        is_wiki = "wikitext" in os.path.basename(os.path.dirname(path))
        seen = set()
        for l, w, f, x in zip(t["lang"], t["word"], t["freq"], t["extra"]):
            if l != lang or not w:
                continue
            if tl:
                sc = script_of(w)
                if sc in tl:
                    w = tl[sc](w)
            k = normalize(w, lang)
            if is_wiki:
                wiki.add(k)
            lw = w.lower()
            if lw != k and int(f or 0) > surface.get(k, ("", -1))[1]:
                surface[k] = (lw, int(f or 0))           # the spelling to analyse and to output (Uzbek ch, not ç)
            r = out[k]
            r[0] += int(f or 0)
            try:
                ex = json.loads(x) if isinstance(x, str) and x else (x or {})
                r[1] += int(ex.get("docs", 0))
                r[3] += int(ex.get("cap", 0))
            except (ValueError, AttributeError, TypeError):
                pass
            if k not in seen:
                r[2] += 1
                seen.add(k)
    return out, used


def known_words(lang, others=None):
    """Keys of the language's lemmas and forms (step 0 + step 1), lemma keys -> lexeme ids, English keys.
    What an earlier run of this step added (lexemes with evidence ['corpus'] only, forms of kind ['corpus'] only) does
    not count as known, so a re-run reproduces its output instead of treating it as already in the lexicon."""
    import duckdb
    db = duckdb.connect()
    db.execute("SET memory_limit='{}'".format(os.environ.get("TURKICLEX_MEMORY", "4GB")))
    p = lambda t: "'{}'".format(os.path.join(MERGED, t + ".parquet"))
    corpus_only = "coalesce(evidence, []) = ['corpus']"
    lemmas = {}
    for lid, key, lemma in db.execute("SELECT lexeme_id, key, lemma FROM {} WHERE lang = ? AND NOT ({})".format(
            p("lexemes"), corpus_only), [lang]).fetchall():
        lemmas.setdefault(normalize(lemma or key, lang), lid)
        lemmas.setdefault(key, lid)
    known = set(lemmas)
    own_forms = {r[0] for r in db.execute("""SELECT DISTINCT form_norm FROM {} WHERE starts_with(lexeme_id, ? || ':')
                                             AND coalesce(kinds, []) <> ['corpus']""".format(p("forms")),
                                          [lang]).fetchall()}
    corpus_forms = {r[0] for r in db.execute("""SELECT DISTINCT form_norm FROM {} WHERE starts_with(lexeme_id, ? || ':')
                                                AND coalesce(kinds, []) = ['corpus']""".format(p("forms")),
                                             [lang]).fetchall()} - own_forms
    known |= own_forms
    if os.path.exists(os.path.join(MERGED, "form_lemma.parquet")):
        known.update(r[0] for r in db.execute("SELECT DISTINCT word FROM {} WHERE lang = ?".format(p("form_lemma")),
                                              [lang]).fetchall() if r[0] not in corpus_forms)
    known -= corpus_forms - set(lemmas)
    english = {r[0] for r in db.execute("SELECT DISTINCT key FROM {} WHERE lang = 'en'".format(p("lexemes"))).fetchall()}
    if others is None:
        others = rules(lang)["neighbours"]
    rel = [o for o in others if o != "en" and o != lang]
    other_cts = {r[0] for r in db.execute("SELECT DISTINCT lower(cts) FROM {} WHERE lang IN ({}) AND cts <> ''".format(
        p("lexemes"), ",".join("'{}'".format(o) for o in rel))).fetchall()} if rel else set()
    verbs = [r[0] for r in db.execute("SELECT lemma FROM {} WHERE lang = ? AND ends_with(lexeme_id, '#VERB') "
                                      "AND NOT ({})".format(p("lexemes"), corpus_only), [lang]).fetchall()]
    known_words.verbs = verbs
    sc = rules(lang).get("scripts") or set()
    known_words.russian = {r[0] for r in db.execute(
        "SELECT DISTINCT key FROM {} WHERE lang = 'ru'".format(p("lexemes"))).fetchall()} if "Cyrl" in sc else set()
    own_cts = {r[0] for r in db.execute("SELECT DISTINCT lower(cts) FROM {} WHERE lang = ? AND cts <> ''".format(
        p("lexemes")), [lang]).fetchall()}
    return known, lemmas, english, other_cts - own_cts


def alphabet_ok(word, lang):
    from evaluation.audit import LAT, CYR
    pat = rules(lang)["foreign_pattern"]
    if pat and pat.search(word):
        return False
    sc = script_of(word)
    alpha = LAT.get(lang) if sc == "Latn" else CYR.get(lang) if sc == "Cyrl" else None
    if alpha is None:
        return True
    letters = {c for c in word.lower() if LETTER.match(c)}
    if letters - set(alpha):
        return False
    pat = rules(lang)["foreign_pattern"]
    return not (pat and pat.search(word))


# ---------------------------------------------------------------------------------------------- TurkicNLP
class Analyser:
    """Apertium FST (all readings) + Glot500 neural lemma/POS + word-level GlotLID, all through turkicnlp."""

    def __init__(self, lang, neural=True, lid=True):
        import turkicnlp
        self.lang = lang
        # the rule-based tokenizer: words are analysed one per sentence, so the Stanza tokenizer is not needed
        # (the Pipeline downloads the Apertium FST / Glot500 models it lacks)
        nlp = turkicnlp.Pipeline(lang, processors=["tokenize", "morph"], tokenize_backend="rule")
        self.fst = next((p for p in nlp._processors if p.NAME == "morph" and hasattr(p, "_analyze_with_fallback")),
                        None)
        self.neural = turkicnlp.Pipeline(lang, processors=["tokenize", "morph_neural"],
                                         tokenize_backend="rule") if neural else None
        self.lid = None
        if lid:
            from turkicnlp.language_id import glotlid_label_for
            from turkicnlp.scripts import LANGUAGE_SCRIPTS
            labels = [glotlid_label_for(l, s.value) for l, c in LANGUAGE_SCRIPTS.items() for s in c.available]
            extra = ["__label__eng_Latn", "__label__rus_Cyrl", "__label__kaz_Arab", "__label__kir_Arab"]
            try:
                self.lid = turkicnlp.LanguageDetection(languages=labels + extra)
            except Exception:                         # a label the model does not know
                self.lid = turkicnlp.LanguageDetection(languages=labels + extra[:2])
            self.lid_prefix = glotlid_label_for(lang, "X")[:-1]

    def fst_readings(self, word):
        if self.fst is None:
            return []
        out = []
        for r in self.fst._analyze_with_fallback(word):
            upos = self.fst._tag_mapper.to_ud_pos(r["pos"]) if self.fst._tag_mapper else "X"
            out.append((r["lemma"], upos or "X"))
        return list(dict.fromkeys(out))

    def neural_batch(self, words, chunk=400):
        """word -> (lemma, upos); each word is analysed as a one-word sentence."""
        res = {}
        if self.neural is None:
            return res
        for i in range(0, len(words), chunk):
            part = words[i:i + chunk]
            doc = self.neural("\n".join(w + " ." for w in part))
            sents = [[x for x in s.words if x.upos != "PUNCT" and x.text not in (".",)] for s in doc.sentences]
            if len(sents) != len(part):                        # tokenizer merged/split: fall back to one doc per word
                sents = []
                for w in part:
                    d = self.neural(w + " .")
                    sents.append([x for s in d.sentences for x in s.words if x.upos != "PUNCT" and x.text != "."])
            for w, ws in zip(part, sents):
                if len(ws) == 1 and ws[0].text.lower() == w.lower() and ws[0].lemma:
                    res[w] = (ws[0].lemma.lower() if ws[0].upos != "PROPN" else ws[0].lemma, ws[0].upos or "X")
        return res

    def lid_raw(self, word):
        """(label, prob) of the top GlotLID label, or ('', 0.0) without LID."""
        if self.lid is None:
            return "", 0.0
        labels, probs = self.lid.predict(word, k=1)
        return labels[0], float(probs[0])

    def other_language(self, word, min_prob):
        lab, prob = self.lid_raw(word)
        if lab and not lab.startswith(self.lid_prefix) and prob >= min_prob:
            return lab.replace("__label__", "")
        return ""


class CachedAnalyser:
    """Analyses of each word (FST readings, neural lemma/POS, GlotLID label) kept in
    data/interim/_turkicnlp_cache/<lang>.jsonl, so a re-run with other thresholds takes minutes, not an hour.
    The TurkicNLP models are loaded only when a word is missing from the cache. --no-cache ignores the file."""

    def __init__(self, lang, factory, path=None, use_file=True):
        self.lang, self.factory, self._an = lang, factory, None
        self.path = path or os.path.join(INTERIM, "_turkicnlp_cache", lang + ".jsonl")
        self.fst, self.neural, self.lid = {}, {}, {}
        self.new = []
        if use_file and os.path.exists(self.path):
            with open(self.path, encoding="utf-8") as f:
                for line in f:
                    try:
                        r = json.loads(line)
                    except ValueError:
                        continue
                    if "fst" in r:
                        self.fst[r["w"]] = [tuple(x) for x in r["fst"]]
                    if "neural" in r:
                        self.neural[r["w"]] = tuple(r["neural"]) if r["neural"] else None
                    if "lid" in r:
                        self.lid[r["w"]] = tuple(r["lid"])
        self.hits = collections.Counter()

    def an(self):
        if self._an is None:
            self._an = self.factory()
        return self._an

    def fst_readings(self, w):
        if w in self.fst:
            self.hits["fst"] += 1
            return self.fst[w]
        r = self.an().fst_readings(w)
        self.fst[w] = r
        self.new.append({"w": w, "fst": r})
        return r

    def neural_batch(self, words):
        miss = [w for w in words if w not in self.neural]
        self.hits["neural"] += len(words) - len(miss)
        if miss:
            got = self.an().neural_batch(miss)
            for w in miss:
                v = got.get(w)
                self.neural[w] = tuple(v) if v else None
                self.new.append({"w": w, "neural": list(v) if v else None})
        return {w: self.neural[w] for w in words if self.neural.get(w)}

    def other_language(self, w, min_prob):
        if w not in self.lid:
            raw = self.an().lid_raw(w) if hasattr(self.an(), "lid_raw") else ("", 0.0)
            self.lid[w] = raw
            self.new.append({"w": w, "lid": list(raw)})
        else:
            self.hits["lid"] += 1
        lab, prob = self.lid[w]
        prefix = self._prefix()
        if lab and not lab.startswith(prefix) and prob >= min_prob:
            return lab.replace("__label__", "")
        return ""

    def _prefix(self):
        try:
            from turkicnlp.language_id import glotlid_label_for
            return glotlid_label_for(self.lang, "X")[:-1]     # '__label__tuk_' (uzb -> uzn, aze -> azj)
        except ImportError:                                   # tests without turkicnlp
            return "__label__{}_".format(self.lang)

    def save(self):
        if not self.new:
            return
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        with open(self.path, "a", encoding="utf-8") as f:
            for r in self.new:
                f.write(json.dumps(r, ensure_ascii=False) + "\n")
        self.new = []


# ---------------------------------------------------------------------------------------------- the step
_CYR_FOLD = str.maketrans({"қ": "к", "ҡ": "к", "ғ": "г", "ҕ": "г", "ң": "н", "ҥ": "н", "ө": "о", "ӧ": "о", "ү": "у",
                           "ұ": "у", "ӱ": "у", "ӳ": "у", "һ": "х", "і": "и", "ә": "а", "ӑ": "а", "ӗ": "е", "ҫ": "с",
                           "ҙ": "з", "җ": "ж", "ӌ": "ч", "ј": "й", "э": "а", "ё": "е", "ў": "у"})
_LAT_FOLD = str.maketrans({"ş": "s", "ç": "c", "ğ": "g", "ı": "i", "ö": "o", "ü": "u", "ä": "a", "ə": "e", "ň": "n",
                           "ý": "y", "ž": "z", "ñ": "n", "á": "a", "ó": "o", "ú": "u", "ǵ": "g", "ń": "n", "â": "a",
                           "î": "i", "û": "u", "ê": "e", "ţ": "t", "ʼ": "", "ʻ": "", "'": ""})


def fold(word, lang):
    """A spelling with the language's own letters typed as their plain look-alikes (Kazakh қ -> к, Turkish ş -> s,
    Uzbek oʻ -> o; with rule fold_extra also Uzbek x -> h): a misspelling folds onto the word it misspells."""
    w = word.lower().translate(_CYR_FOLD if script_of(word) == "Cyrl" else _LAT_FOLD)
    for a_, b_ in (rules(lang).get("fold_extra") or {}).items():
        w = w.replace(a_, b_)
    w = w.replace("-", "").replace(" ", "")
    return re.sub(r"(.)\1+", r"\1", w)              # зертеу / зерттеу: a doubled letter typed once


def mixed_script(word):
    """Letters of two scripts in one word (Kazakh мұғалiм with a Latin i)."""
    lat = any("a" <= c.lower() <= "z" or c in "ıəşçğöüäñ" for c in word)
    cyr = any("\u0400" <= c <= "\u04ff" for c in word)
    return lat and cyr


_RU_CASE = re.compile(r"(?:ами|ями|ов|ах|ях|ой|ей|ом|ем|и|е|у|ю|ы)$")


def new_lemma_problem(key, lang, R, english, russian, folded):
    """Why a new lemma (not a lexeme yet) is rejected, or ''."""
    if not LEMMA_CHARS.match(key) or not all(ch.isalpha() or ch in "-'ʼʻ’" or "\u0600" <= ch <= "\u06ff"
                                             for ch in key):
        return "not a word (digits, symbols)"
    if R["scripts"] and script_of(key) not in R["scripts"]:
        return "script"
    if mixed_script(key) or not alphabet_ok(key, lang):
        return "alphabet"
    if key in english:
        return "English"
    if R.get("reject_russian", True) and russian and not (set(key) & R["own_letters"]):
        if key in russian:
            return "Russian"
        m = _RU_CASE.search(key)                     # республики, энциклопедии: a Russian noun in a case form
        if m and m.start() >= 5 and any(key[:m.start()] + e in russian for e in ("а", "я", "ь", "й", "о", "")):
            return "Russian (inflected)"
    if key in getattr(new_lemma_problem, "tails", ()):
        return "tail of a known word split at an apostrophe"
    if "-" in key:
        parts = [x for x in key.split("-") if x]
        # a free compound of known words (Tatar әдәби-драматик, Kazakh экономикалық-саяси): not a lexeme of its own
        if len(parts) >= 2 and all(x in folded.get(fold(x, lang), ()) or x in getattr(new_lemma_problem, "known", ())
                                   for x in parts):
            return "compound of known words"
    needs = R.get("new_lemma_needs") or ""
    if needs and not (set(key) & set(needs)):
        return "none of the language's own letters"
    same = folded.get(fold(key, lang), set()) - {key}
    if same:
        return "misspelling of a known word"
    return ""


LEMMA_CHARS = re.compile(r"^[^\W\d_]+(?:[-'ʼʻ’][^\W\d_]+)*$", re.U)


def pair_evidence(lang, path=None):
    """word -> {other-side lexeme: (count, max dice)} from data/merged/corpus_pairs_open: parallel pairs whose word in
    this language has no lexeme yet while the other side has one (Tatar 'китапларны' ~ ru:книга#NOUN)."""
    path = path or os.path.join(MERGED, "corpus_pairs_open.parquet")
    out = collections.defaultdict(dict)
    if not os.path.exists(path):
        return out
    import duckdb
    db = duckdb.connect()
    db.execute("SET memory_limit='{}'".format(os.environ.get("TURKICLEX_MEMORY", "4GB")))
    # a one-word sentence pair (bitext: dictionary-like short pairs, e.g. tyvan.ru) counts as a sure alignment
    sure = "CASE WHEN list_contains(evidence, 'parallel') THEN 1.0 ELSE coalesce(max_dice, 0) END"
    q = """SELECT w, other, sum(coalesce("count", 1)), max(d) FROM (
             SELECT src_lemma_norm AS w, tgt_lexeme AS other, "count", {s} AS d FROM read_parquet(?)
             WHERE src_lang = ? AND src_lexeme = '' AND tgt_lexeme <> ''
             UNION ALL
             SELECT tgt_lemma_norm, src_lexeme, "count", {s} FROM read_parquet(?)
             WHERE tgt_lang = ? AND tgt_lexeme = '' AND src_lexeme <> '')""".format(s=sure) + """
           WHERE w IS NOT NULL AND position(' ' IN w) = 0 GROUP BY 1, 2"""
    for w, other, c, d in db.execute(q, [path, lang, path, lang]).fetchall():
        out[normalize(w, lang)][other] = (float(c or 0), float(d or 0))
    return out


# weights of the evidence for a new lemma (log-odds); calibrated per language by its threshold 'accept_score'
SCORE_WEIGHTS = {"bias": -2.0, "fst": 3.0, "per_form": 0.7, "max_forms": 6, "lemma_attested": 1.0,
                 "lemma_seen": 0.4, "lemma_unseen": -1.0, "translation": 1.5, "translation_once": 0.7,
                 "wiki": 0.5, "corpora": 0.5, "related_word": -0.5}


def lemma_features(key, upos, g, attested, a, counts, wiki, other_cts, lang):
    from ..common.translit import cts as to_cts
    need = a.min_lemma_freq if upos != "VERB" else max(1, a.min_lemma_freq // 4)
    tr = g.get("pairs") or {}
    return {"fst": int(bool(g["fst"])), "forms": len(g["forms"]),
            "lemma_freq": attested, "lemma_need": need,
            "translations": len(tr), "translation_count": int(sum(tr.values())),
            "wiki": int(key in wiki or any(normalize(w, lang) in wiki for w in g["forms"])),
            "corpora": max([counts.get(normalize(w, lang), [0, 0, 0])[2] for w in g["forms"]] +
                           [counts.get(key, [0, 0, 0])[2]]),
            "related_word": int((to_cts(key, lang) or "").lower() in other_cts)}


def score_lemma(ft, w=SCORE_WEIGHTS):
    """Probability-like score (logistic) of a new lemma being right, from its evidence."""
    import math
    # forms beyond the first: one form is no paradigm (converbs and participles taken for lemmas: алзып, колдаан)
    z = w["bias"] + w["fst"] * ft["fst"] + w["per_form"] * (min(ft["forms"], w["max_forms"]) - 1)
    z += (w["lemma_attested"] if ft["lemma_freq"] >= ft["lemma_need"] else
          w["lemma_seen"] if ft["lemma_freq"] > 0 else w["lemma_unseen"])
    if ft["translations"]:
        z += w["translation"] if ft["translation_count"] >= 2 else w["translation_once"]
    z += w["wiki"] * ft["wiki"] + w["corpora"] * (ft["corpora"] >= 2) + w["related_word"] * ft["related_word"]
    return 1.0 / (1.0 + math.exp(-z))


def run(lang, a, analyser=None, out_dir_name=None):
    from ..common.translit import cts as to_cts
    R = rules(lang)
    counts, inputs = attestation_counts(lang)
    known, lemma_ids, english, other_cts = known_words(lang)
    own = R["own_letters"]
    scripts_ok = R["scripts"]
    endings = R["verb_citation"] if R.get("verb_citation") is not None else \
        learn_verb_citation(getattr(known_words, "verbs", []))
    stats = collections.Counter()
    folded = collections.defaultdict(set)              # folded spelling -> known lemma keys
    special = {chr(c) for c in _CYR_FOLD} | {chr(c) for c in _LAT_FOLD}     # maketrans keys are code points
    # what follows an apostrophe in a known lemma (oʻzbek -> zbek): the tail of a word a tokenizer split
    tails = set()
    for k in lemma_ids:
        for m in re.finditer(r"[ʼʻ'’‘`´]", k):
            if len(k) - m.end() >= 3:
                tails.add(k[m.end():])
    new_lemma_problem.tails = tails
    new_lemma_problem.known = known
    for k in lemma_ids:
        folded[fold(k, lang)].add(k)
        bare = "".join(ch for ch in k if ch not in special)     # мәселе -> мселе: letters lost in a bad encoding
        if bare != k and len(bare) >= 4:
            folded[fold(bare, lang)].add(k)
    total = sum(v[0] for v in counts.values())
    min_freq = a.min_freq
    if min_freq in (None, "auto", 0):
        mf = R.get("min_freq", "auto")
        if mf in (None, "auto"):
            # small corpora (Altai, Khakas, Nogai, Karachay-Balkar: 0.5-3M words) hold common words only a few times;
            # with 20 they gave almost nothing and coverage stayed at 60-73%
            min_freq = 5 if total < 20e6 else 10 if total < 200e6 else max(20, int(total * 0.1 / 1e6))
        else:
            min_freq = int(mf)
    min_freq = int(min_freq)
    if getattr(a, "min_lemma_freq", 20) == 20 and min_freq < 20:
        a = argparse.Namespace(**dict(vars(a), min_lemma_freq=min_freq))    # the lemma itself: same bar
    run.info = {"running words": total, "min_freq": min_freq, "verb endings": endings,
                "neighbours": R["neighbours"], "scripts": sorted(R["scripts"] or [])}
    cands = []
    for w, (f, docs, ncorp, cap) in counts.items():
        if f < min_freq or (docs and docs < a.min_docs) or w in known or len(w) < 2 or not LETTER.search(w):
            continue
        if cap >= a.name_share * f:                       # written with a capital nearly always: a name
            stats["skipped: names (capitalised in >= {:.0%})".format(a.name_share)] += 1
            continue
        cands.append((w, f, docs, ncorp))
    # analyse and output the written spelling, not the matching key: Uzbek keys fold ch/sh/ng/gʻ to ç/ş/ñ/ğ, which
    # neither the analysers nor readers know (ajratgiç for ajratgich, Dec 20 review)
    surf = {k: v[0] for k, v in getattr(attestation_counts, "surface", {}).items()}
    cands = [(surf.get(w, w), f, docs, ncorp) for w, f, docs, ncorp in cands]
    stats["unknown frequent forms"] = len(cands)
    # step 1b-2: words of parallel pairs held back for want of a lexeme (data/merged/corpus_pairs_open), whose other
    # side is a lexeme: candidates even when rare in the monolingual corpora; their translation is evidence
    pairs = pair_evidence(lang) if not getattr(a, "no_pairs", False) else {}
    have = {normalize(w, lang) for w, *_ in cands}
    n_pair = 0
    for w, ev in list(pairs.items()):
        if w in have or w in known or len(w) < 2 or not LETTER.search(w) or " " in w:
            continue
        # an untranslated side (the 'Kyrgyz' sentence is the Russian one: рассуждать ~ ru:рассуждать): no evidence
        ev = {o: v for o, v in ev.items() if o.split(":", 1)[-1].split("#")[0] != w}
        if not ev or w in getattr(known_words, "russian", ()):
            stats["held-back pair words skipped: same word on both sides / Russian"] += 1
            continue
        pairs[w] = ev
        if sum(c for c, _ in ev.values()) < 2 and max(d for _, d in ev.values()) < 0.5:
            continue
        f, docs, ncorp, cap = counts.get(w, [0, 0, 0, 0])
        if f and cap >= a.name_share * f:
            continue
        cands.append((surf.get(w, w), f, docs, ncorp))
        n_pair += 1
    stats["words of held-back parallel pairs added"] = n_pair
    cands.sort(key=lambda x: -x[1])
    if a.limit:
        cands = cands[:a.limit]
    if getattr(a, "count_only", False):
        return stats, []
    an = analyser or CachedAnalyser(lang, lambda: Analyser(lang, neural=not a.no_neural, lid=not a.no_lid),
                                    use_file=not getattr(a, "no_cache", False))
    fst = {w: an.fst_readings(w) for w, *_ in cands}
    # an FST 'reading' that only echoes the word with POS X is its fallback for an unknown word, not an analysis
    # (Uyghur and Gagauz returned every Latin / Cyrillic / Russian word that way: 71k false 'lemmas' on Dec 19)
    for w in fst:
        fst[w] = [r for r in fst[w] if not (r[1] in ("X", "", None) and normalize(r[0], lang) == normalize(w, lang))]
    kept = []
    for w, f, docs, ncorp in cands:
        if scripts_ok and script_of(w) not in scripts_ok:
            stats["rejected: script"] += 1
            continue
        if mixed_script(w):
            stats["rejected: mixed script"] += 1
            continue
        if not alphabet_ok(w, lang):
            stats["rejected: alphabet"] += 1
            continue
        if fst[w]:
            kept.append((w, f, docs, ncorp))
            continue
        if not (set(w) & own) and (to_cts(w, lang) or "").lower() in other_cts:
            stats["rejected: a word of a related language"] += 1
            continue
        if w in english:
            stats["rejected: English"] += 1
            continue
        other = an.other_language(w, a.lid_reject)
        if other:
            stats["rejected: GlotLID " + other] += 1
            continue
        kept.append((w, f, docs, ncorp))
    # the neural model only where the FST has no reading, or readings with different lemmas (it picks one)
    need = [w for w, *_ in kept if len({normalize(r[0], lang) for r in fst[w]}) != 1]
    cap_n = getattr(a, "max_neural", 0) or 0
    if cap_n and len(need) > cap_n:
        stats["neural: most frequent {:,} of {:,} words analysed (--max-neural)".format(cap_n, len(need))] += 1
        need = need[:cap_n]
    neural = an.neural_batch(need)
    if hasattr(an, "save"):
        an.save()
        if getattr(an, "hits", None):
            stats.update({"cache hits (" + k + ")": v for k, v in an.hits.items()})
    by_lemma = collections.defaultdict(lambda: {"forms": {}, "fst": False, "neural": False, "upos": collections.Counter()})
    for w, f, docs, ncorp in kept:
        readings, nl = fst[w], neural.get(w)
        pick, src = None, ""
        if readings:
            pick = next((r for r in readings if nl and normalize(r[0], lang) == normalize(nl[0], lang)), readings[0])
            src = "fst"
        elif nl:
            pick, src = nl, "neural"
        if not pick or not LETTER.search(pick[0]):
            stats["no analysis"] += 1
            continue
        lemma, upos = pick
        if src == "neural":
            stem_ok = len(lemma) >= 3 and w.startswith(lemma[:max(2, len(lemma) - 2)])
            if not stem_ok:                               # the lemma is not a stem of the word: a model error
                stats["rejected: lemma is not a stem of the form"] += 1
                continue
            if upos == "VERB" and not (R["verb_morph"] or re.compile("$^")).search(w) and w == lemma:
                upos = "X"                                # 'VERB' without any verb ending: let the merge decide
        if upos == "VERB" and src == "neural":
            # a noun stem the neural model took for a verb (Tatar аккаунт -> 'аккаунту', реклама -> 'рекламу')
            kid = str(lemma_ids.get(normalize(lemma, lang), ""))
            rus = getattr(known_words, "russian", set())
            if (kid and not kid.endswith("#VERB")) or lemma.lower() in rus or lemma.lower() + "а" in rus:
                stats["rejected: a noun taken for a verb"] += 1
                continue
        if upos == "VERB" and endings:
            lemma = cite_verb(lemma, endings, lemma_ids, counts, lang)
        key = normalize(lemma, lang)
        g = by_lemma[(key, upos)]
        g["lemma"] = lemma
        g["forms"][w] = f
        g["fst" if src == "fst" else "neural"] = True
        g["upos"][upos] += f
        for other, (c, d) in pairs.get(normalize(w, lang), {}).items():
            g.setdefault("pairs", collections.Counter())[other] += c if d < 1 else max(c, 2)   # sure pair = 2
    entries, near = [], []
    for (key, upos), g in by_lemma.items():
        freq = sum(g["forms"].values())
        if key not in lemma_ids and not g["fst"]:
            # a participle / converb taken for the lemma (ýazan, bilj): a known lemma a few letters shorter wins
            for k in (1, 2, 3):
                stem = key[:-k]
                if len(stem) < 2:
                    break
                # a bare stem must have 4+ letters (an <- anhunyň is chance); the verb form ýaz -> ýazmak may be short
                cands = ([stem] if len(stem) >= 4 else []) + (citation_candidates(stem, endings) if endings else [])
                for cand in cands:
                    cand = normalize(cand, lang)
                    if cand in lemma_ids:
                        key, g["lemma"] = cand, cand
                        break
                if key in lemma_ids:
                    break
        attested = counts.get(key, [0])[0]
        pat = R["foreign_inflection"]
        lpat = R["foreign_lemma"]
        if lpat and key not in lemma_ids and lpat.search(key):
            stats["rejected: inflection of a related language"] += 1
            continue
        if pat and key not in lemma_ids and any(pat.search(w[len(key):]) if w.startswith(key) else pat.search(w[-3:])
                                                for w in g["forms"]):
            stats["rejected: inflection of a related language"] += 1
            continue
        if key in lemma_ids:
            upos = lemma_ids[key].rsplit("#", 1)[-1]          # keep the lexeme's own POS: no ermek#NOUN next to #VERB
            # one form of a known lemma is often a chance match (ion <- ioniýa, öl <- ölçäp): two forms or the FST
            method = "known-lemma"
            ok = g["fst"] or (len(g["forms"]) >= 2 and len(key) >= 3)
        elif not g["fst"] and not R.get("neural_new", True):
            # the neural model's new lemmas were mostly errors in review (Turkish: typos; Sakha: nouns as verbs)
            stats["rejected: new neural lemmas are off for this language"] += 1
            continue
        else:
            # new words: one score from all the evidence (score_lemma), accepted above the language's threshold
            method = "fst" if g["fst"] else "neural"
            feats = lemma_features(key, upos, g, attested, a, counts, getattr(attestation_counts, "wiki", set()),
                                   other_cts, lang)
            g["score"], g["feats"] = score_lemma(feats), feats
            if R.get("accept_score") is not None:      # calibrated on judged samples (evaluation.calibrate_...)
                ok = g["score"] >= R["accept_score"]
            else:
                # until calibrated: the reviewed rule (several forms + the lemma itself in the corpus), or a lemma
                # with a translation from parallel text (2+ aligned pairs), 2+ forms and the lemma itself attested
                # (one form alone is often a converb / possessive taken for the lemma: шуткуп, мастерскаязы)
                ok = (feats["forms"] >= a.min_forms and feats["lemma_freq"] >= feats["lemma_need"]) or feats["fst"] \
                    or (feats["translation_count"] >= 2 and feats["forms"] >= 2 and feats["lemma_freq"] > 0)
            ok = ok and alphabet_ok(key, lang)
            if not ok:
                near.append({"lemma": g["lemma"], "key": key, "upos": upos, "method": method, "freq": freq,
                             "forms": g["forms"], "score": g["score"], "feats": feats, "pairs": g.get("pairs")})
        if ok and method != "known-lemma" and upos == "VERB" and endings and R.get("verb_form_suffixes"):
            # an inflected verb taken for a new verb: Azerbaijani ver-ə-mək (potential), dəyərləndi-mək (past)
            e = next((x for x in endings if key.endswith(x)), None)
            m = re.search("(?:" + R["verb_form_suffixes"] + ")$", key[:-len(e)]) if e else None
            if m and m.start() >= 2:
                base = key[:-len(e)][:m.start()]
                if any(normalize(c, lang) in lemma_ids for c in citation_candidates(base, endings)):
                    stats["rejected (new lemma): inflected form of a known verb"] += 1
                    continue
        if ok and method != "known-lemma":
            why = new_lemma_problem(key, lang, R, english, getattr(known_words, "russian", set()), folded)
            if why:
                stats["rejected (new lemma): " + why] += 1
                continue
        if not ok:
            stats["lemmas not accepted (" + method + ")"] += 1
            continue
        stats["lemmas: " + method] += 1
        stats["forms attached (" + method + ")"] += len(g["forms"])
        entries.append({"lemma": g["lemma"], "key": key, "upos": upos, "method": method, "freq": freq,
                        "forms": g["forms"], "lexeme": lemma_ids.get(key, ""), "score": g.get("score"),
                        "feats": g.get("feats"), "pairs": g.get("pairs")})
    name = out_dir_name or "corpus-lexemes-" + lang
    with Output(name, layer="core", description="Lexemes and forms found in open corpora ({}) with TurkicNLP "
                "(Apertium FST + Glot500 lemmatizer + GlotLID); word counts and analyses only.".format(lang)) as out:
        for p in inputs:
            out.input(p)
        for i, e in enumerate(sorted(entries, key=lambda e: -e["freq"])):
            eid = "{}:{}".format(name, i)
            top = sorted(e["forms"].items(), key=lambda kv: -kv[1])
            out.add("entries", {"src_entry_id": eid, "lang": lang, "script": script_of(e["lemma"]), "lemma": e["lemma"],
                                "lemma_norm": e["key"], "upos": e["upos"], "quality": "bronze",
                                "extra": {"method": e["method"], "freq": e["freq"], "n_forms": len(e["forms"]),
                                          "forms": [w for w, _ in top[:10]], "known_lexeme": e["lexeme"],
                                          "score": round(e["score"], 3) if e.get("score") is not None else None,
                                          "translations": [t for t, _ in collections.Counter(e.get("pairs") or {}).most_common(5)]}})
            for w, f in top:
                out.add("forms", {"src_entry_id": eid, "form": w, "script": script_of(w), "kind": "corpus",
                                  "tags": "freq={}".format(f)})
        for k, v in sorted(stats.items()):
            out.note("{}: {:,}".format(k, v))
        for k, v in run.info.items():
            out.note("rule {}: {}".format(k, v))
    write_review(lang, entries, near, R.get("accept_score") or 0.65)
    return stats, entries


def write_review(lang, entries, near=(), threshold=0.6, n=200, n_near=60, seed=7):
    """Sample of new lemmas for judging: n accepted + n_near just below the threshold (to see whether it can go
    lower). Fill the judgement column (ok / wrong-lemma / foreign / name / junk); evaluation.calibrate_corpus_lexemes
    turns judged files into a threshold per language."""
    os.makedirs(EVAL, exist_ok=True)
    rnd = random.Random(seed)
    new = [e for e in entries if e["method"] != "known-lemma"]
    rnd.shuffle(new)
    below = sorted([e for e in near if e["score"] >= threshold - 0.25], key=lambda e: -e["score"])
    rnd.shuffle(below)
    path = os.path.join(EVAL, "corpus_lexemes_{}_review.tsv".format(lang))
    with open(path, "w", encoding="utf-8") as f:
        f.write("lemma\tupos\tmethod\tscore\taccepted\tfreq\tforms\ttranslations\tevidence\t"
                "judgement (ok / wrong-lemma / foreign / name / junk)\n")
        for e, acc in [(e, 1) for e in new[:n]] + [(e, 0) for e in below[:n_near]]:
            forms = ", ".join(w for w, _ in sorted(e["forms"].items(), key=lambda kv: -kv[1])[:6])
            tr = ", ".join(t.split("#")[0] for t, _ in collections.Counter(e.get("pairs") or {}).most_common(3))
            ev = " ".join("{}={}".format(k, v) for k, v in (e.get("feats") or {}).items())
            sc = "" if e.get("score") is None else "{:.2f}".format(e["score"])
            f.write("\t".join([e["lemma"], e["upos"], e["method"], sc, str(acc), str(e["freq"]), forms, tr, ev, ""])
                    + "\n")
    return path


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--lang", default="tuk", help="comma-separated codes, or 'all' (every language in "
                                                  "config/corpus_rules.json with an analyser)")
    ap.add_argument("--min-freq", default="auto",
                    help="corpus count a form needs; 'auto' = the language's rule (default: 20, or 0.1 per million "
                         "running words if more)")
    ap.add_argument("--min-docs", type=int, default=3)
    ap.add_argument("--min-forms", type=int, default=3, help="neural-only lemmas: different forms needed")
    ap.add_argument("--lid-reject", type=float, default=0.9, help="word-level GlotLID: reject other languages above this")
    ap.add_argument("--limit", type=int, default=0, help="only the N most frequent unknown forms (0 = all)")
    ap.add_argument("--max-neural", type=int, default=80000,
                    help="analyse at most this many words with the neural model per language (most frequent first)")
    ap.add_argument("--name-share", type=float, default=0.8,
                    help="skip words written with a capital letter in at least this share of occurrences (names)")
    ap.add_argument("--min-lemma-freq", type=int, default=20,
                    help="new neural lemmas: corpus count of the lemma itself (verbs in their dictionary form: a quarter)")
    ap.add_argument("--count-only", action="store_true",
                    help="only count the unknown frequent forms per language (no TurkicNLP, no output)")
    ap.add_argument("--no-cache", action="store_true", help="re-analyse every word (ignore the TurkicNLP cache)")
    ap.add_argument("--no-pairs", action="store_true",
                    help="do not use the parallel pairs held back for want of a lexeme (data/merged/corpus_pairs_open)")
    ap.add_argument("--no-neural", action="store_true")
    ap.add_argument("--no-lid", action="store_true")
    a = ap.parse_args(argv)
    if a.min_freq != "auto":
        a.min_freq = int(a.min_freq)
    langs = languages_with_rules() if a.lang == "all" else a.lang.split(",")
    failed = []
    for lang in langs:
        if not rules(lang).get("analyser", True):
            print("{}: skipped, TurkicNLP has no analyser for it".format(lang), file=sys.stderr)
            continue
        try:
            stats, entries = run(lang, a)
        except Exception as e:                       # one language failing must not stop the others
            import traceback
            traceback.print_exc()
            print("{}: FAILED ({}: {})".format(lang, type(e).__name__, e), file=sys.stderr, flush=True)
            failed.append(lang)
            continue
        info = getattr(run, "info", {})
        print("{}: {:,} running words, min_freq {}, verb endings {}; {:,} unknown frequent forms; {:,} lemmas".format(
            lang, info.get("running words", 0), info.get("min_freq"), info.get("verb endings"),
            stats.get("unknown frequent forms", 0), len(entries)), file=sys.stderr, flush=True)
        if not a.count_only:
            print(lang, dict(stats), file=sys.stderr, flush=True)
    if failed:
        print("failed: " + ",".join(failed), file=sys.stderr)
    return 1 if failed and len(failed) == len(langs) else 0


if __name__ == "__main__":
    sys.exit(main())
