"""Run the example queries in queries/*.rq against a loaded store and check their results.

    python3 scripts/test_queries.py                  # store in ./tlx-store
    python3 scripts/test_queries.py --store tlx-store --show 5

Each query file can state what it expects in comment lines at its top:
    # expect: min_rows=20          at least 20 result rows
    # expect: contains=суу         some value in the results contains this text
    # expect: skip                 not run by the test (e.g. a federated query that needs the internet)
Exit code 0 when every query meets its expectations.
"""
import argparse
import glob
import os
import sys
import time

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def expectations(text):
    exp = {}
    for line in text.splitlines():
        line = line.strip()
        if line.startswith("# expect:"):
            k, _, v = line[len("# expect:"):].strip().partition("=")
            exp.setdefault(k.strip(), []).append(v.strip())
    return exp


def run(store, text):
    import pyoxigraph as ox
    r = store.query(text, use_default_graph_as_union=True)
    if isinstance(r, ox.QueryBoolean):
        return [[str(bool(r))]]
    if isinstance(r, ox.QuerySolutions):
        names = [v.value for v in r.variables]
        rows = []
        for sol in r:
            rows.append([("" if sol[n] is None else getattr(sol[n], "value", str(sol[n]))) for n in names])
        return rows
    return [[str(t)] for t in r]


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--store", default=os.path.join(HERE, "tlx-store"))
    ap.add_argument("--queries", default=os.path.join(HERE, "queries"))
    ap.add_argument("--show", type=int, default=3, help="result rows to print per query")
    a = ap.parse_args(argv)
    import pyoxigraph as ox
    if not os.path.isdir(a.store):
        sys.exit("no store at {}: run scripts/load.py first".format(a.store))
    store = ox.Store.read_only(a.store) if hasattr(ox.Store, "read_only") else ox.Store(a.store)
    failed = 0
    for path in sorted(glob.glob(os.path.join(a.queries, "*.rq"))):
        text = open(path, encoding="utf-8").read()
        exp = expectations(text)
        name = os.path.basename(path)
        if "skip" in exp:
            print("SKIP {}".format(name))
            continue
        t0 = time.time()
        try:
            rows = run(store, text)
        except Exception as e:                      # a query that does not run is a failure
            print("FAIL {}: {}".format(name, e))
            failed += 1
            continue
        problems = []
        for v in exp.get("min_rows", []):
            if len(rows) < int(v):
                problems.append("{} rows, expected at least {}".format(len(rows), v))
        for v in exp.get("contains", []):
            if not any(v in cell for row in rows for cell in row):
                problems.append("no result contains '{}'".format(v))
        status = "FAIL" if problems else "ok  "
        failed += bool(problems)
        print("{} {} ({} rows, {:.1f} s){}".format(status, name, len(rows), time.time() - t0,
                                                   ": " + "; ".join(problems) if problems else ""))
        for row in rows[:a.show]:
            print("       " + " | ".join(row))
    print("{} failed".format(failed) if failed else "all queries passed")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
