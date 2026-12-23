#!/usr/bin/env python3
"""
Download the TurkicLex input sources listed in config/sources.json.

Standard library only (Python 3.8+). Downloads resume after interruption,
already-complete files are skipped, and every file gets a line in
data/raw/DOWNLOADS.tsv with its URL, size, SHA-256, licence and layer.

Examples
  python scripts/download.py --list                    # what would be fetched, and what exists
  python scripts/download.py --dry-run                 # resolve every URL, download nothing
  python scripts/download.py                           # everything except 'large' and 'eval' sources
  python scripts/download.py --include-large           # also the multi-GB dumps
  python scripts/download.py --group wordnet comparative
  python scripts/download.py --source panlex kenet
  python scripts/download.py --github-only             # only GitHub-hosted files (e.g. in a sandbox)
  python scripts/download.py --check-urls              # HEAD every URL and report status
  python scripts/download.py --extract                 # unpack zip / tar.* archives after download
  HF_TOKEN=hf_xxx python scripts/download.py --group russian   # token only needed for gated HF datasets
"""
import argparse
import datetime as _dt
import hashlib
import json
import os
import shutil
import sys
import tarfile
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CONFIG = os.path.join(ROOT, "config")
USER_AGENT = "TurkicLex-downloader/0.1 (https://github.com/turkic-nlp; research use)"
GITHUB_HOSTS = ("github.com", "raw.githubusercontent.com", "codeload.github.com", "objects.githubusercontent.com")
CHUNK = 1 << 20


# ---------------------------------------------------------------- config
def load_json(name):
    with open(os.path.join(CONFIG, name), encoding="utf-8") as f:
        return json.load(f)


def expand(source, languages, refresh):
    """Turn one source entry into a list of download jobs (dicts)."""
    sid = source["id"]
    jobs = []

    def job(url, filename=None, optional=False, size_hint_mb=None, verify=False, alternatives=None):
        fn = filename or os.path.basename(urllib.parse.urlparse(url).path) or "download"
        return {
            "source": sid, "url": url, "alternatives": alternatives or [],
            "dest": os.path.join("data", "raw", sid, urllib.parse.unquote(fn)),
            "optional": optional, "size_hint_mb": size_hint_mb, "verify": verify,
            "licence": source.get("licence"), "layer": source.get("layer"),
        }

    kind = source["kind"]
    if kind == "github_repo":
        # whole repository as a zip of its default branch (small dictionary repos)
        ref = "refs/heads/" + source["branch"] if source.get("branch") else "HEAD"
        for repo in source["repos"]:
            jobs.append(job("https://github.com/{}/archive/{}.zip".format(repo, ref), repo.replace("/", "__") + ".zip", optional=True))
    elif kind == "url":
        for f in source["files"]:
            jobs.append(job(f["url"], f.get("filename"), size_hint_mb=f.get("size_hint_mb"), verify=f.get("verify", False)))
    elif kind == "template":
        t = source["template"]
        if t == "kaikki_language":
            for lang in languages:
                name = lang.get("kaikki")
                if not name:
                    continue
                # files copied in by collect_local.py land at the same dest and are skipped as "exists";
                # --refresh re-downloads them from Kaikki
                url =source["url"].format(name_url=urllib.parse.quote(name), name_file=name.replace(" ", "").replace("-", ""))
                jobs.append(job(url, "kaikki-{}.jsonl".format(lang["code"]), optional=True))
        elif t == "apertium_bidix":
            overrides = source.get("file_overrides", {})
            for pair in source["pairs"]:
                url = source["url"].format(pair=pair)
                if pair in overrides:   # repos that still use old file names, e.g. tt-ky
                    url = url.rsplit("/", 1)[0] + "/" + overrides[pair]
                jobs.append(job(url, "apertium-{0}.{0}.dix".format(pair), optional=True))
        elif t == "apertium_mono":
            for code in source["langs"]:
                urls = [source["url"].format(lang=code, ext=e) for e in source["exts"]]
                jobs.append(job(urls[0], "apertium-{}.monolingual".format(code), optional=True, alternatives=urls[1:]))
        elif t == "wikimedia_dumps":
            opt = source.get("optional", False)
            for wiki in source["wikis"]:
                for fn in source["files"]:
                    jobs.append(job(source["url"].format(wiki=wiki, file=fn), os.path.join(wiki, "{}-latest-{}".format(wiki, fn)), optional=opt))
        elif t == "omw_wikt":
            for code in source["codes"]:
                jobs.append(job(source["url"].format(code=code), optional=True))
            for u in source.get("extra_files", []):
                jobs.append(job(u))
        else:
            raise ValueError("unknown template {!r} in source {}".format(t, sid))
    return jobs


# ---------------------------------------------------------------- API-listed sources
DYNAMIC_KINDS = ("hf_dataset", "zenodo_record", "opus", "url_list")


def hf_headers():
    tok = os.environ.get("HF_TOKEN") or os.environ.get("HUGGING_FACE_HUB_TOKEN")
    return {"Authorization": "Bearer " + tok} if tok else {}


def _get_json(url, headers=None):
    with urllib.request.urlopen(_request(url, headers=headers), timeout=60) as r:
        link = r.headers.get("Link") or ""
        return json.loads(r.read().decode("utf-8")), link


def opus_codes(source):
    """OPUS language codes: ISO 639-1 where it exists (from the bcp47 field), else ISO 639-3."""
    codes = []
    for lang in load_json("languages.json")["languages"]:
        if source.get("tiers") and lang.get("tier") not in source["tiers"]:
            continue
        if lang["code"] in source.get("exclude", []):
            continue
        c = (lang.get("bcp47") or lang["code"]).split("-")[0]
        if c not in codes:
            codes.append(c)
    return codes + [c for c in source.get("extra_codes", []) if c not in codes]


def resolve_opus(source, include_large, include_eval, report):
    """Ask the OPUS API which corpora exist for each language pair; one job per corpus file.
    Layer/licence come from source['corpus_licences'] (unknown corpora count as eval)."""
    import itertools
    turkic = opus_codes(source)
    pivots = source.get("pivots", ["en", "ru"])
    pairs = set()
    for a, b in itertools.combinations(turkic, 2):
        pairs.add(tuple(sorted((a, b))))
    for a in turkic:
        for b in pivots:
            pairs.add(tuple(sorted((a, b))))
    lic_map = source.get("corpus_licences", {})
    max_mb = source.get("max_mb", 300)
    jobs, seen = [], set()
    skipped = {"eval": [], "large": []}
    for i, (a, b) in enumerate(sorted(pairs), 1):
        for prep in source.get("preprocessing", ["moses"]):
            url = "https://opus.nlpl.eu/opusapi/?source={}&target={}&preprocessing={}&version=latest".format(a, b, prep)
            try:
                data, _ = _get_json(url)
            except Exception as e:
                report.append("  [opus  ] {}-{} {}: {}".format(a, b, prep, type(e).__name__))
                continue
            for c in data.get("corpora", []):
                u = c.get("url")
                if not u or u in seen or (str(c.get("latest", "True")) != "True" and c.get("latest") is not True):
                    continue
                seen.add(u)
                name = c.get("corpus", "?")
                layer, lic = lic_map.get(name, ["eval", "unknown (not in corpus_licences)"])
                size_mb = (c.get("size") or 0) / 1e3          # the API reports size in kB
                tag = "{} {}-{} ({:,.0f} MB, {:,} pairs)".format(name, a, b, size_mb, c.get("alignment_pairs") or 0)
                if layer == "eval" and not include_eval:
                    skipped["eval"].append(tag); continue
                if size_mb > max_mb and not include_large:
                    skipped["large"].append(tag); continue
                rel = os.path.join(name, c.get("version", ""), prep, os.path.basename(urllib.parse.urlparse(u).path))
                jobs.append({"source": source["id"], "url": u, "alternatives": [], "optional": True,
                             "dest": os.path.join("data", "raw", source["id"], rel), "size_hint_mb": round(size_mb, 1),
                             "verify": False, "licence": lic, "layer": layer, "headers": {}})
        time.sleep(0.2)   # be gentle with the API
    if skipped["eval"]:
        report.append("  [opus  ] {} eval-only corpus files skipped (use --include-eval), e.g. {}".format(len(skipped["eval"]), "; ".join(skipped["eval"][:5])))
    if skipped["large"]:
        report.append("  [opus  ] {} files over {} MB skipped (use --include-large): {}".format(len(skipped["large"]), max_mb, "; ".join(skipped["large"][:15])))
    os.makedirs(os.path.join("data", "raw", source["id"]), exist_ok=True)
    with open(os.path.join("data", "raw", source["id"], "OPUS_INVENTORY.tsv"), "w", encoding="utf-8") as f:
        f.write("status\tcorpus_pair_size\n")
        for j in jobs:
            f.write("selected\t{}\n".format(j["url"]))
        for k, v in skipped.items():
            for t in v:
                f.write("skipped-{}\t{}\n".format(k, t))
    return jobs


def _shard_bin(url):
    """HPLT shard name '<quality bin>_<n>.jsonl.zst' -> bin (10 = best); unknown names sort last."""
    b = os.path.basename(urllib.parse.urlparse(url).path).split("_")[0]
    return int(b) if b.isdigit() else -1


def resolve_url_list(source):
    """A list file (one URL per line, e.g. HPLT's <lang>.map) per entry of source['lists'] ({lang} filled from
    source['langs']). Each URL is saved under data/raw/<id>/ with the path after source['strip_prefix']
    (HPLT: https://data.hplt-project.org/three/sorted/tuk_Latn/10_1.jsonl.zst -> data/raw/hplt/tuk_Latn/10_1.jsonl.zst).
    source['max_files'] caps the shards per list (0 = all). source['max_mb_per_list'] caps the size per list: shards
    are taken best quality bin first (10, 9, ...) until the budget is used (sizes from HEAD requests), so a 229 GB
    language (Turkish) yields a few GB of its best text."""
    sid, jobs = source["id"], []
    budget = float(source.get("max_mb_per_list") or 0)
    for tmpl in source["lists"]:
        for lang in source.get("langs") or [""]:
            url = tmpl.format(lang=lang)
            with urllib.request.urlopen(_request(url), timeout=60) as r:
                urls = [u.strip() for u in r.read().decode("utf-8").splitlines() if u.strip().startswith("http")]
            urls.sort(key=lambda u: -_shard_bin(u))                 # stable: map order within a bin
            if source.get("max_files"):
                urls = urls[:source["max_files"]]
            used = 0.0
            for u in urls:
                size_mb = None
                max_bytes = None
                if budget:
                    if used >= budget:
                        break
                    _, length, _ = head(u)
                    size_mb = int(length) / 1e6 if length and str(length).isdigit() else None
                    if size_mb and used + size_mb > budget:
                        # larger than what is left of the budget: take its first part (zstd JSONL reads as a stream)
                        max_bytes = int((budget - used) * 1e6)
                        size_mb = budget - used
                    used += size_mb or 0
                path = urllib.parse.urlparse(u).path
                pre = source.get("strip_prefix", "")
                rel = path.split(pre, 1)[1] if pre and pre in path else os.path.basename(path)
                jobs.append({"source": sid, "url": u, "alternatives": [], "dest": os.path.join("data", "raw", sid, rel),
                             "optional": False, "size_hint_mb": round(size_mb, 1) if size_mb else None, "verify": False,
                             "licence": source.get("licence"), "layer": source.get("layer"), "headers": {},
                             "max_bytes": max_bytes})
    return jobs


def resolve_dynamic(source, include_large=False, include_eval=False, report=None):
    """List the files of a Hugging Face dataset or Zenodo record and return download jobs."""
    if source["kind"] == "opus":
        return resolve_opus(source, include_large, include_eval, report if report is not None else [])
    if source["kind"] == "url_list":
        return resolve_url_list(source)
    import fnmatch
    import re
    sid = source["id"]
    jobs = []

    def job(url, rel, size=None, headers=None):
        return {"source": sid, "url": url, "alternatives": [], "dest": os.path.join("data", "raw", sid, rel),
                "optional": False, "size_hint_mb": round(size / 1e6, 1) if size else None, "verify": False,
                "licence": source.get("licence"), "layer": source.get("layer"), "headers": headers or {}}

    allow = source.get("allow") or ["*"]
    deny = source.get("deny") or []
    if source["kind"] == "hf_dataset":
        for repo in source["datasets"]:
            files = []
            for sub in source.get("tree_paths") or [""]:      # list only these folders of very large datasets
                url = "https://huggingface.co/api/datasets/{}/tree/main{}?recursive=true".format(
                    repo, "/" + urllib.parse.quote(sub.strip("/")) if sub else "")
                while url:
                    data, link = _get_json(url, hf_headers())
                    files += [f for f in data if f.get("type") == "file"]
                    m = re.search(r'<([^>]+)>;\s*rel="next"', link)
                    url = m.group(1) if m else None
            for f in files:
                path = f["path"]
                if path == ".gitattributes" or not any(fnmatch.fnmatch(path, a) for a in allow) or any(fnmatch.fnmatch(path, d) for d in deny):
                    continue
                dl = "https://huggingface.co/datasets/{}/resolve/main/{}".format(repo, urllib.parse.quote(path))
                jobs.append(job(dl, os.path.join(repo.replace("/", "__"), path), f.get("size"), hf_headers()))
    else:  # zenodo_record
        for rec in source["records"]:
            data, _ = _get_json("https://zenodo.org/api/records/{}".format(rec))
            for f in data.get("files", []):
                name = f.get("key") or f.get("filename")
                if not any(fnmatch.fnmatch(name, a) for a in allow):
                    continue
                url = f["links"].get("self") or f["links"].get("download")
                jobs.append(job(url, os.path.join(str(rec), name), f.get("size")))
    return jobs


# ---------------------------------------------------------------- http
def _request(url, method="GET", headers=None):
    h = {"User-Agent": USER_AGENT}
    h.update(headers or {})
    return urllib.request.Request(url, method=method, headers=h)


def head(url, timeout=30):
    try:
        with urllib.request.urlopen(_request(url, "HEAD"), timeout=timeout) as r:
            return r.status, r.headers.get("Content-Length"), r.geturl()
    except urllib.error.HTTPError as e:
        if e.code in (403, 405):  # some servers refuse HEAD; try a 1-byte GET
            try:
                with urllib.request.urlopen(_request(url, headers={"Range": "bytes=0-0"}), timeout=timeout) as r:
                    total = (r.headers.get("Content-Range") or "").rpartition("/")[2] or None
                    return r.status, total, r.geturl()
            except urllib.error.HTTPError as e2:
                return e2.code, None, url
            except Exception as e2:
                return "ERR " + type(e2).__name__, None, url
        return e.code, None, url
    except Exception as e:
        return "ERR {}: {}".format(type(e).__name__, e), None, url


def fetch(url, dest, retries=3, timeout=60, extra_headers=None, max_bytes=None):
    """Download url to dest with resume. Returns final path. Raises on failure.
    max_bytes: keep only the first max_bytes (a prefix of a large stream-readable file, e.g. an HPLT zstd shard;
    readers stop at the cut)."""
    os.makedirs(os.path.dirname(dest), exist_ok=True)
    part = dest + ".part"
    for attempt in range(1, retries + 1):
        have = os.path.getsize(part) if os.path.exists(part) else 0
        headers = dict(extra_headers or {})
        if have:
            headers["Range"] = "bytes={}-".format(have)
        try:
            with urllib.request.urlopen(_request(url, headers=headers), timeout=timeout) as r:
                if have and r.status != 206:      # server ignored Range: start over
                    have = 0
                total = r.headers.get("Content-Length")
                total = int(total) + have if total else None
                if max_bytes and (total is None or total > max_bytes):
                    total = max_bytes
                mode = "ab" if have else "wb"
                done, t0, last = have, time.time(), 0.0
                with open(part, mode) as out:
                    while True:
                        buf = r.read(CHUNK)
                        if not buf:
                            break
                        if max_bytes and done + len(buf) >= max_bytes:
                            out.write(buf[:max_bytes - done])
                            done = max_bytes
                            break
                        out.write(buf)
                        done += len(buf)
                        now = time.time()
                        if now - last > 2:
                            last = now
                            pct = " {:5.1f}%".format(100 * done / total) if total else ""
                            rate = (done - have) / max(now - t0, 1e-6) / 1e6
                            sys.stderr.write("\r    {:,.1f} MB{} at {:.1f} MB/s   ".format(done / 1e6, pct, rate))
                            sys.stderr.flush()
                sys.stderr.write("\r" + " " * 60 + "\r")
            if total and os.path.getsize(part) < total:
                raise IOError("incomplete: {} of {} bytes".format(os.path.getsize(part), total))
            os.replace(part, dest)
            return dest
        except urllib.error.HTTPError as e:
            if e.code == 416 and have:            # range not satisfiable: part file is already complete
                os.replace(part, dest)
                return dest
            if e.code in (401, 403, 404, 410) or attempt == retries:
                raise
        except Exception:
            if attempt == retries:
                raise
        time.sleep(3 * attempt)
    raise IOError("failed after {} attempts".format(retries))


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for buf in iter(lambda: f.read(CHUNK), b""):
            h.update(buf)
    return h.hexdigest()


def extract(path):
    out = os.path.splitext(path)[0] if not path.endswith(".tar.xz") else path[:-7]
    if zipfile.is_zipfile(path):
        with zipfile.ZipFile(path) as z:
            z.extractall(out + "_unpacked")
        return out + "_unpacked"
    if tarfile.is_tarfile(path):
        with tarfile.open(path) as t:
            if hasattr(tarfile, "data_filter"):      # Python 3.12+ (and patched 3.8-3.11): blocks unsafe paths
                t.extractall(out + "_unpacked", filter="data")
            else:
                root = os.path.realpath(out + "_unpacked")
                for m in t.getmembers():
                    target = os.path.realpath(os.path.join(root, m.name))
                    if not target.startswith(root + os.sep) or m.issym() or m.islnk():
                        raise IOError("unsafe path in archive: {}".format(m.name))
                t.extractall(root)
        return out + "_unpacked"
    return None


# ---------------------------------------------------------------- main
def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--source", nargs="*", help="only these source ids")
    ap.add_argument("--group", nargs="*", help="only these groups (wiktionary, translation, wikidata, wordnet, comparative, dictionary, russian, parallel, scans, eval)")
    ap.add_argument("--include-large", action="store_true", help="also fetch sources marked large (multi-GB)")
    ap.add_argument("--include-huge", action="store_true", help="also fetch sources marked huge (100+ GB, e.g. the full Wikidata dump)")
    ap.add_argument("--include-eval", action="store_true", help="also fetch evaluation-only sources")
    ap.add_argument("--github-only", action="store_true", help="only files hosted on GitHub")
    ap.add_argument("--refresh", action="store_true", help="re-download files that already exist (incl. local Kaikki copies)")
    ap.add_argument("--list", action="store_true", help="list sources and jobs, then exit")
    ap.add_argument("--dry-run", action="store_true", help="print jobs without downloading")
    ap.add_argument("--check-urls", action="store_true", help="HEAD every job URL and report status")
    ap.add_argument("--extract", action="store_true", help="unpack zip/tar archives after download")
    ap.add_argument("--max-mb-per-list", type=float, default=0, help="url_list sources (HPLT): size budget per language")
    ap.add_argument("--only-langs", default="", help="corpus sources (hplt, fineweb2): only these language codes, "
                                                       "e.g. kaz_Cyrl,chv_Cyrl (matched against 'langs' / 'tree_paths')")
    args = ap.parse_args()

    os.chdir(ROOT)
    languages = load_json("languages.json")["languages"]
    sources = load_json("sources.json")["sources"]

    selected = []
    for s in sources:
        if args.source and s["id"] not in args.source:
            continue
        if args.group and s["group"] not in args.group:
            continue
        explicit = bool(args.source)
        if s.get("disabled"):                                  # not available (see disabled_reason); never fetched
            print("  [skip  ] {:<20} disabled: {}".format(s["id"], s.get("disabled_reason", "")))
            continue
        if s.get("large") and not (args.include_large or explicit):
            continue
        if s.get("huge") and not (args.include_huge or explicit):
            continue
        if s["layer"] == "eval" and s["kind"] != "local" and not (args.include_eval or explicit or (args.group and "eval" in args.group)):
            continue
        selected.append(s)
    if args.max_mb_per_list:
        for s in selected:
            if s["kind"] == "url_list":
                s["max_mb_per_list"] = args.max_mb_per_list
    if args.only_langs:
        want = [x for x in args.only_langs.split(",") if x]
        for s in selected:
            if s.get("langs") and s["kind"] == "url_list":
                s["langs"] = [l for l in s["langs"] if l in want]
                if not s["langs"]:
                    s["kind"] = "skip"
            if s.get("tree_paths"):
                s["tree_paths"] = [t for t in s["tree_paths"] if any(t.rstrip("/").endswith("/" + w) for w in want)]
                if not s["tree_paths"]:
                    s["kind"] = "skip"

    jobs, notes = [], []
    for s in selected:
        if s["kind"] == "local":
            p = os.path.normpath(os.path.join(ROOT, s["path"]))
            notes.append("  [local ] {:<20} {} ({})".format(s["id"], "present" if os.path.exists(p) else "MISSING", s["path"]))
        elif s["kind"] == "derived":
            notes.append("  [derive] {:<20} {}".format(s["id"], s.get("command", "")))
        elif s["kind"] == "sparql":
            notes.append("  [query ] {:<20} fetched by scripts/fetch_wikidata.py".format(s["id"]))
        elif s["kind"] == "local_copy":
            notes.append("  [copy  ] {:<20} copied in by scripts/collect_local.py".format(s["id"]))
        elif s["kind"] == "skip":
            continue
        elif s["kind"] == "manual":
            notes.append("  [manual] {:<20} {}".format(s["id"], s["instructions"]))
        elif s["kind"] in DYNAMIC_KINDS:
            if args.list:
                notes.append("  [api   ] {:<20} files listed at run time from {}".format(
                    s["id"], ", ".join(s.get("datasets") or ["zenodo " + str(r) for r in s.get("records", [])] or ["the OPUS API"])))
                continue
            try:
                rep = []
                jobs.extend(resolve_dynamic(s, args.include_large, args.include_eval or explicit_eval(args), rep))
                notes.extend(rep)
            except Exception as e:
                notes.append("  [api   ] {:<20} could not list files: {}: {}".format(s["id"], type(e).__name__, e))
        else:
            jobs.extend(expand(s, languages, args.refresh))

    if args.github_only:
        jobs = [j for j in jobs if urllib.parse.urlparse(j["url"]).hostname in GITHUB_HOSTS]

    skipped_big = [s["id"] for s in sources if (s.get("large") or s.get("huge")) and s not in selected and not args.source]
    if args.list or args.dry_run:
        print("Sources selected: {}".format(", ".join(s["id"] for s in selected)))
        if skipped_big:
            print("Large/huge sources skipped (use --include-large / --include-huge): {}".format(", ".join(skipped_big)))
        for n in notes:
            print(n)
        for j in jobs:
            state = "exists" if os.path.exists(j["dest"]) else "todo"
            flags = ("optional " if j["optional"] else "") + ("verify " if j["verify"] else "")
            size = " ~{} MB".format(j["size_hint_mb"]) if j["size_hint_mb"] else ""
            print("  [{:<6}] {:<18} {}{} {}".format(state, j["source"], j["url"], size, flags.strip()))
        print("{} download jobs.".format(len(jobs)))
        return 0

    if args.check_urls:
        bad = 0
        for j in jobs:
            urls = [j["url"]] + j["alternatives"]
            res = [(u,) + head(u) for u in urls]
            ok = [r for r in res if r[1] in (200, 206)]
            r = ok[0] if ok else res[0]
            size = "{:,.1f} MB".format(int(r[2]) / 1e6) if r[2] and str(r[2]).isdigit() else "?"
            tag = "ok" if ok else ("absent" if j["optional"] else "FAIL")
            bad += 0 if ok or j["optional"] else 1
            print("  {:<6} {:<18} {} {} {}".format(tag, j["source"], r[1], size, r[0]))
        return 1 if bad else 0

    for n in notes:
        print(n)
    log_path = os.path.join("data", "raw", "DOWNLOADS.tsv")
    os.makedirs(os.path.dirname(log_path), exist_ok=True)
    new_log = not os.path.exists(log_path)
    log = open(log_path, "a", encoding="utf-8")
    if new_log:
        log.write("date\tsource\turl\tfile\tbytes\tsha256\tlicence\tlayer\tstatus\n")

    counts = {"downloaded": 0, "exists": 0, "unavailable": 0, "failed": 0}
    for i, j in enumerate(jobs, 1):
        dest = j["dest"]
        if os.path.exists(dest) and os.path.getsize(dest) > 0 and not args.refresh:
            counts["exists"] += 1
            continue
        print("[{}/{}] {}  {}".format(i, len(jobs), j["source"], j["url"]))
        status, path = None, None
        for u in [j["url"]] + j["alternatives"]:
            try:
                path = fetch(u, dest, extra_headers=j.get("headers"), max_bytes=j.get("max_bytes"))
                status, j["url"] = "ok", u
                break
            except urllib.error.HTTPError as e:
                status = "http {}".format(e.code)
            except Exception as e:
                status = "error {}: {}".format(type(e).__name__, e)
        if status == "ok":
            counts["downloaded"] += 1
            digest, size = sha256(path), os.path.getsize(path)
            print("    -> {} ({:,.1f} MB)".format(dest, size / 1e6))
            if args.extract:
                out = extract(path)
                if out:
                    print("    unpacked to {}".format(out))
        elif status in ("http 401", "http 403") and "huggingface.co" in j["url"]:
            counts["failed"] += 1
            digest, size = "", 0
            print("    gated dataset: accept its terms on huggingface.co, then rerun with HF_TOKEN=<your token>")
        elif j["optional"] and status.startswith("http 404"):
            counts["unavailable"] += 1
            digest, size = "", 0
            print("    not available (404); skipped")
        else:
            counts["failed"] += 1
            digest, size = "", 0
            print("    FAILED: {}".format(status))
        log.write("\t".join([_dt.datetime.now().isoformat(timespec="seconds"), j["source"], j["url"], dest,
                             str(size), digest, j["licence"] or "", j["layer"] or "", status or ""]) + "\n")
        log.flush()
    log.close()

    write_licence_register(sources)
    print("Done: {downloaded} downloaded, {exists} already present, {unavailable} not available, {failed} failed.".format(**counts))
    print("Log: {}   Licences: data/raw/LICENSES.md".format(log_path))
    return 1 if counts["failed"] else 0


def explicit_eval(args):
    return bool(args.group and "eval" in args.group)


def write_licence_register(sources):
    layers = load_json("sources.json")["layers"]
    lines = ["# Licence register (generated from config/sources.json)", "",
             "| Source | Name | Licence | Release layer |", "|---|---|---|---|"]
    for s in sources:
        lines.append("| {} | {} | {} | {} ({}) |".format(s["id"], s["name"], s.get("licence", ""), s["layer"], layers[s["layer"]]["licence"]))
    with open(os.path.join("data", "raw", "LICENSES.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")


if __name__ == "__main__":
    sys.exit(main())
