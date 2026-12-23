"""Word alignment of the bitexts -> word translation pairs.

    python3 -m converters.parallel.align                                      # every data/interim/bitext-*/<pair>.tsv.gz
    python3 -m converters.parallel.align --method cooc                        # no eflomal needed (pure Python)
    python3 -m converters.parallel.align --corpus dilmash --max-sents 500000
    python3 -m converters.parallel.align --min-count 3 --min-dice 0.2

For each bitext (e.g. data/interim/bitext-kazparc/kaz-ru.tsv.gz):
  1. tokenise and lowercase both sides; sentences longer than --max-len tokens are skipped
  2. align with eflomal in both directions and keep the intersection (high precision)
  3. count aligned word pairs; keep pairs seen >= --min-count times whose Dice score
     2*c(s,t) / (c(s)+c(t)) >= --min-dice, and only the best --top targets per source word
Output: data/interim/align-<corpus>/translations   evidence 'align:<corpus>', quality bronze,
        extra = {count, dice, src_freq, tgt_freq}; the layer is copied from the bitext folder's REPORT.md.
The aligned words are surface forms (inflected); stage 3 maps them to lemmas with the forms tables.
Large corpora are aligned in chunks of --chunk sentence pairs (eflomal is fastest on 100k-1M pairs at a time).

Methods (--method, default auto = eflomal if installed, else cooc):
  eflomal  Bayesian word aligner (Östling & Tiedemann 2016); pip3 install eflomal (builds C code with OpenMP; on macOS
           this may need: brew install llvm libomp && CC=$(brew --prefix llvm)/bin/clang pip3 install eflomal)
  cooc     no compiled dependency: sentence co-occurrence Dice + competitive linking inside each sentence pair
           (Melamed 2000). Three passes over the bitext; less accurate on long sentences, so --max-len 30 by default
           for this method and --max-sents 1,000,000 per file.
"""
import argparse
import collections
import glob
import gzip
import os
import re
import sys
import tempfile
import time

from ..common.io import Output, INTERIM

TOKEN = re.compile(r"[^\W\d_](?:[^\W\d_]|['’ʼ‘ʻ\-](?=[^\W\d_]))*", re.U)
LOWER_TURKIC_I = {"tur", "aze", "crh", "gag", "kaa"}   # not Turkmen: no ı


def tok(s, lang):
    ts = TOKEN.findall(s)
    if lang in LOWER_TURKIC_I:
        return [t.replace("I", "ı").replace("İ", "i").lower() for t in ts]
    return [t.lower() for t in ts]


def layer_of_bitext(folder):
    try:
        txt = open(os.path.join(folder, "REPORT.md"), encoding="utf-8").read()
        m = re.search(r"layer: `([^`]+)`", txt)
        return m.group(1) if m else "eval"
    except OSError:
        return "eval"


def align_chunk(aligner, src, tgt):
    with tempfile.TemporaryDirectory() as d:
        fwd, rev = os.path.join(d, "fwd"), os.path.join(d, "rev")
        aligner.align([" ".join(s) for s in src], [" ".join(t) for t in tgt],
                      links_filename_fwd=fwd, links_filename_rev=rev, quiet=True)
        with open(fwd) as f1, open(rev) as f2:
            for a, b in zip(f1, f2):
                yield set(a.split()) & set(b.split())


def align_file(path, l1, l2, a, counts, f1, f2):
    from eflomal import Aligner
    aligner = Aligner()
    src, tgt, n = [], [], 0

    def flush():
        for (s, t), links in zip(zip(src, tgt), align_chunk(aligner, src, tgt)):
            for ln in links:
                i, j = ln.split("-")
                i, j = int(i), int(j)
                if i < len(s) and j < len(t):
                    counts[(s[i], t[j])] += 1
            f1.update(s)
            f2.update(t)

    with gzip.open(path, "rt", encoding="utf-8") as f:
        for line in f:
            p = line.rstrip("\n").split("\t")
            if len(p) < 2:
                continue
            s, t = tok(p[0], l1), tok(p[1], l2)
            if not s or not t or len(s) > a.max_len or len(t) > a.max_len:
                continue
            src.append(s)
            tgt.append(t)
            n += 1
            if len(src) >= a.chunk:
                flush()
                src, tgt = [], []
                print("    {:,} sentence pairs aligned".format(n), file=sys.stderr, flush=True)
            if a.max_sents and n >= a.max_sents:
                break
    if src:
        flush()
    return n


def cooc_file(path, l1, l2, a, counts, f1, f2):
    """Competitive linking: global Dice from sentence co-occurrence, then one-to-one links per sentence pair."""
    def pairs_iter():
        n = 0
        with gzip.open(path, "rt", encoding="utf-8") as f:
            for line in f:
                p = line.rstrip("\n").split("\t")
                if len(p) < 2:
                    continue
                s, t = tok(p[0], l1), tok(p[1], l2)
                if not s or not t or len(s) > a.max_len or len(t) > a.max_len:
                    continue
                yield set(s), set(t)
                n += 1
                if a.max_sents and n >= a.max_sents:
                    break

    df1, df2, n = collections.Counter(), collections.Counter(), 0
    for s, t in pairs_iter():
        df1.update(s)
        df2.update(t)
        n += 1
    keep1 = {w for w, c in df1.items() if c >= a.min_count}
    keep2 = {w for w, c in df2.items() if c >= a.min_count}
    co = collections.Counter()
    for k, (s, t) in enumerate(pairs_iter(), 1):
        s, t = s & keep1, t & keep2
        co.update((x, y) for x in s for y in t)
        if k % 200000 == 0:
            print("    co-occurrence: {:,} sentence pairs".format(k), file=sys.stderr, flush=True)
    dice = {k: 2.0 * c / (df1[k[0]] + df2[k[1]]) for k, c in co.items() if c >= a.min_count}
    del co
    for s, t in pairs_iter():
        cands = sorted(((dice[(x, y)], x, y) for x in s & keep1 for y in t & keep2 if (x, y) in dice), reverse=True)
        used1, used2 = set(), set()
        for d, x, y in cands:
            if x not in used1 and y not in used2:
                used1.add(x)
                used2.add(y)
                counts[(x, y)] += 1
        f1.update(s)
        f2.update(t)
    return n


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--corpus", default="all", help="bitext corpus names (bitext-<name> folders) or all")
    ap.add_argument("--pairs", default="", help="only these language pairs, e.g. kaz-ru,kaa-en")
    ap.add_argument("--max-sents", type=int, default=0, help="stop after N sentence pairs per file (0 = all)")
    ap.add_argument("--method", choices=["auto", "eflomal", "cooc"], default="auto")
    ap.add_argument("--max-len", type=int, default=0, help="skip longer sentences (default 60 eflomal, 30 cooc)")
    ap.add_argument("--chunk", type=int, default=500000)
    ap.add_argument("--min-count", type=int, default=3)
    ap.add_argument("--min-dice", type=float, default=0.15)
    ap.add_argument("--top", type=int, default=3)
    a = ap.parse_args(argv)
    try:
        import eflomal  # noqa: F401
        have_eflomal = True
    except ImportError:
        have_eflomal = False
    method = a.method if a.method != "auto" else ("eflomal" if have_eflomal else "cooc")
    if method == "eflomal" and not have_eflomal:
        sys.exit("eflomal is not installed (pip3 install eflomal), or use --method cooc")
    if not a.max_len:
        a.max_len = 60 if method == "eflomal" else 30
    if method == "cooc" and not a.max_sents:
        a.max_sents = 1000000
    print("alignment method: " + method, file=sys.stderr)
    folders = sorted(glob.glob(os.path.join(INTERIM, "bitext-*")))
    if a.corpus != "all":
        want = {"bitext-" + c for c in a.corpus.split(",")}
        folders = [f for f in folders if os.path.basename(f) in want]
    pairs = set(a.pairs.split(",")) if a.pairs else None
    for folder in folders:
        corpus = os.path.basename(folder)[len("bitext-"):]
        files = sorted(glob.glob(os.path.join(folder, "*-*.tsv.gz")))
        files = [p for p in files if not pairs or os.path.basename(p)[:-7] in pairs]
        if not files:
            continue
        with Output("align-" + corpus, layer=layer_of_bitext(folder),
                    description="Word pairs from word alignment ({}) of the '{}' bitexts.".format(
                        "eflomal, intersection of both directions" if method == "eflomal"
                        else "co-occurrence Dice + competitive linking", corpus)) as out:
            for path in files:
                l1, l2 = os.path.basename(path)[:-7].split("-", 1)
                out.input(path)
                t0 = time.time()
                print("  {} {}-{}".format(corpus, l1, l2), file=sys.stderr, flush=True)
                counts, f1, f2 = collections.Counter(), collections.Counter(), collections.Counter()
                n = (align_file if method == "eflomal" else cooc_file)(path, l1, l2, a, counts, f1, f2)
                best = collections.defaultdict(list)
                for (s, t), c in counts.items():
                    if c < a.min_count:
                        continue
                    dice = 2.0 * c / (f1[s] + f2[t])
                    if dice >= a.min_dice:
                        best[s].append((dice, c, t))
                kept = 0
                for s, cands in best.items():
                    for dice, c, t in sorted(cands, reverse=True)[:a.top]:
                        out.add("translations", {"src_lang": l1, "src_lemma": s, "tgt_lang": l2, "tgt_lemma": t,
                                                 "relation": "equivalent", "direction": "both",
                                                 "evidence": "align:" + corpus,
                                                 "src_upos": "", "tgt_upos": "",
                                                 "extra": {"count": c, "dice": round(dice, 3), "src_freq": f1[s],
                                                           "tgt_freq": f2[t], "method": method}})
                        kept += 1
                out.note("{}-{}: {:,} sentence pairs, {:,} aligned word-pair types, {:,} kept ({:.1f} min)".format(
                    l1, l2, n, len(counts), kept, (time.time() - t0) / 60))


if __name__ == "__main__":
    sys.exit(main())
