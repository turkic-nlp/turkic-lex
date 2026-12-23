"""GeoNames -> Turkic place names.

    python3 -m converters.geonames.geonames

Input:  data/raw/geonames/alternateNamesV2.zip, allCountries.zip
        data/raw/wikidata-slice/claims.tsv.gz (P1566 = GeoNames ID) for the link to Wikidata
Output: data/interim/geonames/                                          layer core (CC BY 4.0)
  entities    one row per Turkic-language name of a place: kind 'geoname' (or 'geoname-historic',
              'geoname-colloquial', 'geoname-short'), site 'geonames:<id>'; quality silver for preferred
              names, bronze otherwise. wd_item from GeoNames' own 'wkdt' rows, else from Wikidata P1566.
  statements  for every place with a Turkic name: feature code, country, population
              (subject = wd_item, or 'gn:<id>' when the place has no Wikidata item)
Only names with an explicit Turkic language code are used; unlabelled local names are not guessed.
"""
import gzip
import io
import sys
import time
import zipfile

from ..common.io import Output, raw_path, progress
from ..common.langs import WIKT, TURKIC
from ..common.text import script_of, normalize


def p1566():
    m = {}
    try:
        with gzip.open(raw_path("wikidata-slice", "claims.tsv.gz"), "rt", encoding="utf-8") as f:
            f.readline()
            for line in f:
                q, prop, val = line.rstrip("\n").split("\t")[:3]
                if prop == "P1566" and val.isdigit():
                    m.setdefault(int(val), q)
    except FileNotFoundError:
        pass
    return m


def lines(zpath, member):
    with zipfile.ZipFile(zpath) as z:
        with io.TextIOWrapper(z.open(member), encoding="utf-8") as fh:
            for line in fh:
                yield line.rstrip("\n").split("\t")


def main(argv=None):
    alt = raw_path("geonames", "alternateNamesV2.zip")
    allc = raw_path("geonames", "allCountries.zip")
    with Output("geonames", layer="core", description="GeoNames alternate names in Turkic languages. CC BY 4.0.") as out:
        out.input(alt)
        out.input(allc)
        t0 = time.time()
        wd = p1566()
        names, wkdt = [], {}
        for i, p in enumerate(lines(alt, "alternateNamesV2.txt"), 1):
            progress(i, 5000000, "alternate names", t0)
            if len(p) < 4:
                continue
            code = p[2]
            if code == "wkdt" and p[3].startswith("Q"):
                wkdt.setdefault(int(p[1]), p[3])
                continue
            lang = WIKT.get(code.split("-")[0].lower()) if code else None
            if lang not in TURKIC:
                continue
            flags = [k for k, idx in (("preferred", 4), ("short", 5), ("colloquial", 6), ("historic", 7))
                     if len(p) > idx and p[idx] == "1"]
            names.append((int(p[1]), lang, p[3], flags))
        gids = {n[0] for n in names}
        out.note("{:,} Turkic-language names for {:,} places; {:,} GeoNames->Wikidata links (wkdt), "
                 "{:,} via Wikidata P1566".format(len(names), len(gids), len(wkdt), len(wd)))
        info = {}
        for i, p in enumerate(lines(allc, "allCountries.txt"), 1):
            progress(i, 5000000, "places", t0)
            if len(p) > 14 and p[0].isdigit() and int(p[0]) in gids:
                info[int(p[0])] = (p[6], p[7], p[8], p[14])
        linked = 0
        for gid, lang, name, flags in names:
            q = wkdt.get(gid) or wd.get(gid, "")
            kind = "geoname" + next(("-" + f for f in ("historic", "colloquial", "short") if f in flags), "")
            out.add("entities", {"wd_item": q, "lang": lang, "script": script_of(name), "name": name,
                                 "name_norm": normalize(name, lang), "kind": kind, "site": "geonames:{}".format(gid),
                                 "quality": "silver" if "preferred" in flags else "bronze"})
        for gid in sorted(gids):
            q = wkdt.get(gid) or wd.get(gid, "")
            linked += bool(q)
            subj = q or "gn:{}".format(gid)
            fc, fcode, cc, pop = info.get(gid, ("", "", "", ""))
            if q:
                out.add("statements", {"wd_item": subj, "prop": "geonames:id", "value": gid})
            if fc:
                out.add("statements", {"wd_item": subj, "prop": "geonames:feature", "value": "{}.{}".format(fc, fcode)})
            if cc:
                out.add("statements", {"wd_item": subj, "prop": "geonames:country", "value": cc})
            if pop and pop != "0":
                out.add("statements", {"wd_item": subj, "prop": "geonames:population", "value": pop})
        out.note("{:,} of {:,} places ({:.0%}) linked to a Wikidata item".format(linked, len(gids), linked / max(len(gids), 1)))


if __name__ == "__main__":
    sys.exit(main())
