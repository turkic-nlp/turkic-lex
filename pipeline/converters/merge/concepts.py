"""Stage 4, step 2: attach words to concepts through translations.

    python3 -m converters.merge.concepts            # data/merged/* -> data/merged/concept_links.parquet + CONCEPTS.md
    python3 -m converters.merge.concepts --round 2  # later rounds read the accepted links of earlier rounds
    python3 -m converters.merge.concepts --keep     # after build --base: keep the links of the release (round 0)

Concepts come from the wordnets already in the graph (OEWN, OdeNet, WOLF, KeNet, TatWordNet, UZWORDNET, OMW,
Starlang ...): a lexeme with such a sense is an *anchor*. A word without a concept gets candidates two ways:

  groups   a sense-labelled translation box (Wiktionary, DBnary: data/merged/translation_groups) is one meaning.
           Its concept is chosen from the concepts of its anchor words: each anchor votes 1/k for each of its k
           concepts, plus the overlap of the box label with the concept's English definition (x2), plus 1 when the
           headword has only that concept and only this one box. Chosen when anchors in >= 2 languages agree, or the headword supports it
           (only concept, or label matches the definition), and the runner-up scores < 2/3 of it.
           Every group word that lacks the concept gets it (kind 'group').
  direct   a translation edge to an anchor with k concepts gives each of them weight 1/k (kind 'mono' when k = 1).
           Edges: data/merged/translations, plus corpus edges from step 1 (translations_corpus) at half weight.

Candidates must agree in part of speech (or one side is X). Per (lexeme, concept):
  weight        sum over distinct pivot lexemes of their best weight
  pivot_langs   languages of the supporting pivots; DBnary and Wiktionary are one kind of evidence (wiktionary)
Tiers, calibrated against BabelNet 5.3 (evaluation/babelnet.py, 10 Dec 2026; confirmed = lower bound on precision):
  A   weight >= 2 (--accept-score), supported by a Wiktionary or DBnary translation group, pivots in >= 2 languages
  B   weight >= 2, supported by a Wiktionary or DBnary translation group, one pivot language
      (PanLex meanings count towards the weight but cannot carry a link alone: links whose only group is a
      PanLex meaning were 26% confirmed, with a Wiktionary box 64%)
  C   anything else: kept as a candidate, not accepted. Links from direct translation edges alone stay here: with
      PanLex (10 Dec 2026) they reached weight >= 2 often but were confirmed 16-22% (with a group: 47-65%)
  W   the lexeme's lemma is the label / Wikipedia title of a Wikidata item mapped to the concept (accepted, CC0)
  weight >= 2: 70% confirmed; >= 4: 76%; 1-2: 28-40%; < 1: 8-15%. Curated wordnets measured the same way:
  OMW 75%, TatWordNet 54%, BalkaNet 48%, KeNet 46%.
A lexeme keeps only concepts scoring >= 1/2 of its best one. Accepted = tier A or B.
Targets: Turkic languages and Russian (no Russian wordnet in the graph; Russian concepts help step 3).
Inferred links are open: layer 'core'.
"""
import argparse
import collections
import math
import os
import re
import shutil
import sys
import time

from .build import MERGED, q

STOP = set("""a an the of to in on for and or as by with from at is are be been being that this which who whom whose
what when where how than then there their its it his her they them some any such other into onto about over under
not no one ones something someone used use using especially usually often very more most much many several small
large kind type sort part form act state quality way thing person people""".split())
WORD = re.compile(r"[^\W\d_]{3,}", re.U)


def tokens(text):
    return {w[:6] for w in WORD.findall((text or "").lower()) if w not in STOP}


def overlap(a, b):
    if not a or not b:
        return 0.0
    return len(a & b) / math.sqrt(len(a) * len(b))


class Linker:
    def __init__(self, memory, threads, rnd, accept=2.0, decay=0.5, keep=False):
        import duckdb
        self.db = duckdb.connect()
        self.db.execute("SET memory_limit='{}'".format(memory))
        self.db.execute("SET threads={}".format(threads))
        self.tmp = os.path.join(MERGED, "_duckdb_tmp_concepts")
        os.makedirs(self.tmp, exist_ok=True)
        self.db.execute("SET temp_directory={}".format(q(self.tmp)))
        self.db.execute("SET max_temp_directory_size='{}'".format(os.environ.get("TURKICLEX_TMP_MAX", "15GiB")))
        self.db.execute("SET preserve_insertion_order=false")
        self.round = rnd
        self.keep = keep
        self.accept = float(accept)
        self.decay = float(decay)
        self.t0 = time.time()
        for t in ("lexemes", "senses", "translations", "translation_groups", "definitions", "concepts", "names"):
            p = os.path.join(MERGED, t + ".parquet")
            if not os.path.exists(p):
                sys.exit("missing {}: run python3 -m converters.merge.build first".format(p))
            self.db.execute("CREATE VIEW {} AS SELECT * FROM read_parquet({})".format(t, q(p)))
        p = os.path.join(MERGED, "translations_corpus.parquet")
        self.has_corpus = os.path.exists(p)
        if self.has_corpus:
            self.db.execute("CREATE VIEW translations_corpus AS SELECT * FROM read_parquet({})".format(q(p)))
        self.prev = os.path.join(MERGED, "concept_links.parquet")

    def sql(self, s, label=None):
        t = time.time()
        r = self.db.execute(s)
        if label:
            print("  {} ({:.1f} s)".format(label, time.time() - t), file=sys.stderr, flush=True)
        return r

    def one(self, s):
        return self.db.execute(s).fetchone()[0]

    # ------------------------------------------------------------------------------------------- anchors
    def anchors(self):
        from ..common.translit import TURKIC
        targets = sorted(TURKIC | {"ru"})
        self.db.execute("CREATE OR REPLACE TABLE targets AS SELECT unnest(?::VARCHAR[]) AS lang", [targets])
        prev = ""
        self.has_prev = (self.round > 1 or self.keep) and os.path.exists(self.prev)
        if self.has_prev:
            # earlier rounds' accepted links act as anchors too (they are read before this round overwrites them)
            self.sql("CREATE OR REPLACE TABLE prev_links AS SELECT * FROM read_parquet({}) WHERE accepted".format(
                q(self.prev)))
            # an inferred concept votes at half weight (aw): it must not count like a wordnet sense. Links of the release
            # (--keep) do not vote at all, as in the first round of a build from scratch
            prev = "" if self.keep and self.round == 1 else "UNION ALL SELECT lexeme_id, concept_id, {} AS aw FROM prev_links".format(self.decay)
        # Wikidata items mapped to WordNet (concepts with both wd_item and ILI): their label / Wikipedia title in a
        # language names the concept (kaz Су = Q283 = ili:i115069 'water'). Exact lemma match, nouns only;
        # disambiguators like ' (жеміс)' are dropped; redirects and aliases are not used (H2O, 'ab' ...).
        self.sql("""CREATE OR REPLACE TABLE wd_anchor AS
            WITH c AS (SELECT DISTINCT concept_id, wd_item FROM concepts
                       WHERE coalesce(wd_item, '') <> '' AND concept_id LIKE 'ili:%'),
                 n AS (SELECT DISTINCT n.wd_item, n.lang, regexp_replace(n.name_norm, ' \\([^)]*\\)$', '') AS k
                       FROM names n JOIN targets t USING (lang)
                       WHERE list_has_any(n.kinds, ['label', 'sitelink']))
            SELECT DISTINCT l.lexeme_id, c.concept_id
            FROM n JOIN c USING (wd_item)
            JOIN lexemes l ON l.lang = n.lang AND lower(l.lemma) = n.k AND l.upos IN ('NOUN', 'X')
            WHERE NOT EXISTS (SELECT 1 FROM senses s WHERE s.lexeme_id = l.lexeme_id AND s.concept_id = c.concept_id)""",
                 "Wikidata label anchors")
        self.sql("""CREATE OR REPLACE TABLE anchor AS
            SELECT lexeme_id, concept_id, max(aw) AS aw FROM (
                SELECT lexeme_id, concept_id, 1.0 AS aw FROM senses WHERE concept_id IS NOT NULL
                UNION ALL SELECT lexeme_id, concept_id, 1.0 FROM wd_anchor {}) GROUP BY 1, 2""".format(prev))
        self.sql("""CREATE OR REPLACE TABLE anchor_k AS
            SELECT a.lexeme_id, a.concept_id, a.aw, count(*) OVER (PARTITION BY a.lexeme_id) AS k,
                   l.lang, l.upos
            FROM anchor a JOIN lexemes l USING (lexeme_id)""", "anchors")
        self.sql("""CREATE OR REPLACE TABLE lex AS SELECT lexeme_id, lang, upos, layer FROM lexemes""")

    # ------------------------------------------------------------------------------------------- groups
    def groups(self):
        # a headword with one concept decides its box only if it has one box: a word with several boxes (several
        # Wiktionary senses) but one wordnet concept is ambiguous ('Krise' boxes 'in mathematics' / 'Notlage')
        self.sql("""CREATE OR REPLACE TABLE head_boxes AS
            SELECT src, lexeme_id, count(DISTINCT group_id) AS n FROM translation_groups WHERE role = 'head'
            GROUP BY 1, 2""")
        self.sql("""CREATE OR REPLACE TABLE gvote AS
            SELECT g.group_id, a.concept_id, sum(a.aw / a.k) AS vote, count(DISTINCT a.lang) AS n_langs,
                   list(DISTINCT a.lang) AS langs,
                   bool_or(g.role = 'head') AS head_has,
                   bool_or(g.role = 'head' AND a.k = 1 AND hb.n = 1 AND a.aw = 1) AS head_only,
                   any_value(g.label) AS label
            FROM translation_groups g JOIN anchor_k a USING (lexeme_id)
            LEFT JOIN head_boxes hb ON hb.src = g.src AND hb.lexeme_id = g.lexeme_id
            GROUP BY 1, 2""", "group votes")
        # label <-> English definition overlap (Python: tokenising)
        rows = self.db.execute("""
            SELECT v.group_id, v.concept_id, v.label, d.text FROM gvote v
            JOIN (SELECT concept_id, string_agg(text, ' ') AS text FROM definitions WHERE lang = 'en' GROUP BY 1) d
                 USING (concept_id)
            WHERE coalesce(v.label, '') <> ''""").fetchall()
        sims = []
        cache = {}
        for gid, cid, label, text in rows:
            tl = cache.get(label)
            if tl is None:
                tl = cache[label] = tokens(label)
            s = overlap(tl, tokens(text))
            if s > 0:
                sims.append((gid, cid, s))
        self.sql("CREATE OR REPLACE TABLE gsim(group_id VARCHAR, concept_id VARCHAR, sim DOUBLE)")
        if sims:
            self.db.executemany("INSERT INTO gsim VALUES (?, ?, ?)", sims)
        print("  label/definition overlaps: {:,} of {:,} pairs".format(len(sims), len(rows)), file=sys.stderr)
        self.sql("""CREATE OR REPLACE TABLE gscore AS
            SELECT v.*, coalesce(s.sim, 0) AS sim,
                   v.vote + 2 * coalesce(s.sim, 0) + CASE WHEN v.head_only THEN 1 ELSE 0 END AS score
            FROM gvote v LEFT JOIN gsim s USING (group_id, concept_id)""")
        self.sql("""CREATE OR REPLACE TABLE group_concept AS
            WITH r AS (SELECT *, row_number() OVER (PARTITION BY group_id ORDER BY score DESC, concept_id) AS rk,
                              lead(score) OVER (PARTITION BY group_id ORDER BY score DESC, concept_id) AS second
                       FROM gscore)
            SELECT group_id, concept_id, score, coalesce(second, 0) AS second, n_langs, langs, sim, head_has, head_only
            FROM r WHERE rk = 1
              AND (n_langs >= 2 OR head_only OR (head_has AND sim >= 0.2))
              AND coalesce(second, 0) < score * 2 / 3""", "group concepts")

    # ------------------------------------------------------------------------------------------- candidates
    def candidates(self):
        corpus = ""
        if self.has_corpus:
            corpus = """UNION ALL
                SELECT lexeme_a, lexeme_b, 1, ['alignment'], 0.5 FROM translations_corpus WHERE NOT in_dictionary"""
        # inferred translations (steps 3-4) are not used as edges: rounds 2-4 of 10 Dec 2026 fed them back and
        # precision fell 70% -> 28% -> 12% -> 5% (BabelNet); only source translations are evidence here
        self.sql("""CREATE OR REPLACE TABLE edges AS
            WITH e AS (SELECT lexeme_a, lexeme_b, n_sources, evidence, 1.0 AS w FROM translations
                       WHERE relation IN ('equivalent', 'synonym', 'near_equivalent') OR relation IS NULL {c})
            SELECT lexeme_a AS t, lexeme_b AS p, n_sources, evidence, w FROM e
            UNION ALL SELECT lexeme_b, lexeme_a, n_sources, evidence, w FROM e""".format(c=corpus), "edges")
        # direct: target t (Turkic / Russian, any POS-compatible) -> anchor p with k concepts
        self.sql("""CREATE OR REPLACE TABLE cand_direct AS
            SELECT e.t AS lexeme_id, a.concept_id, e.p AS pvt, a.lang AS pivot_lang,
                   e.w * a.aw / a.k AS weight, a.k = 1 AND a.aw = 1 AS mono, e.n_sources, e.evidence, 'direct' AS kind
            FROM edges e
            JOIN lex lt ON lt.lexeme_id = e.t
            JOIN targets tg ON tg.lang = lt.lang
            JOIN anchor_k a ON a.lexeme_id = e.p
            WHERE (lt.upos = a.upos OR lt.upos = 'X' OR a.upos = 'X')
              AND NOT EXISTS (SELECT 1 FROM anchor x WHERE x.lexeme_id = e.t AND x.concept_id = a.concept_id)""",
                 "direct candidates")
        self.sql("""CREATE OR REPLACE TABLE cand_group AS
            SELECT g.lexeme_id, gc.concept_id, 'group:' || gc.group_id AS pvt, gc.langs AS langs,
                   1.0 AS weight, gc.n_langs,
                   [CASE WHEN g.src LIKE 'panlex%' THEN 'panlex' WHEN g.src LIKE 'dbnary%' THEN 'dbnary'
                         ELSE 'wiktionary' END] AS evidence, 'group' AS kind
            FROM group_concept gc JOIN translation_groups g USING (group_id)
            JOIN targets tg ON tg.lang = g.lang
            WHERE NOT EXISTS (SELECT 1 FROM anchor x WHERE x.lexeme_id = g.lexeme_id AND x.concept_id = gc.concept_id)""",
                 "group candidates")

    def combine(self):
        self.sql("""CREATE OR REPLACE TABLE cl0 AS
            WITH d AS (SELECT lexeme_id, concept_id, pvt, any_value(pivot_lang) AS pivot_lang, max(weight) AS weight,
                              bool_or(mono) AS mono, max(n_sources) AS n_sources, flatten(list(evidence)) AS ev
                       FROM cand_direct GROUP BY 1, 2, 3),
                 dd AS (SELECT lexeme_id, concept_id, sum(weight) AS w_direct, count(*) AS n_pivots,
                               list(DISTINCT pivot_lang) AS d_langs, bool_or(mono) AS mono,
                               max(n_sources) AS max_sources, list_distinct(flatten(list(ev))) AS evidence,
                               list(pvt ORDER BY weight DESC)[1:5] AS sample
                        FROM d GROUP BY 1, 2),
                 gg AS (SELECT lexeme_id, concept_id, count(*) AS n_groups, list_distinct(flatten(list(langs))) AS g_langs,
                               max(n_langs) AS g_nlangs, list_distinct(flatten(list(evidence))) AS g_ev
                        FROM cand_group GROUP BY 1, 2)
            SELECT coalesce(dd.lexeme_id, gg.lexeme_id) AS lexeme_id, coalesce(dd.concept_id, gg.concept_id) AS concept_id,
                   coalesce(w_direct, 0) + coalesce(n_groups, 0) AS weight, coalesce(n_pivots, 0) AS n_pivots,
                   coalesce(n_groups, 0) AS n_groups,
                   list_distinct(coalesce(d_langs, []) || coalesce(g_langs, [])) AS pivot_langs,
                   coalesce(mono, false) AS mono, coalesce(max_sources, 0) AS max_sources,
                   list_distinct(coalesce(evidence, []) || coalesce(g_ev, []))
                       AS evidence, coalesce(sample, []) AS sample, coalesce(g_ev, []) AS group_sources
            FROM dd FULL OUTER JOIN gg USING (lexeme_id, concept_id)""", "combine")
        self.sql("""CREATE OR REPLACE TABLE concept_links AS
            WITH r AS (SELECT c.*, split_part(c.lexeme_id, ':', 1) AS lang, len(pivot_langs) AS n_pivot_langs,
                              max(weight) OVER (PARTITION BY lexeme_id) AS best FROM cl0 c)
            SELECT lexeme_id, concept_id, lang, round(weight, 3) AS score, n_pivot_langs, pivot_langs, n_pivots,
                   n_groups, group_sources, mono, max_sources, evidence, sample,
                   CASE WHEN weight >= {acc} AND list_has_any(group_sources, ['wiktionary', 'dbnary'])
                             AND n_pivot_langs >= 2 THEN 'A'
                        WHEN weight >= {acc} AND list_has_any(group_sources, ['wiktionary', 'dbnary']) THEN 'B'
                        ELSE 'C' END AS tier,
                   {r} AS round, 'core' AS layer      -- inferred links are open
            FROM r WHERE weight >= best / 2""".format(r=self.round, acc=self.accept), "concept links")
        self.sql("ALTER TABLE concept_links ADD COLUMN accepted BOOLEAN")
        self.sql("UPDATE concept_links SET accepted = tier IN ('A', 'B')")
        # tier W: the Wikidata label anchors themselves (accepted; CC0 data)
        self.sql("""INSERT INTO concept_links BY NAME
            SELECT w.lexeme_id, w.concept_id, split_part(w.lexeme_id, ':', 1) AS lang, 2.0 AS score,
                   0 AS n_pivot_langs, []::VARCHAR[] AS pivot_langs, 0 AS n_pivots, 0 AS n_groups, false AS mono,
                   0 AS max_sources, ['wikidata'] AS evidence, []::VARCHAR[] AS sample, 'W' AS tier,
                   {r} AS round, 'cc0' AS layer, true AS accepted
            FROM wd_anchor w""".format(r=self.round), "Wikidata links")

    # ------------------------------------------------------------------------------------------- output
    def write(self):
        out = os.path.join(MERGED, "concept_links.parquet")
        if self.has_prev:
            # links accepted in earlier rounds stay (with their round); earlier candidates were re-scored above
            self.sql("""CREATE OR REPLACE TABLE concept_links AS
                SELECT * FROM prev_links UNION ALL BY NAME
                SELECT * FROM concept_links c WHERE NOT EXISTS (
                    SELECT 1 FROM prev_links o WHERE o.lexeme_id = c.lexeme_id AND o.concept_id = c.concept_id)""")
        for t in ("concept_links", "group_concept"):
            path = os.path.join(MERGED, t + ".parquet")
            self.sql("COPY {} TO {} (FORMAT PARQUET, COMPRESSION ZSTD)".format(t, q(path + ".part")), "write " + t)
            os.replace(path + ".part", path)

    def report(self):
        L = ["# Step 2: words -> concepts through translations (round {})".format(self.round), "",
             "_{} in {:.1f} min_".format(time.strftime("%Y-%m-%d %H:%M"), (time.time() - self.t0) / 60), "",
             "## Totals", ""]
        n_groups = self.one("SELECT count(DISTINCT group_id) FROM translation_groups")
        L.append("- translation groups: {:,}; with a chosen concept: {:,}".format(
            n_groups, self.one("SELECT count(*) FROM group_concept")))
        for tier in ("A", "B", "C", "W"):
            L.append("- tier {}: {:,} links, {:,} lexemes".format(tier, self.one(
                "SELECT count(*) FROM concept_links WHERE tier = '{}'".format(tier)), self.one(
                "SELECT count(DISTINCT lexeme_id) FROM concept_links WHERE tier = '{}'".format(tier))))
        L += ["", "## Lexemes with a concept, per language", "",
              "| lang | lexemes | had a concept | + accepted (A/B) | now | coverage before -> after | candidates only (C) |",
              "|---|---:|---:|---:|---:|---|---:|"]
        rows = self.db.execute("""
            WITH lx AS (SELECT lang, count(*) AS n FROM lexemes WHERE upos <> 'PROPN' GROUP BY 1),
                 had AS (SELECT l.lang, count(DISTINCT a.lexeme_id) AS n FROM anchor a JOIN lexemes l USING (lexeme_id)
                         GROUP BY 1),
                 acc AS (SELECT lang, count(DISTINCT lexeme_id) AS n FROM concept_links c WHERE accepted
                         AND NOT EXISTS (SELECT 1 FROM anchor a WHERE a.lexeme_id = c.lexeme_id) GROUP BY 1),
                 onlyc AS (SELECT lang, count(DISTINCT lexeme_id) AS n FROM concept_links c WHERE tier = 'C'
                           AND NOT EXISTS (SELECT 1 FROM concept_links d WHERE d.lexeme_id = c.lexeme_id AND d.accepted)
                           AND NOT EXISTS (SELECT 1 FROM anchor a WHERE a.lexeme_id = c.lexeme_id) GROUP BY 1)
            SELECT t.lang, coalesce(lx.n, 0), coalesce(had.n, 0), coalesce(acc.n, 0), coalesce(onlyc.n, 0)
            FROM targets t LEFT JOIN lx USING (lang) LEFT JOIN had USING (lang) LEFT JOIN acc USING (lang)
            LEFT JOIN onlyc USING (lang) WHERE coalesce(lx.n, 0) > 0 ORDER BY 2 DESC""").fetchall()
        for lang, n, had, acc, oc in rows:
            L.append("| {} | {:,} | {:,} | {:,} | {:,} | {:.0%} -> {:.0%} | {:,} |".format(
                lang, n, had, acc, had + acc, had / n, (had + acc) / n, oc))
        L += ["", "## Examples (accepted)", ""]
        for lang in ("kaz", "kum", "krc", "nog", "sah", "chv", "ru", "kir", "tuk"):
            for r in self.db.execute("""
                    SELECT c.lexeme_id, c.concept_id, c.tier, c.score, c.pivot_langs, d.text
                    FROM concept_links c LEFT JOIN (SELECT concept_id, any_value(text) AS text FROM definitions
                                                    WHERE lang = 'en' GROUP BY 1) d USING (concept_id)
                    WHERE c.lang = ? AND c.accepted ORDER BY hash(c.lexeme_id || c.concept_id) LIMIT 3""",
                    [lang]).fetchall():
                L.append("- `{}` -> `{}` (tier {}, score {}, via {}) {}".format(
                    r[0], r[1], r[2], r[3], ", ".join(r[4] or []), (r[5] or "")[:90]))
        L += ["", "## Group concept examples", ""]
        for r in self.db.execute("""
                SELECT g.label, gc.concept_id, gc.score, gc.n_langs, gc.sim, d.text
                FROM group_concept gc JOIN (SELECT group_id, any_value(label) AS label FROM translation_groups
                                            GROUP BY 1) g USING (group_id)
                LEFT JOIN (SELECT concept_id, any_value(text) AS text FROM definitions WHERE lang = 'en' GROUP BY 1) d
                     USING (concept_id)
                WHERE g.label <> '' ORDER BY hash(gc.group_id) LIMIT 12""").fetchall():
            L.append("- \"{}\" -> `{}` (score {:.2f}, {} langs, label overlap {:.2f}) {}".format(
                (r[0] or "")[:70], r[1], r[2], r[3], r[4], (r[5] or "")[:80]))
        with open(os.path.join(MERGED, "CONCEPTS.md"), "w", encoding="utf-8") as fh:
            fh.write("\n".join(L) + "\n")
        print("report: " + os.path.join(MERGED, "CONCEPTS.md"), file=sys.stderr)

    def run(self):
        self.anchors()
        self.groups()
        self.candidates()
        self.combine()
        self.write()
        self.report()


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--memory", default="6GB")
    ap.add_argument("--threads", type=int, default=4)
    ap.add_argument("--round", type=int, default=1)
    ap.add_argument("--accept-score", type=float, default=2.0,
                    help="accept links scoring at least this (BabelNet, 10 Dec 2026: >= 2 -> 70%% confirmed, "
                         "curated wordnets 46-75%%; 1-2 -> 28-40%%)")
    ap.add_argument("--decay", type=float, default=0.5, help="vote weight of concepts inferred in earlier rounds")
    ap.add_argument("--keep", action="store_true", help="keep the accepted links that are there (of the release a build started from)")
    a = ap.parse_args(argv)
    lk = Linker(a.memory, a.threads, a.round, a.accept_score, a.decay, a.keep)
    try:
        lk.run()
    finally:
        shutil.rmtree(lk.tmp, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
