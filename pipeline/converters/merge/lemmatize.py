"""Stage 4 / step 1: map inflected word forms to lexemes (lemmas); turn corpus word pairs into lexeme-level evidence.

    python3 -m converters.merge.lemmatize                       # after converters.merge.build
    python3 -m converters.merge.lemmatize --min-suffix-count 20

Inputs (data/merged/): lexemes, forms, corpus_pairs, attestations, translations (step 0, never modified)
Outputs (data/merged/):
  form_lemma           (lang, word, lexeme_id, method, n_candidates): every resolved word form
                       method: 'lemma' (the word is a lexeme key), 'form' (listed as a form of the lexeme in a source:
                       UniMorph, Wiktionary, Apertium, OpenCorpora, enedilim ...), 'suffix' (lexeme key + a suffix
                       string seen in the forms table of that language), 'alternation' (the same, with the final
                       consonant alternation seen in that language's forms, e.g. tur kitap -> kitabı, kaz кітап -> кітабы);
                       the same four methods in CTS spelling ('lemma-cts', 'form-cts', 'suffix-cts', 'alternation-cts')
                       so a Latin corpus word finds a Cyrillic dictionary entry (Karakalpak, Uzbek, Crimean Tatar);
                       English: rule-based plural/past/-ing/comparative candidates checked against English lexemes
  translations_corpus  lexeme pairs supported by corpus alignments / parallel short pairs:
                       corpus_count (aligned occurrences, split evenly over ambiguous lemmas), n_corpus_rows, max_dice,
                       in_dictionary (the pair is already in step-0 translations), evidence, layer
  corpus_pairs_open    corpus pairs that still have a side without a lexeme (phrases, unknown words)
  lexeme_freq          (lexeme_id, freq, n_forms, n_sources): corpus/word-list frequency summed over the lexeme's forms
  lexeme_links         verb citation forms: infinitive lexeme (dictionaries, Wiktionary: kaz оқу, tur görmek) <->
                       stem lexeme (Apertium, StarLing: kaz оқ, tur gör), relation 'verb-citation-form'; later steps
                       treat linked lexemes as one verb
  LEMMATIZE.md         coverage per language (word types and tokens resolved, by method), new vs confirming edges

Suffix stripping is data-driven: the suffix inventory of a language is the set of endings that turn a lexeme key into
one of its listed forms in the forms table (kept if seen >= --min-suffix-count times), so it follows each language's
own vowel harmony without hand-written rules. It is used only for Turkic languages and only for single words;
the longest stem wins; stems have at least 2 letters, and the ending is at most 4 letters or the
stem length + 2 (су + лар is allowed, су + далар is not).
"""
import argparse
import collections
import os
import shutil
import sys
import time

from ..common.translit import TURKIC
from .build import MERGED, q


def strip_lemma(word, keys, suffixes, alternations, min_stem=2):
    """Find (stem_key, method) for an inflected word.

    keys          set of lexeme keys of the language
    suffixes      set of suffix strings of the language ('' not included)
    alternations  dict: surface final letter of the stem -> set of (lemma final letter, suffix) pairs,
                  e.g. 'б' -> {('п', 'ы')} for кітап -> кітабы
    Longest stem first; returns None if nothing matches."""
    n = len(word)
    for i in range(n - 1, min_stem - 1, -1):
        stem, tail = word[:i], word[i:]
        if len(tail) > max(4, i + 2):          # a short stem may carry only a short ending (су+лар, not су+далар)
            continue
        if stem in keys and tail in suffixes:
            return stem, "suffix"
        # alternation: the stem's last letter in the word differs from the lemma's last letter
        for lemma_end, sfx in alternations.get(word[i - 1], ()):
            if sfx == tail:
                cand = word[:i - 1] + lemma_end
                if cand in keys:
                    return cand, "alternation"
    return None


def english_candidates(w):
    """Possible lemmas of an inflected English word (plural, past, -ing, comparative); the caller keeps the first
    one that is an English lexeme."""
    c = []
    if w.endswith("'s"):
        w = w[:-2]
        c.append(w)
    if w.endswith("ies") and len(w) > 4:
        c.append(w[:-3] + "y")
    if w.endswith("es") and len(w) > 3:
        c.append(w[:-2])
    if w.endswith("s") and not w.endswith("ss") and len(w) > 3:
        c.append(w[:-1])
    if w.endswith("ied") and len(w) > 4:
        c.append(w[:-3] + "y")
    if w.endswith("ed") and len(w) > 4:
        c += [w[:-2], w[:-1]]
        if len(w) > 5 and w[-3] == w[-4]:
            c.append(w[:-3])                       # stopped -> stop
    if w.endswith("ing") and len(w) > 5:
        c += [w[:-3], w[:-3] + "e"]
        if w[-4] == w[-5]:
            c.append(w[:-4])                       # running -> run
    for sfx in ("est", "er"):
        if w.endswith(sfx) and len(w) > len(sfx) + 2:
            c += [w[:-len(sfx)], w[:-len(sfx)] + "e"]
            if w.endswith("i" + sfx):
                c.append(w[:-len(sfx) - 1] + "y")  # happier -> happy
    return c


class Lemmatizer:
    def __init__(self, memory, threads, min_suffix_count):
        import duckdb
        self.db = duckdb.connect()
        self.db.execute("SET memory_limit='{}'".format(memory))
        self.db.execute("SET threads={}".format(threads))
        self.tmp = os.path.join(MERGED, "_duckdb_tmp_lem")
        os.makedirs(self.tmp, exist_ok=True)
        self.db.execute("SET temp_directory={}".format(q(self.tmp)))
        self.db.execute("SET max_temp_directory_size='{}'".format(os.environ.get("TURKICLEX_TMP_MAX", "15GiB")))
        self.db.execute("SET preserve_insertion_order=false")
        self.min_suffix = min_suffix_count
        self.t0 = time.time()
        self.base_freq = os.path.join(MERGED, "base_freq.parquet")       # frequencies of the release a build started from
        for t in ("lexemes", "forms", "corpus_pairs", "attestations", "translations"):
            p = os.path.join(MERGED, t + ".parquet")
            if not os.path.exists(p):
                sys.exit("missing {}: run python3 -m converters.merge.build first".format(p))
            self.db.execute("CREATE VIEW {} AS SELECT * FROM read_parquet({})".format(t, q(p)))
        self.db.execute("CREATE OR REPLACE MACRO lrank(l) AS CASE l WHEN 'cc0' THEN 0 WHEN 'core' THEN 1 "
                        "WHEN 'gpl' THEN 2 WHEN 'nc' THEN 3 ELSE 4 END")
        self.db.execute("CREATE OR REPLACE MACRO lname(r) AS ['cc0','core','gpl','nc','eval'][r + 1]")

    def sql(self, s, label=None):
        t = time.time()
        r = self.db.execute(s)
        if label:
            print("  {} ({:.1f} s)".format(label, time.time() - t), file=sys.stderr, flush=True)
        return r

    # --------------------------------------------------------------------------------------------- index
    def index(self):
        self.sql("""CREATE OR REPLACE TABLE idx AS
            SELECT lang, key AS w, lexeme_id, 'lemma' AS method FROM lexemes
            WHERE key NOT LIKE 'cts:%' AND key NOT LIKE 'norm:%'
            UNION
            SELECT split_part(lexeme_id, ':', 1) AS lang, form_norm AS w, lexeme_id, 'form' AS method FROM forms
            WHERE coalesce(form_norm, '') <> ''""", "index: lemmas + listed forms")
        # one method per (lang, w, lexeme): a lemma match beats a form match
        self.sql("""CREATE OR REPLACE TABLE idx1 AS
            SELECT lang, w, lexeme_id, min(method) AS method FROM idx GROUP BY 1, 2, 3""")
        self.sql("DROP TABLE idx")

    def words_to_resolve(self):
        self.db.execute("CREATE OR REPLACE MACRO ckey(c) AS lower(replace(replace(c, 'İ', 'i'), 'I', 'ı'))")
        self.sql("""CREATE OR REPLACE TABLE want AS
            SELECT lang, w, any_value(c) AS c FROM (
                SELECT src_lang AS lang, src_lemma_norm AS w, ckey(src_lemma_cts) AS c FROM corpus_pairs
                WHERE src_lexeme = ''
                UNION ALL SELECT tgt_lang, tgt_lemma_norm, ckey(tgt_lemma_cts) FROM corpus_pairs WHERE tgt_lexeme = ''
                UNION ALL SELECT lang, key, ckey(cts) FROM attestations
                      WHERE lexeme_id IS NULL AND key NOT LIKE 'cts:%' AND key NOT LIKE 'norm:%')
            WHERE coalesce(w, '') <> '' GROUP BY lang, w""", "words to resolve")

    def exact(self):
        self.sql("""CREATE OR REPLACE TABLE res_native AS
            SELECT w.lang, w.w AS word, i.lexeme_id, i.method FROM want w JOIN idx1 i ON i.lang = w.lang AND i.w = w.w""",
                 "exact lookups")
        # the same in CTS spelling, so a Latin corpus word finds a Cyrillic dictionary entry (kaa, uzb, crh, kaz ...)
        self.sql("""CREATE OR REPLACE TABLE idx_cts AS
            SELECT lang, w, lexeme_id, min(method) AS method FROM (
                SELECT lang, ckey(cts) AS w, lexeme_id, 'lemma-cts' AS method FROM lexemes
                WHERE coalesce(cts, '') <> '' AND upos <> 'PROPN'
                UNION ALL
                SELECT split_part(lexeme_id, ':', 1), ckey(cts), lexeme_id, 'form-cts' FROM forms
                WHERE coalesce(cts, '') <> '')
            GROUP BY 1, 2, 3""")
        self.sql("""CREATE OR REPLACE TABLE res_exact AS
            SELECT * FROM res_native
            UNION ALL
            SELECT w.lang, w.w, i.lexeme_id, i.method FROM want w
            JOIN idx_cts i ON i.lang = w.lang AND i.w = w.c
            WHERE coalesce(w.c, '') <> '' AND NOT EXISTS (
                SELECT 1 FROM res_native r WHERE r.lang = w.lang AND r.word = w.w)""", "exact lookups (CTS)")

    # --------------------------------------------------------------------------------------------- suffixes
    def _learn(self, key_expr, form_expr, key_filter):
        langs = sorted(TURKIC)
        lang_list = ", ".join("'{}'".format(l) for l in langs)
        rows = self.db.execute("""
            WITH p AS (SELECT split_part(f.lexeme_id, ':', 1) AS lang, {k} AS key, {f} AS form
                       FROM forms f JOIN lexemes l USING (lexeme_id)
                       WHERE l.lang IN ({ll}) AND {kf}),
                 p2 AS (SELECT * FROM p WHERE length(key) >= 2 AND form <> key AND position(' ' IN form) = 0)
            SELECT lang, 's' AS kind, substr(form, length(key) + 1) AS tail, '' AS a, '' AS b, count(*) AS n
            FROM p2 WHERE starts_with(form, key) GROUP BY 1, 2, 3, 4, 5 HAVING count(*) >= {m}
            UNION ALL
            SELECT lang, 'a', substr(form, length(key) + 1), right(key, 1), substr(form, length(key), 1), count(*)
            FROM p2 WHERE NOT starts_with(form, key) AND length(form) > length(key)
                 AND substr(form, 1, length(key) - 1) = substr(key, 1, length(key) - 1)
            GROUP BY 1, 2, 3, 4, 5 HAVING count(*) >= {m}""".format(
            k=key_expr, f=form_expr, kf=key_filter, ll=lang_list, m=self.min_suffix)).fetchall()
        suffixes = collections.defaultdict(set)
        alternations = collections.defaultdict(lambda: collections.defaultdict(set))
        for lang, kind, tail, a, b, n in rows:
            if kind == "s" and tail and len(tail) <= 12:
                suffixes[lang].add(tail)
            elif kind == "a" and a and b and a != b:
                alternations[lang][b].add((a, tail))
        return suffixes, alternations

    def learn_suffixes(self):
        # endings are learned only from forms that sources list (never from forms this step resolved)
        self.suffixes, self.alternations = self._learn(
            "l.key", "f.form_norm", "l.key NOT LIKE 'cts:%' AND l.key NOT LIKE 'norm:%'")
        self.suffixes_cts, self.alternations_cts = self._learn(
            "ckey(l.cts)", "ckey(f.cts)", "coalesce(l.cts, '') <> '' AND coalesce(f.cts, '') <> ''")
        self.suffix_stats = {l: (len(self.suffixes[l]), sum(len(v) for v in self.alternations[l].values()),
                                 len(self.suffixes_cts[l]))
                             for l in set(self.suffixes) | set(self.alternations) | set(self.suffixes_cts)}
        print("  suffix inventories: " + ", ".join("{} {}".format(l, n) for l, (n, _, _) in sorted(
            self.suffix_stats.items(), key=lambda kv: -kv[1][0])[:12]), file=sys.stderr)

    def strip(self):
        t = time.time()
        recs = []
        langs = sorted(set(self.suffixes) | set(self.suffixes_cts))
        for lang in langs:
            todo = self.db.execute("""
                SELECT w.w, w.c FROM want w ANTI JOIN res_exact r ON r.lang = w.lang AND r.word = w.w
                WHERE w.lang = ? AND position(' ' IN w.w) = 0 AND length(w.w) >= 4""", [lang]).fetchall()
            if not todo:
                continue
            keys = {r[0] for r in self.db.execute(
                "SELECT DISTINCT key FROM lexemes WHERE lang = ? AND key NOT LIKE 'cts:%' AND key NOT LIKE 'norm:%' "
                "AND upos <> 'PROPN'", [lang]).fetchall()}
            ckeys = {r[0] for r in self.db.execute(
                "SELECT DISTINCT ckey(cts) FROM lexemes WHERE lang = ? AND coalesce(cts, '') <> '' AND upos <> 'PROPN'",
                [lang]).fetchall()}
            sfx, alt = self.suffixes.get(lang, set()), self.alternations.get(lang, {})
            sfx_c, alt_c = self.suffixes_cts.get(lang, set()), self.alternations_cts.get(lang, {})
            for w, c in todo:
                hit = strip_lemma(w, keys, sfx, alt) if sfx else None
                if hit:
                    recs.append((lang, w, hit[0], hit[1], "key"))
                    continue
                if c and sfx_c:
                    hit = strip_lemma(c, ckeys, sfx_c, alt_c)
                    if hit:
                        recs.append((lang, w, hit[0], hit[1] + "-cts", "cts"))
        # English: rule-based candidates checked against English lexemes
        en_keys = {r[0] for r in self.db.execute("SELECT DISTINCT key FROM lexemes WHERE lang = 'en' "
                                                 "AND upos <> 'PROPN'").fetchall()}
        for (w,) in self.db.execute("""SELECT w.w FROM want w ANTI JOIN res_exact r ON r.lang = w.lang AND r.word = w.w
                                       WHERE w.lang = 'en' AND position(' ' IN w.w) = 0""").fetchall():
            for cand in english_candidates(w):
                if cand in en_keys:
                    recs.append(("en", w, cand, "suffix", "key"))
                    break
        self.sql("CREATE OR REPLACE TABLE stripped(lang VARCHAR, word VARCHAR, stem VARCHAR, method VARCHAR, "
                 "space VARCHAR)")
        if recs:
            self.db.executemany("INSERT INTO stripped VALUES (?, ?, ?, ?, ?)", recs)
        self.sql("""CREATE OR REPLACE TABLE res_strip AS
            SELECT s.lang, s.word, l.lexeme_id, s.method FROM stripped s
            JOIN lexemes l ON l.lang = s.lang AND l.upos <> 'PROPN'
                 AND ((s.space = 'key' AND l.key = s.stem) OR (s.space = 'cts' AND ckey(l.cts) = s.stem))""")
        print("  suffix stripping: {:,} words ({:.1f} s)".format(len(recs), time.time() - t), file=sys.stderr)

    # --------------------------------------------------------------------------------------------- verbs
    # Infinitive (citation form of dictionaries and Wiktionary) -> verb stem (Apertium, StarLing, Old Turkic).
    # A link is made only when both are VERB lexemes of the same language.
    VERB_INFINITIVE = [
        ("tur", "(mak|mek)$"), ("aze", "(maq|mək)$"), ("tuk", "(mak|mek)$"), ("gag", "(maa|mää|mak|mek)$"),
        ("crh", "(maq|mek)$"), ("uzb", "(moq)$"), ("uig", "(ماق|مەك)$"), ("kum", "(макъ|мек|мак)$"),
        ("kaz", "(у|ю)$"), ("kaa", "(ıw|iw|w|ыў|иў|ў)$"), ("kir", "(уу|үү|оо|өө)$"), ("tat", "(у|ү)$"),
        ("bak", "(ыу|еү|у|ү)$"), ("nog", "(ыв|ув|юв|в)$"), ("krc", "(ыргъа|ирге|ргъа|рге)$"),
        ("kjh", "(арға|ерге|ырға|ірге|рға|рге)$"), ("alt", "(арга|ерге|ырга|ирге|рга|рге)$"),
        ("tyv", "(ар|ер|ыр|ир|ур|үр)$"),
    ]

    def verb_links(self):
        self.sql("CREATE OR REPLACE TABLE vrules(lang VARCHAR, rx VARCHAR)")
        self.db.executemany("INSERT INTO vrules VALUES (?, ?)", self.VERB_INFINITIVE)
        self.sql("""CREATE OR REPLACE TABLE lexeme_links AS
            WITH inf AS (
                SELECT l.lexeme_id, l.lang, l.key, regexp_replace(l.key, r.rx, '') AS stem
                FROM lexemes l JOIN vrules r USING (lang)
                WHERE l.upos = 'VERB' AND regexp_matches(l.key, r.rx))
            SELECT i.lexeme_id AS lexeme_a, s.lexeme_id AS lexeme_b, 'verb-citation-form' AS relation
            FROM inf i JOIN lexemes s ON s.lang = i.lang AND s.key = i.stem AND s.upos = 'VERB'
            WHERE length(i.stem) >= 1 AND i.stem <> i.key""", "verb infinitive <-> stem links")

    # --------------------------------------------------------------------------------------------- outputs
    def outputs(self):
        self.sql("""CREATE OR REPLACE TABLE form_lemma AS
            WITH r AS (SELECT * FROM res_exact UNION ALL SELECT * FROM res_strip)
            SELECT lang, word, lexeme_id, method, count(*) OVER (PARTITION BY lang, word) AS n_candidates FROM r""",
                 "form_lemma")
        # each corpus pair side -> its lexeme (already linked in step 0) or the candidates of its form
        self.sql("""CREATE OR REPLACE TABLE cp AS
            SELECT row_number() OVER () AS rid, * FROM corpus_pairs""")
        for side in ("src", "tgt"):
            self.sql("""CREATE OR REPLACE TABLE cp_{s} AS
                SELECT rid, {s}_lexeme AS lexeme_id, 1 AS k, 'linked' AS method FROM cp WHERE {s}_lexeme <> ''
                UNION ALL
                SELECT c.rid, f.lexeme_id, f.n_candidates, f.method FROM cp c
                JOIN form_lemma f ON f.lang = c.{s}_lang AND f.word = c.{s}_lemma_norm
                WHERE c.{s}_lexeme = ''""".format(s=side))
        self.sql("""CREATE OR REPLACE TABLE cp_pairs AS
            WITH x AS (
                SELECT c.rid, a.lexeme_id AS la, b.lexeme_id AS lb, a.k * b.k AS combos,
                       split_part(a.lexeme_id, '#', 2) = split_part(b.lexeme_id, '#', 2) AS same_pos,
                       c.count, c.max_dice, c.evidence, c.layer, c.n_sources
                FROM cp c JOIN cp_src a USING (rid) JOIN cp_tgt b USING (rid)
                WHERE a.lexeme_id <> b.lexeme_id),
            y AS (SELECT *, bool_or(same_pos) OVER (PARTITION BY rid) AS any_same,
                         count(*) FILTER (WHERE same_pos) OVER (PARTITION BY rid) AS n_same FROM x)
            SELECT rid, la, lb, count, max_dice, evidence, layer, n_sources,
                   1.0 / CASE WHEN any_same THEN n_same ELSE combos END AS weight
            FROM y WHERE same_pos OR NOT any_same""", "corpus pairs -> lexeme pairs")
        self.sql("""CREATE OR REPLACE TABLE translations_corpus AS
            WITH a AS (
                SELECT least(la, lb) AS lexeme_a, greatest(la, lb) AS lexeme_b,
                       sum(count * weight) AS corpus_count, count(*) AS n_corpus_rows, max(max_dice) AS max_dice,
                       max(n_sources) AS n_corpus_sources,
                       list_distinct(flatten(list(evidence))) AS evidence, lname(min(lrank(layer))) AS layer
                FROM cp_pairs GROUP BY 1, 2)
            SELECT a.*, t.lexeme_a IS NOT NULL AS in_dictionary
            FROM a LEFT JOIN translations t ON t.lexeme_a = a.lexeme_a AND t.lexeme_b = a.lexeme_b""",
                 "translations_corpus")
        self.sql("""CREATE OR REPLACE TABLE corpus_pairs_open AS
            SELECT c.* EXCLUDE (rid) FROM cp c ANTI JOIN (SELECT DISTINCT rid FROM cp_pairs) p USING (rid)""")
        self.sql("""CREATE OR REPLACE TABLE lexeme_freq AS
            WITH a AS (
                SELECT lexeme_id, freq, n_sources, 1 AS nf FROM attestations WHERE lexeme_id IS NOT NULL
                UNION ALL
                SELECT f.lexeme_id, a.freq / f.n_candidates, a.n_sources, 1
                FROM attestations a JOIN form_lemma f ON f.lang = a.lang AND f.word = a.key
                WHERE a.lexeme_id IS NULL {})
            SELECT lexeme_id, sum(freq) AS freq, sum(nf) AS n_forms, max(n_sources) AS n_sources
            FROM a GROUP BY lexeme_id""".format("" if not os.path.exists(self.base_freq) else
                "UNION ALL SELECT lexeme_id, freq, n_sources, n_forms FROM read_parquet({})".format(q(self.base_freq))), "lexeme_freq")

    OUT = ["form_lemma", "translations_corpus", "corpus_pairs_open", "lexeme_freq", "lexeme_links"]

    def write(self):
        for t in self.OUT:
            p = os.path.join(MERGED, t + ".parquet")
            self.sql("COPY {} TO {} (FORMAT PARQUET, COMPRESSION ZSTD)".format(t, q(p + ".part")), "write " + t)
            os.replace(p + ".part", p)

    def report(self):
        one = lambda s, *a: self.db.execute(s, list(a)).fetchone()
        L = ["# Step 1: word forms -> lexemes", "",
             "_{} in {:.1f} min; suffix inventories need >= {} occurrences in the forms table_".format(
                 time.strftime("%Y-%m-%d %H:%M"), (time.time() - self.t0) / 60, self.min_suffix), "",
             "## Totals", ""]
        for t in self.OUT:
            L.append("- {}: {:,} rows".format(t, one("SELECT count(*) FROM " + t)[0]))
        n_new, n_conf = one("SELECT count(*) FILTER (WHERE NOT in_dictionary), count(*) FILTER (WHERE in_dictionary) "
                            "FROM translations_corpus")
        L.append("- corpus edges confirming a dictionary/Wiktionary translation: {:,}; new edges: {:,}".format(
            n_conf, n_new))
        L += ["", "## Corpus words resolved per language", "",
              "| lang | word types to resolve | resolved | via lemma | via listed form | via suffix | via alternation "
              "| via CTS spelling | token share resolved |", "|---|---:|---:|---:|---:|---:|---:|---:|---:|"]
        rows = self.db.execute("""
            WITH r AS (SELECT lang, word, min(method) AS method FROM form_lemma GROUP BY 1, 2),
                 w AS (SELECT w.lang, w.w, r.method FROM want w LEFT JOIN r ON r.lang = w.lang AND r.word = w.w),
                 tok AS (SELECT a.lang, sum(a.freq) AS total,
                                sum(a.freq) FILTER (WHERE r.word IS NOT NULL OR a.lexeme_id IS NOT NULL) AS done
                         FROM attestations a LEFT JOIN r ON r.lang = a.lang AND r.word = a.key GROUP BY a.lang)
            SELECT w.lang, count(*), count(method), count(*) FILTER (WHERE method = 'lemma'),
                   count(*) FILTER (WHERE method = 'form'), count(*) FILTER (WHERE method = 'suffix'),
                   count(*) FILTER (WHERE method = 'alternation'), count(*) FILTER (WHERE method LIKE '%-cts'),
                   any_value(tok.done * 1.0 / nullif(tok.total, 0))
            FROM w LEFT JOIN tok USING (lang) GROUP BY w.lang ORDER BY count(*) DESC""").fetchall()
        for r in rows:
            if r[0] in TURKIC or r[1] > 20000:
                L.append("| {} | {:,} | {:,} | {:,} | {:,} | {:,} | {:,} | {:,} | {} |".format(
                    *r[:8], "{:.0%}".format(r[8]) if r[8] is not None else ""))
        L += ["", "## Verb citation forms linked (infinitive <-> stem)", "", "| lang | links |", "|---|---:|"]
        for lang, n in self.db.execute("SELECT split_part(lexeme_a, ':', 1), count(*) FROM lexeme_links GROUP BY 1 "
                                       "ORDER BY 2 DESC").fetchall():
            L.append("| {} | {:,} |".format(lang, n))
        L += ["", "## Suffix inventories", "", "| lang | suffixes | alternation rules | suffixes (CTS spelling) |",
              "|---|---:|---:|---:|"]
        for l, (a, b, c) in sorted(self.suffix_stats.items(), key=lambda kv: -kv[1][0]):
            L.append("| {} | {:,} | {:,} | {:,} |".format(l, a, b, c))
        L += ["", "## Examples", ""]
        for lang in ("kaz", "tur", "bak", "chv", "kjh", "sah", "kaa", "crh", "en"):
            for word, lex, m in self.db.execute("""SELECT word, lexeme_id, method FROM form_lemma
                    WHERE lang = ? AND method NOT IN ('lemma', 'form') ORDER BY hash(word) LIMIT 3""",
                                                [lang]).fetchall():
                L.append("- {} `{}` -> `{}` ({})".format(lang, word, lex, m))
        for a, b, c, d in self.db.execute("""SELECT lexeme_a, lexeme_b, round(corpus_count, 1), max_dice
                FROM translations_corpus WHERE NOT in_dictionary AND corpus_count >= 10
                AND split_part(lexeme_a, ':', 1) IN ('kaz','bak','chv','kjh','sah','kaa','crh','tat','kir')
                ORDER BY hash(lexeme_a) LIMIT 10""").fetchall():
            L.append("- new edge `{}` <-> `{}` (count {}, dice {})".format(a, b, c, d))
        with open(os.path.join(MERGED, "LEMMATIZE.md"), "w", encoding="utf-8") as f:
            f.write("\n".join(L) + "\n")
        print("\n".join(L[:14]), file=sys.stderr)

    def run(self):
        self.index()
        self.words_to_resolve()
        self.exact()
        self.learn_suffixes()
        self.strip()
        self.verb_links()
        self.outputs()
        self.write()
        self.report()


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--memory", default="6GB")
    ap.add_argument("--threads", type=int, default=4)
    ap.add_argument("--min-suffix-count", type=int, default=20,
                    help="a suffix (or alternation) must turn a lemma into a listed form this often")
    a = ap.parse_args(argv)
    try:
        import duckdb  # noqa: F401
    except ImportError:
        sys.exit("duckdb is not installed: pip3 install duckdb")
    lem = Lemmatizer(a.memory, a.threads, a.min_suffix_count)
    try:
        lem.run()
    finally:
        shutil.rmtree(lem.tmp, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
