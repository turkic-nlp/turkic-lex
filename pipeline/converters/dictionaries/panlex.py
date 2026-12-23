"""PanLex meanings (Hugging Face cointegrated/panlex-meanings, PanLex dump 2024-03-01) -> unified tables.

    python3 scripts/download.py --source panlex-meanings      # Turkic + en/ru/de/fr subsets only
    python3 -m converters.dictionaries.panlex

Input: data/raw/panlex-meanings/** (CSV or Parquet; any file layout): one row per expression with
  id, langvar, txt, txt_degr, meaning, langvar_uid ('kaz-000', 'eng-000' ...).
Expressions sharing a `meaning` translate each other (a meaning = one sense in one PanLex source dictionary).

Output: data/interim/panlex-meanings/translations
  * every pair (Turkic expression, expression in another Turkic language or in en/ru/de/fr) of one meaning;
    pivot = 'panlex:meaning:<id>::' so the merge records the meaning as a translation group (step 2 gives each
    group one concept, as for Wiktionary boxes); evidence 'box-pivot:panlex'
  * meanings with more than --max-expressions expressions in these languages are skipped (thesaurus-like
    clusters that would pair unrelated words)
  * no part of speech in PanLex: upos X (the merge joins X to the POS entry of the same spelling)
Languages: ISO 639-3 of langvar_uid; individual codes mapped (azj -> aze, uzn -> uzb); script variants of one
language (kaz-001 ...) count as that language. Licence: the dataset card says CC0 (PanLex's 2024 dump); panlex.org
now states CC BY-NC-SA 4.0. Layer from config/sources.json (default nc until clarified).
"""
import argparse
import glob
import json
import os
import sys
import time

from ..common.io import Output, raw_path, ROOT
from ..common.langs import TURKIC, INDIVIDUAL
from ..common.text import script_of, normalize

PIVOTS = {"eng": "en", "rus": "ru", "deu": "de", "fra": "fr"}


def layer_of(sid):
    with open(os.path.join(ROOT, "config", "sources.json"), encoding="utf-8") as fh:
        for s in json.load(fh)["sources"]:
            if s["id"] == sid:
                return s.get("layer", "nc")
    return "nc"


def our_lang(iso):
    if iso in PIVOTS:
        return PIVOTS[iso]
    if iso in TURKIC:
        return iso
    m = INDIVIDUAL.get(iso)
    return m if m in TURKIC else None


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--max-expressions", type=int, default=40)
    ap.add_argument("--memory", default="4GB")
    a = ap.parse_args(argv)
    import duckdb
    files = sorted(p for p in glob.glob(raw_path("panlex-meanings", "**", "*"), recursive=True)
                   if os.path.isfile(p) and p.endswith((".csv", ".csv.gz", ".parquet", ".tsv")))
    if not files:
        sys.exit("no PanLex files under data/raw/panlex-meanings: python3 scripts/download.py --source panlex-meanings")
    db = duckdb.connect()
    db.execute("SET memory_limit='{}'".format(a.memory))
    parts = []
    for p in files:
        rd = "read_parquet('{}')".format(p) if p.endswith(".parquet") else \
            "read_csv('{}', header=true, all_varchar=true)".format(p)
        parts.append("SELECT CAST(meaning AS BIGINT) AS meaning, CAST(txt AS VARCHAR) AS txt, "
                     "split_part(CAST(langvar_uid AS VARCHAR), '-', 1) AS iso FROM {}".format(rd))
    db.execute("CREATE TABLE raw AS " + " UNION ALL ".join(parts))
    isos = [r[0] for r in db.execute("SELECT DISTINCT iso FROM raw").fetchall()]
    mapping = [(i, our_lang(i)) for i in isos if our_lang(i)]
    db.execute("CREATE TABLE lm(iso VARCHAR, lang VARCHAR)")
    db.executemany("INSERT INTO lm VALUES (?, ?)", mapping)
    db.execute("""CREATE TABLE ex AS SELECT DISTINCT r.meaning, l.lang, trim(r.txt) AS txt
                  FROM raw r JOIN lm l USING (iso) WHERE coalesce(trim(r.txt), '') <> ''""")
    db.execute("DROP TABLE raw")
    turkic = sorted(l for l in set(m for _, m in mapping) if l in TURKIC)
    db.execute("CREATE TABLE tk AS SELECT unnest(?::VARCHAR[]) AS lang", [turkic])
    db.execute("""CREATE TABLE mm AS SELECT meaning FROM ex GROUP BY 1
                  HAVING count(*) FILTER (WHERE lang IN (SELECT lang FROM tk)) > 0 AND count(*) <= {}""".format(
        a.max_expressions))
    n_skip = db.execute("""SELECT count(DISTINCT meaning) FROM ex WHERE lang IN (SELECT lang FROM tk)
                           AND meaning NOT IN (SELECT meaning FROM mm)""").fetchone()[0]
    cur = db.execute("""
        SELECT x.meaning, x.lang, x.txt, y.lang, y.txt
        FROM ex x JOIN mm USING (meaning) JOIN ex y USING (meaning)
        WHERE x.lang IN (SELECT lang FROM tk) AND x.lang <> y.lang
          AND (y.lang NOT IN (SELECT lang FROM tk) OR x.lang < y.lang)""")
    t0 = time.time()
    with Output("panlex-meanings", layer=layer_of("panlex-meanings"),
                description="PanLex meanings (cointegrated/panlex-meanings, PanLex dump 2024-03-01): expressions "
                            "sharing a meaning. Card: CC0; panlex.org now: CC BY-NC-SA 4.0.") as out:
        for p in files:
            out.input(p)
        n = 0
        while True:
            rows = cur.fetchmany(100_000)
            if not rows:
                break
            for meaning, la, wa, lb, wb in rows:
                out.add("translations", {"src_lang": la, "src_lemma": wa, "src_upos": "X", "tgt_lang": lb,
                                         "tgt_lemma": wb, "tgt_upos": "X",
                                         "pivot": "panlex:meaning:{}::".format(meaning), "relation": "equivalent",
                                         "direction": "both", "evidence": "box-pivot:panlex"})
            n += len(rows)
            print("  {:,} pairs ({:.0f} s)".format(n, time.time() - t0), file=sys.stderr, flush=True)
        out.note("languages: {}".format(", ".join("{}->{}".format(i, l) for i, l in sorted(mapping))))
        out.note("{:,} meanings with a Turkic expression skipped (> {} expressions)".format(n_skip, a.max_expressions))


if __name__ == "__main__":
    sys.exit(main())
