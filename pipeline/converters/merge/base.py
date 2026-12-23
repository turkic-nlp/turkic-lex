"""Read a published TurkicLex release (N-Quads) back into tables, so that a new version can start from it.

    python3 -m converters.merge.base --release data/turkiclex-2026-12-23      # -> data/base/*.parquet

The release is all that is needed: the raw and converted sources of earlier versions are not. converters.merge.build
--base data/base then merges new sources into these tables with the same matching rules as a build from scratch.

What comes back exactly: entries (language, spelling, part of speech, identifier, support count, licence tier), forms,
senses, concepts and their links, translations, cognate sets, relations, names, and every accepted inferred link with
its confidence. What the release does not hold, and what follows from it:
  * the sources of a row: rows count as evidence 'release'; support counts are kept and new sources are added to them
  * rejected candidates, and the word senses of translation boxes: old inferred links are kept as they are, new ones
    come from the old translations plus the new sources
"""
import argparse
import hashlib
import os
import sys
import time

from ..common.io import ROOT
from ..common.langs import LANGUAGES
from ..common.text import normalize
from ..common.translit import TURKIC, uyghur_uly
from .build import PRIMARY_SCRIPT, q

BASE_IRI = "https://w3id.org/turkiclex/"
OUT = os.environ.get("TURKICLEX_BASE") or os.path.join(ROOT, "data", "base")
TIERS = {"open": "core", "gpl": "gpl", "nc": "nc"}


class Importer:
    def __init__(self, release, out, memory, threads):
        import duckdb
        self.rel, self.out = release, out
        os.makedirs(out, exist_ok=True)
        self.dbfile = os.path.join(out, "_import.duckdb")
        for f in (self.dbfile, self.dbfile + ".wal"):
            if os.path.exists(f):
                os.remove(f)
        self.db = duckdb.connect(self.dbfile)          # on disk: the parsed quads do not fit in memory
        self.db.execute("SET memory_limit='{}'; SET threads={}; SET preserve_insertion_order=false".format(memory, threads))
        self.db.execute("SET temp_directory={}".format(q(os.path.join(out, "_import_tmp"))))
        self.notes = []
        self.t0 = time.time()
        d = self.db
        d.execute("""CREATE MACRO unesc(s) AS replace(replace(replace(replace(replace(replace(s, '\\\\', chr(1)), '\\"', '"'),
                     '\\n', chr(10)), '\\r', chr(13)), '\\t', chr(9)), chr(1), '\\')""")
        d.execute("""CREATE MACRO lit(o) AS CASE WHEN starts_with(o, '"') THEN
                     unesc(substr(o, 2, length(regexp_extract(o, '^(".*")(@[A-Za-z0-9-]+|\\^\\^<[^>]*>)?$', 1, 's')) - 2)) END""")
        d.execute("""CREATE MACRO tag(o) AS regexp_extract(o, '"@([A-Za-z0-9-]+)$', 1)""")
        d.execute("CREATE MACRO rel(x) AS substr(x, {})".format(len(BASE_IRI) + 1))        # x without '<' '>' and base
        # language of an entry; varieties without an ISO code are written glottolog:<code>
        d.execute("""CREATE MACRO lang_of(id) AS CASE WHEN starts_with(id, 'glottolog:') THEN 'glottolog:' || split_part(id, ':', 2)
                                                      ELSE split_part(id, ':', 1) END""")
        d.execute("""CREATE MACRO lexeme(x) AS split_part(rel(x), '/', 1) || ':' ||
                     url_decode(regexp_extract(rel(x), '^[^/]+/entry/(.*)_[^_]*$', 1)) || '#' || regexp_extract(rel(x), '_([^_]*)$', 1)""")
        d.execute("CREATE TABLE tagmap(tag VARCHAR, lang VARCHAR)")
        d.executemany("INSERT INTO tagmap VALUES (?, ?)", [(l["bcp47"], l["code"]) for l in LANGUAGES])

    def sql(self, s, label=None):
        t = time.time()
        r = self.db.execute(s)
        if label:
            print("  {} ({:.0f} s)".format(label, time.time() - t), file=sys.stderr, flush=True)
        return r

    def one(self, s):
        return self.db.execute(s).fetchone()[0]

    def quads(self, name, files):
        """table <name>(s, p, o, layer): subject without <>, last part of the predicate, object (IRIs without <>)"""
        parts = []
        for layer, rel in files:
            path = os.path.join(self.rel, rel + ".nq.gz")
            if not os.path.exists(path):
                path = path[:-3]
            if not os.path.exists(path):
                self.notes.append("not in the release: " + rel)
                continue
            parts.append("""SELECT line, '{}' AS layer FROM read_csv({}, columns={{'line': 'VARCHAR'}}, header=false, delim='\\x01', quote='',
                            escape='', auto_detect=false, max_line_size=20000000, parallel=false)""".format(layer, q(path)))
        src = " UNION ALL ".join(parts) or "SELECT NULL::VARCHAR AS line, NULL::VARCHAR AS layer WHERE false"
        self.sql("""CREATE OR REPLACE TABLE {n} AS
            SELECT s, regexp_extract(substr(r, 2, strpos(r, '>') - 2), '[^#/]+$') AS p,
                   CASE WHEN starts_with(o0, '<') THEN substr(o0, 2, length(o0) - 2) ELSE o0 END AS o, layer
            FROM (SELECT s, r, regexp_replace(substr(r, strpos(r, '>') + 2), ' <[^<> ]*> \\.$', '') AS o0, layer
                  FROM (SELECT substr(line, 2, strpos(line, '>') - 2) AS s, substr(line, strpos(line, '>') + 2) AS r, layer
                        FROM ({src}) WHERE starts_with(line, '<')))""".format(n=name, src=src), "read " + ", ".join(f[1] for f in files))

    def tiers(self, name):
        return [(layer, "{}/{}".format(tier, name)) for tier, layer in TIERS.items()]

    def copy(self, table, select):
        path = os.path.join(self.out, table + ".parquet")
        self.sql("COPY ({}) TO {} (FORMAT PARQUET, COMPRESSION ZSTD, ROW_GROUP_SIZE 200000)".format(select, q(path)))
        n = self.one("SELECT count(*) FROM read_parquet({})".format(q(path)))
        print("{}: {:,}".format(table, n), file=sys.stderr, flush=True)
        self.notes.append("{}: {:,} rows".format(table, n))

    LANG = "coalesce((SELECT lang FROM tagmap WHERE tagmap.tag = {t}), {t})"

    # --------------------------------------------------------------------------------------------- parts
    def lexemes(self):
        self.quads("x", self.tiers("lexicon"))
        self.sql("""CREATE OR REPLACE TABLE sp AS
            SELECT lexeme(replace(s, '#canonical', '')) AS lexeme_id, lit(o) AS form, tag(o) AS tg
            FROM x WHERE p = 'writtenRep'""", "spellings")
        prim = " ".join("WHEN '{}' THEN '{}'".format(k, v) for k, v in PRIMARY_SCRIPT.items())
        self.sql("""CREATE OR REPLACE TABLE sp2 AS
            SELECT lexeme_id, any_value(form) FILTER (WHERE ends_with(tg, '-x-cts')) AS cts,
                   min(form) FILTER (WHERE tg = 'ug-Latn' AND n_arab) AS uly,
                   any_value(form) FILTER (WHERE tg = 'ug-Arab') AS uey,
                   list(DISTINCT {{'script': CASE WHEN regexp_matches(tg, '-[A-Z][a-z]{{3}}$') THEN right(tg, 4)
                                                 WHEN position('-x-' IN tg) > 0 THEN coalesce(CASE split_part(lexeme_id, ':', 1) {} END, '')
                                                 ELSE '' END, 'form': form}})
                       FILTER (WHERE NOT ends_with(tg, '-x-cts') AND NOT (tg = 'ug-Latn' AND n_arab AND form = uly0)) AS spellings
            FROM (SELECT *, bool_or(tg = 'ug-Arab') OVER (PARTITION BY lexeme_id) AS n_arab,
                         min(form) FILTER (WHERE tg = 'ug-Latn') OVER (PARTITION BY lexeme_id) AS uly0 FROM sp) GROUP BY 1""".format(prim))
        self.sql("""CREATE OR REPLACE TABLE lexemes AS
            WITH e AS (SELECT lexeme(s) AS lexeme_id, any_value(layer) AS layer,
                              any_value(lit(o)) FILTER (WHERE p = 'label') AS lemma,
                              any_value(lit(o)) FILTER (WHERE p = 'upos') AS upos,
                              any_value(lit(o)) FILTER (WHERE p = 'qualityTier') AS quality,
                              any_value(try_cast(lit(o) AS BIGINT)) FILTER (WHERE p = 'supportCount') AS n_sources,
                              any_value(try_cast(lit(o) AS BIGINT)) FILTER (WHERE p = 'corpusFrequency') AS freq
                       FROM x WHERE p IN ('label', 'upos', 'qualityTier', 'supportCount', 'corpusFrequency') AND position('#' IN s) = 0
                         AND position('/entry/' IN s) > 0 GROUP BY 1)
            SELECT lexeme_id, lang_of(lexeme_id) AS lang, regexp_extract(substr(lexeme_id, length(lang_of(lexeme_id)) + 2), '^(.*)#[^#]*$', 1) AS key, upos, lemma,
                   cts, uly, uey, spellings, n_sources, []::VARCHAR[] AS ref_sources, ['release'] AS evidence, layer,
                   coalesce(quality, '') AS quality, '' AS flag, key LIKE '% %' AS mwe, freq
            FROM e LEFT JOIN sp2 USING (lexeme_id)""", "entries")
        # Uyghur entries known in Latin script only: the Latin spelling is the ULY form too
        self.sql("""UPDATE lexemes SET uly = spellings[1].form WHERE lang = 'uig' AND uly IS NULL AND uey IS NULL
                    AND len(spellings) = 1 AND spellings[1].script = 'Latn'""")
        bad = self.one("SELECT count(*) FROM lexemes WHERE lemma IS NULL OR upos IS NULL OR lexeme_id <> lang || ':' || key || '#' || upos")
        if bad:
            sys.exit("{:,} entries could not be read back; is this a TurkicLex release?".format(bad))
        self.copy("lexemes", "SELECT * EXCLUDE (freq) FROM lexemes")
        self.copy("lexeme_freq", "SELECT lexeme_id, freq::DOUBLE AS freq, 1::BIGINT AS n_forms, 1::BIGINT AS n_sources FROM lexemes WHERE freq > 0")
        self.sql("DROP TABLE x; DROP TABLE sp; DROP TABLE sp2")

    def forms(self):
        """13 million forms: written in buckets; the matching key is computed again and checked against the identifier"""
        import pyarrow as pa
        import pyarrow.parquet as pq
        self.quads("x", self.tiers("forms"))
        path = os.path.join(self.out, "forms.parquet")
        w, n, off, buckets = None, 0, 0, 12
        for b in range(buckets):
            rel_ = self.db.sql("""SELECT lexeme(split_part(s, '#f-', 1)) AS lexeme_id, '' AS form_norm,
                       any_value(lit(o)) FILTER (WHERE p = 'writtenRep' AND NOT ends_with(tag(o), '-x-cts')) AS form,
                       any_value(lit(o)) FILTER (WHERE p = 'writtenRep' AND ends_with(tag(o), '-x-cts')) AS cts,
                       NULL::VARCHAR AS uly, NULL::VARCHAR AS uey,
                       any_value(regexp_extract(tag(o), '-([A-Z][a-z]{{3}})$', 1)) FILTER (WHERE p = 'writtenRep' AND NOT ends_with(tag(o), '-x-cts')) AS script,
                       list(DISTINCT lit(o)) FILTER (WHERE p = 'formKind') AS kinds, list(DISTINCT lit(o)) FILTER (WHERE p = 'morphTags') AS tags,
                       1::BIGINT AS n_sources, any_value(layer) AS layer, split_part(s, '#f-', 2) AS id
                FROM x WHERE p IN ('writtenRep', 'formKind', 'morphTags') AND position('#f-' IN s) > 0 AND hash(s) % {n} = {b}
                GROUP BY s""".format(n=buckets, b=b))
            t = (getattr(rel_, "to_arrow_table", None) or rel_.fetch_arrow_table)()
            norm = [normalize(f or "", i.split(":", 1)[0]) for i, f in zip(t["lexeme_id"].to_pylist(), t["form"].to_pylist())]
            off += sum(hashlib.md5(x.encode()).hexdigest()[:12] != i for x, i in zip(norm, t["id"].to_pylist()))
            t = t.set_column(1, "form_norm", pa.array(norm, type=pa.string())).drop_columns(["id"])
            if w is None:
                w = pq.ParquetWriter(path, t.schema, compression="zstd")
            w.write_table(t, row_group_size=200000)
            n += t.num_rows
            print("  forms {}/{}: {:,}".format(b + 1, buckets, n), file=sys.stderr, flush=True)
        w.close()
        self.notes.append("forms: {:,} rows; {:,} get a new form identifier".format(n, off))
        self.sql("DROP TABLE x")

    def concepts(self):
        self.quads("x", self.tiers("concepts"))
        self.quads("li", [("cc0", "links/ili")])
        self.quads("lw", [("cc0", "links/wikidata")])
        # a concept without an ILI has a hashed identifier; it is kept as tlx:<id>, or wd:<item> when it was a Wikidata item
        self.sql("""CREATE OR REPLACE TABLE cwd AS SELECT rel(s) AS c, min(regexp_extract(o, 'Q[0-9]+$')) AS wd FROM lw
                    WHERE starts_with(rel(s), 'concept/') GROUP BY 1""")
        self.sql("""CREATE OR REPLACE MACRO cid(c) AS CASE WHEN regexp_matches(c, '^concept/i[0-9]+$') THEN 'ili:' || substr(c, 9)
                    ELSE 'tlx:' || substr(c, 9) END""")
        self.sql("""CREATE OR REPLACE TABLE concepts AS
            WITH a AS (SELECT rel(s) AS c, any_value(layer) AS layer, any_value(lit(o)) FILTER (WHERE p = 'wn30Offset') AS pwn30
                       FROM x WHERE p IN ('type', 'wn30Offset') GROUP BY 1),
                 i AS (SELECT rel(s) AS c, any_value(regexp_extract(o, '[^/]+$')) AS ili FROM li GROUP BY 1)
            SELECT cid(a.c) AS concept_id, i.ili, a.pwn30, cwd.wd AS wd_item, 1::BIGINT AS n_sources, []::VARCHAR[] AS ref_sources, a.layer
            FROM a LEFT JOIN i USING (c) LEFT JOIN cwd USING (c)""", "concepts")
        self.copy("concepts", "SELECT * FROM concepts")
        self.copy("definitions", """SELECT DISTINCT cid(rel(s)) AS concept_id, {} AS lang, lit(o) AS text, 1::BIGINT AS n_sources, []::VARCHAR[] AS ref_sources,
                                  layer FROM x WHERE p = 'definition'""".format(self.LANG.format(t="tag(o)")))
        self.sql("DROP TABLE x; DROP TABLE li")

    def senses(self):
        self.quads("x", self.tiers("senses"))
        self.sql("""CREATE OR REPLACE TABLE se AS SELECT o AS s, any_value(lexeme(s)) AS lexeme_id FROM x WHERE p = 'sense' GROUP BY 1""")
        self.sql("""CREATE OR REPLACE TABLE senses AS
            WITH a AS (SELECT s, any_value(layer) AS layer, any_value(cid(rel(o))) FILTER (WHERE p = 'isLexicalizedSenseOf') AS concept_id,
                              any_value(try_cast(lit(o) AS BIGINT)) FILTER (WHERE p = 'supportCount') AS n_sources,
                              list(DISTINCT {{'lang': {lang}, 'text': lit(o)}}) FILTER (WHERE p = 'definition') AS glosses,
                              list(DISTINCT lit(o)) FILTER (WHERE p = 'example') AS examples
                       FROM x WHERE p <> 'sense' GROUP BY 1)
            SELECT CASE WHEN concept_id IS NOT NULL THEN lexeme_id || '|' || concept_id
                        ELSE lexeme_id || '|g:' || md5(coalesce(glosses[1].lang, '') || '|' || lower(trim(coalesce(glosses[1].text, '')))) END AS sense_id,
                   lexeme_id, concept_id, glosses, examples, NULL::VARCHAR[] AS domains, coalesce(n_sources, 1) AS n_sources, []::VARCHAR[] AS ref_sources,
                   layer, regexp_extract(s, '[^/]+$') AS iri
            FROM a JOIN se USING (s)""".format(lang=self.LANG.format(t="tag(o)")), "senses")
        self.copy("senses", "SELECT * FROM senses")
        self.sql("DROP TABLE x; DROP TABLE se; DROP TABLE senses")

    def translations(self):
        self.quads("x", self.tiers("translations"))
        # the confidence of a translation is that of its best kind of evidence (scripts/export_kg.py, EVIDENCE_CONF), so
        # it tells that kind; other kinds are only known as lexicon / corpus / cognate
        self.copy("translations", """
            WITH a AS (SELECT s, any_value(layer) AS layer, any_value(lexeme(o)) FILTER (WHERE p = 'source') AS a, any_value(lexeme(o)) FILTER (WHERE p = 'target') AS b,
                              any_value(try_cast(lit(o) AS BIGINT)) FILTER (WHERE p = 'supportCount') AS n, any_value(try_cast(lit(o) AS DOUBLE)) FILTER (WHERE p = 'confidence') AS c,
                              any_value(lit(o)) FILTER (WHERE p = 'relationType') AS rl, coalesce(list(DISTINCT lit(o)) FILTER (WHERE p = 'evidence'), []) AS ev
                       FROM x WHERE p IN ('source', 'target', 'supportCount', 'confidence', 'relationType', 'evidence') GROUP BY 1),
                 t AS (SELECT *, CASE round(c, 2) WHEN 0.76 THEN 'wiktionary' WHEN 0.77 THEN 'cognate' WHEN 0.45 THEN 'apertium' WHEN 0.42 THEN 'dictionary'
                                 WHEN 0.24 THEN 'parallel' WHEN 0.21 THEN 'alignment'
                                 ELSE CASE WHEN list_contains(ev, 'lexicon') THEN 'wikidata' ELSE 'corpus' END END AS top FROM a)
            SELECT least(a, b) AS lexeme_a, greatest(a, b) AS lexeme_b, coalesce(rl, 'equivalent') AS relation, coalesce(n, 1) AS n_sources, coalesce(n, 1) AS n_rows,
                   list_distinct([top] || CASE WHEN list_contains(ev, 'lexicon') AND top IN ('cognate', 'corpus', 'parallel', 'alignment') THEN ['dictionary'] ELSE [] END
                     || CASE WHEN list_contains(ev, 'corpus') AND top NOT IN ('corpus', 'parallel', 'alignment') THEN ['alignment'] ELSE [] END
                     || CASE WHEN list_contains(ev, 'cognate') AND top <> 'cognate' THEN ['cognate'] ELSE [] END) AS evidence,
                   NULL::DOUBLE AS max_dice, layer
            FROM t WHERE a IS NOT NULL AND b IS NOT NULL""")
        self.sql("DROP TABLE x")

    def inferred(self):
        self.quads("x", [("core", "open/inferred")])
        self.copy("translations_inferred", """
            WITH a AS (SELECT s, any_value(lexeme(o)) FILTER (WHERE p = 'source') AS a, any_value(lexeme(o)) FILTER (WHERE p = 'target') AS b,
                              any_value(lit(o)) FILTER (WHERE p = 'inferredBy') AS accepted_by, any_value(try_cast(lit(o) AS DOUBLE)) FILTER (WHERE p = 'confidence') AS conf,
                              any_value(try_cast(lit(o) AS BIGINT)) FILTER (WHERE p = 'pivotLanguages') AS n_pivot_langs,
                              any_value(try_cast(lit(o) AS DOUBLE)) FILTER (WHERE p = 'spellingSimilarity') AS cts_sim,
                              any_value(try_cast(lit(o) AS DOUBLE)) FILTER (WHERE p = 'cognateSimilarity') AS cog_sim
                       FROM x WHERE position('/link/' IN s) > 0 GROUP BY 1)
            SELECT least(a, b) AS lexeme_a, greatest(a, b) AS lexeme_b, split_part(least(a, b), ':', 1) AS lang_a, split_part(greatest(a, b), ':', 1) AS lang_b,
                   n_pivot_langs, cts_sim, cog_sim, accepted_by, true AS accepted, 0 AS round, 'core' AS layer, conf FROM a WHERE a IS NOT NULL AND b IS NOT NULL""")
        self.copy("concept_links", """
            WITH e AS (SELECT o AS s, any_value(lexeme(s)) AS lexeme_id FROM x WHERE p = 'sense' GROUP BY 1),
                 a AS (SELECT s, any_value(cid(rel(o))) FILTER (WHERE p = 'isLexicalizedSenseOf') AS concept_id,
                              any_value(try_cast(lit(o) AS DOUBLE)) FILTER (WHERE p = 'confidence') AS conf
                       FROM x WHERE position('/sense/' IN s) > 0 AND p IN ('isLexicalizedSenseOf', 'confidence') GROUP BY 1)
            SELECT lexeme_id, concept_id, split_part(lexeme_id, ':', 1) AS lang, NULL::DOUBLE AS score, NULL::VARCHAR AS tier, 0 AS round, 'core' AS layer,
                   true AS accepted, conf, regexp_extract(s, '[^/]+$') AS iri
            FROM a JOIN e USING (s) WHERE concept_id IS NOT NULL""")
        self.sql("DROP TABLE x")

    def cognates(self):
        self.quads("x", self.tiers("cognates"))
        self.quads("lc", [("core", "links/concepticon")])
        self.copy("cognates", """
            WITH c AS (SELECT s, lit(o) AS concept FROM x WHERE p IN ('wn30Offset', 'note')
                       UNION SELECT s, 'concepticon:' || regexp_extract(o, '[^/]+$') FROM lc),
                 m AS (SELECT s, layer, CASE WHEN p = 'member' THEN lexeme(o) END AS lexeme_id, CASE WHEN p = 'memberForm' THEN lit(o) END AS f,
                              CASE WHEN p = 'memberForm' THEN {lang} END AS l
                       FROM x WHERE p IN ('member', 'memberForm'))
            SELECT DISTINCT 'tlx:' || regexp_extract(m.s, '[^/]+$') AS set_id, coalesce(m.l, lx.lang) AS lang, coalesce(m.f, lx.lemma) AS form, lx.cts AS cts,
                   m.lexeme_id, c.concept, m.layer
            FROM m LEFT JOIN c USING (s) LEFT JOIN lexemes lx ON lx.lexeme_id = m.lexeme_id""".format(lang=self.LANG.format(t="tag(o)")))
        self.sql("DROP TABLE x; DROP TABLE lc")

    def relations(self):
        self.quads("x", self.tiers("relations"))
        node = "CASE WHEN position('/entry/' IN {c}) > 0 THEN lexeme({c}) ELSE cid(rel({c})) END"
        self.copy("relations", """SELECT DISTINCT {} AS src_id, p AS relation, {} AS tgt_id, 1::BIGINT AS n_sources, []::VARCHAR[] AS ref_sources, layer
                                  FROM x""".format(node.format(c="s"), node.format(c="o")))
        self.sql("DROP TABLE x")

    def entities(self):
        self.quads("x", [("cc0", "open/entities"), ("nc", "nc/entities")])
        item = "CASE WHEN regexp_matches(s, '/entity/Q[0-9]+$') THEN regexp_extract(s, 'Q[0-9]+$') ELSE '' END"
        lang = self.LANG.format(t="regexp_replace(tag(o), '-[A-Z][a-z]{3}$', '')")
        self.copy("names", """SELECT wd_item, lang, lower(name) AS name_norm, name, NULL::VARCHAR AS cts, NULL::VARCHAR AS uly, NULL::VARCHAR AS uey,
                       min(script) AS script, ['name'] AS kinds, NULL::VARCHAR[] AS sites, 1::BIGINT AS n_sources, []::VARCHAR[] AS ref_sources, min(layer) AS layer
                FROM (SELECT {i} AS wd_item, {l} AS lang, lit(o) AS name, regexp_extract(tag(o), '-([A-Z][a-z]{{3}})$', 1) AS script, layer FROM x WHERE p = 'label')
                GROUP BY ALL""".format(i=item, l=lang))
        self.copy("entity_descriptions", """SELECT DISTINCT {} AS wd_item, {} AS lang, lit(o) AS text, 1::BIGINT AS n_sources, []::VARCHAR[] AS ref_sources, layer
                                            FROM x WHERE p = 'description'""".format(item, self.LANG.format(t="tag(o)")))
        self.sql("DROP TABLE x")

    def links(self):
        self.quads("a", [("cc0", "links/wikidata-lexemes")])
        self.quads("b", [("core", "links/geonames")])
        self.copy("links", """SELECT 'wikidata-lexemes' AS part, lexeme(s) AS id, o AS target FROM a
                              UNION ALL SELECT 'geonames', regexp_extract(s, '[^/]+$'), o FROM b""")

    PARTS = ("lexemes", "concepts", "senses", "translations", "inferred", "cognates", "relations", "links", "forms", "entities")

    def run(self, only=()):
        for part in self.PARTS:
            if only and part not in only:
                continue
            print("== " + part, file=sys.stderr, flush=True)
            getattr(self, part)()
        self.sql("CHECKPOINT")
        self.db.close()
        os.remove(self.dbfile)
        with open(os.path.join(self.out, "BASE.md"), "w", encoding="utf-8") as fh:
            fh.write("# Base: {}\n\n_read back in {:.0f} min_\n\n".format(os.path.basename(os.path.abspath(self.rel)), (time.time() - self.t0) / 60) +
                     "\n".join("- " + n for n in self.notes) + "\n")


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--release", required=True, help="unpacked release folder (with open/, gpl/, nc/, links/)")
    ap.add_argument("--out", default=OUT)
    ap.add_argument("--memory", default="4GB")
    ap.add_argument("--threads", type=int, default=4)
    ap.add_argument("--only", default="", help="forms, entities or links: read only these again (the other parts depend on each other)")
    a = ap.parse_args(argv)
    if not os.path.isdir(os.path.join(a.release, "open")):
        sys.exit("no open/ folder in " + a.release)
    Importer(a.release, a.out, a.memory, a.threads).run([x for x in a.only.split(",") if x])


if __name__ == "__main__":
    sys.exit(main())
