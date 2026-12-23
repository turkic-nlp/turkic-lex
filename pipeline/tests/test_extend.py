"""A release can be read back, exported again without loss, and extended with a new source.

The small graph of test_merge_pipeline.py is exported (release 1). Then
  * release 1 is read back (converters.merge.base), built without new sources, and exported: release 2 must say the same
  * release 1 is extended with a small table (converters.dictionaries.table), and the changes are checked
"""
import collections
import glob
import gzip
import os
import subprocess
import sys

import pytest

duckdb = pytest.importorskip("duckdb")
from test_merge_pipeline import ROOT, merged  # noqa: E402,F401

RES = ["--memory", "1GB", "--threads", "2"]


def run(env, *cmd):
    r = subprocess.run([sys.executable] + list(cmd), cwd=ROOT, env=env, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr[-3000:]
    return r


def lines(release):
    out = collections.defaultdict(set)
    for p in glob.glob(release + "/*/*.nq.gz"):
        with gzip.open(p, "rt", encoding="utf-8") as fh:
            rows = fh.read().splitlines()
        out[os.path.relpath(p, release)] = set(rows)
    return out


def extend(first, name, table=None):
    """release 1 (+ a table) -> merged tables and a release"""
    d = os.path.join(first.dir, name)
    env = dict(first.env, TURKICLEX_INTERIM=d + "/interim", TURKICLEX_NORMALIZED=d + "/normalized", TURKICLEX_MERGED=d + "/merged", TURKICLEX_BASE=first.dir + "/base",
               TURKICLEX_DEMOTE="0")
    os.makedirs(d + "/interim")
    if table:
        with open(d + "/new.tsv", "w", encoding="utf-8") as fh:
            fh.write(table)
        run(env, "-m", "converters.dictionaries.table", "--source", "new-dict", "--file", d + "/new.tsv", "--layer", "core")
    run(env, "-m", "converters.normalize.run")
    run(env, "-m", "converters.merge.build", "--base", first.dir + "/base", *RES)
    run(env, "-m", "converters.merge.lemmatize", "--min-suffix-count", "1", *RES)
    run(env, "-m", "converters.merge.concepts", "--keep", *RES)
    run(env, "-m", "converters.merge.translate", "--keep", *RES)
    run(env, "-m", "converters.merge.cognates", "--min-letters", "1", *RES)
    run(env, "scripts/export_kg.py", "--out", d + "/release", *RES)
    db = duckdb.connect()
    return lambda sql: db.execute(sql.replace("@", d + "/merged/")).fetchall(), d + "/release"


@pytest.fixture(scope="module")
def first(merged):  # noqa: F811
    rel = os.path.join(merged.dir, "release1")
    run(merged.env, "scripts/export_kg.py", "--out", rel, *RES)
    run(merged.env, "-m", "converters.merge.base", "--release", rel, "--out", merged.dir + "/base", *RES)
    return merged


def test_release_read_back_and_exported_again_is_the_same(first):
    _, rel2 = extend(first, "again")
    a, b = lines(first.dir + "/release1"), lines(rel2)
    for part in sorted(set(a) | set(b)):
        lost, new = a[part] - b[part], b[part] - a[part]
        assert not lost, (part, len(lost), sorted(lost)[:5])
        assert not new, (part, len(new), sorted(new)[:5])


@pytest.fixture(scope="module")
def second(first):
    return extend(first, "extended", "kaz\tru\ttur\tpos\tgloss\nсу\tвода\t\tNOUN\tсұйықтық\nкөбелек\tбабочка\tkelebek\tNOUN\t\nawla\t\tavlu\tNOUN\t\n"
                                     "бағдарламашы\tпрограммист\t\tNOUN\t\naғаш\tдерево\tağaç\tX\t\n")


def test_new_words_and_translations_are_added(first, second):
    q, _ = second
    old = {r[0] for r in first("SELECT lexeme_id FROM '@lexemes.parquet'")}
    now = {r[0]: r[1] for r in q("SELECT lexeme_id, n_sources FROM '@lexemes.parquet'")}
    assert old <= set(now)                                       # nothing is lost
    assert {"kaz:көбелек#NOUN", "kaz:бағдарламашы#NOUN", "ru:программист#NOUN"} <= set(now)
    assert q("SELECT count(*) FROM '@translations.parquet' WHERE lexeme_a = 'kaz:көбелек#NOUN' AND lexeme_b = 'tur:kelebek#NOUN'") == [(1,)]


def test_known_word_gets_more_support_and_keeps_its_facts(first, second):
    q, _ = second
    n = lambda f: f("SELECT n_sources FROM '@lexemes.parquet' WHERE lexeme_id = 'kaz:су#NOUN'")[0][0]
    assert n(q) == n(first) + 1
    for t in ("forms", "senses", "translations"):
        c = "lexeme_id" if t != "translations" else "lexeme_a"
        f = "SELECT count(*) FROM '@{}.parquet' WHERE {} = 'kaz:су#NOUN'".format(t, c)
        assert q(f)[0][0] >= first(f)[0][0]
    assert q("SELECT count(*) FROM '@senses.parquet' WHERE lexeme_id = 'kaz:су#NOUN' AND glosses[1].text = 'сұйықтық'") == [(1,)]


def test_references_resolve_and_ids_are_unique(second):
    q, _ = second
    assert q("SELECT count(*) - count(DISTINCT lexeme_id) FROM '@lexemes.parquet'") == [(0,)]
    for t, c in (("forms", "lexeme_id"), ("senses", "lexeme_id"), ("translations", "lexeme_a"), ("translations", "lexeme_b"), ("concept_links", "lexeme_id"),
                 ("translations_inferred", "lexeme_a"), ("translations_inferred", "lexeme_b"), ("lexeme_freq", "lexeme_id")):
        assert q("SELECT count(*) FROM '@{}.parquet' x ANTI JOIN '@lexemes.parquet' l ON l.lexeme_id = x.{}".format(t, c)) == [(0,)], (t, c)


def test_old_triples_stay(first, second):
    a, b = lines(first.dir + "/release1"), lines(second[1])
    for part in a:
        gone = {x for x in a[part] - b[part] if "supportCount" not in x and "/links" not in part}
        assert not gone, (part, sorted(gone)[:5])
