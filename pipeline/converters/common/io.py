"""Table writer and per-source report.

Writes data/interim/<source>/<table>.parquet when pyarrow is installed, otherwise <table>.tsv.gz
(same columns; empty string = null). Choose explicitly with TURKICLEX_FORMAT=parquet|tsv.
Rows are streamed in batches, so memory stays flat even for the 2.9 GB English Wiktionary.
"""
import collections
import datetime as _dt
import gzip
import json
import os
import random
import sys
import time

from .schema import TABLES

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
RAW = os.environ.get("TURKICLEX_RAW") or os.path.join(ROOT, "data", "raw")                    # override for test runs
INTERIM = os.environ.get("TURKICLEX_INTERIM") or os.path.join(ROOT, "data", "interim")   # override for test runs

try:
    import pyarrow as _pa
    import pyarrow.parquet as _pq
except ImportError:  # pragma: no cover
    _pa = _pq = None

FORMAT = os.environ.get("TURKICLEX_FORMAT") or ("parquet" if _pa else "tsv")
if FORMAT == "parquet" and not _pa:
    sys.exit("TURKICLEX_FORMAT=parquet needs pyarrow (pip3 install pyarrow)")


def raw_path(*parts):
    return os.path.join(RAW, *parts)


def _clean(v):
    if v is None:
        return ""
    if isinstance(v, (list, tuple)):
        v = "|".join(str(x) for x in v if x not in (None, ""))
    elif isinstance(v, dict):
        v = json.dumps(v, ensure_ascii=False, sort_keys=True)
    return str(v).replace("\t", " ").replace("\r", " ").replace("\n", " ")


class _Table:
    def __init__(self, out_dir, name, batch=50000):
        self.name, self.cols, self.batch = name, TABLES[name], batch
        self.rows, self.count = [], 0
        ext = ".parquet" if FORMAT == "parquet" else ".tsv.gz"
        self.path = os.path.join(out_dir, name + ext)
        self.tmp = self.path + ".part"
        self._pw = None
        if FORMAT == "tsv":
            self._fh = gzip.open(self.tmp, "wt", encoding="utf-8", compresslevel=5)
            self._fh.write("\t".join(self.cols) + "\n")

    def add(self, row):
        self.rows.append([_clean(row.get(c)) for c in self.cols])
        self.count += 1
        if len(self.rows) >= self.batch:
            self.flush()

    def flush(self):
        if not self.rows:
            return
        if FORMAT == "tsv":
            self._fh.write("".join("\t".join(r) + "\n" for r in self.rows))
        else:
            cols = list(zip(*self.rows))
            tbl = _pa.table({c: _pa.array(cols[i], type=_pa.string()) for i, c in enumerate(self.cols)})
            if self._pw is None:
                self._pw = _pq.ParquetWriter(self.tmp, tbl.schema, compression="zstd")
            self._pw.write_table(tbl)
        self.rows = []

    def close(self):
        self.flush()
        if FORMAT == "tsv":
            self._fh.close()
        elif self._pw is not None:
            self._pw.close()
        else:  # empty parquet table: write schema only
            _pq.write_table(_pa.table({c: _pa.array([], type=_pa.string()) for c in self.cols}), self.tmp)
        os.replace(self.tmp, self.path)
        other = self.path[: -len(".parquet")] + ".tsv.gz" if self.path.endswith(".parquet") else \
            self.path[: -len(".tsv.gz")] + ".parquet"
        try:   # a table written in the other format by an earlier run would be stale now
            os.remove(other)
        except OSError:
            pass


class Output:
    """One output folder per source: tables + REPORT.md.

        with Output("apertium-bidix", layer="gpl") as out:
            out.add("translations", {...})
            out.drop("no lemma")              # count a dropped record and its reason
    """

    def __init__(self, source, layer, description=""):
        self.source, self.layer, self.description = source, layer, description
        self.dir = os.path.join(INTERIM, source)
        os.makedirs(self.dir, exist_ok=True)
        self.tables = {}
        self.dropped = collections.Counter()
        self.stats = collections.defaultdict(collections.Counter)   # (table, field) -> Counter
        self.samples = collections.defaultdict(list)                # (table, lang) -> reservoir
        self.seen = collections.Counter()
        self.notes = []
        self.t0 = time.time()
        self.inputs = []

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        if exc_type is None:
            self.close()
        else:  # keep partial files out of the way
            for t in self.tables.values():
                try:
                    t.close()
                    os.replace(t.path, t.path + ".failed")
                except Exception:
                    pass
        return False

    def input(self, path):
        self.inputs.append(os.path.relpath(path, ROOT))

    def add(self, table, row):
        if table not in self.tables:
            self.tables[table] = _Table(self.dir, table)
        if "source" in TABLES[table] and not row.get("source"):
            row["source"] = self.source
        if "layer" in TABLES[table] and not row.get("layer"):
            row["layer"] = self.layer
        self.tables[table].add(row)
        lang = row.get("lang") or row.get("src_lang") or ""
        st = self.stats
        st[(table, "lang")][lang] += 1
        if table == "entries":
            st[(table, "upos")][row.get("upos") or ""] += 1
            st[(table, "script")][row.get("script") or ""] += 1
        if table == "translations":
            st[(table, "pair")]["{}-{}".format(row.get("src_lang"), row.get("tgt_lang"))] += 1
            st[(table, "evidence")][(row.get("evidence") or "").split(":")[0]] += 1
        if table == "entities":
            st[(table, "kind")][row.get("kind") or ""] += 1
        # reservoir sample, 20 per (table, lang)
        key = (table, lang)
        self.seen[key] += 1
        res = self.samples[key]
        if len(res) < 20:
            res.append(row)
        else:
            j = random.randrange(self.seen[key])
            if j < 20:
                res[j] = row

    def drop(self, reason, n=1):
        self.dropped[reason] += n

    def note(self, text):
        self.notes.append(text)

    def close(self):
        for t in self.tables.values():
            t.close()
        self._report()
        print("{}: {} -> {}".format(self.source, ", ".join("{} {:,}".format(n, t.count) for n, t in self.tables.items()),
                                    os.path.relpath(self.dir, ROOT)), file=sys.stderr)

    def _report(self):
        L = ["# {} (stage-2 conversion report)".format(self.source), "",
             "_Generated {} in {:.1f} min; format: {}; layer: `{}`._".format(
                 _dt.datetime.now().strftime("%Y-%m-%d %H:%M"), (time.time() - self.t0) / 60, FORMAT, self.layer), ""]
        if self.description:
            L += [self.description, ""]
        if self.inputs:
            L += ["Inputs: " + ", ".join("`{}`".format(i) for i in self.inputs), ""]
        L += ["## Rows per table", "", "| Table | Rows |", "|---|---:|"]
        L += ["| {} | {:,} |".format(n, t.count) for n, t in self.tables.items()]
        L.append("")
        for (table, field), c in sorted(self.stats.items()):
            if not c:
                continue
            L += ["## {} by {}".format(table, field), "", "| {} | Rows |".format(field), "|---|---:|"]
            for k, v in c.most_common(60):
                L.append("| {} | {:,} |".format(k or "(empty)", v))
            if len(c) > 60:
                L.append("| … {} more | |".format(len(c) - 60))
            L.append("")
        if self.dropped:
            L += ["## Dropped", "", "| Reason | Records |", "|---|---:|"]
            L += ["| {} | {:,} |".format(k, v) for k, v in self.dropped.most_common()]
            L.append("")
        if self.notes:
            L += ["## Notes", ""] + ["- " + n for n in self.notes] + [""]
        L += ["## Random examples (up to 20 per table and language)", ""]
        for (table, lang), rows in sorted(self.samples.items()):
            if not rows:
                continue
            cols = [c for c in TABLES[table] if c not in ("source", "layer") and any(r.get(c) for r in rows)]
            L += ["### {} / {}".format(table, lang or "-"), "", "| " + " | ".join(cols) + " |", "|" + "---|" * len(cols)]
            for r in rows:
                L.append("| " + " | ".join(_clean(r.get(c))[:80].replace("|", "/") for c in cols) + " |")
            L.append("")
        with open(os.path.join(self.dir, "REPORT.md"), "w", encoding="utf-8") as f:
            f.write("\n".join(L) + "\n")


def progress(n, every, what, t0):
    if n % every == 0:
        el = time.time() - t0
        print("  {:,} {} ({:.0f} s, {:,.0f}/s)".format(n, what, el, n / max(el, 1e-9)), file=sys.stderr, flush=True)


try:
    import orjson as _orjson
    loads = _orjson.loads
except ImportError:  # pragma: no cover
    loads = json.loads
