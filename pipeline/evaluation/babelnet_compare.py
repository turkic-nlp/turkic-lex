"""Compare TurkicLex with BabelNet 5.3 (evaluation only: BabelNet is non-commercial and never enters the graph).

    python3 -m evaluation.babelnet gold        # once, if data/eval/babelnet_wn_gold.parquet is missing
    python3 -m evaluation.babelnet synsets     # once, if data/eval/babelnet_synsets.parquet is missing
    python3 -m evaluation.babelnet_compare     # -> data/eval/babelnet_comparison/*.csv + COMPARISON.md

Inputs:
  data/merged/*.parquet                     the merged TurkicLex tables (lexemes, senses, concepts, concept_links,
                                            translations, translations_inferred)
  data/eval/babelnet_wn_gold.parquet        BabelNet senses in synsets mapped to a WordNet 3.0 offset
                                            (lang, lemma_key, upos, pwn30, bn_sources)
  data/eval/babelnet_synsets.parquet        BabelNet concept senses, named entities left out (lang, lemma_key, upos, synset)
  config/swadesh100.tsv                     the Swadesh 100 list with the WordNet 3.0 sense used for each word
                                            (written from SWADESH_100 on the first run; edit it to change a sense)

Outputs (data/eval/babelnet_comparison/):
  swadesh_coverage_per_language.csv       basic vocabulary: Swadesh concepts with a word, per language
  wordnet_concept_senses_per_language.csv   (word, WordNet concept) pairs per language
  turkic_turkic_pairs_totals.csv            Turkic-Turkic word pairs, BabelNet against TurkicLex
  turkic_turkic_pairs_per_language.csv      the same per language
  vocabulary_per_language.csv               concept lemmas, copied labels and overlap per language
  concept_test_cases.csv                    the words for a few concepts in every language, side by side
  COMPARISON.md                             a short report with the headline numbers

Matching. Both sides use the same key: lower case with the Turkish I/İ rule, '_' and '-' as space, apostrophe
variants unified. Words are compared as (language, key); parts of speech are not compared, because BabelNet's
Turkic POS tags are unreliable outside nouns.

The precision of inferred links (the confirmed shares in the paper's precision table) comes from
`python3 -m evaluation.babelnet step2` and `... step3` (data/eval/BABELNET_STEP2.md, BABELNET_STEP3.md).
"""
import argparse
import csv
import os
import sys

import duckdb

from converters.common.io import ROOT
from converters.merge.build import MERGED, q
from evaluation.babelnet import GOLD, LANGS, SYNSETS

EVAL = os.environ.get("TURKICLEX_EVAL") or os.path.join(ROOT, "data", "eval")
OUT = os.path.join(EVAL, "babelnet_comparison")
SWADESH = os.path.join(ROOT, "config", "swadesh100.tsv")
TURKIC = sorted(set(LANGS.values()))
TL_SET = "(" + ",".join("'{}'".format(x) for x in TURKIC) + ")"
COPIED_MIN_LANGS = 6          # same spelling in the same synset in >= this many Turkic languages = a copied label
TEST_CONCEPTS = ["water", "fire", "stone", "bird", "eat", "tongue"]

# The Swadesh 100 list (Swadesh 1971 order) with the WordNet 3.0 sense of the intended meaning, chosen by hand
# from the CILI definitions. Pronouns, determiners and numerals have no WordNet synset ("").
SWADESH_100 = [
    ("I", "PRON", ""),
    ("you", "PRON", ""),
    ("we", "PRON", ""),
    ("this", "PRON", ""),
    ("that", "PRON", ""),
    ("who", "PRON", ""),
    ("what", "PRON", ""),
    ("not", "ADV", "00024073-r"),
    ("all", "ADJ", "02269286-a"),
    ("many", "ADJ", "01551633-a"),
    ("one", "NUM", ""),
    ("two", "NUM", ""),
    ("big", "ADJ", "01382086-a"),
    ("long", "ADJ", "01433493-a"),
    ("small", "ADJ", "01391351-a"),
    ("woman", "NOUN", "10787470-n"),
    ("man", "NOUN", "10287213-n"),
    ("person", "NOUN", "00007846-n"),
    ("fish", "NOUN", "02512053-n"),
    ("bird", "NOUN", "01503061-n"),
    ("dog", "NOUN", "02084071-n"),
    ("louse", "NOUN", "02183857-n"),
    ("tree", "NOUN", "13104059-n"),
    ("seed", "NOUN", "11683989-n"),
    ("leaf", "NOUN", "13152742-n"),
    ("root", "NOUN", "13125117-n"),
    ("bark", "NOUN", "13162297-n"),
    ("skin", "NOUN", "05238282-n"),
    ("flesh", "NOUN", "05268112-n"),
    ("blood", "NOUN", "05399847-n"),
    ("bone", "NOUN", "05269901-n"),
    ("grease", "NOUN", "14890945-n"),
    ("egg", "NOUN", "01460457-n"),
    ("horn", "NOUN", "01325417-n"),
    ("tail", "NOUN", "02157557-n"),
    ("feather", "NOUN", "01896031-n"),
    ("hair", "NOUN", "05254393-n"),
    ("head", "NOUN", "05538625-n"),
    ("ear", "NOUN", "05320899-n"),
    ("eye", "NOUN", "05311054-n"),
    ("nose", "NOUN", "05598147-n"),
    ("mouth", "NOUN", "05302499-n"),
    ("tooth", "NOUN", "05282746-n"),
    ("tongue", "NOUN", "05301072-n"),
    ("claw", "NOUN", "02156140-n"),
    ("foot", "NOUN", "05563266-n"),
    ("knee", "NOUN", "05573602-n"),
    ("hand", "NOUN", "05564590-n"),
    ("belly", "NOUN", "05556943-n"),
    ("neck", "NOUN", "05546540-n"),
    ("breast", "NOUN", "05554405-n"),
    ("heart", "NOUN", "05388805-n"),
    ("liver", "NOUN", "05385534-n"),
    ("drink", "VERB", "01170052-v"),
    ("eat", "VERB", "01168468-v"),
    ("bite", "VERB", "01445932-v"),
    ("see", "VERB", "02129289-v"),
    ("hear", "VERB", "02169702-v"),
    ("know", "VERB", "00594621-v"),
    ("sleep", "VERB", "00014742-v"),
    ("die", "VERB", "00358431-v"),
    ("kill", "VERB", "01323958-v"),
    ("swim", "VERB", "01960911-v"),
    ("fly", "VERB", "01940403-v"),
    ("walk", "VERB", "01904930-v"),
    ("come", "VERB", "01849221-v"),
    ("lie", "VERB", "01547001-v"),
    ("sit", "VERB", "01543123-v"),
    ("stand", "VERB", "01546111-v"),
    ("give", "VERB", "02199590-v"),
    ("say", "VERB", "01009240-v"),
    ("sun", "NOUN", "09450163-n"),
    ("moon", "NOUN", "09358358-n"),
    ("star", "NOUN", "09444100-n"),
    ("water", "NOUN", "14845743-n"),
    ("rain", "NOUN", "11501381-n"),
    ("stone", "NOUN", "09416076-n"),
    ("sand", "NOUN", "15019030-n"),
    ("earth", "NOUN", "14842992-n"),
    ("cloud", "NOUN", "09247410-n"),
    ("smoke", "NOUN", "11508092-n"),
    ("fire", "NOUN", "13480848-n"),
    ("ash", "NOUN", "14769160-n"),
    ("burn", "VERB", "00377002-v"),
    ("path", "NOUN", "03899328-n"),
    ("mountain", "NOUN", "09359803-n"),
    ("red", "ADJ", "00381097-a"),
    ("green", "ADJ", "00375969-a"),
    ("yellow", "ADJ", "00385756-a"),
    ("white", "ADJ", "00393105-a"),
    ("black", "ADJ", "00392812-a"),
    ("night", "NOUN", "15167027-n"),
    ("hot", "ADJ", "01247240-a"),
    ("cold", "ADJ", "01251128-a"),
    ("full", "ADJ", "01083157-a"),
    ("new", "ADJ", "01640850-a"),
    ("good", "ADJ", "01123148-a"),
    ("round", "ADJ", "02040652-a"),
    ("dry", "ADJ", "02551380-a"),
    ("name", "NOUN", "06333653-n"),
]


def norm(col):
    """SQL expression for the shared matching key."""
    e = "replace(replace({}, 'İ', 'i'), 'I', 'ı')".format(col)
    e = "lower({})".format(e)
    for a, b in (("_", " "), ("-", " "), ("’", "'"), ("ʼ", "'"), ("‘", "'"), ("`", "'"), ("ʻ", "'")):
        e = "replace({}, '{}', '{}')".format(e, a, b.replace("'", "''"))
    return "trim({})".format(e)


def chv(e):
    """BabelNet spells many Chuvash words with Latin look-alikes of the Cyrillic letters."""
    return "CASE WHEN lang = 'chv' THEN translate({0}, 'ăĕçÿ', 'ӑӗҫӳ') ELSE {0} END".format(e)


def connect(memory):
    db = duckdb.connect()
    db.execute("SET memory_limit='{}'".format(memory))
    db.execute("SET temp_directory={}".format(q(os.path.join(os.environ.get("TMPDIR", "/tmp"), "bn_compare"))))
    for t in ("lexemes", "senses", "concepts", "concept_links", "translations", "translations_inferred"):
        db.execute("CREATE VIEW {} AS SELECT * FROM read_parquet({})".format(t, q(os.path.join(MERGED, t + ".parquet"))))
    for p in (GOLD, SYNSETS):
        if not os.path.exists(p):
            sys.exit("missing {}: run python3 -m evaluation.babelnet gold / synsets first".format(p))
    db.execute("CREATE VIEW gold AS SELECT lang, {} AS k, pwn30 FROM read_parquet({})".format(chv(norm("lemma_key")), q(GOLD)))
    db.execute("CREATE VIEW bn AS SELECT lang, {} AS k, synset FROM read_parquet({})".format(chv(norm("lemma_key")), q(SYNSETS)))
    # TurkicLex words: one key per lexeme (lexemes known only in another script keep their own spelling)
    db.execute("""CREATE TEMP TABLE tlx AS SELECT lexeme_id, lang, {} AS k, upos FROM lexemes
                  WHERE lang IN {}""".format(norm("lemma"), TL_SET))
    acc = "accepted AND NOT coalesce(rolled_back, false)"
    db.execute("""CREATE TEMP TABLE tl_sense AS
                  SELECT DISTINCT x.lang, x.k, regexp_replace(c.pwn30, '-s$', '-a') AS pwn30 FROM (
                     SELECT lexeme_id, concept_id FROM senses WHERE concept_id IS NOT NULL
                     UNION ALL SELECT lexeme_id, concept_id FROM concept_links WHERE {}) s
                  JOIN tlx x USING (lexeme_id) JOIN concepts c USING (concept_id)
                  WHERE c.pwn30 IS NOT NULL AND c.pwn30 <> ''""".format(acc))
    db.execute("""CREATE TEMP TABLE tl_pair AS
                  WITH e AS (SELECT lexeme_a a, lexeme_b b, 'dict' src FROM translations
                             UNION ALL SELECT lexeme_a, lexeme_b, 'inferred' FROM translations_inferred WHERE {}),
                  w AS (SELECT xa.lang la, xa.k ka, xb.lang lb, xb.k kb, src FROM e
                        JOIN tlx xa ON xa.lexeme_id = e.a JOIN tlx xb ON xb.lexeme_id = e.b
                        WHERE xa.lang <> xb.lang)
                  SELECT CASE WHEN la||'|'||ka < lb||'|'||kb THEN la ELSE lb END la,
                         CASE WHEN la||'|'||ka < lb||'|'||kb THEN ka ELSE kb END ka,
                         CASE WHEN la||'|'||ka < lb||'|'||kb THEN lb ELSE la END lb,
                         CASE WHEN la||'|'||ka < lb||'|'||kb THEN kb ELSE ka END kb,
                         bool_or(src = 'dict') AS dict
                  FROM w GROUP BY 1, 2, 3, 4""".format(acc))
    db.execute("""CREATE TEMP TABLE bn_pair AS
                  WITH w AS (SELECT DISTINCT lang, k, synset FROM bn)
                  SELECT DISTINCT a.lang la, a.k ka, b.lang lb, b.k kb FROM w a JOIN w b
                  ON a.synset = b.synset AND a.lang < b.lang""")
    return db


def swadesh_list():
    """config/swadesh100.tsv (word, pos, pwn30): written from SWADESH_100 on the first run, then read as it
    stands, so the chosen senses can be reviewed and changed without touching the code."""
    if not os.path.exists(SWADESH):
        with open(SWADESH, "w", encoding="utf-8", newline="") as fh:
            w = csv.writer(fh, delimiter="\t")
            w.writerow(["word", "pos", "pwn30"])
            w.writerows(SWADESH_100)
    with open(SWADESH, encoding="utf-8") as fh:
        return list(csv.DictReader(fh, delimiter="\t"))


def write(db, name, sql):
    path = os.path.join(OUT, name)
    db.execute("COPY ({}) TO {} (HEADER, DELIMITER ',')".format(sql, q(path)))
    return db.execute("SELECT * FROM read_csv_auto({})".format(q(path))).fetchall()


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--memory", default=os.environ.get("TURKICLEX_MEMORY", "4GB"))
    a = ap.parse_args(argv)
    os.makedirs(OUT, exist_ok=True)
    db = connect(a.memory)
    rep = ["# TurkicLex compared with BabelNet 5.3", ""]

    # 1. Swadesh: concepts that BabelNet maps to WordNet at all
    sw = [r for r in swadesh_list() if r["pwn30"]]
    db.execute("CREATE TEMP TABLE sw (word VARCHAR, pos VARCHAR, pwn30 VARCHAR)")
    db.executemany("INSERT INTO sw VALUES (?, ?, ?)", [(r["word"], r["pos"], r["pwn30"]) for r in sw])
    db.execute("CREATE TEMP TABLE swm AS SELECT * FROM sw WHERE pwn30 IN (SELECT pwn30 FROM gold)")
    n_sw, n_swm = len(sw), db.execute("SELECT count(*) FROM swm").fetchone()[0]
    db.execute("""CREATE TEMP TABLE sw_cov AS
        WITH l AS (SELECT unnest({}) lang),
        bnc AS (SELECT DISTINCT g.lang, s.word FROM gold g JOIN swm s USING (pwn30)),
        tlc AS (SELECT DISTINCT t.lang, s.word FROM tl_sense t JOIN swm s USING (pwn30)),
        tla AS (SELECT DISTINCT x.lang, s.word FROM translations t
                JOIN swm s ON t.lexeme_a = 'en:' || s.word || '#' || s.pos OR t.lexeme_b = 'en:' || s.word || '#' || s.pos
                JOIN tlx x ON x.lexeme_id IN (t.lexeme_a, t.lexeme_b)
                UNION SELECT lang, word FROM tlc)
        SELECT l.lang,
          (SELECT count(*) FROM bnc WHERE bnc.lang = l.lang) bn,
          (SELECT count(*) FROM tlc WHERE tlc.lang = l.lang) tl_concept,
          (SELECT count(*) FROM tla WHERE tla.lang = l.lang) tl_any,
          (SELECT count(*) FROM tla WHERE tla.lang = l.lang AND word NOT IN (SELECT word FROM bnc WHERE bnc.lang = l.lang)) tl_not_bn,
          (SELECT count(*) FROM bnc WHERE bnc.lang = l.lang AND word NOT IN (SELECT word FROM tla WHERE tla.lang = l.lang)) bn_not_tl
        FROM l""".format("[" + ",".join("'{}'".format(x) for x in TURKIC) + "]"))
    rows = write(db, "swadesh_coverage_per_language.csv", "SELECT * FROM sw_cov ORDER BY tl_any DESC, bn DESC, lang")
    tl80 = sum(1 for r in rows if r[3] >= n_swm - 4)
    bn80 = sum(1 for r in rows if r[1] >= n_swm - 4)
    med = lambda xs: sorted(xs)[len(xs) // 2]
    rep += ["## Basic vocabulary", "",
            "Swadesh concepts with a WordNet sense: {}; of these, mapped by BabelNet: {} (the test set).".format(n_sw, n_swm),
            "Languages with at least {} of {}: TurkicLex {}, BabelNet {}. Median coverage: TurkicLex {}, BabelNet {}."
            .format(n_swm - 4, n_swm, tl80, bn80, med([r[3] for r in rows]), med([r[1] for r in rows])), ""]

    # 2. (word, WordNet concept) pairs
    rows = write(db, "wordnet_concept_senses_per_language.csv", """
        WITH b AS (SELECT DISTINCT lang, k, pwn30 FROM gold)
        SELECT lang,
          (SELECT count(*) FROM b WHERE b.lang = l.lang) bn_pairs,
          (SELECT count(DISTINCT pwn30) FROM b WHERE b.lang = l.lang) bn_concepts,
          (SELECT count(*) FROM tl_sense t WHERE t.lang = l.lang) tl_pairs,
          (SELECT count(DISTINCT pwn30) FROM tl_sense t WHERE t.lang = l.lang) tl_concepts,
          (SELECT count(*) FROM tl_sense t JOIN b USING (lang, k, pwn30) WHERE t.lang = l.lang) n_both
        FROM (SELECT unnest({}) lang) l ORDER BY tl_pairs DESC""".format("[" + ",".join("'{}'".format(x) for x in TURKIC) + "]"))
    more = sum(1 for r in rows if r[3] > r[1])
    rep += ["## WordNet senses", "", "TurkicLex has more (word, concept) pairs in {} of {} languages; totals: "
            "BabelNet {:,}, TurkicLex {:,}, both {:,}.".format(more, len(rows), sum(r[1] for r in rows),
                                                              sum(r[3] for r in rows), sum(r[5] for r in rows)), ""]

    # 3. Turkic-Turkic word pairs
    rows = write(db, "turkic_turkic_pairs_totals.csv", """
        SELECT (SELECT count(*) FROM bn_pair) bn_pairs,
               (SELECT count(*) FROM bn_pair WHERE ka <> kb) bn_pairs_diff,
               (SELECT count(*) FROM tl_pair) tl_pairs,
               (SELECT count(*) FROM tl_pair WHERE dict) tl_dict,
               (SELECT count(*) FROM tl_pair WHERE NOT dict) tl_inf_only,
               (SELECT count(*) FROM tl_pair JOIN bn_pair USING (la, ka, lb, kb)) overlap""")
    rep += ["## Turkic-Turkic pairs", "", "BabelNet {:,} (different spellings {:,}); TurkicLex {:,} (direct {:,}, "
            "inferred only {:,}); in both {:,}.".format(*rows[0]), ""]
    write(db, "turkic_turkic_pairs_per_language.csv", """
        WITH bp AS (SELECT la lang, ka k, kb o FROM bn_pair UNION ALL SELECT lb, kb, ka FROM bn_pair),
             tp AS (SELECT la lang, ka k, kb o FROM tl_pair UNION ALL SELECT lb, kb, ka FROM tl_pair)
        SELECT l.lang,
          (SELECT count(*) FROM bp WHERE bp.lang = l.lang) bn_pairs,
          (SELECT count(*) FROM bp WHERE bp.lang = l.lang AND k <> o) bn_pairs_diffspell,
          (SELECT count(DISTINCT k) FROM bp WHERE bp.lang = l.lang) bn_words_linked,
          (SELECT count(*) FROM tp WHERE tp.lang = l.lang) tl_pairs,
          (SELECT count(*) FROM tp WHERE tp.lang = l.lang AND k <> o) tl_pairs_diffspell,
          (SELECT count(DISTINCT k) FROM tp WHERE tp.lang = l.lang) tl_words_linked
        FROM (SELECT unnest({}) lang) l ORDER BY bn_pairs DESC""".format("[" + ",".join("'{}'".format(x) for x in TURKIC) + "]"))

    # 4. vocabulary and copied labels
    write(db, "vocabulary_per_language.csv", """
        WITH w AS (SELECT DISTINCT lang, k, synset FROM bn),
             cp AS (SELECT synset, k FROM w GROUP BY 1, 2 HAVING count(DISTINCT lang) >= {}),
             bl AS (SELECT DISTINCT lang, k FROM bn),
             bc AS (SELECT DISTINCT w.lang, w.k FROM w JOIN cp USING (synset, k)),
             tl AS (SELECT DISTINCT lang, k FROM tlx WHERE upos IS DISTINCT FROM 'PROPN')
        SELECT *, round(100.0 * bn_lemmas_found_in_tl / nullif(bn_concept_lemmas, 0), 1) bn_in_tl_pct,
               round(100.0 * bn_copied_labels / nullif(bn_concept_lemmas, 0), 1) copied_pct FROM (
        SELECT l.lang,
          (SELECT count(*) FROM bl WHERE bl.lang = l.lang) bn_concept_lemmas,
          (SELECT count(*) FROM tl WHERE tl.lang = l.lang) tl_lexemes_nonpropn,
          (SELECT count(*) FROM bl JOIN tl USING (lang, k) WHERE bl.lang = l.lang) bn_lemmas_found_in_tl,
          (SELECT count(*) FROM tl WHERE tl.lang = l.lang AND k NOT IN (SELECT k FROM bl WHERE bl.lang = l.lang)) tl_lexemes_not_in_bn,
          (SELECT count(*) FROM bc WHERE bc.lang = l.lang) bn_copied_labels
        FROM (SELECT unnest({}) lang) l) ORDER BY bn_concept_lemmas DESC""".format(
        COPIED_MIN_LANGS, "[" + ",".join("'{}'".format(x) for x in TURKIC) + "]"))

    # 5. test cases
    write(db, "concept_test_cases.csv", """
        SELECT s.word || ' (' || s.pwn30 || ')' concept, l.lang,
          (SELECT string_agg(DISTINCT k, ', ') FROM gold g WHERE g.lang = l.lang AND g.pwn30 = s.pwn30) bn,
          (SELECT string_agg(DISTINCT k, ', ') FROM tl_sense t WHERE t.lang = l.lang AND t.pwn30 = s.pwn30) tl
        FROM sw s, (SELECT unnest({}) lang) l WHERE s.word IN ({}) ORDER BY 1, 2""".format(
        "[" + ",".join("'{}'".format(x) for x in TURKIC) + "]", ",".join("'{}'".format(w) for w in TEST_CONCEPTS)))

    with open(os.path.join(OUT, "COMPARISON.md"), "w", encoding="utf-8") as fh:
        fh.write("\n".join(rep) + "\n")
    print("\n".join(rep))


if __name__ == "__main__":
    main()
