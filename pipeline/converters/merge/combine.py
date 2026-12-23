"""Add the tables of an earlier release (data/base) to the tables built from new sources (called by build --base).

The entries themselves were merged in build (mentions of kind 'base'); base_map(old, new) says which entry each entry of
the release is now. Here every other table of the release follows its entries: rows that a new source also gives are
joined (support counts add up, evidence and glosses are united, the freer licence layer wins), all others are kept as
they are. Accepted inferred links are kept as round 0; one that a new source now attests is dropped, because the attested
one replaces it.

Only rows of entries that both sides have are grouped; the rest is copied through, so the step needs little memory.
"""
import os
import sys

BEST = "lname(min(lrank(layer)))"
UNITE = "list_distinct(flatten(list(coalesce({0}, [])))) AS {0}"


def combine(b, merged):
    """b: the Builder (its DuckDB holds base_map and the macros); merged: folder with the new tables"""
    from .build import q
    db = b.db
    new = lambda t: "read_parquet({})".format(q(os.path.join(merged, t + ".parquet")))
    base = lambda t: "read_parquet({})".format(q(os.path.join(b.base, t + ".parquet")))
    has = lambda t: os.path.exists(os.path.join(b.base, t + ".parquet"))

    def write(t, sql):
        path = os.path.join(merged, t + ".parquet")
        db.execute("COPY ({}) TO {} (FORMAT PARQUET, COMPRESSION ZSTD, ROW_GROUP_SIZE 200000)".format(sql, q(path + ".part")))
        os.replace(path + ".part", path)
        n = b.one("SELECT count(*) FROM read_parquet({})".format(q(path)))
        print("  + release: {} {:,}".format(t, n), file=sys.stderr, flush=True)

    lost = b.one("SELECT count(*) FROM {} l ANTI JOIN base_map m ON m.old = l.lexeme_id".format(base("lexemes")))
    moved = b.one("SELECT count(*) FROM base_map WHERE old <> new")
    b.notes.append("release this build starts from: {:,} entries, {:,} of them joined to another entry, {:,} left out".format(
        b.one("SELECT count(*) FROM base_map") + lost, moved, lost))
    db.execute("COPY (SELECT * FROM base_map WHERE old <> new) TO {} (FORMAT PARQUET)".format(q(os.path.join(merged, "changes.parquet"))))
    # only entries that moved need a look-up; all others keep their identifier
    db.execute("CREATE OR REPLACE TABLE mv AS SELECT old, new FROM base_map WHERE old <> new")
    db.execute("CREATE OR REPLACE TABLE gone AS SELECT lexeme_id AS old FROM {} l ANTI JOIN base_map m ON m.old = l.lexeme_id".format(base("lexemes")))

    def moved_rows(t, col="lexeme_id"):
        return """(SELECT x.* REPLACE (coalesce(mv.new, x.{c}) AS {c}) FROM {t} x LEFT JOIN mv ON mv.old = x.{c}
                   WHERE x.{c} NOT IN (SELECT old FROM gone))""".format(c=col, t=base(t))

    def by_entry(t, key, aggregates):
        """tables with one lexeme_id: rows of entries that have new rows or that moved are grouped by key"""
        db.execute("""CREATE OR REPLACE TABLE hot AS SELECT DISTINCT lexeme_id FROM {n} UNION SELECT new FROM mv""".format(n=new(t)))
        write(t, """SELECT * FROM {m} WHERE lexeme_id NOT IN (SELECT lexeme_id FROM hot)
                    UNION ALL BY NAME
                    SELECT {k}, {a} FROM (SELECT * FROM {m} WHERE lexeme_id IN (SELECT lexeme_id FROM hot) UNION ALL BY NAME SELECT * FROM {n})
                    GROUP BY {k}""".format(m=moved_rows(t), n=new(t), k=key, a=aggregates))

    by_entry("forms", "lexeme_id, form_norm", "any_value(form) AS form, any_value(cts) AS cts, any_value(uly) AS uly, any_value(uey) AS uey, any_value(script) AS script, "
             + UNITE.format("kinds") + ", " + UNITE.format("tags") + ", sum(n_sources)::BIGINT AS n_sources, " + BEST + " AS layer")
    # a sense keeps the identifier it has in the release
    by_entry("senses", "lexeme_id, coalesce(concept_id, sense_id)", "any_value(sense_id) AS sense_id, any_value(concept_id) AS concept_id, " + ", ".join(
        UNITE.format(c) for c in ("glosses", "examples", "domains", "ref_sources")) + ", sum(n_sources)::BIGINT AS n_sources, " + BEST + " AS layer, any_value(iri) AS iri")
    path = os.path.join(merged, "senses.parquet")
    write("senses", "SELECT sense_id, lexeme_id, concept_id, glosses, examples, domains, n_sources, ref_sources, layer, iri FROM read_parquet({})".format(q(path)))

    # pairs of entries
    def pairs(t, extra=""):
        return """(SELECT least(a, b) AS lexeme_a, greatest(a, b) AS lexeme_b, x.* EXCLUDE (a, b) FROM (
                     SELECT coalesce(ma.new, x.lexeme_a) AS a, coalesce(mb.new, x.lexeme_b) AS b, x.* EXCLUDE (lexeme_a, lexeme_b)
                     FROM {t} x LEFT JOIN mv ma ON ma.old = x.lexeme_a LEFT JOIN mv mb ON mb.old = x.lexeme_b
                     WHERE x.lexeme_a NOT IN (SELECT old FROM gone) AND x.lexeme_b NOT IN (SELECT old FROM gone)) x WHERE a <> b {e})""".format(t=base(t), e=extra)

    db.execute("CREATE OR REPLACE TABLE hot AS SELECT lexeme_a, lexeme_b FROM {n} UNION SELECT lexeme_a, lexeme_b FROM {p} WHERE lexeme_a IN (SELECT new FROM mv) "
               "OR lexeme_b IN (SELECT new FROM mv)".format(n=new("translations"), p=pairs("translations")))
    write("translations", """SELECT x.* FROM {p} x ANTI JOIN hot USING (lexeme_a, lexeme_b)
              UNION ALL BY NAME
              SELECT lexeme_a, lexeme_b, arg_max(relation, n_sources) AS relation, sum(n_sources)::BIGINT AS n_sources, sum(n_rows)::BIGINT AS n_rows, {e},
                     max(max_dice) AS max_dice, {l} AS layer
              FROM (SELECT x.* FROM {p} x JOIN hot USING (lexeme_a, lexeme_b) UNION ALL BY NAME SELECT * FROM {n}) GROUP BY 1, 2""".format(
        p=pairs("translations"), n=new("translations"), e=UNITE.format("evidence"), l=BEST))

    # concepts: identifiers of the release are used for the synsets of sources that are read again (build.concepts)
    write("concepts", """SELECT concept_id, any_value(ili) AS ili, any_value(pwn30) AS pwn30, any_value(wd_item) AS wd_item, sum(n_sources)::BIGINT AS n_sources, {}, {} AS layer
                         FROM (SELECT * FROM {} UNION ALL BY NAME SELECT * FROM {}) GROUP BY 1""".format(UNITE.format("ref_sources"), BEST, base("concepts"), new("concepts")))
    write("definitions", """SELECT concept_id, lang, text, sum(n_sources)::BIGINT AS n_sources, {}, {} AS layer
                            FROM (SELECT * FROM {} UNION ALL BY NAME SELECT * FROM {}) GROUP BY 1, 2, 3""".format(UNITE.format("ref_sources"), BEST, base("definitions"), new("definitions")))
    write("relations", """SELECT src_id, relation, tgt_id, sum(n_sources)::BIGINT AS n_sources, {r}, {l} AS layer FROM (
                            SELECT coalesce(ma.new, x.src_id) AS src_id, x.relation, coalesce(mb.new, x.tgt_id) AS tgt_id, x.n_sources, x.ref_sources, x.layer
                            FROM {b} x LEFT JOIN mv ma ON ma.old = x.src_id LEFT JOIN mv mb ON mb.old = x.tgt_id
                            WHERE x.src_id NOT IN (SELECT old FROM gone) AND x.tgt_id NOT IN (SELECT old FROM gone)
                            UNION ALL BY NAME SELECT * FROM {n}) WHERE src_id <> tgt_id GROUP BY 1, 2, 3""".format(
        r=UNITE.format("ref_sources"), l=BEST, b=base("relations"), n=new("relations")))
    write("cognates", """SELECT DISTINCT x.* REPLACE (CASE WHEN x.lexeme_id IN (SELECT old FROM gone) THEN NULL ELSE coalesce(mv.new, x.lexeme_id) END AS lexeme_id)
                         FROM {} x LEFT JOIN mv ON mv.old = x.lexeme_id UNION ALL BY NAME SELECT * FROM {}""".format(base("cognates"), new("cognates")))
    # names of entities: a name of the release gets the support of the new sources; names that it does not have are added
    write("names", """SELECT x.* REPLACE (list_distinct(list_concat(coalesce(x.kinds, []), coalesce(n.kinds, []))) AS kinds, x.n_sources + coalesce(n.n_sources, 0) AS n_sources,
                                          list_distinct(list_concat(coalesce(x.ref_sources, []), coalesce(n.ref_sources, []))) AS ref_sources)
                      FROM {b} x LEFT JOIN {n} n USING (wd_item, lang, name_norm)
                      UNION ALL BY NAME SELECT n.* FROM {n} n ANTI JOIN {b} x USING (wd_item, lang, name_norm)""".format(b=base("names"), n=new("names")))
    write("entity_descriptions", "SELECT * FROM {b} UNION ALL BY NAME SELECT x.* FROM {n} x ANTI JOIN {b} USING (wd_item, lang, text)".format(
        b=base("entity_descriptions"), n=new("entity_descriptions")))

    # inferred links and frequencies: read by lemmatize, concepts and translate
    write("base_freq", "SELECT lexeme_id, sum(freq) AS freq, sum(n_forms)::BIGINT AS n_forms, max(n_sources) AS n_sources FROM {} GROUP BY 1".format(moved_rows("lexeme_freq")))
    write("concept_links", """SELECT DISTINCT ON (lexeme_id, concept_id) x.* FROM {} x ANTI JOIN (SELECT lexeme_id, concept_id FROM {} WHERE concept_id IS NOT NULL) s
                              USING (lexeme_id, concept_id)""".format(moved_rows("concept_links"), new("senses")))
    write("translations_inferred", """SELECT DISTINCT ON (lexeme_a, lexeme_b) x.* REPLACE (split_part(lexeme_a, ':', 1) AS lang_a, split_part(lexeme_b, ':', 1) AS lang_b)
                                      FROM {} x ANTI JOIN {} t USING (lexeme_a, lexeme_b)""".format(pairs("translations_inferred"), new("translations")))
    if has("links"):
        write("links", """SELECT x.* REPLACE (coalesce(mv.new, x.id) AS id) FROM {} x LEFT JOIN mv ON x.part = 'wikidata-lexemes' AND mv.old = x.id
                          WHERE x.part <> 'wikidata-lexemes' OR x.id NOT IN (SELECT old FROM gone)""".format(base("links")))
    # the report counts the combined tables
    for t in b.OUT_TABLES:
        kind = db.execute("SELECT table_type FROM information_schema.tables WHERE table_name = ?", [t]).fetchone()
        if kind:
            db.execute("DROP {} {}".format("VIEW" if "VIEW" in kind[0] else "TABLE", t))
        db.execute("CREATE VIEW {} AS SELECT * FROM {}".format(t, new(t)))
