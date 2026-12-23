#!/usr/bin/env python3
"""
Copy the TurkicLex inputs that already exist elsewhere in turkic-nlp into
data/raw/<source>/, so every input to the pipeline sits under one folder.

The sources and their file patterns are the 'local_copy' entries in
config/sources.json. Files are copied (not linked), keep their modification
times, and are skipped when an identical-size, same-age copy is already there.
Every copy is logged with its SHA-256 in data/raw/LOCAL_COPIES.tsv.
Re-run it any time to refresh the snapshots (e.g. the growing news corpus).

  python scripts/collect_local.py --list         # what would be copied, with sizes
  python scripts/collect_local.py                # copy everything
  python scripts/collect_local.py --source news-corpus tuecl-parallel
"""
import argparse
import datetime as _dt
import glob
import hashlib
import json
import os
import re
import shutil
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def load(name):
    with open(os.path.join(ROOT, "config", name), encoding="utf-8") as f:
        return json.load(f)


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for buf in iter(lambda: f.read(1 << 20), b""):
            h.update(buf)
    return h.hexdigest()


def plan(sources, languages, only):
    """Yield (source, src_path, dest_path) for every file to consider."""
    kaikki_code = {l["kaikki"]: l["code"] for l in languages if l.get("kaikki")}
    for s in sources:
        if only and s["id"] not in only:
            continue
        for spec in s.get("local_copy", []):
            base = os.path.normpath(os.path.join(ROOT, spec["base"]))
            matches = sorted(glob.glob(os.path.join(ROOT, spec["glob"]), recursive=True))
            if not matches:
                print("  warning: no files match {} ({})".format(spec["glob"], s["id"]), file=sys.stderr)
            for src in matches:
                if not os.path.isfile(src) or os.path.basename(src).startswith("."):
                    continue
                rel = os.path.relpath(src, base)
                if spec.get("rename") == "kaikki":
                    m = re.match(r"raw_(.+)\.jsonl$", os.path.basename(src))
                    code = kaikki_code.get(m.group(1)) if m else None
                    if not code:
                        print("  warning: no language code for {}".format(src), file=sys.stderr)
                        continue
                    rel = "kaikki-{}.jsonl".format(code)
                yield s, src, os.path.join(ROOT, "data", "raw", s["id"], rel)


def up_to_date(src, dest):
    if not os.path.exists(dest):
        return False
    a, b = os.stat(src), os.stat(dest)
    return a.st_size == b.st_size and int(b.st_mtime) >= int(a.st_mtime)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--source", nargs="*", help="only these source ids")
    ap.add_argument("--list", action="store_true", help="show what would be copied, then exit")
    args = ap.parse_args()

    sources = load("sources.json")["sources"]
    languages = load("languages.json")["languages"]
    jobs = list(plan(sources, languages, args.source))

    if args.list:
        per = {}
        for s, src, dest in jobs:
            n, size, todo = per.get(s["id"], (0, 0, 0))
            per[s["id"]] = (n + 1, size + os.path.getsize(src), todo + (0 if up_to_date(src, dest) else 1))
        for sid, (n, size, todo) in per.items():
            print("  {:<20} {:>5} files {:>9.1f} MB   {} to copy".format(sid, n, size / 1e6, todo))
        print("  total {:.1f} MB".format(sum(v[1] for v in per.values()) / 1e6))
        return 0

    log_path = os.path.join(ROOT, "data", "raw", "LOCAL_COPIES.tsv")
    os.makedirs(os.path.dirname(log_path), exist_ok=True)
    new_log = not os.path.exists(log_path)
    copied = skipped = 0
    with open(log_path, "a", encoding="utf-8") as log:
        if new_log:
            log.write("date\tsource\tfrom\tto\tbytes\tsha256\tlicence\tlayer\n")
        for s, src, dest in jobs:
            if up_to_date(src, dest):
                skipped += 1
                continue
            os.makedirs(os.path.dirname(dest), exist_ok=True)
            tmp = dest + ".part"
            shutil.copy2(src, tmp)
            os.replace(tmp, dest)
            copied += 1
            log.write("\t".join([_dt.datetime.now().isoformat(timespec="seconds"), s["id"],
                                 os.path.relpath(src, ROOT), os.path.relpath(dest, ROOT),
                                 str(os.path.getsize(dest)), sha256(dest), s.get("licence", ""), s["layer"]]) + "\n")
            if copied % 50 == 0:
                print("  ... {} files copied".format(copied))
    print("Done: {} copied, {} already up to date. Log: {}".format(copied, skipped, os.path.relpath(log_path, ROOT)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
