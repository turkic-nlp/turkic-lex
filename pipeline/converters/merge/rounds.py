"""Inference rounds: what each round added, whether it is good enough to keep, and whether to stop.

    python3 -m converters.merge.rounds --round 2 --min-new 2000 --min-rounds 2
    python3 -m converters.merge.rounds --rollback-from 2      # un-accept everything rounds >= 2 added

Per round: accepted concept links (step 2) and accepted inferred translations (steps 3-4) whose `round` is this
round, appended to data/merged/ROUNDS.md (round 1 starts a new file).

Precision gate (needs the BabelNet gold files of evaluation/babelnet.py; evaluation only, nothing enters the graph):
the round's new links and pairs are checked the same way as in BABELNET_STEP2/3.md. If either confirmed share falls
below --gate (default 0.75) x round 1's share (with >= 300 evaluable items), the round is rolled back: its links
stay in the tables as candidates (accepted = false, rolled_back = true) and the loop stops. Without gold files only
the count rule applies.

Exit code: 0 = continue; 10 = stop (round >= --min-rounds and fewer than --min-new new accepted links, or the round
was rolled back).
"""
import argparse
import os
import sys
import time

from .build import MERGED, q

STOP = 10
EVAL = os.environ.get("TURKICLEX_EVAL") or os.path.join(os.path.dirname(MERGED), "eval")
CL = os.path.join(MERGED, "concept_links.parquet")
TI = os.path.join(MERGED, "translations_inferred.parquet")


def connect():
    import duckdb
    db = duckdb.connect()
    db.execute("SET preserve_insertion_order=false")
    db.execute("CREATE MACRO k(w) AS lower(replace(replace(w, 'İ', 'i'), 'I', 'ı'))")
    return db


def rates(db, rnd):
    """(concept-link share, evaluable, translation share, evaluable) for the accepted items of round rnd."""
    wn, syn = os.path.join(EVAL, "babelnet_wn_gold.parquet"), os.path.join(EVAL, "babelnet_synsets.parquet")
    if not (os.path.exists(wn) and os.path.exists(syn)):
        return None
    lex, con = os.path.join(MERGED, "lexemes.parquet"), os.path.join(MERGED, "concepts.parquet")
    c = db.execute("""
        WITH g AS (SELECT lang, lemma_key, upos, list(DISTINCT pwn30) AS offs FROM read_parquet({wn}) GROUP BY 1, 2, 3),
             o AS (SELECT concept_id, any_value(pwn30) AS pwn30 FROM read_parquet({con})
                   WHERE coalesce(pwn30, '') <> '' GROUP BY 1)
        SELECT avg(list_contains(g.offs, o.pwn30)::INT), count(*)
        FROM read_parquet({cl}) c JOIN read_parquet({lex}) l USING (lexeme_id) JOIN o USING (concept_id)
        JOIN g ON g.lang = l.lang AND g.lemma_key = k(l.lemma) AND g.upos = l.upos
        WHERE c.accepted AND c.round = ?""".format(wn=q(wn), con=q(con), cl=q(CL), lex=q(lex)), [rnd]).fetchone()
    t = db.execute("""
        WITH b AS (SELECT lang, lemma_key, upos, list(DISTINCT synset) AS syn FROM read_parquet({syn}) GROUP BY 1, 2, 3),
             t AS (SELECT lexeme_a, lexeme_b FROM read_parquet({ti}) WHERE accepted AND round = ?),
             ids AS (SELECT lexeme_a AS id FROM t UNION SELECT lexeme_b FROM t),
             lx AS (SELECT l.lexeme_id, list_distinct(flatten(list(b.syn))) AS syn
                    FROM read_parquet({lex}) l JOIN ids ON ids.id = l.lexeme_id
                    JOIN b ON b.lang = l.lang AND b.lemma_key = k(l.lemma) AND (b.upos = l.upos OR l.upos = 'X')
                    GROUP BY 1)
        SELECT avg((len(list_intersect(a.syn, b.syn)) > 0)::INT), count(*)
        FROM t JOIN lx a ON a.lexeme_id = t.lexeme_a JOIN lx b ON b.lexeme_id = t.lexeme_b""".format(
        syn=q(syn), ti=q(TI), lex=q(lex)), [rnd]).fetchone()
    return (c[0] or 0.0, c[1], t[0] or 0.0, t[1])


def rollback(db, first):
    """accepted -> false for everything rounds >= first added (kept as candidates, flagged rolled_back)."""
    for path, extra in ((CL, ""), (TI, ", NULL::VARCHAR AS accepted_by")):
        cols = {r[0] for r in db.execute("DESCRIBE SELECT * FROM read_parquet({})".format(q(path))).fetchall()}
        excl = ["accepted"] + (["accepted_by"] if extra else []) + (["rolled_back"] if "rolled_back" in cols else [])
        keep_by = "CASE WHEN round >= {f} AND accepted THEN NULL ELSE accepted_by END AS accepted_by".format(f=first) \
            if extra else ""
        db.execute("""COPY (SELECT * EXCLUDE ({ex}), accepted AND round < {f} AS accepted,
                                   coalesce({rb}, false) OR (accepted AND round >= {f}) AS rolled_back{kb}
                            FROM read_parquet({p})) TO {o} (FORMAT PARQUET, COMPRESSION ZSTD)""".format(
            ex=", ".join(excl), f=first, rb="rolled_back" if "rolled_back" in cols else "NULL",
            kb=(", " + keep_by) if keep_by else "", p=q(path), o=q(path + ".part")))
        os.replace(path + ".part", path)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--round", type=int)
    ap.add_argument("--min-new", type=int, default=2000, help="stop when a round adds fewer accepted links")
    ap.add_argument("--min-rounds", type=int, default=2, help="never stop on the count rule before this round")
    ap.add_argument("--gate", type=float, default=0.75, help="keep a round only if its BabelNet confirmed share is "
                                                             ">= gate x round 1's (0 = no precision gate)")
    ap.add_argument("--rollback-from", type=int, help="un-accept everything this round and later rounds added")
    a = ap.parse_args(argv)
    db = connect()
    if a.rollback_from:
        rollback(db, a.rollback_from)
        print("rolled back rounds >= {}".format(a.rollback_from), file=sys.stderr)
        return 0
    if not a.round:
        ap.error("--round or --rollback-from is required")
    r = a.round
    c_new, c_lex = db.execute("""SELECT count(*), count(DISTINCT lexeme_id) FILTER (WHERE first) FROM (
        SELECT lexeme_id, round, min(round) OVER (PARTITION BY lexeme_id) = round AS first
        FROM read_parquet({}) WHERE accepted) WHERE round = ?""".format(q(CL)), [r]).fetchone()
    t_new = db.execute("SELECT count(*) FROM read_parquet({}) WHERE accepted AND round = ?".format(q(TI)),
                       [r]).fetchone()[0]
    t_lex = db.execute("""WITH x AS (SELECT lexeme_a AS l, round FROM read_parquet({p}) WHERE accepted
                                     UNION ALL SELECT lexeme_b, round FROM read_parquet({p}) WHERE accepted),
                               f AS (SELECT l, min(round) AS r FROM x GROUP BY 1)
                          SELECT count(*) FROM f WHERE r = ?""".format(p=q(TI)), [r]).fetchone()[0]
    by = db.execute("""SELECT accepted_by, count(*) FROM read_parquet({}) WHERE accepted AND round = ?
                       GROUP BY 1 ORDER BY 2 DESC""".format(q(TI)), [r]).fetchall() if t_new else []
    decision, code = "continue", 0
    prec = rates(db, r) if a.gate > 0 else None
    base = rates(db, 1) if (prec and r > 1) else None
    if prec and base:
        low = [name for name, (p, n, p1, n1) in (("concepts", (prec[0], prec[1], base[0], base[1])),
                                                  ("translations", (prec[2], prec[3], base[2], base[3])))
               if n >= 300 and n1 >= 300 and p < a.gate * p1]
        if low:
            rollback(db, r)
            decision, code = "rolled back: {} below {:.0%} of round 1".format(" and ".join(low), a.gate), STOP
    if code == 0 and r >= a.min_rounds and c_new + t_new < a.min_new:
        decision, code = "stop: fewer than {:,} new links".format(a.min_new), STOP
    c_all = db.execute("SELECT count(*) FROM read_parquet({}) WHERE accepted".format(q(CL))).fetchone()[0]
    t_all = db.execute("SELECT count(*) FROM read_parquet({}) WHERE accepted".format(q(TI))).fetchone()[0]
    path = os.path.join(MERGED, "ROUNDS.md")
    if r == 1 or not os.path.exists(path):
        with open(path, "w", encoding="utf-8") as fh:
            fh.write("# Inference rounds (steps 2-4)\n\n"
                     "Rules: a round is rolled back when its BabelNet confirmed share (evaluation only) falls below "
                     "{:.0%} of round 1's; after round >= {}, the loop stops when a round adds fewer than {:,} accepted "
                     "links. Totals are after the decision.\n\n"
                     "| round | finished | new concept links | lexemes with a first concept | BabelNet: concepts "
                     "| new translations | lexemes with a first inferred translation | BabelNet: translations "
                     "| new translations by reason | total concept links | total inferred translations | decision |\n"
                     "|---:|---|---:|---:|---:|---:|---:|---:|---|---:|---:|---|\n".format(a.gate, a.min_rounds,
                                                                                          a.min_new))
    fmt = lambda p, n: "{:.1%} of {:,}".format(p, n) if prec else "-"
    with open(path, "a", encoding="utf-8") as fh:
        fh.write("| {} | {} | {:,} | {:,} | {} | {:,} | {:,} | {} | {} | {:,} | {:,} | {} |\n".format(
            r, time.strftime("%Y-%m-%d %H:%M"), c_new, c_lex, fmt(prec[0], prec[1]) if prec else "-", t_new, t_lex,
            fmt(prec[2], prec[3]) if prec else "-", ", ".join("{} {:,}".format(k, v) for k, v in by),
            c_all, t_all, decision))
    print("round {}: +{:,} concept links, +{:,} translations{} -> {}".format(
        r, c_new, t_new, " (BabelNet {:.1%} / {:.1%})".format(prec[0], prec[2]) if prec else "", decision),
        file=sys.stderr)
    return code


if __name__ == "__main__":
    sys.exit(main())
