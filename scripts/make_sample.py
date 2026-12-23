"""Cut a small, self-contained sample out of a TurkicLex release, for trying the data without the full download.

    python3 scripts/make_sample.py data/turkiclex-2026-12-23 data/sample/turkiclex-sample.nq.gz

The sample holds a few basic concepts (water, fire, stone, bird, bread, mother, tongue, eat): every entry that has a
sense of one of them, with its forms, senses, frequencies and lexicon membership; the translations among these
entries (attested and inferred); their cognate sets; the concepts with definitions and relations among them; the
outward links of all these; and the Wikidata-linked named entities of the concepts. Graph names are kept.
"""
import gzip
import os
import re
import sys

BASE = "https://w3id.org/turkiclex/"
CONCEPTS = ["i115069", "i115054", "i86083", "i43203", "i77313", "i91462", "i64817", "i27459"]
SENSE_OF = "<http://www.w3.org/ns/lemon/ontolex#isLexicalizedSenseOf>"
SENSE = "<http://www.w3.org/ns/lemon/ontolex#sense>"
ENTRY = "<http://www.w3.org/ns/lemon/lime#entry>"
SRC = "<http://www.w3.org/ns/lemon/vartrans#source>"
TGT = "<http://www.w3.org/ns/lemon/vartrans#target>"
TRANS = "<http://www.w3.org/ns/lemon/vartrans#translatableAs>"
MEMBER = "<" + BASE + "ns#member>"
MATCH = "<http://www.w3.org/2004/02/skos/core#exactMatch>"
WD = re.compile(r"<http://www\.wikidata\.org/entity/(Q[0-9]+)>")


def lines(path):
    with gzip.open(path, "rt", encoding="utf-8") as f:
        for line in f:
            s, rest = line.split(" ", 1)
            p, rest = rest.split(" ", 1)
            o = rest.rsplit(" ", 2)[0]
            yield line, s, p, o


def files(rel, kind):
    return [os.path.join(rel, t, kind + ".nq.gz") for t in ("open", "gpl", "nc")
            if os.path.exists(os.path.join(rel, t, kind + ".nq.gz"))]


def main(rel, out):
    C = {"<{}concept/{}>".format(BASE, c) for c in CONCEPTS}
    S, E = set(), set()
    sense_files = files(rel, "senses") + [os.path.join(rel, "open", "inferred.nq.gz")]
    for f in sense_files:
        for _, s, p, o in lines(f):
            if p == SENSE_OF and o in C:
                S.add(s)
    for f in sense_files:
        for _, s, p, o in lines(f):
            if p == SENSE and o in S:
                E.add(s)
    print("concepts {}, senses {}, entries {}".format(len(C), len(S), len(E)), file=sys.stderr)
    keep = []
    # translations among the sample entries
    tfiles = files(rel, "translations") + [os.path.join(rel, "open", "inferred.nq.gz")]
    hits = {}
    for f in tfiles:
        for _, s, p, o in lines(f):
            if p in (SRC, TGT) and o in E:
                hits[s] = hits.get(s, 0) + 1
    L = {k for k, v in hits.items() if v == 2}          # source and target both among the entries
    del hits
    for f in tfiles:
        for line, s, p, o in lines(f):
            if s in L or (p == TRANS and s in E and o in E) or s in S:
                keep.append(line)
    # entries, canonical and other forms, senses, frequencies, lexicons
    langs = {e.split("/")[4] for e in E}          # <https://w3id.org/turkiclex/{lang}/entry/...>
    lex = {"<{}{}/lexicon>".format(BASE, l) for l in langs}
    for f in files(rel, "lexicon") + files(rel, "forms") + files(rel, "senses"):
        for line, s, p, o in lines(f):
            head = s.split("#", 1)[0] + (">" if "#" in s else "")
            if s in E or head in E or s in S or (s in lex and (p != ENTRY or o in E)):
                keep.append(line)
    # cognate sets with a member among the entries
    cfiles = files(rel, "cognates")
    sets = set()
    for f in cfiles:
        for _, s, p, o in lines(f):
            if p == MEMBER and o in E:
                sets.add(s)
    for f in cfiles:
        for line, s, p, o in lines(f):
            if s in sets:
                keep.append(line)
    # concepts and relations among them
    for f in files(rel, "concepts") + files(rel, "relations"):
        for line, s, p, o in lines(f):
            if s in C and (not o.startswith("<" + BASE + "concept/") or o in C):
                keep.append(line)
    # outward links, and the named entities of the concepts' Wikidata items
    qs = set()
    for f in sorted(os.listdir(os.path.join(rel, "links"))):
        for line, s, p, o in lines(os.path.join(rel, "links", f)):
            if s in C or s in E or s in sets:
                keep.append(line)
                m = WD.match(o)
                if m and s in C:
                    qs.add("<{}entity/{}>".format(BASE, m.group(1)))
    ent = os.path.join(rel, "open", "entities.nq.gz")
    if os.path.exists(ent):
        for line, s, p, o in lines(ent):
            if s in qs:
                keep.append(line)
    os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
    seen = set()
    with gzip.open(out, "wt", encoding="utf-8") as f:
        for line in keep:
            if line not in seen:
                seen.add(line)
                f.write(line)
    print("sample: {:,} lines -> {}".format(len(seen), out), file=sys.stderr)


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
