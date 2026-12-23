"""Stage 3a: spelling normalisation + Common Turkic Alphabet (CTS) for every word in every converted source.

    python3 -m converters.normalize.run                       # all data/interim/<source>/
    python3 -m converters.normalize.run --source gh-tyv-rus,eng-kaz
    python3 -m converters.normalize.run --skip wikidata-slice  # the 40M-name slice takes longest

Input:  data/interim/<source>/<table>.parquet (or .tsv.gz)
Output: data/normalized/<source>/<table>.parquet — the same rows and columns, plus for each word column X:
    X_fixed    spelling repaired, orthography unchanged (stress marks, homoglyphs, apostrophes, old Turkmen Latin ...)
    X_norm     matching key: language-aware lowercase of X_fixed (Turkish I/ı, Uzbek ʻ ...)
    X_script   script of the word (Latn, Cyrl, Arab, Orkh, Hani ...)
    X_cts      Common Turkic Alphabet transliteration (Turkic languages; '' for other languages)
    X_uly      Uyghur only: Uyghur Latin script (ULY)
    X_uey      Uyghur only: Uyghur Arabic script (UEY) — filled also when the source wrote Uyghur in Latin
    X_flag     'script' when the script is not one the language is written in (e.g. a Russian word labelled Turkmen);
               'junk:<kind>' when the word cannot be a lemma (a sentence, a definition, markup, a cross-reference ...;
               converters.common.clean). Stage 0 leaves junk words out of lexemes and translations.
Before X_fixed is computed, entries, translations, forms and cognates go through converters.common.clean.tidy
(usage labels, trailing periods, HTML entities, variant lists 'a, b' -> 'a') and converters.common.repair (leftover marks,
notation of cognate lists, letters of another script); entity names and corpus counts do not.
The original column X is never changed.

Word columns per table:
    entries.lemma (lang)            forms.form (lang of its entry)      translations.src_lemma / tgt_lemma
    entities.name (lang)            cognates.form (lang)                attestations.word (lang)
Tables without word columns (senses, relations, statements, descriptions, concepts) are hard-linked unchanged.
Each source gets data/normalized/<source>/NORMALIZE.md (rows, CTS coverage per language, flags, examples).
"""
import argparse
import collections
import csv
import functools
import glob
import gzip
import os
import random
import shutil
import sys
import time

from ..common.io import ROOT, INTERIM
from ..common.text import normalize
from ..common.translit import variants, TURKIC
from ..common.clean import tidy, junk_kind
from ..common.repair import repair

try:
    import pyarrow as pa
    import pyarrow.parquet as pq
except ImportError:  # pragma: no cover
    pa = pq = None

OUT = os.environ.get("TURKICLEX_NORMALIZED") or os.path.join(ROOT, "data", "normalized")
csv.field_size_limit(10 ** 9)

WORD_COLS = {
    "entries": [("lemma", "lang")],
    "forms": [("form", None)],
    "translations": [("src_lemma", "src_lang"), ("tgt_lemma", "tgt_lang")],
    "entities": [("name", "lang")],
    "cognates": [("form", "lang")],
    "attestations": [("word", "lang")],
}
SUFFIXES = ("fixed", "norm", "script", "cts", "uly", "uey", "flag")
SCRIPTS = {
    "tur": "Latn", "aze": "Latn Cyrl Arab", "azb": "Arab Latn", "uzb": "Latn Cyrl Arab", "kaz": "Cyrl Latn Arab",
    "kir": "Cyrl Arab Latn", "tuk": "Latn Cyrl Arab", "tat": "Cyrl Latn Arab", "bak": "Cyrl", "uig": "Arab Latn Cyrl",
    "crh": "Latn Cyrl", "chv": "Cyrl", "sah": "Cyrl", "kaa": "Latn Cyrl", "gag": "Latn Cyrl", "krc": "Cyrl Latn",
    "kum": "Cyrl Latn", "nog": "Cyrl", "tyv": "Cyrl", "kjh": "Cyrl", "alt": "Cyrl", "atv": "Cyrl", "cjs": "Cyrl",
    "dlg": "Cyrl", "kdr": "Latn Cyrl Hebr", "klj": "Latn Arab", "slr": "Latn", "ybe": "Latn", "ota": "Arab Latn",
    "chg": "Arab Latn", "otk": "Orkh Latn Ougr Brah", "trk-pro": "Latn", "ru": "Cyrl", "en": "Latn", "de": "Latn",
    "fr": "Latn", "uk": "Cyrl", "zh": "Hani", "ar": "Arab",
}
SCRIPTS = {k: set(v.split()) for k, v in SCRIPTS.items()}


CLEAN_TABLES = {"entries", "translations", "forms", "cognates"}


COGNATE_SOURCES = {"cognet", "gh-tonga-starling", "turk-tili", "cldf"}      # lists written in linguists' notation


@functools.lru_cache(maxsize=1_000_000)
def word_variants(word, lang, clean=True, layer="", cognate=False):
    v = variants(tidy(word, lang) if clean else word, lang)
    if clean and lang in TURKIC and not lang.endswith("-pro") and (cognate or not junk_kind(v["fixed"], lang)):
        why, new = repair(lang, v["fixed"], layer, cognate)
        if why and new is None:
            v["norm"], v["flag"] = normalize(v["fixed"], lang), "junk:" + why
            return v
        if why:
            v = variants(new, lang)
    v["norm"] = normalize(v["fixed"], lang)
    ok = SCRIPTS.get(lang)
    v["flag"] = "script" if ok and v["script"] and v["script"] not in ok else ""
    if clean and not v["flag"]:
        j = junk_kind(v["fixed"], lang)
        if j:
            v["flag"] = "junk:" + j
    return v


# ---------------------------------------------------------------------------------------------- table IO
def table_files(src_dir):
    out = {}
    for p in sorted(glob.glob(os.path.join(src_dir, "*.parquet")) + glob.glob(os.path.join(src_dir, "*.tsv.gz"))):
        name = os.path.basename(p).split(".")[0]
        if p.endswith(".tsv.gz") and name in out:          # parquet wins over a stale tsv
            continue
        if "-" in name and name not in WORD_COLS:          # bitext sentence files (kaz-ru.tsv.gz) are not tables
            continue
        out[name] = p
    return out


def read_batches(path, batch=200_000):
    if path.endswith(".parquet"):
        pf = pq.ParquetFile(path)
        for b in pf.iter_batches(batch_size=batch):
            yield b.to_pydict()
    else:
        with gzip.open(path, "rt", encoding="utf-8", newline="") as f:
            rd = csv.reader(f, delimiter="\t", quoting=csv.QUOTE_NONE)
            cols = next(rd)
            buf = {c: [] for c in cols}
            n = 0
            for row in rd:
                for c, v in zip(cols, row + [""] * (len(cols) - len(row))):
                    buf[c].append(v)
                n += 1
                if n >= batch:
                    yield buf
                    buf, n = {c: [] for c in cols}, 0
            if n:
                yield buf


class Writer:
    def __init__(self, path):
        self.path, self.tmp, self.w, self.fh, self.cols = path, path + ".part", None, None, None

    def write(self, cols):
        if pa is not None and self.path.endswith(".parquet"):
            t = pa.table({k: pa.array([("" if x is None else str(x)) for x in v], type=pa.string())
                          for k, v in cols.items()})
            if self.w is None:
                self.w = pq.ParquetWriter(self.tmp, t.schema, compression="zstd")
            self.w.write_table(t)
        else:
            if self.fh is None:
                self.cols = list(cols)
                self.fh = gzip.open(self.tmp, "wt", encoding="utf-8", compresslevel=5)
                self.fh.write("\t".join(self.cols) + "\n")
            n = len(next(iter(cols.values()))) if cols else 0
            for i in range(n):
                self.fh.write("\t".join(str(cols[c][i] or "").replace("\t", " ").replace("\n", " ")
                                        for c in self.cols) + "\n")

    def close(self):
        if self.w is not None:
            self.w.close()
        if self.fh is not None:
            self.fh.close()
        if os.path.exists(self.tmp):
            os.replace(self.tmp, self.path)


def link_or_note(src, dst):
    try:
        if os.path.exists(dst):
            os.remove(dst)
        os.link(src, dst)
        return "linked"
    except OSError:
        try:
            if os.path.getsize(src) < 200 * 2 ** 20:
                shutil.copy2(src, dst)
                return "copied"
        except OSError:
            pass
        return "read from data/interim"


# ---------------------------------------------------------------------------------------------- one source
def normalize_source(name, sample_n=12):
    src_dir = os.path.join(INTERIM, name)
    files = table_files(src_dir)
    if not files:
        return None
    dst_dir = os.path.join(OUT, name)
    os.makedirs(dst_dir, exist_ok=True)
    t0 = time.time()
    stats = collections.defaultdict(collections.Counter)        # lang -> counters
    examples = collections.defaultdict(list)                   # lang -> sample rows
    seen = collections.Counter()
    table_notes = []
    entry_lang = {}
    if "entries" in files:                                      # forms need the language of their entry
        for b in read_batches(files["entries"]):
            entry_lang.update(zip(b["src_entry_id"], b["lang"]))
    main_lang = collections.Counter(entry_lang.values()).most_common(1)[0][0] if entry_lang else ""
    for table, path in files.items():
        ext = ".parquet" if (pa is not None and path.endswith(".parquet")) else ".tsv.gz"
        dst = os.path.join(dst_dir, table + ext)
        if table not in WORD_COLS:
            table_notes.append("{}: {}".format(table, link_or_note(path, dst)))
            continue
        w = Writer(dst)
        rows = 0
        for b in read_batches(path):
            n = len(next(iter(b.values()))) if b else 0
            rows += n
            for col, lang_col in WORD_COLS[table]:
                if col not in b:
                    continue
                if lang_col:
                    langs = b.get(lang_col) or [""] * n
                else:
                    langs = [entry_lang.get(e, main_lang) for e in b.get("src_entry_id", [""] * n)]
                new = {s: [] for s in SUFFIXES}
                layers = b.get("layer") or [""] * n
                cognate = table == "cognates" or name in COGNATE_SOURCES
                for word, lang, layer in zip(b[col], langs, layers):
                    word, lang = word or "", lang or ""
                    if not word:
                        for s in SUFFIXES:
                            new[s].append("")
                        continue
                    v = word_variants(word, lang, table in CLEAN_TABLES, layer or "", cognate)
                    for s in SUFFIXES:
                        new[s].append(v.get(s, ""))
                    st = stats[lang]
                    st["words"] += 1
                    if lang in TURKIC:
                        st["turkic"] += 1
                        st["cts"] += bool(v["cts"])
                        st["changed_by_fix"] += v["fixed"] != word
                    st["flag:" + v["flag"].split(":")[0]] += bool(v["flag"])
                    key = (lang,)
                    seen[key] += 1
                    ex = examples[lang]
                    rec = (table + "." + col, word, v["fixed"], v["cts"], v.get("uly", ""), v.get("uey", ""), v["flag"])
                    if len(ex) < sample_n:
                        ex.append(rec)
                    elif random.randrange(seen[key]) < sample_n:
                        ex[random.randrange(sample_n)] = rec
                for s in SUFFIXES:
                    b["{}_{}".format(col, s)] = new[s]
            w.write(b)
        w.close()
        table_notes.append("{}: {:,} rows normalised".format(table, rows))
    report(name, dst_dir, files, table_notes, stats, examples, time.time() - t0)
    return stats


def report(name, dst_dir, files, notes, stats, examples, secs):
    L = ["# {} (stage-3a normalisation)".format(name), "",
         "_{} in {:.1f} min_".format(time.strftime("%Y-%m-%d %H:%M"), secs / 60), "",
         "Input: " + ", ".join("`{}`".format(os.path.relpath(p, ROOT)) for p in files.values()), ""]
    L += ["## Tables", ""] + ["- " + n for n in notes] + [""]
    L += ["## Words per language", "", "| lang | words | Turkic | with CTS | repaired by fix | script flags | junk |",
          "|---|---:|---:|---:|---:|---:|---:|"]
    for lang, c in sorted(stats.items(), key=lambda kv: -kv[1]["words"]):
        L.append("| {} | {:,} | {:,} | {:,} | {:,} | {:,} | {:,} |".format(
            lang or "(none)", c["words"], c["turkic"], c["cts"], c["changed_by_fix"], c["flag:script"], c["flag:junk"]))
    L += ["", "## Examples", "", "| column | lang | original | fixed | CTS | ULY | UEY | flag |",
          "|---|---|---|---|---|---|---|---|"]
    for lang, ex in sorted(examples.items()):
        for col, o, f, c, u, e, fl in ex[:6]:
            L.append("| {} | {} | {} | {} | {} | {} | {} | {} |".format(col, lang, o, f, c, u, e, fl).replace("\n", " "))
    with open(os.path.join(dst_dir, "NORMALIZE.md"), "w", encoding="utf-8") as fh:
        fh.write("\n".join(L) + "\n")


def summary_from_reports():
    """Per-language totals read back from every data/normalized/*/NORMALIZE.md ('Words per language' table)."""
    total = collections.defaultdict(collections.Counter)
    for path in glob.glob(os.path.join(OUT, "*", "NORMALIZE.md")):
        in_table = False
        with open(path, encoding="utf-8") as fh:
            for line in fh:
                if line.startswith("## "):
                    in_table = line.strip() == "## Words per language"
                    continue
                if not in_table or not line.startswith("| ") or line.startswith("| lang") or line.startswith("|---"):
                    continue
                c = [x.strip() for x in line.strip().strip("|").split("|")]
                if len(c) < 6:
                    continue
                lang = "" if c[0] == "(none)" else c[0]
                num = [int(x.replace(",", "") or 0) for x in c[1:6]]
                total[lang].update({"words": num[0], "cts": num[2], "changed_by_fix": num[3], "flag:script": num[4]})
    return total


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--source", default="all", help="comma-separated data/interim folder names, or all")
    ap.add_argument("--skip", default="", help="folders to skip")
    a = ap.parse_args(argv)
    names = sorted(d for d in os.listdir(INTERIM) if os.path.isdir(os.path.join(INTERIM, d)) and not d.startswith("_"))
    if a.source != "all":
        want = a.source.split(",")
        names = [n for n in names if n in want]
    skip = set(a.skip.split(",")) if a.skip else set()
    total = collections.defaultdict(collections.Counter)
    for i, name in enumerate(names, 1):
        if name in skip:
            continue
        t0 = time.time()
        st = normalize_source(name)
        if st is None:
            continue
        for lang, c in st.items():
            total[lang].update(c)
        print("[{}/{}] {} ({:.1f} min)".format(i, len(names), name, (time.time() - t0) / 60), file=sys.stderr, flush=True)
    os.makedirs(OUT, exist_ok=True)
    total = summary_from_reports()      # all sources, so a --source run does not shrink the summary
    with open(os.path.join(OUT, "SUMMARY.md"), "w", encoding="utf-8") as fh:
        fh.write("# Normalisation summary\n\n| lang | words | with CTS | repaired | script flags |\n|---|---:|---:|---:|---:|\n")
        for lang, c in sorted(total.items(), key=lambda kv: -kv[1]["words"]):
            fh.write("| {} | {:,} | {:,} | {:,} | {:,} |\n".format(lang or "(none)", c["words"], c["cts"],
                                                                 c["changed_by_fix"], c["flag:script"]))
    print("summary: " + os.path.relpath(os.path.join(OUT, "SUMMARY.md"), ROOT))


if __name__ == "__main__":
    sys.exit(main())
