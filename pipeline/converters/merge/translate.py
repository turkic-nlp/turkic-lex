"""Stage 4, step 3: inferred translations between Turkic languages.

    python3 -m converters.merge.translate             # round 1: data/merged/translations_inferred.parquet + TRANSLATE.md
    python3 -m converters.merge.translate --round 2   # keeps the accepted pairs, adds new ones (new concepts)

Two kinds of evidence for a pair (a, b) of lexemes in two different Turkic languages that is not yet a translation:

  pivots    a -- p -- b through translation edges, p in any third language (English, Russian, German, French or
            another Turkic language). TIAD-style: one path is weak (p may be ambiguous); the pair is counted by
            its distinct pivot lexemes and pivot languages. Hubs are skipped: a pivot with more than 6 translations
            into one language, or more than 120 Turkic translations in all, gives no paths through that language
            (or none at all).
  concepts  a and b share a concept: a wordnet sense (anchor) or an accepted step-2 link (concept_links.accepted).

Parts of speech must agree (or one is X). Features per pair: n_pivots, n_pivot_langs, n_concepts, cts_sim
(1 - Levenshtein distance / length of the CTS spellings: cognates score high, the input of step 4).
score = n_pivot_langs + 2 * (shares a concept) + (cts_sim >= 0.75)   (for sorting; acceptance uses the rule below)
Accepted, calibrated against BabelNet 5.3 (evaluation/babelnet.py step3, 10 Dec 2026; confirmed share = lower
bound: curated Apertium pairs score 40%, Wiktionary pairs 78% on the same measure):
  similar spelling (cts_sim >= 0.75) and any pivot or concept          59-80% confirmed
  or mid spelling (>= 0.5) + a shared concept + a pivot language         47-56%
  or a shared concept + pivots in >= 4 languages                         27%, most unconfirmed pairs look right
     (корооз = бөтүүк 'rooster', сабый = evlat 'child'); BabelNet lacks them
Pivot paths alone with different spellings stay candidates (4-15%): pivots are often ambiguous.
Inferred translations are open: layer 'core'.
"""
import argparse
import os
import shutil
import sys
import time

from ..common.translit import TURKIC
from .build import MERGED, q


class Translator:
    def __init__(self, memory, threads, accept, max_per_lang, max_degree, rnd=1, keep=False):
        import duckdb
        self.db = duckdb.connect()
        self.db.execute("SET memory_limit='{}'".format(memory))
        self.db.execute("SET threads={}".format(threads))
        self.tmp = os.path.join(MERGED, "_duckdb_tmp_translate")
        os.makedirs(self.tmp, exist_ok=True)
        self.db.execute("SET temp_directory={}".format(q(self.tmp)))
        self.db.execute("SET max_temp_directory_size='{}'".format(os.environ.get("TURKICLEX_TMP_MAX", "15GiB")))
        self.db.execute("SET preserve_insertion_order=false")
        self.accept, self.max_per_lang, self.max_degree, self.round = accept, max_per_lang, max_degree, rnd
        self.keep = keep
        self.t0 = time.time()
        for t in ("lexemes", "senses", "translations", "concept_links"):
            p = os.path.join(MERGED, t + ".parquet")
            if not os.path.exists(p):
                sys.exit("missing {}: run the merge (build) and step 2 (concepts) first".format(p))
            self.db.execute("CREATE VIEW {} AS SELECT * FROM read_parquet({})".format(t, q(p)))
        # living and historical Turkic languages; Proto-Turkic reconstructions are not translations
        self.db.execute("CREATE TABLE turkic AS SELECT unnest(?::VARCHAR[]) AS lang",
                        [sorted(l for l in TURKIC if not l.endswith("-pro"))])

    def sql(self, s, label=None):
        t = time.time()
        r = self.db.execute(s)
        if label:
            print("  {} ({:.1f} s)".format(label, time.time() - t), file=sys.stderr, flush=True)
        return r

    def one(self, s):
        return self.db.execute(s).fetchone()[0]

    def prepare(self):
        prev = os.path.join(MERGED, "translations_inferred.parquet")
        self.has_prev = (self.round > 1 or self.keep) and os.path.exists(prev)
        if self.has_prev:
            # pairs accepted in earlier rounds: kept as they are and not proposed again
            self.sql("CREATE TABLE prev AS SELECT * FROM read_parquet({}) WHERE accepted".format(q(prev)),
                     "earlier rounds")
        else:
            self.sql("CREATE TABLE prev(lexeme_a VARCHAR, lexeme_b VARCHAR)")
        self.sql("""CREATE TABLE lex AS SELECT l.lexeme_id, l.lang, l.upos, coalesce(nullif(l.cts, ''), l.key) AS cts,
                           l.lang IN (SELECT lang FROM turkic) AS turkic, l.layer
                    FROM lexemes l""", "lexemes")
        self.sql("""CREATE TABLE edges AS
            -- source translations only: pivot paths through inferred pairs made rounds 2-4 drift (10 Dec 2026)
            WITH t AS (SELECT lexeme_a, lexeme_b FROM translations),
                 e AS (SELECT lexeme_a AS x, lexeme_b AS y FROM t UNION SELECT lexeme_b, lexeme_a FROM t)
            SELECT e.x AS p, lp.lang AS p_lang, lp.upos AS p_upos, e.y AS t, lt.lang AS t_lang, lt.upos AS t_upos
            FROM e JOIN lex lp ON lp.lexeme_id = e.x JOIN lex lt ON lt.lexeme_id = e.y
            WHERE lt.turkic AND lt.lang <> lp.lang""", "edges (pivot -> Turkic)")
        self.sql("""CREATE TABLE nb AS
            WITH c AS (SELECT *, count(*) OVER (PARTITION BY p, t_lang) AS per_lang,
                              count(*) OVER (PARTITION BY p) AS degree FROM edges)
            SELECT p, p_lang, p_upos, t, t_lang, t_upos FROM c
            WHERE per_lang <= {} AND degree <= {}""".format(self.max_per_lang, self.max_degree), "pivot neighbourhoods")
        self.sql("""CREATE TABLE members AS
            SELECT DISTINCT lexeme_id, concept_id FROM senses WHERE concept_id IS NOT NULL
            UNION SELECT lexeme_id, concept_id FROM concept_links WHERE accepted""", "concept members")

    def pairs(self):
        self.sql("""CREATE TABLE via_pivot AS
            SELECT least(a.t, b.t) AS lexeme_a, greatest(a.t, b.t) AS lexeme_b,
                   count(DISTINCT a.p) AS n_pivots, count(DISTINCT a.p_lang) AS n_pivot_langs,
                   list(DISTINCT a.p_lang) AS pivot_langs, list(DISTINCT a.p)[1:5] AS pivot_sample
            FROM nb a JOIN nb b ON a.p = b.p AND a.t < b.t AND a.t_lang <> b.t_lang
                 AND a.p_lang NOT IN (a.t_lang, b.t_lang) AND b.p_lang NOT IN (a.t_lang, b.t_lang)
                 AND (a.t_upos = b.t_upos OR a.t_upos = 'X' OR b.t_upos = 'X')
            GROUP BY 1, 2""", "pairs through pivots")
        self.sql("""CREATE TABLE via_concept AS
            WITH m AS (SELECT m.lexeme_id, m.concept_id, l.lang, l.upos,
                              count(*) OVER (PARTITION BY m.concept_id) AS size
                       FROM members m JOIN lex l USING (lexeme_id) WHERE l.turkic)
            SELECT least(a.lexeme_id, b.lexeme_id) AS lexeme_a, greatest(a.lexeme_id, b.lexeme_id) AS lexeme_b,
                   count(DISTINCT a.concept_id) AS n_concepts, list(DISTINCT a.concept_id)[1:3] AS concept_sample
            FROM m a JOIN m b ON a.concept_id = b.concept_id AND a.lexeme_id < b.lexeme_id AND a.lang <> b.lang
                 AND (a.upos = b.upos OR a.upos = 'X' OR b.upos = 'X')
            WHERE a.size <= 300
            GROUP BY 1, 2""", "pairs through shared concepts")
        self.sql("""CREATE TABLE cand AS
            SELECT coalesce(p.lexeme_a, c.lexeme_a) AS lexeme_a, coalesce(p.lexeme_b, c.lexeme_b) AS lexeme_b,
                   coalesce(n_pivots, 0) AS n_pivots, coalesce(n_pivot_langs, 0) AS n_pivot_langs,
                   coalesce(pivot_langs, []) AS pivot_langs, coalesce(pivot_sample, []) AS pivot_sample,
                   coalesce(n_concepts, 0) AS n_concepts, coalesce(concept_sample, []) AS concept_sample
            FROM via_pivot p FULL OUTER JOIN via_concept c USING (lexeme_a, lexeme_b)""", "candidates")
        self.sql("""CREATE TABLE translations_inferred AS
            WITH n AS (SELECT c.* FROM cand c ANTI JOIN translations t USING (lexeme_a, lexeme_b)
                       ANTI JOIN prev p USING (lexeme_a, lexeme_b)),
                 s AS (SELECT n.*, split_part(lexeme_a, ':', 1) AS lang_a, split_part(lexeme_b, ':', 1) AS lang_b,
                              CASE WHEN la.cts <> '' AND lb.cts <> '' THEN round(1 - levenshtein(la.cts, lb.cts)::DOUBLE
                                   / greatest(length(la.cts), length(lb.cts)), 3) END AS cts_sim
                       FROM n JOIN lex la ON la.lexeme_id = n.lexeme_a JOIN lex lb ON lb.lexeme_id = n.lexeme_b)
            -- licence: every inferred pair is open ('core'), whatever the layers of its evidence
            SELECT *, n_pivot_langs + 2 * (n_concepts > 0)::INT + (coalesce(cts_sim, 0) >= 0.75)::INT AS score,
                   {r} AS round, 'core' AS layer
            FROM s""".format(r=self.round), "new pairs")
        self.sql("ALTER TABLE translations_inferred ADD COLUMN accepted BOOLEAN")
        self.sql("""UPDATE translations_inferred SET accepted =
            coalesce(cts_sim, 0) >= 0.75
            OR (coalesce(cts_sim, 0) >= 0.5 AND n_concepts > 0 AND n_pivot_langs >= 1)
            OR (n_concepts > 0 AND n_pivot_langs >= 4)""")

    def write(self):
        path = os.path.join(MERGED, "translations_inferred.parquet")
        if self.has_prev:
            self.sql("""CREATE OR REPLACE TABLE translations_inferred AS
                SELECT * FROM prev UNION ALL BY NAME SELECT * FROM translations_inferred""")
        self.sql("COPY translations_inferred TO {} (FORMAT PARQUET, COMPRESSION ZSTD)".format(q(path + ".part")),
                 "write")
        os.replace(path + ".part", path)

    def report(self):
        L = ["# Step 3: inferred translations between Turkic languages (round {})".format(self.round), "",
             "_{} in {:.1f} min_".format(time.strftime("%Y-%m-%d %H:%M"), (time.time() - self.t0) / 60), "",
             "## Totals", ""]
        L.append("- candidate pairs (not yet translations): {:,}; accepted: {:,}".format(
            self.one("SELECT count(*) FROM translations_inferred"),
            self.one("SELECT count(*) FROM translations_inferred WHERE accepted")))
        L += ["", "## By score", "", "| score | pairs | with shared concept | mean pivot languages |", "|---|---:|---:|---:|"]
        for r in self.db.execute("""SELECT least(score, 7), count(*), count(*) FILTER (WHERE n_concepts > 0),
                                           avg(n_pivot_langs) FROM translations_inferred GROUP BY 1 ORDER BY 1""").fetchall():
            L.append("| {}{} | {:,} | {:,} | {:.2f} |".format(r[0], "+" if r[0] == 7 else "", r[1], r[2], r[3]))
        L += ["", "## Accepted per language", "", "| lang | accepted pairs | lexemes with a new translation |",
              "|---|---:|---:|"]
        for r in self.db.execute("""
                WITH x AS (SELECT lang_a AS lang, lexeme_a AS lx FROM translations_inferred WHERE accepted
                           UNION ALL SELECT lang_b, lexeme_b FROM translations_inferred WHERE accepted)
                SELECT lang, count(*), count(DISTINCT lx) FROM x GROUP BY 1 ORDER BY 2 DESC""").fetchall():
            L.append("| {} | {:,} | {:,} |".format(*r))
        L += ["", "## Examples (accepted)", ""]
        for r in self.db.execute("""SELECT lexeme_a, lexeme_b, score, n_pivot_langs, n_concepts, cts_sim, pivot_sample
                                    FROM translations_inferred WHERE accepted
                                    ORDER BY hash(lexeme_a || lexeme_b) LIMIT 30""").fetchall():
            L.append("- `{}` = `{}` (score {}, {} pivot langs, {} concepts, CTS sim {}; via {})".format(
                r[0], r[1], r[2], r[3], r[4], r[5], ", ".join((r[6] or [])[:3])))
        with open(os.path.join(MERGED, "TRANSLATE.md"), "w", encoding="utf-8") as fh:
            fh.write("\n".join(L) + "\n")
        print("report: " + os.path.join(MERGED, "TRANSLATE.md"), file=sys.stderr)

    def run(self):
        self.prepare()
        self.pairs()
        self.write()
        self.report()


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--memory", default="6GB")
    ap.add_argument("--threads", type=int, default=4)
    ap.add_argument("--max-per-lang", type=int, default=6, help="pivot hub limit: translations into one language")
    ap.add_argument("--max-degree", type=int, default=120, help="pivot hub limit: Turkic translations in all")
    ap.add_argument("--round", type=int, default=1, help="> 1: keep and build on the pairs accepted so far")
    ap.add_argument("--keep", action="store_true", help="keep the accepted pairs that are there (of the release a build started from)")
    a = ap.parse_args(argv)
    tr = Translator(a.memory, a.threads, None, a.max_per_lang, a.max_degree, a.round, a.keep)
    try:
        tr.run()
    finally:
        shutil.rmtree(tr.tmp, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
