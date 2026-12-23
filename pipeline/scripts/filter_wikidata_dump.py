#!/usr/bin/env python3
"""
Stream the full Wikidata JSON dump once and keep only what TurkicLex needs:
labels, aliases and descriptions in Turkic language codes (plus the 'mul' default
label/aliases of each kept item, which Latin-script languages fall back to), Turkic sitelinks,
English label + description of every kept item, and a few statements
(P31, P279, P361, P527, P1566, P8814).

The dump is not stored: by default it is streamed straight from
dumps.wikimedia.org through curl and (p)gzip. If you already downloaded it
(python3 scripts/download.py --source wikidata-full), pass --input <file>.

Output (data/raw/wikidata-slice/, gzipped TSV, CC0):
  labels.tsv.gz        qid  lang  label
  aliases.tsv.gz       qid  lang  alias
  descriptions.tsv.gz  qid  lang  description
  sitelinks.tsv.gz     qid  site  title
  en.tsv.gz            qid  en_label  en_description
  claims.tsv.gz        qid  prop  value
  MANIFEST.json        counts, dump source, timing

An item is kept if it has a Turkic label, alias or sitelink (a Turkic description alone
does not count: bots add "Wikimedia category"-type descriptions to millions of items).
Expect several hours end to end (the dump is >100 GB compressed); on a Mac run it
under `caffeinate -i` so the machine does not sleep (and keep the lid open / power on).
Dropped connections are resumed at the exact byte (HTTP Range); if the dump file changes
on the server mid-run, the run stops and the output is marked incomplete.

  caffeinate -i python3 scripts/filter_wikidata_dump.py
  python3 scripts/filter_wikidata_dump.py --input data/raw/wikidata-full/latest-all.json.gz
  python3 scripts/filter_wikidata_dump.py --limit 200000      # quick trial on the first 200k entities
"""
import argparse
import datetime as _dt
import gzip
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import time

try:
    import orjson as _fastjson
    loads = _fastjson.loads
except ImportError:  # pip install orjson makes parsing ~3x faster
    loads = json.loads

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "data", "raw", "wikidata-slice")
PROPS = ["P31", "P279", "P361", "P527", "P1566", "P8814"]


def config():
    with open(os.path.join(ROOT, "config", "sources.json"), encoding="utf-8") as f:
        S = {s["id"]: s for s in json.load(f)["sources"]}
    langs = S["wikidata-terms"]["langs"]
    sites = S["wikipedia"]["wikis"] + S["wiktionary-native"]["wikis"] + ["trwiktionary"]
    url = S["wikidata-full"]["files"][0]["url"]
    return langs, sites, url


class ResumableGzipLines:
    """Stream a .gz file over HTTP and yield its lines. If the connection drops, reconnect with an
    HTTP Range request at the exact byte reached and keep feeding the same decompressor, so a
    7-hour stream survives network hiccups. If-Range makes the server send the whole file (status
    200) if it changed in the meantime (e.g. a new weekly dump): then we stop instead of mixing files."""

    def __init__(self, url, max_retries=200):
        self.url, self.max_retries = url, max_retries
        self.offset, self.total, self.validator = 0, None, None
        self.complete, self.reconnects, self.error = False, 0, None

    def _open(self):
        import urllib.request
        h = {"User-Agent": "TurkicLex-filter/0.2 (research; resumable stream)"}
        if self.offset:
            h["Range"] = "bytes={}-".format(self.offset)
            if self.validator:
                h["If-Range"] = self.validator
        r = urllib.request.urlopen(urllib.request.Request(self.url, headers=h), timeout=180)
        if self.offset and r.status != 206:
            r.close()
            raise RuntimeError("server did not resume (status {}): the file probably changed on the server".format(r.status))
        if not self.offset:
            n = r.headers.get("Content-Length")
            self.total = int(n) if n else None
            self.validator = r.headers.get("ETag") or r.headers.get("Last-Modified")
        return r

    def __iter__(self):
        import zlib
        d, buf, fails = zlib.decompressobj(31), b"", 0
        while True:
            try:
                r = self._open()
                with r:
                    while True:
                        chunk = r.read(1 << 20)
                        if not chunk:
                            break
                        self.offset += len(chunk)
                        fails = 0
                        data = d.decompress(chunk)
                        while d.eof and d.unused_data:      # concatenated gzip members
                            rest = d.unused_data
                            d = zlib.decompressobj(31)
                            data += d.decompress(rest)
                        buf += data
                        if b"\n" in buf:
                            lines = buf.split(b"\n")
                            buf = lines.pop()
                            for ln in lines:
                                yield ln + b"\n"
                if self.total is None or self.offset >= self.total:
                    if buf:
                        yield buf
                    self.complete = d.eof
                    if not d.eof:
                        self.error = "gzip stream ended early"
                    return
                raise IOError("connection closed at byte {:,} of {:,}".format(self.offset, self.total))
            except RuntimeError as e:
                self.error = str(e)
                return
            except Exception as e:  # network errors: reconnect and resume
                fails += 1
                self.reconnects += 1
                if fails > self.max_retries:
                    self.error = "gave up after {} failed reconnects: {}".format(fails - 1, e)
                    return
                wait = min(300, 5 * fails)
                print("  stream interrupted at {:,} bytes ({}: {}); resuming in {} s".format(
                    self.offset, type(e).__name__, e, wait), file=sys.stderr, flush=True)
                time.sleep(wait)


def open_stream(path, url):
    """Return (binary line iterator, description, process or None)."""
    unz = shutil.which("pigz") or shutil.which("gzip")
    if path:
        if unz:
            p = subprocess.Popen([unz, "-dc", path], stdout=subprocess.PIPE, bufsize=1 << 20)
            return p.stdout, "{} ({})".format(path, os.path.basename(unz)), p
        return gzip.open(path, "rb"), path, None
    reader = ResumableGzipLines(url)
    return reader, url + " (streamed, resumable)", reader


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--input", help="local latest-all.json.gz instead of streaming")
    ap.add_argument("--limit", type=int, default=0, help="stop after N entities (trial run)")
    ap.add_argument("--pivot-langs", default="ru", help="comma-separated pivot languages whose label, description and aliases "
                    "are written to pivots.tsv.gz for every kept item (default: ru; English is always in en.tsv.gz)")
    args = ap.parse_args()

    langs, sites, url = config()
    L, W = set(langs), set(sites)
    # cheap byte-level prefilter so most entities are skipped without JSON parsing
    pre = re.compile(rb'"language":\s*"(?:' + b"|".join(re.escape(l.encode()) for l in langs) + rb')"'
                     rb'|"(?:' + b"|".join(re.escape(s.encode()) for s in sites) + rb')":\s*\{')

    os.makedirs(OUT, exist_ok=True)
    pivots = [x.strip() for x in args.pivot_langs.split(",") if x.strip() and x.strip() != "en"]
    names = ["labels", "aliases", "descriptions", "sitelinks", "en", "claims"] + (["pivots"] if pivots else [])
    tmp = {n: os.path.join(OUT, n + ".tsv.gz.part") for n in names}
    fh = {n: gzip.open(tmp[n], "wt", encoding="utf-8", compresslevel=5) for n in names}
    heads = {"labels": "qid\tlang\tlabel", "aliases": "qid\tlang\talias", "descriptions": "qid\tlang\tdescription",
             "sitelinks": "qid\tsite\ttitle", "en": "qid\ten_label\ten_description", "claims": "qid\tprop\tvalue",
             "pivots": "qid\tlang\tlabel\tdescription\taliases"}
    for n in names:
        fh[n].write(heads[n] + "\n")
    counts = {n: 0 for n in names}
    clean = lambda s: s.replace("\t", " ").replace("\n", " ").replace("\r", " ")

    stream, desc, proc = open_stream(args.input, url)
    print("Reading", desc, file=sys.stderr)
    t0 = time.time()
    seen = kept = 0
    try:
        for line in stream:
            if len(line) < 3:
                continue  # the opening '[' and closing ']'
            seen += 1
            if args.limit and seen > args.limit:
                break
            if seen % 1_000_000 == 0:
                el = time.time() - t0
                pct = ""
                if isinstance(proc, ResumableGzipLines) and proc.total:
                    frac = proc.offset / proc.total
                    pct = ", {:.1f}% of the dump, ~{:.0f} min left".format(100 * frac, el / 60 * (1 - frac) / max(frac, 1e-9))
                print("  {:,} entities, {:,} kept, {:.0f} min, {:,.0f}/s{}".format(seen, kept, el / 60, seen / el, pct), file=sys.stderr, flush=True)
            if not pre.search(line):
                continue
            e = loads(line.rstrip(b",\n"))
            qid = e.get("id", "")
            if not qid.startswith("Q"):
                continue
            # keep rule: a Turkic label, alias or sitelink. A Turkic description alone does not count:
            # bots add descriptions like "Wikimedia category" to millions of items that have no Turkic name.
            labs = [(lang, v["value"]) for lang, v in e.get("labels", {}).items() if lang in L]
            alis = [(lang, v["value"]) for lang, vs in e.get("aliases", {}).items() if lang in L for v in vs]
            sls = [(site, v["title"]) for site, v in e.get("sitelinks", {}).items() if site in W]
            if not (labs or alis or sls):
                continue
            for lang, val in labs:
                fh["labels"].write("{}\t{}\t{}\n".format(qid, lang, clean(val))); counts["labels"] += 1
            for lang, val in alis:
                fh["aliases"].write("{}\t{}\t{}\n".format(qid, lang, clean(val))); counts["aliases"] += 1
            for site, val in sls:
                fh["sitelinks"].write("{}\t{}\t{}\n".format(qid, site, clean(val))); counts["sitelinks"] += 1
            for lang, v in e.get("descriptions", {}).items():
                if lang in L:
                    fh["descriptions"].write("{}\t{}\t{}\n".format(qid, lang, clean(v["value"]))); counts["descriptions"] += 1
            kept += 1
            # Wikidata "mul" = default label/aliases for all languages; identical per-language copies
            # (often Latin-script names in tr/az/uz/tk) get removed in its favour, so keep it for kept items
            mul = e.get("labels", {}).get("mul")
            if mul:
                fh["labels"].write("{}\tmul\t{}\n".format(qid, clean(mul["value"]))); counts["labels"] += 1
            for v in e.get("aliases", {}).get("mul", []):
                fh["aliases"].write("{}\tmul\t{}\n".format(qid, clean(v["value"]))); counts["aliases"] += 1
            en_l = e.get("labels", {}).get("en", {}).get("value", "")
            en_d = e.get("descriptions", {}).get("en", {}).get("value", "")
            fh["en"].write("{}\t{}\t{}\n".format(qid, clean(en_l), clean(en_d))); counts["en"] += 1
            for pl in pivots:
                pl_l = e.get("labels", {}).get(pl, {}).get("value", "")
                pl_d = e.get("descriptions", {}).get(pl, {}).get("value", "")
                pl_a = "|".join(clean(v["value"]).replace("|", "/") for v in e.get("aliases", {}).get(pl, []))
                if pl_l or pl_d or pl_a:
                    fh["pivots"].write("{}\t{}\t{}\t{}\t{}\n".format(qid, pl, clean(pl_l), clean(pl_d), pl_a)); counts["pivots"] += 1
            claims = e.get("claims", {})
            for prop in PROPS:
                for st in claims.get(prop, []):
                    if st.get("rank") == "deprecated":
                        continue
                    dv = st.get("mainsnak", {}).get("datavalue", {}).get("value")
                    if isinstance(dv, dict):
                        dv = dv.get("id")
                    if isinstance(dv, str):
                        fh["claims"].write("{}\t{}\t{}\n".format(qid, prop, clean(dv))); counts["claims"] += 1
    finally:
        for f in fh.values():
            f.close()
    rc = 0
    if isinstance(proc, ResumableGzipLines):
        if not (args.limit and seen > args.limit) and not proc.complete:
            rc = 1
            print("Stream problem: {}".format(proc.error), file=sys.stderr)
        print("Reconnects during the stream: {}".format(proc.reconnects), file=sys.stderr)
    elif proc:
        if args.limit and seen > args.limit:
            proc.kill()
        rc = proc.wait()
    # a broken download makes gzip exit non-zero ("unexpected end of file"): never call that complete
    complete = not args.limit and rc == 0 and seen > 1_000_000
    if not args.limit and rc != 0:
        print("Stream ended with error (exit {}): output kept as *.trial.tsv.gz; rerun, or download first and use --input.".format(rc), file=sys.stderr)
    for n in names:
        final = os.path.join(OUT, n + (".tsv.gz" if complete else ".trial.tsv.gz"))
        os.replace(tmp[n], final)
    manifest = {"source": desc, "finished": _dt.datetime.now().isoformat(timespec="seconds"),
                "complete": complete, "entities_read": seen, "items_kept": kept, "rows": counts,
                "minutes": round((time.time() - t0) / 60, 1),
                "bytes_read": getattr(proc, "offset", None), "bytes_total": getattr(proc, "total", None),
                "reconnects": getattr(proc, "reconnects", None), "stream_error": getattr(proc, "error", None), "langs": langs, "sites": sites, "props": PROPS}
    with open(os.path.join(OUT, "MANIFEST.json" if complete else "MANIFEST.trial.json"), "w") as f:
        json.dump(manifest, f, indent=2)
    print("Done: {:,} entities read, {:,} kept. Rows: {}".format(seen, kept, counts), file=sys.stderr)
    if not complete:
        print("(trial / incomplete run: files are named *.trial.tsv.gz)", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
