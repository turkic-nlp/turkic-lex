"""Write ATTRIBUTION.md: the resources whose content is in the TurkicLex release, by release tier.

    python3 scripts/write_attribution.py data/release [more output folders ...]

The list is config/attribution.json. A build that starts from a published release keeps the resources of that release;
add an entry for every new source. The script names sources that are missing from the list.
"""
import fnmatch
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TIERS = [("open", "Open release (CC BY-SA 4.0)"), ("gpl", "GPL add-on (GPL-3.0)"),
         ("nc", "Non-commercial add-on (CC BY-NC-SA 4.0)")]


def check(res):
    """every source that reaches the merge must be listed; in a build from scratch, every listed one must be there too"""
    norm = os.path.join(ROOT, "data", "normalized")
    dropped = set(json.load(open(os.path.join(ROOT, "config", "layer_overrides.json"), encoding="utf-8"))["eval"])
    dirs = {d for d in (os.listdir(norm) if os.path.isdir(norm) else []) if os.path.isdir(os.path.join(norm, d))
            and any(f.endswith(".parquet") for f in os.listdir(os.path.join(norm, d)))} - dropped
    pats = [p for r in res for p in r["dirs"]]
    missing = sorted(d for d in dirs if not any(fnmatch.fnmatch(d, p) for p in pats))
    if missing:
        print("\nATTRIBUTION INCOMPLETE. Add these sources to config/attribution.json (name, licence, location), then run\n"
              "python3 scripts/write_attribution.py <release folder> again: " + ", ".join(missing) + "\n", file=sys.stderr)
    if not os.path.exists(os.path.join(ROOT, "data", "base", "lexemes.parquet")):      # not started from a release
        stale = sorted(p for p in pats if not any(fnmatch.fnmatch(d, p) for d in dirs))
        if stale:
            print("listed in config/attribution.json but not in this build: " + ", ".join(stale), file=sys.stderr)


def cell(x):
    return (x or "").replace("|", "/")


def main(outs):
    cfg = json.load(open(os.path.join(ROOT, "config", "attribution.json"), encoding="utf-8"))
    res = cfg["resources"]
    check(res)
    L = ["# TurkicLex: sources and attribution", "",
         "TurkicLex is built from the resources below; every one of them contributes content to the release. "
         "Their content is merged into TurkicLex entries, senses and links, and individual rows do not name "
         "their sources. Each resource is listed under the release part that holds its content. Please cite "
         "TurkicLex and, where you use a part substantially, the resources it comes from.", ""]
    for tier, title in TIERS:
        rows = [r for r in res if r["tier"] == tier]
        L += ["## " + title, "", "| resource | licence | location |", "|---|---|---|"]
        L += ["| {} | {} | {} |".format(cell(r["name"]), cell(r["licence"]), cell(r["location"])) for r in rows]
        L.append("")
    if cfg.get("tools"):
        L += ["## Tools used in the build", "", "These shaped the data but contributed no content of their own.", ""]
        L += ["- {}: {} ({})".format(t["name"], t["use"], t["location"]) for t in cfg["tools"]]
        L.append("")
    text = "\n".join(L)
    for out in outs:
        os.makedirs(out, exist_ok=True)
        with open(os.path.join(out, "ATTRIBUTION.md"), "w", encoding="utf-8") as f:
            f.write(text)
    print("ATTRIBUTION.md: {} resources ({})".format(
        len(res), ", ".join("{} {}".format(sum(r["tier"] == t for r in res), t) for t, _ in TIERS)))


if __name__ == "__main__":
    main(sys.argv[1:] or [os.path.join(ROOT, "data", "release")])
