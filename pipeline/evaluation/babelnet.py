"""Evaluate inferred concept links against BabelNet 5.3 (evaluation only: BabelNet is non-commercial and never
enters the graph or the release).

    python3 -m evaluation.babelnet gold              # once: data/eval/babelnet_wn_gold.parquet (not released)
    python3 -m evaluation.babelnet gold --langs KK,KY
    python3 -m evaluation.babelnet step2             # data/merged/concept_links -> data/eval/BABELNET_STEP2.md
    python3 -m evaluation.babelnet synsets           # once: data/eval/babelnet_synsets.parquet (not released)
    python3 -m evaluation.babelnet step3             # data/merged/translations_inferred -> data/eval/BABELNET_STEP3.md

Gold. The Turkic extraction (../babelnet_turkic/<LANG>/senses.jsonl.gz) carries WordNet 3.0 offsets only on the
Turkish WordNet-slice senses (source WNTR, ~102k). Those give a BabelNet synset -> WordNet offset map; every Turkic
sense in such a synset (from Wikipedia, Wiktionary, OmegaWiki ...) becomes a gold pair
(language, lemma, POS, WordNet offset). Our concepts carry the same offset (concepts.pwn30, via CILI).

Scoring. A link (lexeme, concept) is *evaluable* when the concept has a WordNet 3.0 offset and BabelNet has the
lemma (same language, same POS) in at least one offset-mapped synset; it is *confirmed* when one of those synsets
has the concept's offset. BabelNet is incomplete, so the confirmed share is a lower bound on precision. The same
measure for the links that came from wordnets (anchors) is the reference: an inferred tier close to it is as good
as curated data, as far as BabelNet can tell. BabelNet's own Turkic senses come partly from Wiktionary
translations, as do many of ours; the report splits gold by BabelNet source so that overlap stays visible.
"""
import argparse
import gzip
import json
import os
import sys
import time

from converters.common.io import ROOT
from converters.merge.build import MERGED, q

BABELNET = os.environ.get("TURKICLEX_BABELNET") or os.path.join(os.path.dirname(ROOT), "babelnet_turkic")
EVAL = os.environ.get("TURKICLEX_EVAL") or os.path.join(ROOT, "data", "eval")
GOLD = os.path.join(EVAL, "babelnet_wn_gold.parquet")
SYNSETS = os.path.join(EVAL, "babelnet_synsets.parquet")
LANGS = {"TR": "tur", "TT": "tat", "UZ": "uzb", "KK": "kaz", "AZ": "aze", "AZB": "azb", "KY": "kir", "BA": "bak",
         "CV": "chv", "SAH": "sah", "TK": "tuk", "KAA": "kaa", "GAG": "gag", "UG": "uig", "CRH": "crh", "TYV": "tyv",
         "KRC": "krc", "OTA": "ota", "ALT": "alt", "KUM": "kum", "KJH": "kjh", "CJS": "cjs", "NOG": "nog",
         "DLG": "dlg", "OTK": "otk", "KDR": "kdr", "CHG": "chg"}
BN_POS = {"n": "NOUN", "v": "VERB", "a": "ADJ", "s": "ADJ", "r": "ADV"}


def key(w):
    return (w or "").replace("_", " ").replace("İ", "i").replace("I", "ı").lower().strip()


def offset(o):
    """'01469425n' -> '01469425-n' (satellite adjectives as -a, as in the merged concepts)"""
    o = o.strip()
    if len(o) < 9 or not o[:8].isdigit():
        return ""
    p = o[8]
    return "{}-{}".format(o[:8], "a" if p == "s" else p)


def senses(lang):
    path = os.path.join(BABELNET, lang, "senses.jsonl.gz")
    if not os.path.exists(path):
        return
    with gzip.open(path, "rt", encoding="utf-8") as fh:
        for line in fh:
            yield json.loads(line)


def cmd_gold(a):
    import pyarrow as pa
    import pyarrow.parquet as pq
    os.makedirs(EVAL, exist_ok=True)
    t = time.time()
    syn2off = {}
    for r in senses("TR"):
        o = offset(r.get("wordnet_offset") or "")
        if o:
            syn2off[r["synset"]] = o
    print("synset -> WordNet offset: {:,} synsets ({:.0f} s)".format(len(syn2off), time.time() - t), file=sys.stderr)
    langs = a.langs.split(",") if a.langs else list(LANGS)
    parts = os.path.join(EVAL, "_gold_parts")
    os.makedirs(parts, exist_ok=True)
    for bl in langs:
        rows = {}
        for r in senses(bl):
            o = syn2off.get(r.get("synset"))
            if not o:
                continue
            k = (key(r.get("lemma")), BN_POS.get(r.get("pos"), "X"), o)
            rows.setdefault(k, set()).add(r.get("source") or "")
        tab = pa.table({"lang": [LANGS[bl]] * len(rows), "lemma_key": [k[0] for k in rows],
                        "upos": [k[1] for k in rows], "pwn30": [k[2] for k in rows],
                        "bn_sources": [sorted(v) for v in rows.values()]})
        pq.write_table(tab, os.path.join(parts, bl + ".parquet"))
        print("  {}: {:,} gold pairs ({:.0f} s)".format(bl, len(rows), time.time() - t), file=sys.stderr, flush=True)
    import duckdb
    db = duckdb.connect()
    db.execute("COPY (SELECT * FROM read_parquet({})) TO {} (FORMAT PARQUET)".format(
        q(os.path.join(parts, "*.parquet")), q(GOLD)))
    print("gold: " + GOLD, file=sys.stderr)


def cmd_step2(a):
    import duckdb
    db = duckdb.connect()
    db.execute("SET memory_limit='{}'".format(a.memory))
    for t in ("concept_links", "concepts", "senses", "lexemes"):
        db.execute("CREATE VIEW {} AS SELECT * FROM read_parquet({})".format(t, q(os.path.join(MERGED, t + ".parquet"))))
    db.execute("CREATE VIEW gold AS SELECT * FROM read_parquet({})".format(q(GOLD)))
    db.execute("CREATE MACRO k(w) AS lower(replace(replace(w, 'İ', 'i'), 'I', 'ı'))")
    db.execute("""CREATE TABLE goldw AS SELECT lang, lemma_key, upos, list(DISTINCT pwn30) AS offs,
                         list_distinct(flatten(list(bn_sources))) AS srcs FROM gold GROUP BY 1, 2, 3""")
    db.execute("""CREATE TABLE goldp AS SELECT lang, lemma_key, upos, pwn30, bn_sources FROM gold""")
    db.execute("CREATE TABLE off AS SELECT concept_id, any_value(pwn30) AS pwn30 FROM concepts "
               "WHERE coalesce(pwn30, '') <> '' GROUP BY 1")
    # evaluated items: inferred links (with tier) + anchor senses from wordnets as the reference
    db.execute("""CREATE TABLE items AS
        SELECT c.lexeme_id, c.concept_id, c.lang, c.tier, c.score, c.n_pivot_langs, c.n_groups, c.mono,
               list_contains(c.evidence, 'wiktionary') AS wikt, 'inferred' AS kind,
               array_to_string(list_sort(list_intersect(c.evidence, ['wiktionary', 'dbnary', 'panlex', 'wikidata'])),
                               '+') AS groups
        FROM concept_links c
        UNION ALL
        SELECT s.lexeme_id, s.concept_id, l.lang, 'anchor:' || coalesce(s.ref_sources[1], 'other'), NULL, NULL, NULL,
               NULL, NULL, 'anchor', NULL
        FROM senses s JOIN lexemes l USING (lexeme_id) WHERE s.concept_id IS NOT NULL""")
    db.execute("""CREATE TABLE ev AS
        SELECT i.*, o.pwn30, list_contains(g.offs, o.pwn30) AS ok, g.srcs,
               list_contains(gp.bn_sources, 'WNTR') AS via_wntr
        FROM items i JOIN lexemes l USING (lexeme_id) JOIN off o USING (concept_id)
        JOIN goldw g ON g.lang = i.lang AND g.lemma_key = k(l.lemma) AND g.upos = l.upos
        LEFT JOIN goldp gp ON gp.lang = i.lang AND gp.lemma_key = k(l.lemma) AND gp.upos = l.upos
                           AND gp.pwn30 = o.pwn30""")

    def table(sql, head):
        rows = db.execute(sql).fetchall()
        out = ["| " + " | ".join(head) + " |", "|" + "---|" * len(head)]
        for r in rows:
            out.append("| " + " | ".join(
                "{:.1%}".format(x) if isinstance(x, float) else "{:,}".format(x) if isinstance(x, int) else str(x)
                for x in r) + " |")
        return out

    L = ["# Step 2 concept links vs BabelNet 5.3 (evaluation only)", "",
         "_{}_".format(time.strftime("%Y-%m-%d %H:%M")), "",
         "Confirmed = BabelNet lists the lemma (same language, POS) in a synset with the concept's WordNet offset.",
         "Evaluable = the lemma has at least one WordNet-mapped BabelNet synset. Confirmed share = lower bound on",
         "precision; compare with the wordnet anchors (curated data) measured the same way.", ""]
    L += ["## By tier (all languages)", ""]
    L += table("""SELECT tier, count(*) AS evaluable, avg(ok::INT)::DOUBLE AS confirmed
                  FROM ev GROUP BY 1 ORDER BY 1""", ["tier / anchor source", "evaluable", "confirmed"])
    L += ["", "## Inferred links by the source of their translation groups (accepted tiers A/B)", ""]
    L += table("""SELECT coalesce(nullif(groups, ''), '(no group)'), count(*), avg(ok::INT)::DOUBLE FROM ev
                  WHERE kind = 'inferred' AND tier IN ('A', 'B') GROUP BY 1 ORDER BY 2 DESC""",
               ["group sources", "evaluable", "confirmed"])
    L += ["", "## Accepted inferred links by round", ""]
    L += table("""SELECT round, count(*), avg(ok::INT)::DOUBLE FROM ev e JOIN concept_links c USING (lexeme_id, concept_id)
                  WHERE e.kind = 'inferred' AND c.accepted GROUP BY 1 ORDER BY 1""", ["round", "evaluable", "confirmed"])
    L += ["", "## Inferred links by tier and language (languages with >= 50 evaluable links)", ""]
    L += table("""SELECT lang, tier, count(*), avg(ok::INT)::DOUBLE FROM ev WHERE kind = 'inferred'
                  GROUP BY 1, 2 HAVING count(*) >= 50 ORDER BY 1, 2""", ["lang", "tier", "evaluable", "confirmed"])
    L += ["", "## Inferred links: pivot languages and groups", ""]
    L += table("""SELECT least(n_pivot_langs, 5) AS pivot_langs, n_groups > 0 AS from_group, mono, count(*),
                         avg(ok::INT)::DOUBLE FROM ev WHERE kind = 'inferred' GROUP BY 1, 2, 3 ORDER BY 1, 2, 3""",
                   ["pivot langs (5 = 5+)", "from a box", "monosemous pivot", "evaluable", "confirmed"])
    L += ["", "## Inferred links: score bins", ""]
    L += table("""SELECT CASE WHEN score < 0.5 THEN 'a <0.5' WHEN score < 1 THEN 'b 0.5-1' WHEN score < 2 THEN 'c 1-2'
                              WHEN score < 4 THEN 'd 2-4' ELSE 'e 4+' END AS bin, tier, count(*), avg(ok::INT)::DOUBLE
                  FROM ev WHERE kind = 'inferred' GROUP BY 1, 2 ORDER BY 1, 2""",
                   ["score", "tier", "evaluable", "confirmed"])
    L += ["", "## Candidate acceptance rules", "",
          "links = all inferred links the rule accepts (evaluable or not); confirmed = on the evaluable ones.", ""]
    rules = [("current: tier A, B or W", "tier IN ('A', 'B', 'W')"),
             ("group + score >= 2", "n_groups > 0 AND score >= 2"),
             ("score >= 2", "score >= 2"),
             ("score >= 2, or a box + monosemous pivot", "score >= 2 OR (n_groups > 0 AND mono)"),
             ("score >= 3, or a box + monosemous pivot", "score >= 3 OR (n_groups > 0 AND mono)"),
             ("score >= 4, or a box + monosemous pivot", "score >= 4 OR (n_groups > 0 AND mono)")]
    rows = ["| rule | links | lexemes | evaluable | confirmed |", "|---|---|---|---|---|"]
    for name, cond in rules:
        n, nl = db.execute("SELECT count(*), count(DISTINCT lexeme_id) FROM concept_links WHERE " + cond).fetchone()
        e, c = db.execute("SELECT count(*), avg(ok::INT) FROM ev WHERE kind = 'inferred' AND (" + cond + ")").fetchone()
        rows.append("| {} | {:,} | {:,} | {:,} | {:.1%} |".format(name, n, nl, e, c or 0))
    L += rows
    L += ["", "## Overlap with BabelNet's own Wiktionary-derived senses", "",
          "Confirmed links whose gold pair BabelNet has only from Wiktionary (WIKT/WIKITR) may share our evidence.", ""]
    L += table("""SELECT tier, count(*) FILTER (WHERE ok) AS confirmed,
                         avg((ok AND NOT list_has_any(srcs, ['WIKI', 'WIKIDATA', 'WIKIRED', 'OMWIKI', 'WNTR', 'GEONM',
                              'WIKIDATA_ALIAS']))::INT)::DOUBLE AS share_wiktionary_only_words
                  FROM ev WHERE kind = 'inferred' GROUP BY 1 ORDER BY 1""",
                   ["tier", "confirmed", "share of evaluable from Wiktionary-only words"])
    L += ["", "## Wrong-looking examples (tier A/B, not confirmed)", ""]
    for r in db.execute("""SELECT e.lexeme_id, e.concept_id, e.tier, e.score, g.offs FROM ev e
                           JOIN lexemes l USING (lexeme_id)
                           JOIN goldw g ON g.lang = e.lang AND g.lemma_key = k(l.lemma) AND g.upos = l.upos
                           WHERE e.kind = 'inferred' AND e.tier IN ('A', 'B') AND NOT e.ok
                           ORDER BY hash(e.lexeme_id) LIMIT 20""").fetchall():
        L.append("- `{}` -> `{}` (tier {}, score {}); BabelNet offsets {}".format(r[0], r[1], r[2], r[3], r[4][:4]))
    os.makedirs(EVAL, exist_ok=True)
    path = os.path.join(EVAL, "BABELNET_STEP2.md")
    with open(path, "w", encoding="utf-8") as fh:
        fh.write("\n".join(L) + "\n")
    print("report: " + path, file=sys.stderr)


def cmd_synsets(a):
    """(language, lemma, POS, synset) for every Turkic concept sense (named entities left out): two words of two
    languages are a gold translation pair when they share a synset."""
    import pyarrow as pa
    import pyarrow.parquet as pq
    os.makedirs(EVAL, exist_ok=True)
    parts = os.path.join(EVAL, "_synset_parts")
    os.makedirs(parts, exist_ok=True)
    t = time.time()
    for bl in (a.langs.split(",") if a.langs else list(LANGS)):
        rows = set()
        for r in senses(bl):
            if r.get("type") != "CONCEPT":
                continue
            rows.add((key(r.get("lemma")), BN_POS.get(r.get("pos"), "X"), r.get("synset")))
        rows = sorted(rows)
        pq.write_table(pa.table({"lang": [LANGS[bl]] * len(rows), "lemma_key": [x[0] for x in rows],
                                 "upos": [x[1] for x in rows], "synset": [x[2] for x in rows]}),
                       os.path.join(parts, bl + ".parquet"))
        print("  {}: {:,} concept senses ({:.0f} s)".format(bl, len(rows), time.time() - t), file=sys.stderr, flush=True)
    import duckdb
    duckdb.connect().execute("COPY (SELECT * FROM read_parquet({})) TO {} (FORMAT PARQUET)".format(
        q(os.path.join(parts, "*.parquet")), q(SYNSETS)))
    print("synsets: " + SYNSETS, file=sys.stderr)


def cmd_step3(a):
    import duckdb
    db = duckdb.connect()
    db.execute("SET memory_limit='{}'".format(a.memory))
    for t in ("translations_inferred", "translations", "lexemes"):
        db.execute("CREATE VIEW {} AS SELECT * FROM read_parquet({})".format(t, q(os.path.join(MERGED, t + ".parquet"))))
    db.execute("CREATE MACRO k(w) AS lower(replace(replace(w, 'İ', 'i'), 'I', 'ı'))")
    db.execute("""CREATE TABLE bn AS SELECT lang, lemma_key, upos, list(DISTINCT synset) AS syn
                  FROM read_parquet({}) GROUP BY 1, 2, 3""".format(q(SYNSETS)))
    db.execute("CREATE TABLE bnlang AS SELECT DISTINCT lang FROM bn")
    db.execute("""CREATE TABLE lx AS SELECT l.lexeme_id, b.syn FROM lexemes l
                  JOIN bn b ON b.lang = l.lang AND b.lemma_key = k(l.lemma) AND (b.upos = l.upos OR l.upos = 'X')""")
    db.execute("CREATE TABLE lx1 AS SELECT lexeme_id, list_distinct(flatten(list(syn))) AS syn FROM lx GROUP BY 1")
    has_cog = "cog_sim" in {r[0] for r in db.execute("DESCRIBE translations_inferred").fetchall()}
    # items: inferred pairs + existing Turkic-Turkic translations by evidence type (the reference)
    db.execute("""CREATE TABLE items AS
        SELECT lexeme_a, lexeme_b, 'inferred' AS kind, score, n_pivot_langs, n_concepts, cts_sim, accepted
               {extra}
        FROM translations_inferred
        UNION ALL
        SELECT lexeme_a, lexeme_b, 'existing:' || array_to_string(list_sort(evidence), '+'), NULL, NULL, NULL, NULL, NULL
               {extra_null}
        FROM translations
        WHERE split_part(lexeme_a, ':', 1) IN (SELECT lang FROM bnlang)
          AND split_part(lexeme_b, ':', 1) IN (SELECT lang FROM bnlang)
          AND split_part(lexeme_a, ':', 1) <> split_part(lexeme_b, ':', 1)""".format(
        extra=", cog_sim, accepted_by" if has_cog else "", extra_null=", NULL, NULL" if has_cog else ""))
    db.execute("""CREATE TABLE ev AS
        SELECT i.*, len(list_intersect(a.syn, b.syn)) > 0 AS ok
        FROM items i JOIN lx1 a ON a.lexeme_id = i.lexeme_a JOIN lx1 b ON b.lexeme_id = i.lexeme_b""")

    def table(sql, head):
        out = ["| " + " | ".join(head) + " |", "|" + "---|" * len(head)]
        for r in db.execute(sql).fetchall():
            out.append("| " + " | ".join(
                "{:.1%}".format(x) if isinstance(x, float) else "{:,}".format(x) if isinstance(x, int) else str(x)
                for x in r) + " |")
        return out

    L = ["# Step 3 inferred translations vs BabelNet 5.3 (evaluation only)", "",
         "_{}_".format(time.strftime("%Y-%m-%d %H:%M")), "",
         "Confirmed = the two words share a BabelNet concept synset. Evaluable = both words have one. A lower bound",
         "on precision; existing translations measured the same way are the reference.", "",
         "## Reference: existing Turkic-Turkic translations by evidence (>= 200 evaluable)", ""]
    L += table("""SELECT kind, count(*), avg(ok::INT)::DOUBLE FROM ev WHERE kind <> 'inferred' GROUP BY 1
                  HAVING count(*) >= 200 ORDER BY 2 DESC""", ["evidence", "evaluable", "confirmed"])
    L += ["", "## Inferred pairs by score", ""]
    L += table("""SELECT least(score, 7) AS score, count(*), avg(ok::INT)::DOUBLE FROM ev WHERE kind = 'inferred'
                  GROUP BY 1 ORDER BY 1""", ["score (7 = 7+)", "evaluable", "confirmed"])
    L += ["", "## Inferred pairs by evidence", ""]
    L += table("""SELECT least(n_pivot_langs, 4) AS pivot_langs, n_concepts > 0 AS concept,
                         CASE WHEN cts_sim >= 0.75 THEN 'similar' WHEN cts_sim >= 0.5 THEN 'mid' ELSE 'different' END,
                         count(*), avg(ok::INT)::DOUBLE FROM ev WHERE kind = 'inferred'
                  GROUP BY 1, 2, 3 ORDER BY 1, 2, 3""",
                   ["pivot langs (4 = 4+)", "shared concept", "CTS spelling", "evaluable", "confirmed"])
    cols = {r[0] for r in db.execute("DESCRIBE translations_inferred").fetchall()}
    if "cog_sim" in cols:
        L += ["", "## Step 4: learned cognate similarity (pairs with raw spelling similarity < 0.75)", ""]
        L += table("""SELECT CASE WHEN cog_sim >= 0.9 THEN 'a >= 0.9' WHEN cog_sim >= 0.75 THEN 'b 0.75-0.9'
                                  WHEN cog_sim >= 0.6 THEN 'c 0.6-0.75' WHEN cog_sim >= 0.4 THEN 'd 0.4-0.6'
                                  ELSE 'e < 0.4' END AS cog, n_concepts > 0 AS concept, count(*),
                             avg(ok::INT)::DOUBLE
                      FROM ev WHERE kind = 'inferred' AND coalesce(cts_sim, 0) < 0.75 GROUP BY 1, 2 ORDER BY 1, 2""",
                       ["learned cognate similarity", "shared concept", "evaluable", "confirmed"])
        L += ["", "## Learned cognate similarity >= 0.75 by other evidence", ""]
        L += table("""SELECT n_concepts > 0 AS concept, least(n_pivot_langs, 3) AS pivot_langs, count(*),
                             avg(ok::INT)::DOUBLE
                      FROM ev WHERE kind = 'inferred' AND coalesce(cts_sim, 0) < 0.75 AND cog_sim >= 0.75
                      GROUP BY 1, 2 ORDER BY 1, 2""", ["shared concept", "pivot langs (3 = 3+)", "evaluable", "confirmed"])
        L += ["", "## Accepted by reason", ""]
        L += table("""SELECT coalesce(accepted_by, '(candidate)'), count(*), avg(ok::INT)::DOUBLE FROM ev
                      WHERE kind = 'inferred' GROUP BY 1 ORDER BY 2 DESC""", ["reason", "evaluable", "confirmed"])
    if "round" in {r[0] for r in db.execute("DESCRIBE translations_inferred").fetchall()}:
        L += ["", "## Accepted pairs by round", ""]
        L += table("""SELECT t.round, count(*), avg(ok::INT)::DOUBLE FROM ev e
                      JOIN translations_inferred t USING (lexeme_a, lexeme_b)
                      WHERE e.kind = 'inferred' AND t.accepted GROUP BY 1 ORDER BY 1""", ["round", "evaluable", "confirmed"])
    L += ["", "## Accepted vs not", ""]
    L += table("""SELECT accepted, count(*), avg(ok::INT)::DOUBLE FROM ev WHERE kind = 'inferred' GROUP BY 1
                  ORDER BY 1""", ["accepted", "evaluable", "confirmed"])
    path = os.path.join(EVAL, "BABELNET_STEP3.md")
    with open(path, "w", encoding="utf-8") as fh:
        fh.write("\n".join(L) + "\n")
    print("report: " + path, file=sys.stderr)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sp = ap.add_subparsers(dest="cmd", required=True)
    g = sp.add_parser("gold")
    g.add_argument("--langs", default="", help="BabelNet folder codes, e.g. KK,KY (default: all)")
    s = sp.add_parser("step2")
    s.add_argument("--memory", default="4GB")
    y = sp.add_parser("synsets")
    y.add_argument("--langs", default="", help="BabelNet folder codes (default: all)")
    s3 = sp.add_parser("step3")
    s3.add_argument("--memory", default="4GB")
    a = ap.parse_args(argv)
    {"gold": cmd_gold, "step2": cmd_step2, "synsets": cmd_synsets, "step3": cmd_step3}[a.cmd](a)


if __name__ == "__main__":
    sys.exit(main())
