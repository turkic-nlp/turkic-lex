"""Parallel corpora -> one normalised bitext per corpus and language pair, plus what can be read off directly.


    python3 -m converters.parallel.bitext                          # all corpora on disk
    python3 -m converters.parallel.bitext --corpus kazparc,tatoeba
    python3 -m converters.parallel.bitext --no-attest              # skip word counts (less memory)

Corpora (data/raw/...):
  dilmash        dilmash/tahrirchi__dilmash/data/kaa_{eng,rus,uzb}-*.parquet         kaa-en, kaa-ru, kaa-uzb
  kazparc        kazparc/issai__kazparc/kazparc/01_kazparc_all_entries.csv           kaz-en, kaz-ru, kaz-tur
  tatoeba        tatoeba/{sentences,links}.tar.bz2      every Turkic sentence with its Turkic / en / ru / de / fr links
  bak-rus        parallel-open/AigizK__bashkir-russian-parallel-corpora/data/*.parquet        bak-ru
  crh            parallel-open/QIRIM__crh-parallel-corpora/{rus,eng,ukr}_crh.csv               crh-ru, crh-en, crh-uk
  chv-rus        parallel-open/alexantonov__chuvash_russian_parallel/data/*.parquet           chv-ru
  kjh-rus        parallel-eval/adeshkin__khakas-russian-parallel-corpus/data/*.parquet       kjh-ru
  bgpu           parallel-eval/bashkorttele__trilingual-parallel-phrasebooks-bgpu/data/*.jsonl
                 Bashkir-Russian-X phrasebooks (X = alt, kaz, sah, ar, zh)
  sah-rus        parallel-eval/wmt__yakut/data/yakut.zip (sah-ru.parallel.uniq.tsv)           sah-ru
  sozluk1        turkmen-dictionaries/sozluk1/articles.jsonl   dictionary example sentences   tuk-en
  opus-<Corpus>  opus/<Corpus>/<version>/moses/<l1>-<l2>.txt.zip   every OPUS corpus downloaded by scripts/download.py
                 --source opus (Turkic-Turkic, Turkic-en/ru); layer from config opus.corpus_licences; --corpus opus = all
  parhf-<l1>-<l2> parhf-<l1>-<l2>/**  Hugging Face parallel datasets (config ids parhf-*); --corpus parhf = all
  manual-<name>  parallel-manual/<name>/  <c1>-<c2>.tsv[.gz] or line-aligned <x>.<c1> + <x>.<c2> files (e.g. TIL
                 corpus pairs, a user's own export); layer eval
  yaturk         yaturk/dimakarp1996__YaTURK-7lang/data/train-*.parquet   ru/en <-> bak, kaz, tat, kir, chv

Output: data/interim/bitext-<corpus>/
  <l1>-<l2>.tsv.gz   sentence pairs (l1 is the Turkic side), deduplicated  -> input of converters.parallel.align
  translations       pairs where both sides are at most 3 words (dictionary-like rows, phrasebook entries,
                     Tatoeba one-word sentences), evidence 'bitext:<corpus>', quality bronze
  attestations       word-form counts of the Turkic side (freq >= 2)
The layer of each corpus comes from config/sources.json (dilmash, kazparc, tatoeba, parallel-open, parallel-eval, yaturk).
"""
import argparse
import collections
import csv
import glob
import gzip
import io
import json
import os
import re
import sys
import tarfile
import zipfile

from ..common.io import Output, raw_path, ROOT
from ..common.langs import WIKT, BY_CODE, INDIVIDUAL
from ..common.text import normalize

csv.field_size_limit(10 ** 9)
TOKEN = re.compile(r"[^\W\d_](?:[^\W\d_]|['’ʼ‘ʻ\-](?=[^\W\d_]))*", re.U)
COL_LANG = {"ba": "bak", "bak": "bak", "bashkir": "bak", "ru": "ru", "rus": "ru", "russian": "ru", "en": "en",
            "eng": "en", "english": "en", "kk": "kaz", "kaz": "kaz", "kazakh": "kaz", "tt": "tat", "tat": "tat",
            "tatar": "tat", "ky": "kir", "kir": "kir", "kyrgyz": "kir", "cv": "chv", "chv": "chv", "chuvash": "chv",
            "kjh": "kjh", "tr": "tur", "tur": "tur", "uz": "uzb", "uzb": "uzb", "kaa": "kaa", "sah": "sah",
            "alt": "alt", "ar": "ar", "zh": "zh", "uk": "uk", "ukr": "uk", "de": "de", "deu": "de", "fr": "fr",
            "fra": "fr", "crh": "crh", "tyv": "tyv", "tuvan": "tyv", "yakut": "sah", "sakha": "sah", "kaa": "kaa",
            "karakalpak": "kaa", "tt_cyrl": "tat", "en_text": "en", "ru_text": "ru", "kk_text": "kaz"}
TURKIC = set(BY_CODE)
PIVOTS = {"eng": "en", "rus": "ru", "deu": "de", "fra": "fr"}


def layer_of(source_id):
    try:
        d = json.load(open(os.path.join(ROOT, "config", "sources.json"), encoding="utf-8"))
        for s in (d["sources"] if isinstance(d, dict) else d):
            if s["id"] == source_id:
                return s.get("layer", "eval")
    except (OSError, ValueError, KeyError):
        pass
    return "eval"


class Bitext:
    """Collects sentence pairs of one corpus: writes <l1>-<l2>.tsv.gz, short pairs, word counts."""

    def __init__(self, out, name, attest=True, langs=None):
        self.out, self.name, self.attest, self.langs = out, name, attest, langs
        self.files, self.seen = {}, collections.defaultdict(set)
        self.freq = collections.defaultdict(collections.Counter)
        self.n = collections.Counter()
        self.short = 0

    def add(self, l1, s1, l2, s2):
        s1, s2 = (s1 or "").strip(), (s2 or "").strip()
        if not s1 or not s2 or s1 == s2 or l1 == l2:
            return
        if l1 not in TURKIC and l2 in TURKIC:
            l1, s1, l2, s2 = l2, s2, l1, s1
        if l1 not in TURKIC:
            return
        if self.langs and l1 not in self.langs and l2 not in self.langs:
            return
        if l2 in TURKIC and l2 < l1:              # Turkic-Turkic: one file per unordered pair (aze-bak, not bak-aze)
            l1, s1, l2, s2 = l2, s2, l1, s1
        s1, s2 = " ".join(s1.split()), " ".join(s2.split())
        key = "{}-{}".format(l1, l2)
        h = hash((s1, s2))
        if h in self.seen[key]:
            return
        self.seen[key].add(h)
        if key not in self.files:
            self.files[key] = gzip.open(os.path.join(self.out.dir, key + ".tsv.gz"), "wt", encoding="utf-8")
        self.files[key].write(s1.replace("\t", " ") + "\t" + s2.replace("\t", " ") + "\n")
        self.n[key] += 1
        t1, t2 = TOKEN.findall(s1), TOKEN.findall(s2)
        if self.attest:
            self.freq[l1].update(t.lower() if l1 not in ("tur", "aze", "crh", "gag", "kaa") else normalize(t, l1)
                                 for t in t1)
        if 0 < len(t1) <= 3 and 0 < len(t2) <= 3 and len(s1) <= 60 and len(s2) <= 60:
            w1, w2 = s1.strip(" .!?,;:—–-\"'«»“”…"), s2.strip(" .!?,;:—–-\"'«»“”…")
            if w1 and w2 and w1.lower() != w2.lower():
                self.out.add("translations", {"src_lang": l1, "src_lemma": w1, "tgt_lang": l2, "tgt_lemma": w2,
                                              "relation": "equivalent", "direction": "both",
                                              "evidence": "bitext:" + self.name})
                self.short += 1

    def close(self):
        for f in self.files.values():
            f.close()
        for lang, c in self.freq.items():
            for w, n in c.items():
                if n >= 2:
                    self.out.add("attestations", {"lang": lang, "word": w, "word_norm": normalize(w, lang),
                                                  "kind": "form", "freq": n, "extra": {"corpus": self.name}})
        for key, n in sorted(self.n.items()):
            self.out.note("{}: {:,} sentence pairs -> {}.tsv.gz".format(key, n, key))
        self.out.note("{:,} short pairs (<= 3 words each side) added as translations".format(self.short))


def parquet_rows(path, columns=None, batch=50000):
    import pyarrow.parquet as pq
    pf = pq.ParquetFile(path)
    cols = [c for c in (columns or pf.schema_arrow.names) if c in pf.schema_arrow.names]
    for b in pf.iter_batches(batch_size=batch, columns=cols):
        for r in b.to_pylist():
            yield r


def lang_cols(names):
    return {c: COL_LANG[c.lower()] for c in names if c.lower() in COL_LANG}


# ---------------------------------------------------------------- corpora
def dilmash(bt):
    for path in sorted(glob.glob(raw_path("dilmash", "*", "data", "*.parquet"))):
        bt.out.input(path)
        for r in parquet_rows(path):
            l1 = COL_LANG.get((r.get("src_lang") or "").split("_")[0].lower())
            l2 = COL_LANG.get((r.get("tgt_lang") or "").split("_")[0].lower())
            if l1 and l2:
                bt.add(l1, r.get("src_sent"), l2, r.get("tgt_sent"))


def kazparc(bt):
    path = raw_path("kazparc", "issai__kazparc", "kazparc", "01_kazparc_all_entries.csv")
    if not os.path.exists(path):
        return
    bt.out.input(path)
    with open(path, encoding="utf-8", newline="") as f:
        for r in csv.DictReader(f):
            for other in ("ru", "en", "tr"):
                bt.add("kaz", r.get("kk"), COL_LANG[other], r.get(other))


def tatoeba(bt):
    sp, lp = raw_path("tatoeba", "sentences.tar.bz2"), raw_path("tatoeba", "links.tar.bz2")
    if not (os.path.exists(sp) and os.path.exists(lp)):
        return
    bt.out.input(sp)
    bt.out.input(lp)

    def lines(path):
        with tarfile.open(path, "r:bz2") as t:
            for m in t:
                if m.isfile() and m.name.endswith(".csv"):
                    for line in io.TextIOWrapper(t.extractfile(m), encoding="utf-8", errors="replace"):
                        yield line.rstrip("\n").split("\t")

    def code(c):
        c2 = INDIVIDUAL.get(c, c)
        return c2 if c2 in TURKIC else PIVOTS.get(c)

    turkic_codes = {c for c in TURKIC | set(INDIVIDUAL) if code(c) in TURKIC}
    turkic = {}
    for p in lines(sp):
        if len(p) >= 3 and p[1] in turkic_codes:
            turkic[p[0]] = (code(p[1]), p[2])
    links, need = [], set()
    for p in lines(lp):
        if len(p) >= 2 and p[0] in turkic:
            links.append((p[0], p[1]))
            need.add(p[1])
    other = {}
    for p in lines(sp):
        if len(p) >= 3 and p[0] in need and code(p[1]):
            other[p[0]] = (code(p[1]), p[2])
    for a, b in links:
        if b in other:
            (l1, s1), (l2, s2) = turkic[a], other[b]
            bt.add(l1, s1, l2, s2)


def bak_rus(bt):
    for path in sorted(glob.glob(raw_path("parallel-open", "AigizK__bashkir-russian-parallel-corpora", "data", "*.parquet"))):
        bt.out.input(path)
        for r in parquet_rows(path):
            lc = lang_cols(r.keys())
            ls = list(lc.items())
            if len(ls) >= 2:
                bt.add(ls[0][1], r[ls[0][0]], ls[1][1], r[ls[1][0]])


def crh(bt):
    for path in sorted(glob.glob(raw_path("parallel-open", "QIRIM__crh-parallel-corpora", "*_crh.csv"))):
        other = COL_LANG.get(os.path.basename(path).split("_")[0])
        if not other:
            continue
        bt.out.input(path)
        with open(path, encoding="utf-8", newline="") as f:
            for r in csv.DictReader(f):
                crh_text = r.get("crh_Latn") or r.get("crh_Cyrl")
                bt.add("crh", crh_text, other, r.get("target_lang"))


def generic_parquet(pattern):
    def run(bt):
        for path in sorted(glob.glob(raw_path(*pattern))):
            bt.out.input(path)
            for r in parquet_rows(path):
                ls = list(lang_cols(r.keys()).items())
                if len(ls) >= 2:
                    bt.add(ls[0][1], r[ls[0][0]], ls[1][1], r[ls[1][0]])
    return run


def bgpu(bt):
    for path in sorted(glob.glob(raw_path("parallel-eval", "bashkorttele__trilingual-parallel-phrasebooks-bgpu", "data",
                                          "*.jsonl"))):
        bt.out.input(path)
        with open(path, encoding="utf-8") as f:
            for line in f:
                try:
                    r = json.loads(line)
                except ValueError:
                    continue
                o = COL_LANG.get(r.get("lang_other", ""), r.get("lang_other"))
                bt.add("bak", r.get("text_ba"), "ru", r.get("text_ru"))
                if o:
                    bt.add("bak", r.get("text_ba"), o, r.get("text_other"))
                    bt.add(o, r.get("text_other"), "ru", r.get("text_ru"))


def sozluk1(bt):
    """Example sentences of the sozluk1 Turkmen-English dictionary (articles.jsonl senses[].examples {tk, en})."""
    path = raw_path("turkmen-dictionaries", "sozluk1", "articles.jsonl")
    if not os.path.exists(path):
        return
    bt.out.input(path)
    with open(path, encoding="utf-8") as f:
        for line in f:
            try:
                a = json.loads(line)
            except ValueError:
                continue
            for se in a.get("senses") or []:
                for ex in se.get("examples") or []:
                    en = re.sub(r"\s*\[[^\]]*\]\s*$", "", ex.get("en") or "")    # trailing editorial notes [a girl's name]
                    tk, en = (ex.get("tk") or ""), en
                    if a.get("from") == "Английский":
                        tk, en = en, tk
                    bt.add("tuk", tk, "en", en)


def sah_rus(bt):
    path = raw_path("parallel-eval", "wmt__yakut", "data", "yakut.zip")
    if not os.path.exists(path):
        return
    bt.out.input(path)
    with zipfile.ZipFile(path) as z:
        name = next((n for n in z.namelist() if n.endswith("sah-ru.parallel.uniq.tsv")), None)
        if not name:
            return
        with z.open(name) as f:
            for line in io.TextIOWrapper(f, encoding="utf-8", errors="replace"):
                p = line.rstrip("\n").split("\t")
                if len(p) >= 2:
                    bt.add("sah", p[0], "ru", p[1])


def yaturk(bt):
    cols = ["russian", "english", "bashkir", "kazakh", "tatar", "kyrgyz", "chuvash"]
    for path in sorted(glob.glob(raw_path("yaturk", "*", "data", "train-*.parquet"))):
        bt.out.input(path)
        for r in parquet_rows(path, cols):
            filled = [(COL_LANG[c], r[c]) for c in cols if r.get(c)]
            tk = [x for x in filled if x[0] in TURKIC]
            pv = [x for x in filled if x[0] not in TURKIC]
            for l1, s1 in tk:
                for l2, s2 in pv:
                    bt.add(l1, s1, l2, s2)


# ---------------------------------------------------------------- OPUS (moses zips from scripts/download.py --source opus)
def opus_code(c):
    """OPUS code (ISO 639-1 where it exists, else 639-3) -> project code ('tk' -> 'tuk', 'en' -> 'en')."""
    c = c.lower()
    if c in ("en", "ru", "de", "fr", "uk", "ar", "zh"):
        return c
    if c in BY_CODE:
        return c
    for lang in BY_CODE.values():
        if (lang.get("bcp47") or "").split("-")[0].lower() == c:
            return lang["code"]
    return WIKT.get(c)


def opus_corpora():
    """{'opus-<Corpus>': ('opus:<Corpus>', reader)} for every OPUS corpus with moses files on disk."""
    out = {}
    for d in sorted(glob.glob(raw_path("opus", "*"))):
        name = os.path.basename(d)
        if glob.glob(os.path.join(d, "*", "moses", "*.txt.zip")):
            out["opus-" + name] = ("opus:" + name, opus_reader(name))
    return out


def opus_reader(corpus, max_pairs=3000000):
    def run(bt):
        for path in sorted(glob.glob(raw_path("opus", corpus, "*", "moses", "*.txt.zip"))):
            pair = os.path.basename(path)[:-len(".txt.zip")]
            if "-" not in pair:
                continue
            c1, c2 = pair.split("-", 1)
            l1, l2 = opus_code(c1), opus_code(c2)
            if not l1 or not l2 or (l1 not in TURKIC and l2 not in TURKIC):
                continue
            if bt.langs and l1 not in bt.langs and l2 not in bt.langs:     # --langs: do not read other pairs at all
                continue
            try:
                z = zipfile.ZipFile(path)
            except zipfile.BadZipFile:
                bt.out.note("bad zip: " + path)
                continue
            names = z.namelist()
            f1 = [n for n in names if n.endswith("." + c1)]
            f2 = [n for n in names if n.endswith("." + c2)]
            if not f1 or not f2:
                continue
            bt.out.input(path)
            n = 0
            with z.open(f1[0]) as a1, z.open(f2[0]) as a2:
                for s1, s2 in zip(io.TextIOWrapper(a1, encoding="utf-8", errors="replace"),
                                  io.TextIOWrapper(a2, encoding="utf-8", errors="replace")):
                    bt.add(l1, s1, l2, s2)
                    n += 1
                    if n >= max_pairs:
                        bt.out.note("{}: stopped at {:,} pairs".format(pair, max_pairs))
                        break
    return run


# ---------------------------------------------------------------- parallel-manual (anything the user drops in)
def manual_corpora():
    """data/raw/parallel-manual/<name>/ -> corpus 'manual-<name>' (layer eval: licence unknown until checked).
    Accepted inside <name>/: <c1>-<c2>.tsv[.gz] (two tab-separated columns), or line-aligned file pairs
    <anything>.<c1> + <anything>.<c2> (Moses style, e.g. the TIL corpus train.tk / train.en), also inside
    sub-folders named <c1>-<c2>."""
    return {"manual-" + os.path.basename(d): ("parallel-manual", manual_reader(d))
            for d in sorted(glob.glob(raw_path("parallel-manual", "*"))) if os.path.isdir(d)}


def manual_reader(folder):
    def run(bt):
        for path in sorted(glob.glob(os.path.join(folder, "**", "*.tsv*"), recursive=True)):
            pair = os.path.basename(path).split(".")[0]
            if "-" not in pair:
                continue
            c1, c2 = pair.split("-", 1)
            l1, l2 = opus_code(c1), opus_code(c2)
            if not (l1 and l2):
                continue
            bt.out.input(path)
            fh = gzip.open(path, "rt", encoding="utf-8", errors="replace") if path.endswith(".gz") else \
                open(path, encoding="utf-8", errors="replace")
            with fh:
                for line in fh:
                    p = line.rstrip("\n").split("\t")
                    if len(p) >= 2:
                        bt.add(l1, p[0], l2, p[1])
        files = [f for f in glob.glob(os.path.join(folder, "**", "*"), recursive=True)
                 if os.path.isfile(f) and ".tsv" not in f]
        by_stem = collections.defaultdict(dict)
        for f in files:
            stem, _, ext = f.rpartition(".")
            if stem and opus_code(ext):
                by_stem[stem][ext] = f
        for stem, d in sorted(by_stem.items()):
            if len(d) != 2:
                continue
            (c1, f1), (c2, f2) = sorted(d.items())
            l1, l2 = opus_code(c1), opus_code(c2)
            bt.out.input(f1)
            bt.out.input(f2)
            with open(f1, encoding="utf-8", errors="replace") as a1, open(f2, encoding="utf-8", errors="replace") as a2:
                for s1, s2 in zip(a1, a2):
                    bt.add(l1, s1, l2, s2)
    return run


# ---------------------------------------------------------------- parhf (parallel datasets on Hugging Face)
PAIR_COLS = [("src", "tgt"), ("source", "target"), ("source_text", "target_text"), ("text1", "text2"), ("sentence1", "sentence2")]


def parhf_corpora():
    """data/raw/parhf-<l1>-<l2>/ (config ids parhf-*) -> corpus 'parhf-<l1>-<l2>', layer from the config entry."""
    return {os.path.basename(d): (os.path.basename(d), parhf_reader(d))
            for d in sorted(glob.glob(raw_path("parhf-*"))) if os.path.isdir(d)}


def parhf_rows(path):
    if path.endswith(".parquet"):
        for r in parquet_rows(path):
            yield r
    elif ".jsonl" in path or path.endswith(".json"):
        opener = gzip.open if path.endswith(".gz") else open
        with opener(path, "rt", encoding="utf-8", errors="replace") as f:
            for line in f:
                try:
                    yield json.loads(line)
                except ValueError:
                    continue
    elif path.endswith((".csv", ".tsv", ".csv.gz", ".tsv.gz")):
        opener = gzip.open if path.endswith(".gz") else open
        with opener(path, "rt", encoding="utf-8", errors="replace") as f:
            for r in csv.DictReader(f, delimiter="\t" if ".tsv" in path else ","):
                yield r


def parhf_reader(folder):
    """Language columns are found by name (COL_LANG: 'ru', 'tyv', 'russian' ...), inside a 'translation' dict, or as a
    src/tgt pair whose languages come from the folder name parhf-<l1>-<l2>."""
    parts = os.path.basename(folder).split("-")
    l1, l2 = (opus_code(parts[1]), opus_code(parts[2])) if len(parts) >= 3 else (None, None)

    def run(bt):
        for path in sorted(glob.glob(os.path.join(folder, "**", "*"), recursive=True)):
            if not os.path.isfile(path) or not path.endswith((".parquet", ".jsonl", ".json", ".jsonl.gz", ".csv",
                                                               ".tsv", ".csv.gz", ".tsv.gz")):
                continue
            bt.out.input(path)
            how = None
            for r in parhf_rows(path):
                if how is None:
                    tr = r.get("translation") if isinstance(r.get("translation"), dict) else None
                    lc = lang_cols(tr.keys() if tr else r.keys())
                    if len(lc) >= 2:
                        how = ("dict" if tr else "cols", list(lc.items())[:2])
                    else:
                        pc = next(((a, b) for a, b in PAIR_COLS if a in r and b in r), None)
                        if pc and l1 and l2:
                            how = ("pair", [(pc[0], l1), (pc[1], l2)])
                    if how is None:
                        bt.out.note("{}: no language columns found in {}".format(os.path.basename(folder), list(r)[:8]))
                        break
                src = r["translation"] if how[0] == "dict" else r
                (c1, la), (c2, lb) = how[1]
                bt.add(la, str(src.get(c1) or ""), lb, str(src.get(c2) or ""))
    return run


def opus_layer(source_id):
    """'opus:<Corpus>' -> layer from config opus.corpus_licences (unknown corpora -> eval)."""
    try:
        d = json.load(open(os.path.join(ROOT, "config", "sources.json"), encoding="utf-8"))
        s = [x for x in (d["sources"] if isinstance(d, dict) else d) if x["id"] == "opus"][0]
        return s.get("corpus_licences", {}).get(source_id.split(":", 1)[1], ["eval"])[0]
    except (OSError, ValueError, KeyError, IndexError):
        return "eval"


CORPORA = {
    "dilmash": ("dilmash", dilmash),
    "kazparc": ("kazparc", kazparc),
    "tatoeba": ("tatoeba", tatoeba),
    "bak-rus": ("parallel-open", bak_rus),
    "crh": ("parallel-open", crh),
    "chv-rus": ("parallel-open", generic_parquet(("parallel-open", "alexantonov__chuvash_russian_parallel", "data",
                                                  "*.parquet"))),
    "kjh-rus": ("parallel-eval", generic_parquet(("parallel-eval", "adeshkin__khakas-russian-parallel-corpus", "data",
                                                  "*.parquet"))),
    "bgpu": ("parallel-eval", bgpu),
    "sah-rus": ("parallel-eval", sah_rus),
    "yaturk": ("yaturk", yaturk),
    "sozluk1": ("turkmen-dictionaries", sozluk1),     # not in config -> layer eval (no licence)
}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--corpus", default="all", help=", ".join(CORPORA) + ", opus, opus-<Corpus> or all")
    ap.add_argument("--no-attest", action="store_true", help="skip word-form counts")
    ap.add_argument("--langs", default="", help="keep only pairs with one of these Turkic languages, e.g. tuk")
    a = ap.parse_args(argv)
    try:
        import pyarrow  # noqa: F401
    except ImportError:
        print("note: pyarrow missing (pip3 install pyarrow): Parquet corpora will be skipped", file=sys.stderr)
    corpora = dict(CORPORA, **opus_corpora(), **manual_corpora(), **parhf_corpora())
    for name in (list(corpora) if a.corpus == "all" else a.corpus.split(",")):
        if name in ("opus", "parhf"):                          # --corpus opus / parhf = all such corpora on disk
            for k in [k for k in corpora if k.startswith(name + "-")]:
                run_one(k, corpora[k], a)
            continue
        if name == "opus":                                   # --corpus opus = every OPUS corpus on disk
            for k in [k for k in corpora if k.startswith("opus-")]:
                run_one(k, corpora[k], a)
            continue
        run_one(name, corpora[name], a)


def run_one(name, spec, a):
    source_id, fn = spec
    layer = opus_layer(source_id) if source_id.startswith("opus:") else layer_of(source_id)
    with Output("bitext-" + name, layer=layer,
                description="Parallel corpus '{}' (source {}): normalised sentence pairs for word alignment, "
                            "short pairs, word counts.".format(name, source_id)) as out:
        bt = Bitext(out, name, attest=not a.no_attest, langs=set(filter(None, a.langs.split(","))) or None)
        try:
            fn(bt)
        except ImportError:
            out.note("pyarrow missing: pip3 install pyarrow")
        bt.close()


if __name__ == "__main__":
    sys.exit(main())
