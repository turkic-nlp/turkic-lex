"""How much of each language's running text the lexicon covers, and which dictionary lexemes the corpora never show.

    python3 -m evaluation.corpus_coverage                          # all languages with corpus counts
    python3 -m evaluation.corpus_coverage --langs kaz,kir --append docs/LANGUAGE_STATS.md

Inputs (data/merged): attestations (corpus word counts, freq >= 2 per corpus, keyed like lexemes), form_lemma and
forms (inflected forms of lexemes), lexemes, lexeme_freq.
A corpus word is covered when it is a lexeme (attestations.lexeme_id), a listed form of one (forms), or resolved to
one by step 1 (form_lemma). Reported per language:
  tokens        share of running words covered (frequency-weighted); only words in the language's own scripts
                (config/corpus_rules.json scripts + transliterated ones) with 2+ letters are counted
  top-1k/10k/50k  share of the 1,000 / 10,000 / 50,000 most frequent word types covered
  unattested    dictionary lexemes (not corpus-only, one word, not PROPN) with no corpus frequency at all, as a share
                of those lexemes; only meaningful where the corpora are large (running words column)
data/eval/CORPUS_COVERAGE.md also lists, per language, the most frequent uncovered words (what to add next) and a
random sample of unattested lexemes (archaic, misspelt or junk entries to review).
"""
import argparse
import datetime
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MERGED = os.environ.get("TURKICLEX_MERGED") or os.path.join(ROOT, "data", "merged")
EVAL = os.environ.get("TURKICLEX_EVAL") or os.path.join(ROOT, "data", "eval")
COLS = ["running words", "tokens", "top-1k", "top-10k", "top-50k", "unattested"]


def p(t):
    return "'{}'".format(os.path.join(MERGED, t + ".parquet"))


SCRIPT_RE = {"Cyrl": "[\u0400-\u04ff]", "Latn": "[a-zA-Z\u00c0-\u024f\u0259]", "Arab": "[\u0600-\u06ff]"}


def script_filter(lang):
    """SQL condition: the word is in one of the language's scripts (config/corpus_rules.json scripts + translit), has
    2+ letters; Latin-script interface words in a Cyrillic wiki (english, php, oldid) or Kazakh Arabic letters in
    Uyghur fragments are not the lexicon's job."""
    try:
        sys.path.insert(0, ROOT)
        from converters.corpora.corpus_lexemes import rules
        r = rules(lang)
        scripts = set(r.get("scripts") or []) | set((r.get("translit") or {}).keys())
    except Exception:
        scripts = set()
    cond = "length(a.key) >= 2"
    if scripts:
        cond += " AND (" + " OR ".join("regexp_matches(a.word, '{}')".format(SCRIPT_RE[s]) for s in sorted(scripts)
                                      if s in SCRIPT_RE) + ")"
        other = [SCRIPT_RE[s] for s in SCRIPT_RE if s not in scripts]
        if other:
            cond += " AND NOT (" + " OR ".join("regexp_matches(a.word, '{}')".format(o) for o in other) + ")"
    return cond


def coverage(db, lang, n_top=30, n_sample=30):
    db.execute("""CREATE OR REPLACE TEMP TABLE att AS
        SELECT a.key, a.word, a.freq,
               (a.lexeme_id IS NOT NULL OR fm.form_norm IS NOT NULL OR fl.word IS NOT NULL) AS covered
        FROM (SELECT * FROM {a} a WHERE lang = ? AND freq > 0 AND {sf}) a
        LEFT JOIN (SELECT DISTINCT form_norm FROM {f} WHERE starts_with(lexeme_id, ? || ':')) fm
               ON fm.form_norm = a.key
        LEFT JOIN (SELECT DISTINCT word FROM {fl} WHERE lang = ?) fl ON fl.word = a.key""".format(
        a=p("attestations"), f=p("forms"), fl=p("form_lemma"), sf=script_filter(lang)), [lang, lang, lang])
    # hyphenated word + clitic or case ending (Tuvan өске-даа, Kazakh ақш-тың; hyphen = space in the keys): covered
    # when every part is a covered word, a lexeme or a form
    db.execute("""CREATE OR REPLACE TEMP TABLE known AS
        SELECT key AS k FROM att WHERE covered AND position(' ' IN key) = 0
        UNION SELECT key FROM {l} WHERE lang = ?""".format(l=p("lexemes")), [lang])
    db.execute("""UPDATE att SET covered = true WHERE NOT covered AND position(' ' IN key) > 0 AND key IN (
        SELECT key FROM (SELECT key, unnest(string_split(key, ' ')) AS part FROM att
                         WHERE NOT covered AND position(' ' IN key) > 0) x
        LEFT JOIN known ON known.k = x.part GROUP BY key HAVING bool_and(known.k IS NOT NULL))""")
    total, cov = db.execute("SELECT sum(freq), sum(freq) FILTER (WHERE covered) FROM att").fetchone()
    if not total:
        return None
    row = {"running words": int(total), "tokens": (cov or 0) / total}
    for n, name in ((1000, "top-1k"), (10000, "top-10k"), (50000, "top-50k")):
        k, c = db.execute("""SELECT count(*), count(*) FILTER (WHERE covered)
                             FROM (SELECT covered FROM att ORDER BY freq DESC LIMIT ?)""", [n]).fetchone()
        row[name] = c / k if k >= n else None
    top = db.execute("SELECT word, freq FROM att WHERE NOT covered ORDER BY freq DESC LIMIT ?", [n_top]).fetchall()
    corpus_only = "coalesce(l.evidence, []) = ['corpus']"
    n, un = db.execute("""SELECT count(*), count(*) FILTER (WHERE coalesce(f.freq, 0) = 0)
        FROM {l} l LEFT JOIN {lf} f USING (lexeme_id)
        WHERE l.lang = ? AND NOT {co} AND l.upos <> 'PROPN' AND position(' ' IN l.lemma) = 0""".format(
        l=p("lexemes"), lf=p("lexeme_freq"), co=corpus_only), [lang]).fetchone()
    row["unattested"] = un / n if n else None
    sample = db.execute("""SELECT l.lemma, l.upos, l.n_sources FROM {l} l LEFT JOIN {lf} f USING (lexeme_id)
        WHERE l.lang = ? AND NOT {co} AND l.upos <> 'PROPN' AND position(' ' IN l.lemma) = 0
          AND coalesce(f.freq, 0) = 0 ORDER BY hash(l.lexeme_id) LIMIT {k}""".format(
        l=p("lexemes"), lf=p("lexeme_freq"), co=corpus_only, k=n_sample), [lang]).fetchall()
    db.execute("DROP TABLE att")
    db.execute("DROP TABLE known")
    return row, top, sample


def fmt(v, col):
    if v is None:
        return "–"
    return "{:,}".format(v) if col == "running words" else "{:.1%}".format(v)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--langs", default="", help="comma-separated (default: every language with corpus counts)")
    ap.add_argument("--min-words", type=int, default=100000, help="skip languages with fewer running words")
    ap.add_argument("--memory", default=os.environ.get("TURKICLEX_MEMORY", "4GB"))
    ap.add_argument("--append", default="", help="markdown file to log the table to (with today's date)")
    a = ap.parse_args(argv)
    import duckdb
    db = duckdb.connect()
    db.execute("SET memory_limit='{}'".format(a.memory))
    langs = a.langs.split(",") if a.langs else [r[0] for r in db.execute(
        "SELECT lang FROM {} GROUP BY 1 HAVING sum(freq) >= ? ORDER BY sum(freq) DESC".format(p("attestations")),
        [a.min_words]).fetchall()]
    rows, details = [], []
    for lang in langs:
        res = coverage(db, lang)
        if not res:
            continue
        row, top, sample = res
        rows.append((lang, row))
        details.append((lang, top, sample))
        print("{}: {}".format(lang, ", ".join("{} {}".format(c, fmt(row.get(c), c)) for c in COLS)),
              file=sys.stderr, flush=True)
    table = ["| lang | " + " | ".join(COLS) + " |", "|---|" + "---:|" * len(COLS)]
    table += ["| {} | {} |".format(l, " | ".join(fmt(r.get(c), c) for c in COLS)) for l, r in rows]
    os.makedirs(EVAL, exist_ok=True)
    out = os.path.join(EVAL, "CORPUS_COVERAGE.md")
    with open(out, "w", encoding="utf-8") as f:
        f.write("# Corpus coverage of the lexicon\n\n_{}_\n\n".format(datetime.date.today()))
        f.write("tokens = share of running words that are a lexeme or a form of one; top-N = share of the N most "
                "frequent word types; unattested = dictionary lexemes (one word, not PROPN, not corpus-only) never "
                "seen in the corpora.\n\n")
        f.write("\n".join(table) + "\n")
        for lang, top, sample in details:
            f.write("\n## {}\n\nMost frequent uncovered words: {}\n\nUnattested lexemes (random): {}\n".format(
                lang, ", ".join("{} ({:,})".format(w, int(fq)) for w, fq in top),
                ", ".join("{} {} [{}]".format(l, u, n) for l, u, n in sample)))
    print("report: " + os.path.relpath(out, ROOT), file=sys.stderr)
    if a.append:
        with open(a.append, "a", encoding="utf-8") as f:
            f.write("\n### Corpus coverage, {}\n\n{}\n".format(datetime.date.today(), "\n".join(table)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
