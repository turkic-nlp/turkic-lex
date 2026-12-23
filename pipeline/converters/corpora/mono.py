"""Monolingual web/encyclopaedia corpora -> word-form frequencies (attestations).

    python3 -m converters.corpora.mono                          # every corpus below that is on disk
    python3 -m converters.corpora.mono --corpus fineweb2 --langs tuk --max-docs 2000000

Corpora (data/raw/<id>/...), each optional:
  fineweb2    fineweb2/HuggingFaceFW__fineweb-2/data/<lang>_<Script>/{train,test}/*.parquet   column 'text' (ODC-By)
  hplt        hplt/<lang>_<Script>/*.jsonl.zst | *.jsonl.gz          field 'text' (HPLT 3.0 'sorted' shards, CC0
              packaging; scripts/download.py --source hplt). Shards are named <quality bin>_<n>: --hplt-min-bin 7 skips
              the lower bins. (.zst needs: pip3 install zstandard)
  leipzig     leipzig/*.tar.gz  (Leipzig Corpora Collection, e.g. tuk_community_2017.tar.gz; the language is the
              first part of the file name; *-words.txt gives counts directly, else *-sentences.txt is tokenised)
  wikitext    wikipedia/<wiki>-latest-pages-articles-multistream.xml.bz2   article text with wiki markup removed
  textdir     mono-text/<lang>/*.txt[.gz]   any plain text the user drops in (one file or many)
  hfmono      monohf-<lang>-<name>/**       Hugging Face monolingual datasets (config ids monohf-*: parquet / jsonl 'text')

--out-suffix '-kaz' writes data/interim/mono-<corpus>-kaz, so languages can be counted one at a time
(scripts/count_corpora.sh downloads a language's shards, counts them, deletes them, and moves on).

Output: data/interim/mono-<corpus>/attestations: kind 'form', freq = corpus count, extra = {docs: number of documents,
cap: occurrences written with a capital letter (names)}.
Word counts only are kept (no text), so the layer follows the corpus licence for derived statistics:
fineweb2/hplt/wikitext core, leipzig/textdir eval.

--lid (needs turkicnlp[lid], i.e. fasttext + the GlotLID model): every document is classified with GlotLID over the
Turkic languages + English + Russian; a document counts only when its top label is the corpus language (FineWeb-2
"tuk_Latn" holds Kazakh and Karakalpak Latin text too). Skipped documents are reported per language.

Counting follows converters.corpora.news: Latin dotted/dotless i only for tur/aze/crh/gag/kaa, documents with more
than 3% Russian function words are skipped (Cyrillic Turkic web text often mixes in Russian).
"""
import argparse
import bz2
import collections
import glob
import gzip
import io
import json
import os
import re
import sys
import tarfile

from ..common.io import Output, raw_path, ROOT
from ..common.langs import BY_CODE, WIKT
from ..common.text import normalize

TOKEN = re.compile(r"[^\W\d_](?:[^\W\d_]|['’ʼ‘ʻ`´ʹ′\-](?=[^\W\d_]))*", re.U)   # Uzbek o`zbek, g´oya
# gambling spam that fills web crawls of small languages; 3+ hits in a document drop it
SPAM = re.compile(r"(?i)\b(?:mostbet|1xbet|xbet|melbet|pin[- ]?up|casino|kazino|казино|bukmeker\w*|букмекер\w*|"
                  r"slot(?:lar|lari|tar|ы)?|слот\w*|ставк\w*|bonus\w*|jackpot|рулетк\w*|ruletka)\b")
_DOC_FOREIGN = {}


def doc_foreign(lang):
    """Per-language regex of a neighbour's marks (config/corpus_rules.json 'doc_foreign'): 3+ hits drop the
    document. Turkmen web text holds Kazakh 2021 Latin (jáne, úshin), Uyghur holds Kazakh in Arabic script."""
    if lang not in _DOC_FOREIGN:
        rx = None
        try:
            with open(os.path.join(ROOT, "config", "corpus_rules.json"), encoding="utf-8") as f:
                v = (json.load(f).get(lang) or {}).get("doc_foreign")
            rx = re.compile(v) if v else None
        except (OSError, ValueError, re.error):
            rx = None
        _DOC_FOREIGN[lang] = rx
    return _DOC_FOREIGN[lang]


RU_FUNCTION = set("и в на что с по не для из к как о от это за его а но также он она они был была были при до "
                  "которые который которая года году более".split())
TURKIC_I = ("tur", "aze", "crh", "gag", "kaa")
LAYER = {"fineweb2": "core", "hplt": "core", "wikitext": "core", "leipzig": "core", "textdir": "eval", "hfmono": "nc"}


MACRO = {"azj": "aze", "uzn": "uzb", "uzs": "uzb"}   # corpus codes (FineWeb-2, HPLT) -> the project's codes


def lang_of(code):
    """'tuk_Latn', 'tk', 'tuk', 'azj_Latn' -> 'tuk' / 'aze' (None if not Turkic)."""
    c = code.split("_")[0].split("-")[0].lower()
    c = MACRO.get(c, c)
    if c in BY_CODE:
        return c
    c2 = WIKT.get(c)
    if c2 in BY_CODE:
        return c2
    for lang in BY_CODE.values():
        if (lang.get("bcp47") or "").lower() == c or (lang.get("wiki") or "") == c + "wiki":
            return lang["code"]
    return None


class LID:
    """GlotLID through turkicnlp (optional). keep(lang, text) -> True when the top label is lang."""
    def __init__(self, min_prob=0.5):
        import turkicnlp
        from turkicnlp.language_id import glotlid_label_for
        from turkicnlp.scripts import LANGUAGE_SCRIPTS
        labels = [glotlid_label_for(l, s.value) for l, c in LANGUAGE_SCRIPTS.items() for s in c.available]
        # Arabic-script Kazakh / Kyrgyz (China) fill Uyghur web text; without their labels GlotLID cannot flag them
        extra = ["__label__eng_Latn", "__label__rus_Cyrl", "__label__kaz_Arab", "__label__kir_Arab"]
        try:
            self.lid = turkicnlp.LanguageDetection(languages=labels + extra)
        except Exception:                             # a label the model does not know
            self.lid = turkicnlp.LanguageDetection(languages=labels + extra[:2])
        self.label_for, self.min_prob = glotlid_label_for, min_prob
        self.wrong = collections.defaultdict(collections.Counter)
        # a language the GlotLID model has no label for cannot be confirmed: its documents are kept
        try:
            all_labels = [str(l) for l in (getattr(self.lid, "labels", None) or [])]
        except TypeError:
            all_labels = []
        self.has_label = lambda lang: (not all_labels) or any(
            l.startswith(self.label_for(lang, "X")[:-1]) for l in all_labels)

    def keep(self, lang, text):
        prefix = self.label_for(lang, "X")[:-1]                  # '__label__tuk_' (uzb -> uzn, aze -> azj)
        if not self.has_label(lang):
            return True
        labels, probs = self.lid.predict(text[:3000], k=1)
        if not labels[0].startswith(prefix) or probs[0] < self.min_prob:
            self.wrong[lang][labels[0].replace("__label__", "")] += 1
            return False
        return True


class Counter:
    lid = None

    def __init__(self, max_docs):
        self.freq = collections.defaultdict(collections.Counter)
        self.docs = collections.defaultdict(collections.Counter)
        self.cap = collections.defaultdict(collections.Counter)     # occurrences written with a capital letter
        self.ndocs = collections.Counter()
        self.skipped = collections.Counter()
        self.spam = collections.Counter()
        self.foreign = collections.Counter()
        self.max_docs = max_docs

    def full(self, lang):
        return self.max_docs and self.ndocs[lang] >= self.max_docs

    def text(self, lang, text, lid=True):
        """lid=False: a curated single-language source; GlotLID is not asked (it confuses e.g. Karakalpak Latin
        with Crimean Tatar / Azerbaijani and would drop most of such a corpus)."""
        if not text or self.full(lang):
            return
        toks = TOKEN.findall(text)
        if not toks:
            return
        if SPAM.search(text) and len(SPAM.findall(text)) >= 3:
            self.spam[lang] += 1                          # betting / casino spam (Azerbaijani HPLT: mostbet, pin up)
            return
        fr = doc_foreign(lang)
        if fr is not None and len(fr.findall(text)) >= 3:
            self.foreign[lang] += 1                       # a neighbour language GlotLID does not separate
            return
        if sum(1 for t in toks if t.lower() in RU_FUNCTION) > 0.03 * len(toks) and lang not in ("ru",):
            self.skipped[lang] += 1
            return
        if lid and self.lid is not None and len(toks) >= 5 and not self.lid.keep(lang, text):
            self.skipped[lang] += 1
            return
        ws = [normalize(t, lang) if lang in TURKIC_I else t.lower() for t in toks]
        self.freq[lang].update(ws)
        self.cap[lang].update(w for w, t in zip(ws, toks) if t[:1].isupper())
        self.docs[lang].update(set(ws))
        self.ndocs[lang] += 1

    def counts(self, lang, word, n):
        self.freq[lang][word.lower() if lang not in TURKIC_I else normalize(word, lang)] += n


# ---------------------------------------------------------------- readers
def parquet_texts(path, column="text", lang_column=None, lang_values=None):
    """Texts of a parquet column; with lang_column, only rows whose language value is in lang_values."""
    import pyarrow.parquet as pq
    pf = pq.ParquetFile(path)
    cols = [column] + ([lang_column] if lang_column else [])
    for b in pf.iter_batches(batch_size=20000, columns=cols):
        texts = b.column(0).to_pylist()
        if not lang_column:
            for t in texts:
                yield t
            continue
        for t, l in zip(texts, b.column(1).to_pylist()):
            if str(l or "").lower() in lang_values:
                yield t


# language codes used in the 'lang' column of multilingual HF datasets that are not ISO 639-3 (kknews: qq = Karakalpak)
ROW_LANG = {"qq": "kaa", "kk": "kaz", "uz": "uzb", "oz": "uzb", "ru": "rus", "ky": "kir", "tt": "tat", "ba": "bak"}


def _row_lang_values(lang):
    return {k for k, v in ROW_LANG.items() if v == lang} | {lang}


def fineweb2(c, out, langs):
    for d in sorted(glob.glob(raw_path("fineweb2", "*", "data", "*"))):
        lang = lang_of(os.path.basename(d))
        if not lang or (langs and lang not in langs):
            continue
        for path in sorted(glob.glob(os.path.join(d, "*", "*.parquet"))):
            out.input(path)
            for t in parquet_texts(path):
                if c.full(lang):
                    break
                c.text(lang, t)


def jsonl_lines(path):
    """Lines of a (compressed) JSONL file; a file cut short (a prefix download) ends at the cut, without error."""
    try:
        for line in _jsonl_lines(path):
            yield line
    except (EOFError, OSError, ValueError) as e:            # truncated gzip / zstd stream
        print("note: {} ends early ({}): read up to there".format(os.path.basename(path), type(e).__name__),
              file=sys.stderr)
    except Exception as e:                                  # zstandard.ZstdError
        if type(e).__name__ != "ZstdError":
            raise
        print("note: {} ends early: read up to there".format(os.path.basename(path)), file=sys.stderr)


def _jsonl_lines(path):
    if path.endswith(".zst"):
        import zstandard
        fh = io.TextIOWrapper(zstandard.ZstdDecompressor().stream_reader(open(path, "rb"), read_across_frames=True), encoding="utf-8")
    elif path.endswith(".gz"):
        fh = gzip.open(path, "rt", encoding="utf-8")
    else:
        fh = open(path, encoding="utf-8")
    with fh:
        for line in fh:
            yield line


HPLT_MIN_BIN = 0


def hplt(c, out, langs):
    for d in sorted(glob.glob(raw_path("hplt", "*"))):
        lang = lang_of(os.path.basename(d))
        if not lang or (langs and lang not in langs):
            continue
        for path in sorted(p for p in glob.glob(os.path.join(d, "*.jsonl*")) if not p.endswith(".part")):
            b = os.path.basename(path).split("_")[0]
            if HPLT_MIN_BIN and b.isdigit() and int(b) < HPLT_MIN_BIN:
                continue
            out.input(path)
            try:
                for line in jsonl_lines(path):
                    if c.full(lang):
                        break
                    try:
                        c.text(lang, json.loads(line).get("text"))
                    except ValueError:
                        continue
            except ImportError:
                out.note("zstandard missing (pip3 install zstandard): skipped " + os.path.basename(path))


def leipzig(c, out, langs):
    for path in sorted(glob.glob(raw_path("leipzig", "*.tar.gz"))):
        lang = lang_of(os.path.basename(path))
        if not lang or (langs and lang not in langs):
            continue
        out.input(path)
        with tarfile.open(path, "r:gz") as t:
            members = [m for m in t if m.isfile()]
            words = [m for m in members if m.name.endswith("-words.txt")]
            sents = [m for m in members if m.name.endswith("-sentences.txt")]
            if words:                                   # id \t word \t freq
                for line in io.TextIOWrapper(t.extractfile(words[0]), encoding="utf-8", errors="replace"):
                    p = line.rstrip("\n").split("\t")
                    if len(p) >= 3 and p[2].isdigit() and TOKEN.fullmatch(p[1]):
                        c.counts(lang, p[1], int(p[2]))
            elif sents:                                 # id \t sentence
                for line in io.TextIOWrapper(t.extractfile(sents[0]), encoding="utf-8", errors="replace"):
                    c.text(lang, line.split("\t", 1)[-1])


MARKUP = [re.compile(p, re.S) for p in (r"<!--.*?-->", r"<ref[^>]*/>", r"<ref.*?</ref>", r"\{\|.*?\|\}",
                                         r"\{\{[^{}]*\}\}", r"\{\{[^{}]*\}\}", r"<[^>]+>")]
LINK = re.compile(r"\[\[(?:[^|\]]*\|)?([^\]]*)\]\]")
NS_LINK = re.compile(r"\[\[[^\]:]{1,30}:[^\]]*\]\]")


def wiki_plain(t):
    for p in MARKUP:
        t = p.sub(" ", t)
    t = NS_LINK.sub(" ", t)
    t = LINK.sub(r"\1", t)
    return re.sub(r"\[https?://\S+\s*([^\]]*)\]", r"\1", t)


def wikitext(c, out, langs):
    for path in sorted(glob.glob(raw_path("wikipedia", "*wiki-latest-pages-articles-multistream.xml.bz2"))):
        lang = lang_of(os.path.basename(path).split("-")[0][:-4])
        if not lang or (langs and lang not in langs):
            continue
        out.input(path)
        buf, inside, ns0 = [], False, False
        for line in io.TextIOWrapper(bz2.open(path), encoding="utf-8", errors="replace"):
            if "<ns>" in line:
                ns0 = "<ns>0</ns>" in line
            if "<text" in line:
                inside, buf = True, [line.split("<text", 1)[1].split(">", 1)[-1]]
                if "</text>" in line:
                    inside = False
            elif inside:
                buf.append(line)
                if "</text>" in line:
                    inside = False
            else:
                continue
            if not inside and buf:
                text = "".join(buf).split("</text>")[0]
                buf = []
                if ns0 and not text.lstrip().lower().startswith(("#redirect", "#перенаправление", "#yönlendirme")):
                    c.text(lang, wiki_plain(text.replace("&lt;", "<").replace("&gt;", ">").replace("&quot;", '"')
                                            .replace("&amp;", "&")))
                if c.full(lang):
                    break


def textdir(c, out, langs):
    for d in sorted(glob.glob(raw_path("mono-text", "*"))):
        lang = lang_of(os.path.basename(d))
        if not lang or (langs and lang not in langs):
            continue
        for path in sorted(glob.glob(os.path.join(d, "*.txt")) + glob.glob(os.path.join(d, "*.txt.gz"))):
            out.input(path)
            fh = gzip.open(path, "rt", encoding="utf-8", errors="replace") if path.endswith(".gz") else \
                open(path, encoding="utf-8", errors="replace")
            with fh:
                para = []
                for line in fh:                          # one 'document' per paragraph
                    if line.strip():
                        para.append(line)
                        continue
                    c.text(lang, "".join(para))
                    para = []
                c.text(lang, "".join(para))


def hfmono(c, out, langs):
    """data/raw/monohf-<lang>-<name>/**: Hugging Face monolingual datasets (parquet 'text' column, jsonl 'text' field,
    or .txt); the language is the second part of the folder name (config/sources.json ids monohf-*)."""
    for d in sorted(glob.glob(raw_path("monohf-*"))):
        lang = lang_of(os.path.basename(d).split("-")[1]) if os.path.basename(d).count("-") >= 2 else None
        if not lang or (langs and lang not in langs):
            continue
        for path in sorted(glob.glob(os.path.join(d, "**", "*"), recursive=True)):
            if not os.path.isfile(path):
                continue
            if path.endswith(".parquet"):
                import pyarrow.parquet as pq
                cols = pq.ParquetFile(path).schema_arrow.names
                col = next((x for x in ("text", "content", "content_text", "sentence", "Text") if x in cols), None)
                if not col:
                    out.note("no text column in " + path)
                    continue
                out.input(path)
                lc = next((x for x in ("lang", "language") if x in cols), None)
                for t in parquet_texts(path, col, lc, _row_lang_values(lang) if lc else None):
                    c.text(lang, t, lid=False)
            elif ".jsonl" in path or path.endswith(".json"):
                out.input(path)
                for line in jsonl_lines(path):
                    try:
                        r = json.loads(line)
                    except ValueError:
                        continue
                    lv = r.get("lang") or r.get("language")
                    if lv and str(lv).lower() not in _row_lang_values(lang):
                        continue
                    c.text(lang, r.get("text") or r.get("content") or r.get("content_text") or "", lid=False)
            elif path.endswith(".txt") or path.endswith(".txt.gz"):
                out.input(path)
                fh = gzip.open(path, "rt", encoding="utf-8", errors="replace") if path.endswith(".gz") else \
                    open(path, encoding="utf-8", errors="replace")
                with fh:
                    for line in fh:
                        c.text(lang, line, lid=False)


CORPORA = {"fineweb2": fineweb2, "hplt": hplt, "leipzig": leipzig, "wikitext": wikitext, "textdir": textdir,
           "hfmono": hfmono}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--corpus", default="all", help=", ".join(CORPORA) + " or all")
    ap.add_argument("--langs", default="", help="comma-separated codes (default: every Turkic language found)")
    ap.add_argument("--min-freq", type=int, default=2)
    ap.add_argument("--max-docs", type=int, default=0, help="per language (0 = all)")
    ap.add_argument("--hplt-min-bin", type=int, default=0, help="HPLT: skip shards of lower quality bins (5..10)")
    ap.add_argument("--out-suffix", default="", help="output folder mono-<corpus><suffix>, e.g. '-kaz' when languages "
                                                     "are counted one at a time (the corpus shards are deleted between)")
    ap.add_argument("--lid", action="store_true", help="keep only documents GlotLID assigns to the corpus language "
                                                        "(needs turkicnlp[lid])")
    a = ap.parse_args(argv)
    global HPLT_MIN_BIN
    HPLT_MIN_BIN = a.hplt_min_bin
    langs = set(filter(None, a.langs.split(",")))
    for name in (list(CORPORA) if a.corpus == "all" else a.corpus.split(",")):
        with Output("mono-" + name + a.out_suffix, layer=LAYER[name],
                    description="Monolingual corpus '{}': word-form frequencies only (no text).".format(name)) as out:
            c = Counter(a.max_docs)
            if a.lid:
                c.lid = LID()
            try:
                CORPORA[name](c, out, langs)
            except ImportError as e:
                out.note("missing module: {} (pip3 install pyarrow / zstandard)".format(e))
            for lang in sorted(c.freq):
                n = 0
                for w, f in c.freq[lang].items():
                    if f >= a.min_freq and len(w) <= 60:
                        out.add("attestations", {"lang": lang, "word": w, "word_norm": normalize(w, lang),
                                                 "kind": "form", "freq": f,
                                                 "extra": {"docs": c.docs[lang][w], "cap": c.cap[lang][w]}
                                                 if c.docs[lang] else {}})
                        n += 1
                out.note("{}: {:,} documents ({:,} skipped as another language), {:,} forms with freq >= {}".format(
                    lang, c.ndocs[lang], c.skipped[lang], n, a.min_freq))
                if c.spam[lang] or c.foreign[lang]:
                    out.note("{}: {:,} spam documents (betting / casino) and {:,} documents with a neighbour "
                             "language's marks dropped".format(lang, c.spam[lang], c.foreign[lang]))
                if c.lid is not None and c.lid.wrong[lang]:
                    out.note("{}: GlotLID labels of skipped documents: {}".format(lang, ", ".join(
                        "{} {:,}".format(k, v) for k, v in c.lid.wrong[lang].most_common(8))))


if __name__ == "__main__":
    sys.exit(main())
