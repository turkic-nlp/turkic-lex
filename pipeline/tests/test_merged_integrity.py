"""Integrity checks on the real merged output (data/merged/, or $TURKICLEX_MERGED). Skipped if it does not exist.

    python3 -m converters.merge.build
    python3 -m pytest tests/test_merged_integrity.py -q
"""
import os

import pytest

duckdb = pytest.importorskip("duckdb")

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MERGED = os.environ.get("TURKICLEX_MERGED") or os.path.join(ROOT, "data", "merged")
TABLES = ["lexemes", "forms", "senses", "concepts", "definitions", "translations", "corpus_pairs", "names",
          "entity_descriptions", "attestations", "cognates", "relations"]
LAYERS = {"cc0", "core", "gpl", "nc", "eval"}
REF_NAMES = {"OEWN", "CILI", "KeNet", "BalkaNet", "Starlang", "TatWordNet", "UZWORDNET", "Uyghur WordNet", "OMW",
             "Wikidata", "Wikipedia", "GeoNames", "Wiktionary", "Apertium", "OdeNet", "WOLF", "DBnary"}

pytestmark = pytest.mark.skipif(not os.path.exists(os.path.join(MERGED, "lexemes.parquet")),
                                reason="no merged output; run python3 -m converters.merge.build")


@pytest.fixture(scope="module")
def q():
    db = duckdb.connect()
    db.execute("SET threads=4")
    for t in TABLES:
        p = os.path.join(MERGED, t + ".parquet")
        if os.path.exists(p):
            db.execute("CREATE VIEW {} AS SELECT * FROM read_parquet('{}')".format(t, p.replace("'", "''")))

    def run(sql):
        return db.execute(sql).fetchall()
    return run


def test_all_tables_present():
    missing = [t for t in TABLES if not os.path.exists(os.path.join(MERGED, t + ".parquet"))]
    assert not missing


def test_lexeme_ids_unique(q):
    assert q("SELECT count(*) - count(DISTINCT lexeme_id) FROM lexemes")[0][0] == 0


def test_lexeme_id_matches_columns(q):
    assert q("SELECT count(*) FROM lexemes WHERE lexeme_id <> lang || ':' || key || '#' || upos")[0][0] == 0


def test_no_empty_keys_or_languages(q):
    assert q("SELECT count(*) FROM lexemes WHERE coalesce(lang, '') = '' OR coalesce(key, '') = '' "
             "OR coalesce(lemma, '') = ''")[0][0] == 0


@pytest.mark.parametrize("table,col", [("translations", "lexeme_a"), ("translations", "lexeme_b"),
                                       ("senses", "lexeme_id"), ("forms", "lexeme_id")])
def test_references_resolve(q, table, col):
    n = q("SELECT count(*) FROM {t} x ANTI JOIN lexemes l ON l.lexeme_id = x.{c}".format(t=table, c=col))[0][0]
    assert n == 0


@pytest.mark.parametrize("table", ["attestations", "cognates"])
def test_optional_links_resolve(q, table):
    n = q("SELECT count(*) FROM {} x ANTI JOIN lexemes l ON l.lexeme_id = x.lexeme_id "
          "WHERE x.lexeme_id IS NOT NULL".format(table))[0][0]
    assert n == 0


def test_sense_concepts_exist(q):
    assert q("SELECT count(*) FROM senses s ANTI JOIN concepts c ON c.concept_id = s.concept_id "
             "WHERE s.concept_id IS NOT NULL")[0][0] == 0


def test_translation_pairs_unique_and_ordered(q):
    assert q("SELECT count(*) FROM translations WHERE lexeme_a >= lexeme_b")[0][0] == 0
    assert q("SELECT count(*) - count(DISTINCT (lexeme_a, lexeme_b)) FROM translations")[0][0] == 0


@pytest.mark.parametrize("table", ["lexemes", "senses", "concepts", "definitions", "translations", "forms", "names",
                                   "attestations", "cognates", "relations", "corpus_pairs", "entity_descriptions"])
def test_layers_valid(q, table):
    bad = q("SELECT DISTINCT layer FROM {} WHERE layer IS NULL OR layer NOT IN ('cc0','core','gpl','nc','eval')"
            .format(table))
    assert not bad


@pytest.mark.parametrize("table", ["lexemes", "senses", "concepts", "names", "definitions"])
def test_only_reference_sources_named(q, table):
    names = {r[0] for r in q("SELECT DISTINCT unnest(ref_sources) FROM {}".format(table))}
    assert names <= REF_NAMES, names - REF_NAMES


def test_support_counts_positive(q):
    for t in ("lexemes", "senses", "translations", "forms", "names"):
        assert q("SELECT count(*) FROM {} WHERE n_sources < 1".format(t))[0][0] == 0


def test_corpus_pairs_have_an_unlinked_side(q):
    assert q("SELECT count(*) FROM corpus_pairs WHERE src_lexeme <> '' AND tgt_lexeme <> ''")[0][0] == 0


def test_cts_present_for_turkic_cyrillic_and_latin(q):
    rows = q("""SELECT lang, count(*) FILTER (WHERE coalesce(cts, '') = '') * 1.0 / count(*) FROM lexemes
                WHERE lang IN ('kaz','kir','tat','bak','chv','sah','tyv','kjh','kum','tur','aze','uzb','tuk','crh','kaa','uig')
                GROUP BY lang""")
    for lang, missing in rows:
        assert missing < 0.05, (lang, missing)


def test_uyghur_has_both_scripts(q):
    n, uly, uey = q("SELECT count(*), count(uly), count(uey) FROM lexemes WHERE lang = 'uig' AND key NOT LIKE 'cts:%'"
                    " AND key NOT LIKE 'norm:%'")[0]
    assert n > 0 and uly / n > 0.9 and uey / n > 0.9


def test_no_cjk_names_for_turkic(q):
    n = q("""SELECT count(*) FROM names WHERE lang IN ('kaz','kir','tat','bak','tur','aze','uzb','uig','tuk','crh')
             AND script NOT IN ('Latn','Cyrl','Arab')""")[0][0]
    assert n == 0


@pytest.mark.parametrize("lang,minimum", [("tur", 100000), ("kaz", 20000), ("tat", 20000), ("uzb", 20000),
                                          ("kir", 10000), ("uig", 10000), ("bak", 10000), ("chv", 10000),
                                          ("tuk", 5000), ("sah", 5000), ("kaa", 5000), ("crh", 5000),
                                          ("tyv", 5000), ("kjh", 3000), ("kum", 2000), ("krc", 2000),
                                          ("alt", 1000), ("nog", 1000), ("gag", 1000)])
def test_coverage_floor(q, lang, minimum):
    """Guards against a broken join silently dropping a language (floors far below the expected counts)."""
    assert q("SELECT count(*) FROM lexemes WHERE lang = ?".replace("?", "'" + lang + "'"))[0][0] >= minimum


def test_known_words(q):
    """Spot checks: a few everyday words exist and carry the expected CTS and links."""
    rows = dict(q("SELECT lexeme_id, cts FROM lexemes WHERE lexeme_id IN ('kaz:су#NOUN','tuk:suw#NOUN','uig:سۇ#NOUN',"
                  "'tur:su#NOUN','kir:суу#NOUN')"))
    assert rows.get("kaz:су#NOUN") == "su"
    assert rows.get("tuk:suw#NOUN") == "suv"
    assert rows.get("uig:سۇ#NOUN") == "su"
    assert q("SELECT count(*) FROM translations WHERE 'kaz:су#NOUN' IN (lexeme_a, lexeme_b)")[0][0] >= 5


# ------------------------------------------------------------------------------------------------- step 1 outputs
STEP1 = ["form_lemma", "translations_corpus", "corpus_pairs_open", "lexeme_freq", "lexeme_links"]
step1 = pytest.mark.skipif(not os.path.exists(os.path.join(MERGED, "form_lemma.parquet")),
                           reason="no step-1 output; run python3 -m converters.merge.lemmatize")


@pytest.fixture(scope="module")
def q1(q):
    db = duckdb.connect()
    for t in TABLES + STEP1:
        p = os.path.join(MERGED, t + ".parquet")
        if os.path.exists(p):
            db.execute("CREATE VIEW {} AS SELECT * FROM read_parquet('{}')".format(t, p.replace("'", "''")))
    return lambda sql: db.execute(sql).fetchall()


@step1
@pytest.mark.parametrize("table,col", [("form_lemma", "lexeme_id"), ("translations_corpus", "lexeme_a"),
                                       ("translations_corpus", "lexeme_b"), ("lexeme_freq", "lexeme_id"),
                                       ("lexeme_links", "lexeme_a"), ("lexeme_links", "lexeme_b")])
def test_step1_references_resolve(q1, table, col):
    assert q1("SELECT count(*) FROM {t} x ANTI JOIN lexemes l ON l.lexeme_id = x.{c}".format(t=table, c=col))[0][0] == 0


@step1
def test_step1_corpus_edges_ordered_unique(q1):
    assert q1("SELECT count(*) FROM translations_corpus WHERE lexeme_a >= lexeme_b")[0][0] == 0
    assert q1("SELECT count(*) - count(DISTINCT (lexeme_a, lexeme_b)) FROM translations_corpus")[0][0] == 0


@step1
def test_step1_in_dictionary_flag_correct(q1):
    n = q1("""SELECT count(*) FROM translations_corpus c
              LEFT JOIN translations t USING (lexeme_a, lexeme_b)
              WHERE c.in_dictionary <> (t.lexeme_a IS NOT NULL)""")[0][0]
    assert n == 0


@step1
def test_step1_verb_links_are_verbs_of_one_language(q1):
    assert q1("""SELECT count(*) FROM lexeme_links WHERE relation = 'verb-citation-form' AND
                 (lexeme_a NOT LIKE '%#VERB' OR lexeme_b NOT LIKE '%#VERB'
                  OR split_part(lexeme_a, ':', 1) <> split_part(lexeme_b, ':', 1))""")[0][0] == 0


@step1
def test_step1_open_pairs_not_resolved_elsewhere(q1):
    assert q1("SELECT count(*) FROM corpus_pairs_open") [0][0] <= q1("SELECT count(*) FROM corpus_pairs")[0][0]


@step1
def test_step1_methods_valid(q1):
    assert {r[0] for r in q1("SELECT DISTINCT method FROM form_lemma")} <= {
        "lemma", "form", "suffix", "alternation", "lemma-cts", "form-cts", "suffix-cts", "alternation-cts"}
