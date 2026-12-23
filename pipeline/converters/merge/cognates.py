"""Stage 4, step 4: cognate evidence with learned sound correspondences.

    python3 -m converters.merge.cognates     # updates data/merged/translations_inferred.parquet + COGNATES.md

Raw spelling similarity (step 3, cts_sim) misses regular sound changes: Chuvash р ~ common Turkic з (хӗр / qız),
Sakha с ~ ş/s, Tuvan/Khakas ч ~ ş ... This step learns, for every pair of Turkic languages, which CTS letters
correspond, and scores candidate pairs with a weighted edit distance:

  training   pairs of forms known to be related: the same cognate set (StarLing, CogNet) and existing translations
             whose CTS spellings are already fairly close (raw similarity >= 0.4: likely cognates, including those
             with regular changes). Each pair is aligned with plain Levenshtein; aligned letter pairs are counted.
  model      p(y | x) per language pair (x in the first language, '-' = gap), add-0.1 smoothing; a pair of
             languages with < 3,000 aligned letters backs off to its rarer language against all others.
             substitution cost(x, y) = 1 - p(y | x) / max_z p(z | x): a regular correspondence costs ~0.
  cog_sim    1 - weighted distance / length of the longer word (0 .. 1), for candidates of step 3 that have a
             pivot or a concept and a raw similarity below 0.75 (the similar ones are already accepted).

Acceptance is widened (calibrated against BabelNet: python3 -m evaluation.babelnet step3, 10 Dec 2026):
  accepted_by 'cognate' when cog_sim >= --min-cog (default 0.75) and the pair shares a concept: 50-61% confirmed.
  Without a concept: 29-34% even with pivots in 3+ languages, below curated Apertium pairs (40%): candidates.
"""
import argparse
import collections
import os
import shutil
import sys
import time

from .build import MERGED, q

GAP = "-"


def align(a, b):
    """Plain Levenshtein alignment -> list of (x, y) letter pairs ('-' for a gap)."""
    n, m = len(a), len(b)
    d = [[0] * (m + 1) for _ in range(n + 1)]
    for i in range(n + 1):
        d[i][0] = i
    for j in range(m + 1):
        d[0][j] = j
    for i in range(1, n + 1):
        ai = a[i - 1]
        row, prev = d[i], d[i - 1]
        for j in range(1, m + 1):
            row[j] = min(prev[j] + 1, row[j - 1] + 1, prev[j - 1] + (ai != b[j - 1]))
    out = []
    i, j = n, m
    while i > 0 or j > 0:
        if i > 0 and j > 0 and d[i][j] == d[i - 1][j - 1] + (a[i - 1] != b[j - 1]):
            out.append((a[i - 1], b[j - 1]))
            i, j = i - 1, j - 1
        elif i > 0 and d[i][j] == d[i - 1][j] + 1:
            out.append((a[i - 1], GAP))
            i -= 1
        else:
            out.append((GAP, b[j - 1]))
            j -= 1
    return out


def raw_sim(a, b):
    if not a or not b:
        return 0.0
    n, m = len(a), len(b)
    prev = list(range(m + 1))
    for i in range(1, n + 1):
        cur = [i] + [0] * m
        for j in range(1, m + 1):
            cur[j] = min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (a[i - 1] != b[j - 1]))
        prev = cur
    return 1 - prev[m] / max(n, m)


class Costs:
    """cost(x, y) from aligned-letter counts: 1 - p(y|x) / max_z p(z|x)."""
    def __init__(self, counts, alpha=0.1):
        by_x = collections.defaultdict(dict)
        for (x, y), c in counts.items():
            by_x[x][y] = c
        self.cost = {}
        for x, ys in by_x.items():
            best = max(ys.values())
            for y, c in ys.items():
                self.cost[(x, y)] = round(1 - (c + alpha) / (best + alpha), 4)

    def get(self, x, y):
        c = self.cost.get((x, y))
        if c is None:
            return 0.0 if x == y else 1.0
        return c


def weighted_sim(a, b, costs):
    n, m = len(a), len(b)
    if not n or not m:
        return 0.0
    get = costs.get
    prev = [0.0] * (m + 1)
    for j in range(1, m + 1):
        prev[j] = prev[j - 1] + get(GAP, b[j - 1])
    for i in range(1, n + 1):
        ai = a[i - 1]
        cur = [prev[0] + get(ai, GAP)] + [0.0] * m
        dcost = get(ai, GAP)
        for j in range(1, m + 1):
            bj = b[j - 1]
            cur[j] = min(prev[j] + dcost, cur[j - 1] + get(GAP, bj), prev[j - 1] + get(ai, bj))
        prev = cur
    return max(0.0, 1 - prev[m] / max(n, m))


class Flip:
    def __init__(self, costs):
        self.c = costs

    def get(self, x, y):
        return self.c.get(y, x)


class CognateScorer:
    def __init__(self, memory, threads, min_cog, min_letters):
        import duckdb
        self.db = duckdb.connect()
        self.db.execute("SET memory_limit='{}'".format(memory))
        self.db.execute("SET threads={}".format(threads))
        self.tmp = os.path.join(MERGED, "_duckdb_tmp_cognates")
        os.makedirs(self.tmp, exist_ok=True)
        self.db.execute("SET temp_directory={}".format(q(self.tmp)))
        self.db.execute("SET preserve_insertion_order=false")
        self.min_cog, self.min_letters = min_cog, min_letters
        self.t0 = time.time()
        for t in ("lexemes", "translations", "cognates", "translations_inferred"):
            p = os.path.join(MERGED, t + ".parquet")
            if not os.path.exists(p):
                sys.exit("missing {}: run steps 0-3 first".format(p))
            self.db.execute("CREATE VIEW {} AS SELECT * FROM read_parquet({})".format(t, q(p)))
        from ..common.translit import TURKIC
        self.turkic = {l for l in TURKIC if not l.endswith("-pro")}

    def log(self, msg):
        print("  {} ({:.0f} s)".format(msg, time.time() - self.t0), file=sys.stderr, flush=True)

    # ------------------------------------------------------------------------------------------- training
    def training_pairs(self):
        langs = sorted(self.turkic)
        self.db.execute("CREATE TABLE turkic AS SELECT unnest(?::VARCHAR[]) AS lang", [langs])
        self.db.execute("""CREATE TABLE lx AS SELECT lexeme_id, lang, lower(coalesce(nullif(cts, ''), '')) AS c
                           FROM lexemes WHERE lang IN (SELECT lang FROM turkic) AND coalesce(cts, '') <> ''""")
        rows = self.db.execute("""
            WITH cg AS (SELECT DISTINCT set_id, lang, lower(coalesce(nullif(cts, ''), form)) AS c FROM cognates
                        WHERE lang IN (SELECT lang FROM turkic) AND coalesce(form, '') <> ''),
                 s AS (SELECT set_id FROM cg GROUP BY 1 HAVING count(*) <= 60)
            SELECT a.lang, a.c, b.lang, b.c, 'set' FROM cg a JOIN cg b USING (set_id)
            WHERE a.lang < b.lang AND set_id IN (SELECT set_id FROM s)
            UNION ALL
            SELECT la.lang, la.c, lb.lang, lb.c, 'tr' FROM translations t
            JOIN lx la ON la.lexeme_id = t.lexeme_a JOIN lx lb ON lb.lexeme_id = t.lexeme_b
            WHERE la.lang <> lb.lang""").fetchall()
        self.log("training candidates: {:,}".format(len(rows)))
        pairs = collections.defaultdict(collections.Counter)    # (la, lb) sorted -> letter pair counts
        n_used = collections.Counter()
        for la, a, lb, b, kind in rows:
            a, b = a.replace(" ", ""), b.replace(" ", "")
            if not a or not b or len(a) > 20 or len(b) > 20:
                continue
            if kind == "tr" and raw_sim(a, b) < 0.4:
                continue
            if la > lb:
                la, lb, a, b = lb, la, b, a
            pairs[(la, lb)].update(align(a, b))
            n_used[(la, lb)] += 1
        self.pair_counts, self.n_used = pairs, n_used
        pooled = collections.defaultdict(collections.Counter)    # lang -> counts with that language's letter first
        for (la, lb), cnt in pairs.items():
            for (x, y), c in cnt.items():
                pooled[la][(x, y)] += c
                pooled[lb][(y, x)] += c
        self.pooled = pooled
        self.models = {k: Costs(v) for k, v in pairs.items() if sum(v.values()) >= self.min_letters}
        self.pooled_models = {k: Costs(v) for k, v in pooled.items() if sum(v.values()) >= self.min_letters}
        self.log("models: {} language pairs, {} pooled languages, from {:,} training pairs".format(
            len(self.models), len(self.pooled_models), sum(n_used.values())))

    def costs_for(self, la, lb):
        """costs with la's letters as x; None -> plain edit distance"""
        if la < lb and (la, lb) in self.models:
            return self.models[(la, lb)]
        if lb < la and (lb, la) in self.models:
            return Flip(self.models[(lb, la)])
        na, nb = sum(self.pooled.get(la, {}).values()), sum(self.pooled.get(lb, {}).values())
        if la in self.pooled_models and (na <= nb or lb not in self.pooled_models):
            return self.pooled_models[la]
        if lb in self.pooled_models:
            return Flip(self.pooled_models[lb])
        return None

    # ------------------------------------------------------------------------------------------- scoring
    def score(self):
        import pyarrow as pa
        import pyarrow.parquet as pq
        cur = self.db.execute("""
            SELECT t.lexeme_a, t.lexeme_b, t.lang_a, t.lang_b, la.c, lb.c FROM translations_inferred t
            JOIN lx la ON la.lexeme_id = t.lexeme_a JOIN lx lb ON lb.lexeme_id = t.lexeme_b
            WHERE coalesce(t.cts_sim, 0) < 0.75 AND (t.n_concepts > 0 OR t.n_pivot_langs >= 1)""")
        out = os.path.join(self.tmp, "cog.parquet")
        writer = None
        n = 0
        cache = {}
        while True:
            batch = cur.fetchmany(200_000)
            if not batch:
                break
            A, B, S = [], [], []
            for a_id, b_id, la, lb, a, b in batch:
                a, b = a.replace(" ", ""), b.replace(" ", "")
                key = (la, lb)
                c = cache.get(key)
                if c is None:
                    c = cache[key] = self.costs_for(la, lb) or False
                s = weighted_sim(a, b, c) if c else raw_sim(a, b)
                A.append(a_id)
                B.append(b_id)
                S.append(round(s, 3))
            t = pa.table({"lexeme_a": A, "lexeme_b": B, "cog_sim": S})
            if writer is None:
                writer = pq.ParquetWriter(out, t.schema)
            writer.write_table(t)
            n += len(batch)
            self.log("scored {:,} pairs".format(n))
        if writer:
            writer.close()
        self.db.execute("CREATE TABLE cog AS SELECT * FROM read_parquet({})".format(q(out)) if writer else
                        "CREATE TABLE cog(lexeme_a VARCHAR, lexeme_b VARCHAR, cog_sim DOUBLE)")

    def write(self):
        path = os.path.join(MERGED, "translations_inferred.parquet")
        self.db.execute("""CREATE TABLE ti AS
            SELECT t.* EXCLUDE (accepted{x}), {c} AS cog_sim{b} FROM translations_inferred t
            LEFT JOIN cog c USING (lexeme_a, lexeme_b)""".format(
            x=", cog_sim, accepted_by" if "cog_sim" in self.cols() else "",
            # a link of the release (round 0) keeps its value
            c="CASE WHEN t.round = 0 THEN coalesce(t.cog_sim, c.cog_sim, t.cts_sim) ELSE coalesce(c.cog_sim, t.cog_sim, t.cts_sim) END"
              if "cog_sim" in self.cols() else "coalesce(c.cog_sim, t.cts_sim)",
            b=", t.accepted_by AS accepted_before" if "accepted_by" in self.cols() else ", NULL::VARCHAR AS accepted_before"))
        rb = "coalesce(rolled_back, false)" if "rolled_back" in self.cols() else "false"
        self.db.execute("""CREATE TABLE ti2 AS SELECT *,
            CASE WHEN {rb} THEN NULL                         -- a round rolled back by the precision gate
                 WHEN round = 0 THEN accepted_before             -- a link of the release that this build started from
                 WHEN coalesce(cts_sim, 0) >= 0.75 THEN 'spelling'
                 WHEN coalesce(cts_sim, 0) >= 0.5 AND n_concepts > 0 AND n_pivot_langs >= 1 THEN 'spelling+concept'
                 WHEN n_concepts > 0 AND n_pivot_langs >= 4 THEN 'concept'
                 WHEN coalesce(cog_sim, 0) >= {m} AND n_concepts > 0 THEN 'cognate'
            END AS accepted_by FROM ti""".format(m=self.min_cog, rb=rb))
        self.db.execute("CREATE TABLE ti3 AS SELECT * EXCLUDE (accepted_before), accepted_by IS NOT NULL AS accepted FROM ti2")
        self.db.execute("COPY ti3 TO {} (FORMAT PARQUET, COMPRESSION ZSTD)".format(q(path + ".part")))
        os.replace(path + ".part", path)
        self.log("written")

    def cols(self):
        return {r[0] for r in self.db.execute("DESCRIBE translations_inferred").fetchall()}

    def report(self):
        path = os.path.join(MERGED, "translations_inferred.parquet")
        self.db.execute("CREATE VIEW out AS SELECT * FROM read_parquet({})".format(q(path)))
        L = ["# Step 4: cognates with learned sound correspondences (rounds so far: {})".format(
                 self.db.execute("SELECT max(round) FROM out").fetchone()[0]), "",
             "_{} in {:.1f} min; cognate acceptance: cog_sim >= {}_".format(
                 time.strftime("%Y-%m-%d %H:%M"), (time.time() - self.t0) / 60, self.min_cog), "",
             "## Accepted pairs by reason", "", "| reason | pairs |", "|---|---:|"]
        for r in self.db.execute("SELECT coalesce(accepted_by, '(candidate)'), count(*) FROM out GROUP BY 1 "
                                 "ORDER BY 2 DESC").fetchall():
            L.append("| {} | {:,} |".format(*r))
        L += ["", "## Learned correspondences (most frequent non-identical, selected language pairs)", ""]
        for pair in (("chv", "tur"), ("chv", "kaz"), ("sah", "tur"), ("kaz", "tur"), ("kir", "tyv"), ("kjh", "kaz")):
            cnt = self.pair_counts.get(tuple(sorted(pair)))
            if not cnt:
                continue
            top = [(x, y, c) for (x, y), c in cnt.most_common() if x != y and GAP not in (x, y)][:10]
            L.append("- {}-{} ({:,} training pairs): ".format(*sorted(pair), self.n_used[tuple(sorted(pair))]) +
                     ", ".join("{}:{} ({})".format(x, y, c) for x, y, c in top))
        L += ["", "## Newly accepted as cognates, per language", "", "| lang | pairs |", "|---|---:|"]
        for r in self.db.execute("""WITH x AS (SELECT lang_a AS l FROM out WHERE accepted_by = 'cognate'
                                               UNION ALL SELECT lang_b FROM out WHERE accepted_by = 'cognate')
                                    SELECT l, count(*) FROM x GROUP BY 1 ORDER BY 2 DESC""").fetchall():
            L.append("| {} | {:,} |".format(*r))
        L += ["", "## Examples (cognate)", ""]
        for r in self.db.execute("""SELECT o.lexeme_a, o.lexeme_b, o.cts_sim, o.cog_sim FROM out o
                                    WHERE accepted_by = 'cognate' AND (lang_a IN ('chv', 'sah', 'tyv', 'kjh')
                                          OR lang_b IN ('chv', 'sah', 'tyv', 'kjh'))
                                    ORDER BY hash(lexeme_a || lexeme_b) LIMIT 25""").fetchall():
            L.append("- `{}` = `{}` (raw {}, learned {})".format(*r))
        with open(os.path.join(MERGED, "COGNATES.md"), "w", encoding="utf-8") as fh:
            fh.write("\n".join(L) + "\n")
        print("report: " + os.path.join(MERGED, "COGNATES.md"), file=sys.stderr)

    def run(self):
        self.training_pairs()
        self.score()
        self.write()
        self.report()


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--memory", default="6GB")
    ap.add_argument("--threads", type=int, default=4)
    ap.add_argument("--min-cog", type=float, default=0.75)
    ap.add_argument("--min-letters", type=int, default=3000, help="aligned letters needed for a language-pair model")
    a = ap.parse_args(argv)
    cs = CognateScorer(a.memory, a.threads, a.min_cog, a.min_letters)
    try:
        cs.run()
    finally:
        shutil.rmtree(cs.tmp, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
