"""Draw blind samples for a human audit of the graph.

    python3 -m evaluation.draw_audit                       # -> data/eval/audit/<lang>.tsv + key.tsv + README.md
    python3 -m evaluation.draw_audit --langs kaz,uzb,kum

One sheet per language, for people who read it well. The sheets don't show which rule accepted a row or whether BabelNet
knows it; key.tsv does, with the size of each stratum, so that precision can be weighted back to the whole graph.
Strata per language: concept links by tier, inferred translations by rule, each split by whether BabelNet can check them;
rejected translation candidates; entries that join two scripts.
"""
import argparse, csv, os, random
import duckdb
from converters.common.io import ROOT
from converters.merge.build import MERGED, q
from evaluation.babelnet import GOLD, SYNSETS

OUT = os.path.join(ROOT, "data", "eval", "audit")
ACC = "accepted AND NOT coalesce(rolled_back, false)"
LANGS = "tur,kaz,uzb,tat,kir,sah,tyv,kum,kjh,ota"
NEAR = ("tur", "aze", "kaz", "uzb", "tat", "kir")       # the other word of a pair is in one of these, so that judges can be found
README = """# Human audit of TurkicLex

One sheet per language. Please have two people judge each sheet independently, without looking at `key.tsv`.
Fill in the column `judgement` and, where useful, `comment`:

| kind | question | answers |
|---|---|---|
| concept | Can the word have the meaning described? | yes / close (broader, narrower or related) / no / unsure |
| translation | Can the two words translate each other in some context? | yes / close / no / unsure |
| script | Are the spellings the same word in different scripts? | yes / no / unsure |

For translations also fill in `origin`: inherited / borrowed / unrelated / unsure (are the two words historically the
same word, and if so, inherited from a common ancestor or borrowed?).

Reference works may be used. Mark `unsure` rather than guess. `key.tsv` holds the stratum of every row and its size
(`population`): precision for the whole graph is the mean of the strata, weighted by `population`.
"""


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--langs", default=LANGS)
    ap.add_argument("--per-stratum", type=int, default=15)
    ap.add_argument("--memory", default=os.environ.get("TURKICLEX_MEMORY", "2GB"))
    a = ap.parse_args()
    os.makedirs(OUT, exist_ok=True)
    db = duckdb.connect()
    db.execute("SET memory_limit='{}'".format(a.memory)); db.execute("SET threads=2")
    db.execute("SET temp_directory={}".format(q(os.path.join(os.environ.get("TMPDIR", "/tmp"), "audit"))))
    for t in ("lexemes", "concept_links", "translations_inferred", "definitions"):
        db.execute("CREATE VIEW {} AS SELECT * FROM read_parquet({})".format(t, q(os.path.join(MERGED, t + ".parquet"))))
    k = "lower(replace(replace({}, 'İ', 'i'), 'I', 'ı'))"
    langs = a.langs.split(",")
    L = "(" + ",".join("'%s'" % x for x in langs) + ")"
    N = "(" + ",".join("'%s'" % x for x in set(langs) | set(NEAR)) + ")"
    db.execute("CREATE TEMP TABLE lx AS SELECT lexeme_id, lang, lemma, upos, {} k, spellings FROM lexemes WHERE lang IN {}".format(k.format("lemma"), N))
    db.execute("CREATE TEMP TABLE g AS SELECT DISTINCT lang, lemma_key k, upos FROM read_parquet({})".format(q(GOLD)))
    db.execute("CREATE TEMP TABLE b AS SELECT DISTINCT lang, lemma_key k FROM read_parquet({})".format(q(SYNSETS)))
    db.execute("CREATE TEMP TABLE df AS SELECT concept_id, min(text) d FROM definitions WHERE lang = 'en' GROUP BY 1")
    db.execute("""CREATE TEMP TABLE item AS
        SELECT x.lang, 'concept' kind, 'tier ' || c.tier || CASE WHEN g.k IS NULL THEN ', not in BabelNet' ELSE ', in BabelNet' END stratum,
               x.lexeme_id || ' -> ' || c.concept_id id, x.lemma || ' (' || x.upos || ')' word, df.d other
        FROM concept_links c JOIN lx x USING (lexeme_id) JOIN df USING (concept_id) LEFT JOIN g ON g.lang = x.lang AND g.k = x.k AND g.upos = x.upos
        WHERE {acc} AND x.lang IN {L}
        UNION ALL
        SELECT l, 'translation', coalesce(accepted_by, 'rejected') || CASE WHEN ba.k IS NULL OR bb.k IS NULL THEN ', not in BabelNet' ELSE ', in BabelNet' END,
               x.lexeme_id || ' = ' || y.lexeme_id, x.lemma || ' (' || x.upos || ')', y.lang || ': ' || y.lemma || ' (' || y.upos || ')'
        FROM (SELECT lang_a l, lexeme_a a, lexeme_b b, lang_b o, accepted_by FROM translations_inferred WHERE ({acc}) OR NOT coalesce(accepted, false)
              UNION ALL SELECT lang_b, lexeme_b, lexeme_a, lang_a, accepted_by FROM translations_inferred WHERE ({acc}) OR NOT coalesce(accepted, false)) t
        JOIN lx x ON x.lexeme_id = t.a JOIN lx y ON y.lexeme_id = t.b
        LEFT JOIN b ba ON ba.lang = x.lang AND ba.k = x.k LEFT JOIN b bb ON bb.lang = y.lang AND bb.k = y.k
        WHERE t.l IN {L} AND t.o IN {N} AND (accepted_by IS NOT NULL OR hash(t.a || t.b) % 20 = 0)
        UNION ALL
        SELECT lang, 'script', 'joined scripts', lexeme_id, lemma, array_to_string(list_transform(spellings, lambda s: s.script || ' ' || s.form), '; ')
        FROM lx WHERE lang IN {L} AND len(list_distinct(list_transform(spellings, lambda s: s.script))) > 1
        """.format(acc=ACC, L=L, N=N))
    db.execute("CREATE TEMP TABLE pop AS SELECT lang, kind, stratum, count(*) n FROM item GROUP BY ALL")
    rows = db.execute("""SELECT lang, kind, stratum, id, word, other, n * CASE WHEN stratum LIKE 'rejected%' THEN 20 ELSE 1 END
        FROM (SELECT *, row_number() OVER (PARTITION BY lang, kind, stratum ORDER BY hash(id || 'audit1')) r FROM item) JOIN pop USING (lang, kind, stratum)
        WHERE r <= ? * CASE WHEN kind = 'script' THEN 2 ELSE 1 END ORDER BY lang""", [a.per_stratum]).fetchall()
    rng, key = random.Random(1), []
    for lang in langs:
        v = [r for r in rows if r[0] == lang]
        rng.shuffle(v)
        v.sort(key=lambda r: r[1])
        with open(os.path.join(OUT, lang + ".tsv"), "w", encoding="utf-8", newline="") as fh:
            w = csv.writer(fh, delimiter="\t")
            w.writerow(["no", "kind", "word", "meaning, translation or spellings", "judgement", "origin", "comment"])
            for i, r in enumerate(v, 1):
                w.writerow([i, r[1], r[4], r[5], "", "", ""])
                key.append([lang, i, r[1], r[2], r[3], r[6]])
        print(lang, len(v))
    with open(os.path.join(OUT, "key.tsv"), "w", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh, delimiter="\t"); w.writerow(["lang", "no", "kind", "stratum", "id", "population"]); w.writerows(key)
    open(os.path.join(OUT, "README.md"), "w", encoding="utf-8").write(README)


if __name__ == "__main__":
    main()
