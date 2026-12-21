"""Load TurkicLex N-Quads files into a local Oxigraph store (a folder on disk).

    python3 scripts/load.py --sample                         # the small sample in data/sample/ (seconds)
    python3 scripts/load.py --quick                          # open tier + links: entries, senses, concepts, translations
    python3 scripts/load.py --tiers open,links               # the open tier and the link graphs, all parts
    python3 scripts/load.py --tiers open,gpl,nc,links        # everything
    python3 scripts/load.py --data data/turkiclex-2026-12-21 --store tlx-store

Named graphs are kept (graph/open, graph/gpl, graph/nc, graph/entities, graph/links-*). Queries in
scripts/serve.py and scripts/test_queries.py see the union of all loaded graphs.
"""
import argparse
import glob
import gzip
import os
import sys
import time

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
QUICK_PARTS = ["lexicon", "senses", "concepts", "translations", "inferred", "relations", "cognates"]


def latest_release():
    found = sorted(glob.glob(os.path.join(HERE, "data", "turkiclex-*")))
    return found[-1] if found else None


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data", default=None, help="release folder (default: the newest data/turkiclex-*)")
    ap.add_argument("--store", default=os.path.join(HERE, "tlx-store"), help="store folder (default: tlx-store)")
    ap.add_argument("--tiers", default="open,links", help="comma list of open, gpl, nc, links")
    ap.add_argument("--parts", default="", help="comma list of file names without .nq.gz (lexicon, forms, senses, "
                                                 "concepts, relations, translations, inferred, cognates, entities)")
    ap.add_argument("--quick", action="store_true", help="open + links, without forms and named entities")
    ap.add_argument("--sample", action="store_true", help="load data/sample/turkiclex-sample.nq.gz only")
    a = ap.parse_args(argv)
    try:
        import pyoxigraph as ox
    except ImportError:
        sys.exit("pyoxigraph is missing: pip install -r requirements.txt")

    if a.sample:
        files = [os.path.join(HERE, "data", "sample", "turkiclex-sample.nq.gz")]
    else:
        rel = a.data or latest_release()
        if not rel or not os.path.isdir(rel):
            sys.exit("no release folder found: download one into data/ (see README) or pass --data")
        tiers = a.tiers.split(",")
        parts = QUICK_PARTS if a.quick else [p for p in a.parts.split(",") if p]
        files = []
        for t in tiers:
            for f in sorted(glob.glob(os.path.join(rel, t, "*.nq.gz"))):
                name = os.path.basename(f)[:-len(".nq.gz")]
                if t == "links" or not parts or name in parts:
                    files.append(f)
    files = [f for f in files if os.path.exists(f)]
    if not files:
        sys.exit("nothing to load")
    store = ox.Store(a.store)
    t0 = time.time()
    for f in files:
        t1 = time.time()
        with gzip.open(f, "rb") as fh:
            store.bulk_load(input=fh, format=ox.RdfFormat.N_QUADS)
        print("loaded {} ({:.0f} s)".format(os.path.relpath(f, HERE), time.time() - t1), flush=True)
    if hasattr(store, "optimize"):
        store.optimize()
    store.flush()
    print("store {}: {:,} quads in {:.0f} s".format(a.store, len(store), time.time() - t0))


if __name__ == "__main__":
    main()
