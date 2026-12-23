"""Stage 4 / step 0: merge all normalised sources into one set of OntoLex-shaped tables (no inference).

    pip3 install duckdb                         # once
    python3 -m converters.merge.build           # data/normalized/* -> data/merged/*.parquet + MERGE.md
    python3 -m converters.merge.build --memory 8GB --threads 4
    python3 -m converters.merge.build --base data/base       # add the new sources in data/normalized to an earlier release

With --base (tables of converters.merge.base) the entries of the release take part in the joins with their support
counts, so a new source meets the same matching rules as in a build from scratch; every other table of the release is
then added to the new ones (converters.merge.combine).

What step 0 does
  * lexemes      one row per (language, matching key, POS). Words are joined across sources and scripts:
                 - matching key = the normalised spelling in the language's main script (kaz Cyrillic, uzb Latin,
                   uig Arabic ...); a word written in another script of the same language is joined through its
                   CTS spelling when exactly one main-script word has that CTS (kaz 'su' -> су); Uyghur Latin (ULY)
                   is joined through its Arabic spelling
                 - a word with unknown POS (X) joins the entry of the same spelling with the most sources
                 Words come from entries and from dictionary/Wiktionary translations. Corpus pairs (align-*, bitext-*,
                 opus-dic), cognate lists and word counts never create entries; they only link to existing ones.
  * forms        inflected/variant/script forms per lexeme (from entries' forms tables)
  * senses       one per (lexeme, concept) where a concept is known, else one per distinct gloss
  * concepts     ILI concepts (ili:i…), Wikidata items used as senses (wd:Q…), source synsets without ILI
                 (kenet:…, tatwordnet:…); Starlang ENG31 links are turned into ILI ids
  * definitions  concept definitions (CILI/OEWN English, wordnet synset glosses in Turkic languages)
  * translations one row per unordered lexeme pair, with evidence types and support counts
  * translation_groups  words of one sense-labelled translation box (group_id, label = gloss, role head/member)
  * corpus_pairs corpus word pairs whose words are not (yet) entries: inflected forms, phrases (input of step 1)
  * names        Wikidata/Wikipedia/GeoNames/Qazan names per item and language; labels in a script the language
                 does not use (CJK character items labelled in every language) are dropped
  * entity_descriptions  Wikidata descriptions and Wikipedia first sentences (wd item, lang, text)
  * attestations word counts per (language, key), linked to a lexeme when one exists
  * cognates     cognate-set members, linked to lexemes when one exists
  * relations    wordnet and dictionary relations between concepts or lexemes (Wikipedia article links and
                 Wikidata statements stay in data/normalized: they are entity graph, not lexicon)

Provenance: source names are kept only for the reference graphs in REF_SOURCES
(wordnets, Wikidata, Wikipedia, Wiktionary, GeoNames, Apertium), and only on lexemes, senses, concepts and
definitions; translations, forms and cognates carry counts, evidence types and layers but no source names. Every
other source counts in n_sources and in the licence layer. Each row's layer is the least restrictive layer among the sources that contributed it
(cc0 < core < gpl < nc < eval).
"""
import argparse
import json
import os
import re
import shutil
import sys
import time

from ..common.io import ROOT, INTERIM
from ..common.translit import TURKIC, variants
from ..common.text import normalize
from ..normalize.run import SCRIPTS, WORD_COLS, SUFFIXES
from ..common.schema import TABLES

NORMALIZED = os.environ.get("TURKICLEX_NORMALIZED") or os.path.join(ROOT, "data", "normalized")
MERGED = os.environ.get("TURKICLEX_MERGED") or os.path.join(ROOT, "data", "merged")
# inflected forms that were stored as lexemes (evaluation.lemma_check verdict 'form-of'): with one source only they
# are merged into the lexeme they inflect (TURKICLEX_DEMOTE=0 turns this off; TURKICLEX_DEMOTE_MAX_SOURCES=n)
LEMMA_CHECK = os.environ.get("TURKICLEX_DEMOTE_LIST") or os.path.join(ROOT, "data", "eval", "demote_forms.parquet")
CILI = os.environ.get("TURKICLEX_CILI") or os.path.join(ROOT, "data", "raw", "cili")

REF_SOURCES = {
    "oewn": "OEWN", "cili": "CILI", "kenet": "KeNet", "balkanet-twn": "BalkaNet", "starlang-wordnets": "Starlang",
    "tatwordnet": "TatWordNet", "uzwordnet": "UZWORDNET", "uyghur-wordnet": "Uyghur WordNet", "omw-wikt": "OMW",
    "wikidata-slice": "Wikidata", "wikidata-lexemes": "Wikidata", "wikipedia": "Wikipedia", "ruwiki": "Wikipedia",
    "geonames": "GeoNames", "wiktextract-en": "Wiktionary", "wiktextract-tr": "Wiktionary",
    "wiktextract-ru": "Wiktionary", "wiktextract-fr": "Wiktionary", "wiktextract-de": "Wiktionary",
    "ruwikt-tables": "Wiktionary", "wiktionary-native": "Wiktionary", "apertium-bidix": "Apertium",
    "apertium-mono": "Apertium", "apertium-rus-bidix": "Apertium", "apertium-rus-mono": "Apertium",
    "odenet": "OdeNet", "wolf": "WOLF", "dbnary-ru": "DBnary", "dbnary-tr": "DBnary",
}
WORDNETS = {"oewn", "kenet", "balkanet-twn", "starlang-wordnets", "tatwordnet", "uzwordnet", "uyghur-wordnet",
            "omw-wikt", "odenet", "wolf"}
LAYERS = ["cc0", "core", "gpl", "nc", "eval"]
BASE_SRC = "turkiclex-release"        # the release that a build starts from (--base)
# number of sources of a group of mentions; the release counts with the support it had
N_SRC = "(count(DISTINCT src) FILTER (WHERE src <> '{b}') + coalesce(max(support), 0))".format(b=BASE_SRC)
N_DICT = "(count(DISTINCT src) FILTER (WHERE src <> '{b}' AND src NOT LIKE 'corpus-lexemes-%') + coalesce(max(support), 0))".format(b=BASE_SRC)
NOT_LATIN = "('kaz', 'tat', 'kir', 'bak', 'chv', 'sah')"
LAYER_OVERRIDES = os.environ.get("TURKICLEX_LAYER_OVERRIDES") or os.path.join(ROOT, "config", "layer_overrides.json")


def layer_overrides():
    """(sources whose 'eval' rows become 'nc', sources whose rows are all 'eval', sources whose rows are all 'core')
    from config/layer_overrides.json"""
    if not os.path.exists(LAYER_OVERRIDES):
        return set(), set(), set()
    import json
    with open(LAYER_OVERRIDES, encoding="utf-8") as f:
        d = json.load(f)
    return set(d.get("nc", [])), set(d.get("eval", [])), set(d.get("core", []))


def layer_expr(src_col="src", layer_col="layer"):
    """SQL for a row's licence layer after config/layer_overrides.json"""
    to_nc, to_eval, to_core = layer_overrides()
    lit = lambda xs: "(" + ", ".join("'{}'".format(x.replace("'", "''")) for x in sorted(xs)) + ")"
    e = layer_col
    if to_nc:
        e = "CASE WHEN {s} IN {l} AND {c} = 'eval' THEN 'nc' ELSE {e} END".format(s=src_col, l=lit(to_nc), c=layer_col, e=e)
    if to_eval:
        e = "CASE WHEN {s} IN {l} THEN 'eval' ELSE {e} END".format(s=src_col, l=lit(to_eval), e=e)
    if to_core:
        e = "CASE WHEN {s} IN {l} THEN 'core' ELSE {e} END".format(s=src_col, l=lit(to_core), e=e)
    return e


def corpus_source(src):
    return src.startswith("align-") or src.startswith("bitext-") or src == "opus-dic"


def evidence_type(src):
    if src.startswith("corpus-lexemes"):
        return "corpus"
    if src.startswith("align-") or src == "opus-dic":
        return "alignment"
    if src.startswith("bitext-"):
        return "parallel"
    if src.startswith("wiktextract") or src.startswith("dbnary") or src in ("ruwikt-tables", "wiktionary-native"):
        return "wiktionary"
    if src.startswith("apertium"):
        return "apertium"
    if src in WORDNETS or src == "cili":
        return "wordnet"
    if src.startswith("wikidata"):
        return "wikidata"
    if src in ("cognet", "gh-tonga-starling", "turk-tili", "cldf", "krc-vocabulary"):
        return "cognate"
    return "dictionary"


PRIMARY_SCRIPT = {
    "tur": "Latn", "aze": "Latn", "azb": "Arab", "uzb": "Latn", "kaz": "Cyrl", "kir": "Cyrl", "tuk": "Latn",
    "tat": "Cyrl", "bak": "Cyrl", "uig": "Arab", "crh": "Latn", "chv": "Cyrl", "sah": "Cyrl", "kaa": "Latn",
    "gag": "Latn", "krc": "Cyrl", "kum": "Cyrl", "nog": "Cyrl", "tyv": "Cyrl", "kjh": "Cyrl", "alt": "Cyrl",
    "atv": "Cyrl", "cjs": "Cyrl", "dlg": "Cyrl", "kdr": "Latn", "klj": "Latn", "slr": "Latn", "ybe": "Latn",
    "ota": "Arab", "chg": "Arab", "otk": "Latn", "trk-pro": "Latn",
}


def primary_script(lang):
    """Main script of a Turkic language (the matching key is built in it); None for other languages."""
    return PRIMARY_SCRIPT.get(lang)


def tables_present(name):
    import glob
    return sorted(glob.glob(os.path.join(NORMALIZED, "*", name + ".parquet")))


def q(path):
    return "'" + path.replace("'", "''") + "'"


class Builder:
    def __init__(self, memory, threads, base=None):
        import duckdb
        os.makedirs(MERGED, exist_ok=True)
        self.base = base
        self.tmp = os.path.join(MERGED, "_duckdb_tmp")
        os.makedirs(self.tmp, exist_ok=True)
        self.db = duckdb.connect()
        self.db.execute("SET memory_limit='{}'".format(memory))
        self.db.execute("SET max_temp_directory_size='{}'".format(os.environ.get("TURKICLEX_TMP_MAX", "15GiB")))
        self.done_files = set()       # tables already written as parquet (partitioned ones)
        self.db.execute("SET threads={}".format(threads))
        self.db.execute("SET temp_directory={}".format(q(self.tmp)))
        self.db.execute("SET preserve_insertion_order=false")
        self.notes = []
        self.t0 = time.time()

    def sql(self, s, label=None):
        t = time.time()
        r = self.db.execute(s)
        if label:
            print("  {} ({:.1f} s)".format(label, time.time() - t), file=sys.stderr, flush=True)
        return r

    def one(self, s):
        return self.db.execute(s).fetchone()[0]

    # ----------------------------------------------------------------------------------------- inputs
    def view(self, table, exclude=()):
        """src_<table>: all sources' <table>.parquet with a src column; every schema column exists (NULL if absent)."""
        files = [f for f in tables_present(table) if os.path.basename(os.path.dirname(f)) not in exclude]
        name = "src_" + table
        want = list(TABLES.get(table, []))
        for col, _ in WORD_COLS.get(table, []):
            want += ["{}_{}".format(col, s) for s in SUFFIXES]
        if files:
            flist = "[" + ", ".join(q(f) for f in files) + "]"
            self.sql("""CREATE OR REPLACE VIEW {n}_raw AS
                        SELECT regexp_extract(filename, '([^/\\\\]+)[/\\\\][^/\\\\]+$', 1) AS src, *
                        FROM read_parquet({f}, union_by_name=true, filename=true)""".format(n=name, f=flist))
            have = {r[0] for r in self.db.execute("DESCRIBE {}_raw".format(name)).fetchall()}
            cols = ", ".join(('{} AS "layer"'.format(layer_expr()) if c == "layer" else '"{0}"'.format(c))
                             if c in have else 'NULL::VARCHAR AS "{0}"'.format(c)
                             for c in want if c != "src")
            # evaluation-only data never enters the graph: rows whose layer is 'eval' after
            # config/layer_overrides.json, and every row of a source forced to 'eval' (tables without a layer column)
            where = ""
            if os.environ.get("TURKICLEX_KEEP_EVAL", "0") != "1":
                to_eval = layer_overrides()[1]
                cond = []
                if "layer" in have:
                    cond.append("coalesce({}, '') <> 'eval'".format(layer_expr()))
                if to_eval:
                    cond.append("src NOT IN (" + ", ".join("'{}'".format(x.replace("'", "''")) for x in sorted(to_eval)) + ")")
                if cond:
                    where = " WHERE " + " AND ".join(cond)
            self.sql("CREATE OR REPLACE VIEW {n} AS SELECT src, {c} FROM {n}_raw{w}".format(n=name, c=cols, w=where))
        else:
            cols = ", ".join('NULL::VARCHAR AS "{0}"'.format(c) for c in want if c != "src")
            self.sql("CREATE OR REPLACE VIEW {n} AS SELECT NULL::VARCHAR AS src, {c} WHERE false".format(n=name, c=cols))
        return bool(files)

    def setup(self):
        for t in ("entries", "forms", "senses", "concepts", "translations", "cognates", "attestations", "entities",
                  "descriptions"):
            self.view(t)
        self.view("relations", exclude=("wikipedia",))      # 133M article links: entity graph, not merged
        srcs = set()
        for t in ("entries", "translations", "senses", "concepts", "entities", "relations", "cognates", "attestations"):
            try:
                srcs.update(r[0] for r in self.db.execute("SELECT DISTINCT src FROM src_" + t).fetchall())
            except Exception:
                pass
        rows = [(s, REF_SOURCES.get(s), evidence_type(s), corpus_source(s)) for s in sorted(srcs) if s]
        if self.base:
            rows.append((BASE_SRC, None, "release", False))
        # layer of each source (tables without a layer column, e.g. concepts and forms, take it from here)
        parts = []
        for t in ("entries", "translations", "senses", "entities", "relations", "cognates", "attestations"):
            try:
                self.db.execute("SELECT layer FROM src_{} LIMIT 0".format(t))
                parts.append("SELECT src, layer FROM src_{}".format(t))
            except Exception:
                pass
        layer_sql = " UNION ALL ".join("SELECT src, mode(layer) AS layer FROM ({}) GROUP BY src".format(p)
                                       for p in parts) or "SELECT NULL::VARCHAR AS src, NULL::VARCHAR AS layer"
        self.sql("CREATE OR REPLACE TABLE src_layer AS SELECT src, mode(layer) AS layer FROM ({}) GROUP BY src"
                 .format(layer_sql))
        have = {r[0] for r in self.db.execute("SELECT src FROM src_layer").fetchall()}
        for d in sorted(srcs):
            if d and d not in have:          # e.g. cili (concepts only): take the layer from its conversion report
                lay = "eval"
                for rep in (os.path.join(INTERIM, d, "REPORT.md"), os.path.join(NORMALIZED, d, "REPORT.md")):
                    if os.path.exists(rep):
                        m = re.search(r"layer: `([^`]+)`", open(rep, encoding="utf-8").read())
                        if m:
                            lay = m.group(1)
                            break
                self.db.execute("INSERT INTO src_layer VALUES (?, ?)", [d, lay])
        self.sql("UPDATE src_layer SET layer = {}".format(layer_expr()))      # config/layer_overrides.json
        to_nc, to_eval, to_core = layer_overrides()
        if to_nc or to_eval or to_core:
            self.notes.append("licence layers from config/layer_overrides.json: {} sources eval -> nc, {} forced to "
                              "eval, {} set to core".format(len(to_nc), len(to_eval), len(to_core)))
        self.sql("CREATE OR REPLACE TABLE srcinfo(src VARCHAR, ref VARCHAR, etype VARCHAR, corpus BOOLEAN)")
        self.db.executemany("INSERT INTO srcinfo VALUES (?, ?, ?, ?)", rows)
        langs = sorted(set(SCRIPTS) | TURKIC)
        self.sql("CREATE OR REPLACE TABLE langinfo(lang VARCHAR, prim VARCHAR, turkic BOOLEAN)")
        self.db.executemany("INSERT INTO langinfo VALUES (?, ?, ?)",
                            [(l, primary_script(l), l in TURKIC) for l in langs])
        self.sql("""CREATE OR REPLACE MACRO lrank(l) AS CASE l WHEN 'cc0' THEN 0 WHEN 'core' THEN 1 WHEN 'gpl' THEN 2
                    WHEN 'nc' THEN 3 ELSE 4 END""")
        self.sql("CREATE OR REPLACE MACRO lname(r) AS ['cc0','core','gpl','nc','eval'][r + 1]")
        self.sql("""CREATE OR REPLACE MACRO qrank(x) AS CASE x WHEN 'gold' THEN 0 WHEN 'silver' THEN 1
                    WHEN 'bronze' THEN 2 ELSE 3 END""")
        self.sql("CREATE OR REPLACE MACRO qname(r) AS ['gold','silver','bronze',''][r + 1]")
        self.sql("CREATE OR REPLACE MACRO jget(x, p) AS CASE WHEN x LIKE '{%' AND json_valid(x) "
                 "THEN json_extract_string(x, p) END")
        self.sql("CREATE OR REPLACE MACRO ckey(c) AS lower(replace(replace(c, 'İ', 'i'), 'I', 'ı'))")
        # matching key before the cross-script join (see module docstring)
        self.sql("""CREATE OR REPLACE MACRO key0(lang, norm, script, cts, uey, prim, turkic) AS
            CASE WHEN norm IS NULL OR norm = '' THEN NULL
                 WHEN lang = 'uig' AND script = 'Arab' THEN norm
                 WHEN lang = 'uig' AND script = 'Latn' AND coalesce(uey, '') <> '' THEN uey
                 WHEN lang = 'uig' THEN CASE WHEN coalesce(cts, '') <> '' THEN 'cts:' || ckey(cts) ELSE 'norm:' || norm END
                 WHEN turkic AND prim IS NOT NULL AND script IS DISTINCT FROM prim THEN
                      CASE WHEN coalesce(cts, '') <> '' THEN 'cts:' || ckey(cts) ELSE 'norm:' || norm END
                 ELSE norm END""")
        ili31 = os.path.join(CILI, "ili-map-pwn31.tab")
        ili30 = os.path.join(CILI, "ili-map-pwn30.tab")
        for name, path in (("ili31", ili31), ("ili30", ili30)):
            if os.path.exists(path):
                self.sql("""CREATE OR REPLACE TABLE {} AS SELECT column0 AS ili, column1 AS off
                            FROM read_csv({}, delim='\t', header=false, columns={{'column0':'VARCHAR','column1':'VARCHAR'}})"""
                         .format(name, q(path)))
            else:
                self.sql("CREATE OR REPLACE TABLE {}(ili VARCHAR, off VARCHAR)".format(name))
                self.notes.append("{} missing: no ILI mapping from it".format(path))

    # ----------------------------------------------------------------------------------------- lexemes
    def mentions(self):
        side = """SELECT t.src, '{kind}' AS kind, NULL AS ref, t.{p}lang AS lang, t.{w} AS word, t.{w}_fixed AS fixed,
                         t.{w}_norm AS norm, t.{w}_script AS script, t.{w}_cts AS cts, t.{w}_uly AS uly,
                         t.{w}_uey AS uey, t.{w}_flag AS flag, coalesce(nullif(t.{p}upos, ''), 'X') AS upos,
                         t.layer, '' AS quality, NULL::BIGINT AS support, NULL::VARCHAR AS bkey
                  FROM src_translations t JOIN srcinfo s USING (src) WHERE NOT s.corpus"""
        self.sql("""CREATE OR REPLACE TABLE m0 AS
            SELECT e.src, 'entry' AS kind, e.src_entry_id AS ref, e.lang, e.lemma AS word, e.lemma_fixed AS fixed,
                   e.lemma_norm AS norm, e.lemma_script AS script, e.lemma_cts AS cts, e.lemma_uly AS uly,
                   e.lemma_uey AS uey, e.lemma_flag AS flag, coalesce(nullif(e.upos, ''), 'X') AS upos, e.layer,
                   coalesce(e.quality, '') AS quality, NULL::BIGINT AS support, NULL::VARCHAR AS bkey
            FROM src_entries e
            UNION ALL """ + side.format(kind="tsrc", p="src_", w="src_lemma") + """
            UNION ALL """ + side.format(kind="ttgt", p="tgt_", w="tgt_lemma") + self.base_mentions(), "mentions")
        self.sql("""CREATE OR REPLACE TABLE m1 AS
            SELECT m.*, l.prim, coalesce(l.turkic, false) AS turkic,
                   coalesce(m.bkey, key0(m.lang, m.norm, m.script, m.cts, m.uey, l.prim, coalesce(l.turkic, false))) AS k0
            FROM m0 m LEFT JOIN langinfo l USING (lang)
            WHERE coalesce(m.norm, '') <> '' AND coalesce(m.lang, '') <> ''
              AND position('[[' IN m.norm) = 0 AND position(']]' IN m.norm) = 0   -- unparsed wiki markup
              AND position('|' IN m.norm) = 0                                      -- ([[#казахский|валюта]])
              AND coalesce(m.flag, '') NOT LIKE 'junk%'          -- sentences, definitions, markup ... (common.clean)""", "keys")
        self.sql("DROP TABLE m0")       # intermediate tables are freed as soon as they are used: an in-memory DuckDB
                                        # keeps every live table in RAM or temp space (15 GiB cap, TURKICLEX_TMP_MAX)
        # Entries of a release were matched with each other when it was built: they keep their key and part of speech, and only
        # new words join them. Two exceptions, both when a new source is the first to tell: an entry known only in another
        # script joins its main-script word, and an entry with unknown part of speech gets one.
        self.sql("CREATE OR REPLACE TABLE basekey AS SELECT DISTINCT lang, k0 AS key, upos FROM m1 WHERE kind = 'base'")
        # cross-script join: secondary-script words -> the main-script word with the same CTS: the only one, or the
        # one that has >= 80% of the mentions (Uzbek qanday 12x next to a scholarly ḳanday 1x blocked the join of
        # Cyrillic қандай and with it ~500k corpus occurrences)
        self.sql("""CREATE OR REPLACE TABLE primcts AS
            WITH c AS (SELECT lang, ckey(cts) AS c, k0, sum(coalesce(support, 1)) AS n FROM m1
                       WHERE turkic AND script = prim AND coalesce(cts, '') <> '' GROUP BY 1, 2, 3)
            SELECT lang, c, first(k0 ORDER BY n DESC, k0) AS key FROM c
            GROUP BY lang, c HAVING max(n) >= 0.8 * sum(n)""", "cts index")
        self.sql("""CREATE OR REPLACE TABLE m2a AS
            SELECT m1.*, CASE WHEN m1.bkey IS NOT NULL AND (p.lang, p.key) IN (SELECT (lang, key) FROM basekey) THEN m1.k0
                              ELSE coalesce(p.key, m1.k0) END AS key0
            FROM m1 LEFT JOIN primcts p ON p.lang = m1.lang AND m1.k0 = 'cts:' || p.c""", "cross-script join")
        self.variant_keys()
        self.sql("""CREATE OR REPLACE TABLE m2 AS
            SELECT m2a.* EXCLUDE (key0), coalesce(km.to_key, m2a.key0) AS key
            FROM m2a LEFT JOIN keymap km ON km.lang = m2a.lang AND km.from_key = m2a.key0""", "variant keys applied")
        self.sql("DROP TABLE m2a")
        self.sql("DROP TABLE m1")
        # POS: a word with unknown POS (X) joins the POS entry of the same spelling with the most sources
        self.sql("""CREATE OR REPLACE TABLE keypos AS
            SELECT lang, key, first(upos ORDER BY n DESC, upos) AS best FROM (          -- ties: deterministic
                SELECT lang, key, upos, {n} AS n FROM m2 WHERE upos <> 'X' GROUP BY 1, 2, 3)
            GROUP BY lang, key""".format(n=N_SRC))
        self.sql("""CREATE OR REPLACE TABLE m3 AS
            SELECT m2.*, CASE WHEN m2.upos <> 'X' OR (m2.kind = 'base' AND (m2.lang, m2.key) IN (SELECT (lang, key) FROM basekey WHERE upos <> 'X'))
                              THEN m2.upos ELSE coalesce(k.best, 'X') END AS pos
            FROM m2 LEFT JOIN keypos k USING (lang, key)""")
        self.sql("DROP TABLE m2")
        self.pos_splits()
        self.foreign_words()
        self.sql("ALTER TABLE m3 ADD COLUMN lexeme_id VARCHAR")
        self.sql("UPDATE m3 SET lexeme_id = lang || ':' || key || '#' || pos")
        self.demote_forms()
        self.sql("""CREATE OR REPLACE TABLE lexemes AS
            SELECT lexeme_id, any_value(lang) AS lang, any_value(key) AS key, any_value(pos) AS upos,
                   coalesce(any_value(fixed) FILTER (WHERE flag = 'label'), mode(fixed) FILTER (WHERE script = prim), mode(fixed)) AS lemma,   -- the release keeps its lemma
                   mode(cts) FILTER (WHERE coalesce(cts, '') <> '') AS cts,
                   mode(uly) FILTER (WHERE coalesce(uly, '') <> '') AS uly,
                   mode(uey) FILTER (WHERE coalesce(uey, '') <> '') AS uey,
                   list(DISTINCT {'script': script, 'form': fixed}) AS spellings,
                   -- corpus-found lexemes (step 1b) count as a source only for words no dictionary has
                   greatest({n}, 1) AS n_sources,
                   list(DISTINCT s.ref) FILTER (WHERE s.ref IS NOT NULL) AS ref_sources,
                   list(DISTINCT s.etype) AS evidence,
                   lname(min(lrank(layer))) AS layer,
                   qname(min(qrank(quality))) AS quality,
                   CASE WHEN bool_and(coalesce(flag, '') = 'script') THEN 'script' ELSE '' END AS flag,
                   any_value(key) LIKE '% %' AS mwe
            FROM m3 JOIN srcinfo s USING (src)
            WHERE lexeme_id NOT IN (SELECT lexeme_id FROM demote)
            GROUP BY lexeme_id""".replace("{n}", N_DICT), "lexemes")
        # lookup for linking: (lang, key) -> best lexeme
        self.sql("""CREATE OR REPLACE TABLE lexkey AS
            SELECT lang, key, first(lexeme_id ORDER BY n_sources DESC, lexeme_id) AS lexeme_id FROM lexemes GROUP BY lang, key""")
        self.sql("CREATE OR REPLACE TABLE entrymap AS SELECT DISTINCT src, ref AS src_entry_id, "
                 "coalesce(d.target, m3.lexeme_id) AS lexeme_id FROM m3 LEFT JOIN demote d USING (lexeme_id) "
                 "WHERE kind = 'entry'")
        if self.base:       # where each entry of the release went (usually itself)
            self.sql("CREATE OR REPLACE TABLE base_map AS SELECT ref AS old, any_value(coalesce(d.target, m3.lexeme_id)) AS new "
                     "FROM m3 LEFT JOIN demote d USING (lexeme_id) WHERE kind = 'base' GROUP BY ref")
        self.sql("""CREATE OR REPLACE TABLE demoted_spellings AS
            SELECT DISTINCT d.target AS lexeme_id, m3.src, m3.ref AS src_entry_id, m3.norm, m3.fixed, m3.cts, m3.uly,
                   m3.uey, m3.script FROM m3 JOIN demote d USING (lexeme_id) WHERE m3.kind = 'entry'""")
        # the demoted spelling still finds its lexeme (translations, corpus counts): key -> the lexeme it inflects
        self.sql("""INSERT INTO lexkey SELECT DISTINCT split_part(d.lexeme_id, ':', 1), d.key, d.target FROM demote d
                    ANTI JOIN lexkey k ON k.lang = split_part(d.lexeme_id, ':', 1) AND k.key = d.key""")
        self.sql("DROP TABLE m3")

    def pos_splits(self):
        """posmap(lang, key, from_pos, to_pos, rule): one Turkic word split into lexemes by POS that a source got wrong
        (audit DUP-POS-SPLIT). Mentions with from_pos take to_pos; translations follow.
          case       NOUN vs PROPN by how the word is written: a PROPN lexeme written in lower case next to a
                     lower-case NOUN (tovus, bino) is the noun; a NOUN written capitalised next to a capitalised PROPN
                     (Esvatini, Albaniya) is the name. Written differently (zümrüt / Zümrüt) both stay.
          minority   a POS that one dictionary gives (corpus lexemes not counted) next to a POS of the same spelling
                     that 3+ give (şu anda NOUN 1 vs ADV 9, pezevenk INTJ 1 vs NOUN 13): joined to that one. Never
                     across VERB / non-VERB (Karakalpak uch NOUN tip vs uch- VERB fly), never PROPN."""
        self.sql("""CREATE OR REPLACE TABLE posn AS
            SELECT lang, key, pos, {n} AS n,
                   avg(CASE WHEN regexp_matches(fixed, '^\\p{Lu}') THEN 1.0
                            WHEN regexp_matches(fixed, '^\\p{Ll}') THEN 0.0 END) AS cap
            FROM m3 WHERE turkic AND pos <> 'X' AND key NOT LIKE 'cts:%' AND key NOT LIKE 'norm:%'
            GROUP BY 1, 2, 3""".replace("{n}", N_DICT), "POS splits: stats")
        self.sql("""CREATE OR REPLACE TABLE posmap AS
            WITH cs AS (
                SELECT a.lang, a.key, a.pos AS from_pos, b.pos AS to_pos, 'case' AS rule, 1 AS pri
                FROM posn a JOIN posn b USING (lang, key)
                WHERE (a.pos = 'PROPN' AND b.pos = 'NOUN' AND a.cap < 0.5 AND b.cap < 0.5)
                   OR (a.pos = 'NOUN' AND b.pos = 'PROPN' AND a.cap > 0.5 AND b.cap > 0.5)),
            top AS (
                SELECT lang, key, first(pos ORDER BY n DESC, pos) AS pos, max(n) AS n FROM posn
                WHERE pos <> 'PROPN' GROUP BY 1, 2),
            mi AS (
                SELECT a.lang, a.key, a.pos AS from_pos, t.pos AS to_pos, 'minority' AS rule, 2 AS pri
                FROM posn a JOIN top t USING (lang, key)
                WHERE a.pos <> t.pos AND a.pos <> 'PROPN' AND a.n <= 1 AND t.n >= 3
                  AND (a.pos = 'VERB') = (t.pos = 'VERB'))
            SELECT lang, key, from_pos, first(to_pos ORDER BY pri) AS to_pos, first(rule ORDER BY pri) AS rule
            FROM (SELECT * FROM cs UNION ALL SELECT * FROM mi) GROUP BY 1, 2, 3""", "POS splits: map")
        # no chains: a target that is itself mapped away keeps its own lexeme
        self.sql("""DELETE FROM posmap WHERE EXISTS (SELECT 1 FROM posmap p2 WHERE p2.lang = posmap.lang
                    AND p2.key = posmap.key AND p2.from_pos = posmap.to_pos)""")
        self.sql("DELETE FROM posmap WHERE (lang, key, from_pos) IN (SELECT (lang, key, upos) FROM basekey)")
        self.sql("""UPDATE m3 SET pos = p.to_pos FROM posmap p
                    WHERE m3.lang = p.lang AND m3.key = p.key AND m3.pos = p.from_pos""", "POS splits: applied")
        self.sql("DROP TABLE posn")
        for rule, n in self.db.execute("SELECT rule, count(*) FROM posmap GROUP BY 1 ORDER BY 1").fetchall():
            self.notes.append("POS splits ({}): {:,} lexemes joined to the same word's other POS".format(rule, n))

    def foreign_words(self):
        """Words of a pivot language that a dictionary or a Wiktionary lists on the Turkic side: English words under a
        language not written in Latin (Kazakh 'butter'), Russian words under Turkmen. Only words that one source gives
        and that did not join a word in the language's own script."""
        self.sql("""CREATE OR REPLACE TABLE pivotkey AS SELECT lang, key, {n} AS n FROM m3 WHERE lang IN ('en', 'ru') GROUP BY 1, 2""".format(n=N_SRC))
        self.sql("""CREATE OR REPLACE TABLE foreign_w AS
            WITH o AS (SELECT lang, key, any_value(lower(fixed)) AS w, {n} AS n, bool_and(script = 'Latn') AS latn, bool_and(script = 'Cyrl') AS cyrl,
                              bool_and(s.etype IN ('wiktionary', 'dictionary')) AS plain
                       FROM m3 JOIN srcinfo s USING (src) WHERE turkic AND script IS DISTINCT FROM prim AND (key LIKE 'cts:%' OR key LIKE 'norm:%')
                       GROUP BY 1, 2),
                 parts AS (SELECT lang, key, unnest(string_split(w, ' ')) AS p FROM o WHERE lang IN {nl} AND latn AND n = 1 AND plain),
                 eng AS (SELECT parts.lang, parts.key FROM parts LEFT JOIN pivotkey e ON e.lang = 'en' AND e.key = parts.p AND e.n >= 2
                         GROUP BY 1, 2 HAVING count(*) = count(e.key) AND (count(*) >= 2 OR max(length(p)) >= 5))
            SELECT lang, key FROM eng
            UNION SELECT o.lang, o.key FROM o JOIN pivotkey r ON r.lang = 'ru' AND r.key = o.w WHERE o.lang = 'tuk' AND o.cyrl AND o.n = 1 AND o.plain"""
                 .format(n=N_SRC, nl=NOT_LATIN), "words of a pivot language")
        self.notes.append("words of a pivot language filed under a Turkic one, left out: {:,}".format(self.one("SELECT count(*) FROM foreign_w")))
        self.sql("DELETE FROM m3 WHERE (lang, key) IN (SELECT (lang, key) FROM foreign_w)")
        self.sql("DROP TABLE pivotkey")

    def base_mentions(self):
        """entries of the release this build starts from: one mention per spelling, with key and support count as they are"""
        if not self.base:
            return ""
        return """
            UNION ALL SELECT '{s}', 'base', lexeme_id, lang, coalesce(sp.form, lemma), coalesce(sp.form, lemma), key, sp.script, cts, uly, uey, CASE WHEN sp.form = lemma THEN 'label' ELSE '' END, upos,
                   layer, coalesce(quality, ''), n_sources, key
            FROM (SELECT *, unnest(CASE WHEN len(spellings) > 0 THEN spellings ELSE [{{'script': '', 'form': lemma}}] END) AS sp FROM read_parquet({p}))""".format(
            s=BASE_SRC, p=q(os.path.join(self.base, "lexemes.parquet")))

    def demote_forms(self):
        """Table demote(lexeme_id, key, target): lexemes that evaluation.lemma_check found to be inflected forms of
        another lexeme (verdict form-of: the analyser's lemma is a lexeme and the rest is an inflectional ending of the
        graph's paradigms), with at most TURKICLEX_DEMOTE_MAX_SOURCES sources. Their entries become entries of the
        lexeme they inflect (their spelling becomes a form of it), and their key points there. Kept apart: targets
        that are themselves demoted or no longer exist."""
        on = os.environ.get("TURKICLEX_DEMOTE", "1") != "0" and os.path.exists(LEMMA_CHECK)
        self.sql("CREATE OR REPLACE TABLE demote(lexeme_id VARCHAR, key VARCHAR, target VARCHAR)")
        if not on:
            self.notes.append("inflected forms stored as lexemes: not merged (no {} or TURKICLEX_DEMOTE=0)".format(
                os.path.relpath(LEMMA_CHECK, ROOT)))
            return
        mx = int(os.environ.get("TURKICLEX_DEMOTE_MAX_SOURCES", "1"))
        self.sql("""CREATE OR REPLACE TABLE m3n AS
            SELECT lexeme_id, any_value(key) AS key, {n} AS n FROM m3 GROUP BY lexeme_id""".format(n=N_SRC))
        self.sql("""INSERT INTO demote
            SELECT c.lexeme_id, n.key, c.form_of FROM read_parquet({p}) c
            JOIN m3n n ON n.lexeme_id = c.lexeme_id
            JOIN m3n t ON t.lexeme_id = c.form_of
            WHERE coalesce(c.form_of, '') <> '' AND n.n <= {mx}
              AND c.form_of <> c.lexeme_id""".format(p=q(LEMMA_CHECK), mx=mx), "inflected forms stored as lexemes")
        self.sql("DELETE FROM demote WHERE target IN (SELECT lexeme_id FROM demote)")    # no chains
        self.sql("DELETE FROM demote WHERE lexeme_id IN (SELECT lang || ':' || key || '#' || upos FROM basekey)")
        self.sql("DROP TABLE m3n")
        for lang, n in self.db.execute("""SELECT split_part(lexeme_id, ':', 1), count(*) FROM demote
                                          GROUP BY 1 ORDER BY 2 DESC""").fetchall():
            self.notes.append("inflected form stored as a lexeme, merged into its lemma ({}): {:,}".format(lang, n))

    # characters that a degraded spelling loses: language letters typed as their Russian look-alikes, soft/hard signs,
    # Latin diacritics typed as plain ASCII letters
    CYR_SPECIAL = "әөүұқғңһіӣӯҗҙҫҡӑӗӳӧӱӌҥӊҷҕҹҝјӄ"
    CYR_PLAIN = "аоуукгнхиийжзскаеуоучннчгчгйк"

    def variant_keys(self):
        """keymap(lang, from_key, to_key, rule): spelling variants of one word that the matching key does not join.
        A key is mapped only when it is the poorer spelling (fewer special letters), comes from one source, and the
        richer spelling comes from two or more sources, so real minimal pairs (kar/kâr, кол/қол) seen in several
        sources stay apart.
          capital-I   tur/aze/crh/gag/kaa word seen only capitalised with I (Ibranice -> ıbranice) next to
                      the same word with i: İ was typed as I                                   audit DUP-CAP-I-TWIN
          cyrillic    Kazakh қ ң ғ ө ү ұ і һ ..., soft/hard sign, typed as Russian letters     DUP-CYR-LETTER, DUP-SOFT-HARD
          latin       ý ş ç ğ ö ü ä ň ž ... typed as ASCII (Turkmen yok -> ýok)                DUP-DIACRITIC
          joined      written apart / with a hyphen vs written together (iş birliği / işbirliği, Uzbek yonma-yon /
                      yonmayon, a dictionary's line-break hyphen asos-langan / asoslangan): one word; the spelling
                      with more sources is the key, on a tie the apart spelling when all its parts are words
                                                                                       DUP-HYPHEN-SPACE
        The other spelling stays a spelling of the lexeme."""
        assert len(self.CYR_SPECIAL) == len(self.CYR_PLAIN)
        self.sql("""CREATE OR REPLACE TABLE keystat AS
            SELECT lang, key0 AS key, {n} AS n, any_value(script) AS script,
                   bool_and(regexp_matches(fixed, 'I')) AS all_cap_i,
                   lower(replace(any_value(fixed), 'İ', 'i')) AS alt_i
            FROM m2a WHERE turkic AND key0 NOT LIKE 'cts:%' AND key0 NOT LIKE 'norm:%'
            GROUP BY 1, 2""".format(n=N_SRC), "variant keys: key stats")
        # a word known only in another script of the language joins the one main-script word whose Common Turkic form differs
        # only in letters that the orthographies write differently: v / w / u, iy / ıy / i, long vowels (awla = аула,
        # dawıl = дауыл); the parts of speech must agree
        fold = ("replace(replace(replace(regexp_replace(regexp_replace(lower(cts), '[ıi]y', 'i', 'g'), '[ː:]', '', 'g'), "
                "'v', 'u'), 'w', 'u'), 'ä', 'ə')")
        self.sql("""CREATE OR REPLACE TABLE foldkey AS
            SELECT lang, key0 AS key, {f} AS f, key0 LIKE 'cts:%' AS other, list(DISTINCT upos) AS pos
            FROM m2a WHERE turkic AND coalesce(cts, '') <> '' AND (key0 LIKE 'cts:%' OR script = prim) AND key0 NOT LIKE 'norm:%'
              AND NOT regexp_matches(fixed, '^[A-Z]{{2,}}$') GROUP BY 1, 2, 3""".format(f=fold), "script joins: folded spellings")
        self.sql("""CREATE OR REPLACE TABLE keystat2 AS
            SELECT *, CASE WHEN script = 'Cyrl'
                           THEN replace(replace(translate(key, '{sp}', '{pl}'), 'ь', ''), 'ъ', '')
                           WHEN script = 'Latn' THEN strip_accents(key) END AS deg,
                      CASE WHEN script = 'Cyrl'
                           THEN length(key) - length(regexp_replace(key, '[{sp}ьъ]', '', 'g'))
                           WHEN script = 'Latn' THEN length(key) - length(regexp_replace(key, '[^a-zı ʼ''\\-]', '', 'g'))
                      END AS rich
            FROM keystat""".format(sp=self.CYR_SPECIAL, pl=self.CYR_PLAIN), "variant keys: degraded spellings")
        self.sql("""CREATE OR REPLACE TABLE keymap AS
            WITH best AS (
                SELECT lang, deg, first(key ORDER BY n DESC, rich DESC, key) AS to_key,
                       max(n) AS to_n, max(rich) AS to_rich
                FROM keystat2 WHERE deg IS NOT NULL GROUP BY 1, 2 HAVING count(*) > 1),
            deg_map AS (
                SELECT k.lang, k.key AS from_key, b.to_key,
                       CASE WHEN k.script = 'Cyrl' THEN 'cyrillic' ELSE 'latin' END AS rule
                FROM keystat2 k JOIN best b USING (lang, deg)
                JOIN keystat2 t ON t.lang = b.lang AND t.key = b.to_key
                WHERE k.key <> b.to_key AND k.n = 1 AND t.n >= 2 AND k.rich < t.rich),
            cap_map AS (
                SELECT k.lang, k.key AS from_key, t.key AS to_key, 'capital-I' AS rule
                FROM keystat k JOIN keystat t ON t.lang = k.lang AND t.key = k.alt_i
                WHERE k.lang IN ('tur', 'aze', 'crh', 'gag', 'kaa') AND k.all_cap_i AND k.key <> k.alt_i
                  AND t.n >= k.n AND NOT t.all_cap_i),
            sp AS (
                SELECT lang, key, n, replace(key, ' ', '') AS j FROM keystat
                WHERE key LIKE '% %' AND NOT starts_with(key, '*') AND NOT starts_with(key, '-')
                  AND NOT ends_with(key, '-')),
            spp AS (SELECT lang, key, unnest(string_split(key, ' ')) AS p FROM sp),
            pr AS (
                SELECT u.lang, u.key, bool_and(k.key IS NOT NULL AND length(u.p) >= 2) AS ok
                FROM spp u LEFT JOIN keystat k ON k.lang = u.lang AND k.key = u.p
                WHERE u.p <> '' GROUP BY 1, 2),
            joined_map AS (
                SELECT s.lang,
                       CASE WHEN s.n > t.n OR (s.n = t.n AND pr.ok) THEN t.key ELSE s.key END AS from_key,
                       CASE WHEN s.n > t.n OR (s.n = t.n AND pr.ok) THEN s.key ELSE t.key END AS to_key,
                       'joined' AS rule
                FROM sp s JOIN keystat t ON t.lang = s.lang AND t.key = s.j
                JOIN pr ON pr.lang = s.lang AND pr.key = s.key),
            script_map AS (
                SELECT o.lang, o.key AS from_key, min(m.key) AS to_key, 'script' AS rule
                FROM foldkey o JOIN foldkey m ON m.lang = o.lang AND m.f = o.f AND NOT m.other
                WHERE o.other AND length(o.f) >= 3 GROUP BY 1, 2
                HAVING count(DISTINCT m.key) = 1 AND bool_and(o.pos = ['X'] OR len(list_filter(o.pos, lambda x: x <> 'X' AND NOT list_contains(m.pos, x))) = 0))
            SELECT lang, from_key, any_value(to_key) AS to_key, any_value(rule) AS rule FROM (
                SELECT * FROM cap_map UNION ALL SELECT * FROM deg_map UNION ALL SELECT * FROM joined_map UNION ALL SELECT * FROM script_map)
            GROUP BY 1, 2""", "variant keys: map")
        self.sql("DROP TABLE foldkey")
        # no chains: a target that is itself mapped keeps its own key
        self.sql("DELETE FROM keymap WHERE to_key IN (SELECT from_key FROM keymap k2 WHERE k2.lang = keymap.lang)")
        self.sql("""DELETE FROM keymap WHERE (lang, from_key) IN (SELECT (lang, key) FROM basekey)
                    AND (from_key NOT LIKE 'cts:%' OR (lang, to_key) IN (SELECT (lang, key) FROM basekey))""")
        for rule, n in self.db.execute("SELECT rule, count(*) FROM keymap GROUP BY 1 ORDER BY 1").fetchall():
            self.notes.append("variant keys ({}): {:,} spellings joined to their fuller spelling".format(rule, n))
        self.sql("DROP TABLE keystat2")
        self.sql("DROP TABLE keystat")

    def key_join(self, alias, lang, w):
        """SQL fragment that computes the matching key for word column w of a table alias, then maps it."""
        return """key0({a}.{lang}, {a}.{w}_norm, {a}.{w}_script, {a}.{w}_cts, {a}.{w}_uey, li.prim,
                       coalesce(li.turkic, false))""".format(a=alias, lang=lang, w=w)

    def link_table(self, name, select_from, lang, w):
        """Add key + lexeme_id (via lexkey, incl. the cross-script CTS join) to rows of a source table."""
        self.sql("""CREATE OR REPLACE TABLE {n}_k AS
            SELECT x.*, {k} AS k0 FROM ({sel}) x LEFT JOIN langinfo li ON li.lang = x.{lang}""".format(
            n=name, k=self.key_join("x", lang, w), sel=select_from, lang=lang))
        self.sql("""CREATE OR REPLACE TABLE {n}_l AS
            SELECT y.*, coalesce(km.to_key, p.key, y.k0) AS key, lk.lexeme_id
            FROM {n}_k y
            LEFT JOIN primcts p ON p.lang = y.{lang} AND y.k0 = 'cts:' || p.c
            LEFT JOIN keymap km ON km.lang = y.{lang} AND km.from_key = coalesce(p.key, y.k0)
            LEFT JOIN lexkey lk ON lk.lang = y.{lang} AND lk.key = coalesce(km.to_key, p.key, y.k0)""".format(
            n=name, lang=lang))
        self.sql("DROP TABLE {}_k".format(name))

    # ----------------------------------------------------------------------------------------- translations
    def translations(self):
        # exact lexeme of each side: non-corpus rows were mentions (lexeme by key + POS rule), corpus rows link by key
        self.sql("""CREATE OR REPLACE TABLE tr0 AS
            SELECT row_number() OVER () AS rid, t.src, t.src_lang, t.src_lemma, t.src_lemma_norm, t.src_lemma_script,
                   t.src_lemma_cts, t.src_lemma_uey, coalesce(nullif(t.src_upos, ''), 'X') AS src_upos,
                   t.tgt_lang, t.tgt_lemma, t.tgt_lemma_norm, t.tgt_lemma_script, t.tgt_lemma_cts, t.tgt_lemma_uey,
                   coalesce(nullif(t.tgt_upos, ''), 'X') AS tgt_upos, coalesce(nullif(t.relation, ''), 'equivalent') AS relation,
                   t.layer, t.extra, coalesce(t."pivot", '') AS pv, coalesce(t.evidence, '') AS tr_evidence
            FROM src_translations t""", "translations: rows")
        # keys and lexemes are computed once per distinct word (lang, spelling, script, CTS, UEY, POS), not per row:
        # with PanLex (+3.3M rows) the per-row version ran out of 15 GiB temporary space
        for side in ("src", "tgt"):
            wid = ("md5(concat_ws(chr(31), {s}_lang, coalesce({s}_lemma_norm, ''), coalesce({s}_lemma_script, ''), "
                   "coalesce({s}_lemma_cts, ''), coalesce({s}_lemma_uey, ''), {s}_upos))").format(s=side)
            self.sql("""CREATE OR REPLACE TABLE tr_{s}_w AS
                SELECT {wid} AS wid, any_value({s}_lang) AS {s}_lang, any_value({s}_lemma_norm) AS {s}_lemma_norm,
                       any_value({s}_lemma_script) AS {s}_lemma_script, any_value({s}_lemma_cts) AS {s}_lemma_cts,
                       any_value({s}_lemma_uey) AS {s}_lemma_uey, any_value({s}_upos) AS {s}_upos
                FROM tr0 GROUP BY 1""".format(s=side, wid=wid), "translations: distinct words " + side)
            self.sql("""CREATE OR REPLACE TABLE tr_{s} AS
                SELECT k.wid, coalesce(km.to_key, pc.key, k.k0) AS key, k.lang, k.upos
                FROM (SELECT x.wid, x.{s}_lang AS lang, x.{s}_upos AS upos, {kexpr} AS k0 FROM tr_{s}_w x
                      LEFT JOIN langinfo li ON li.lang = x.{s}_lang) k
                LEFT JOIN primcts pc ON pc.lang = k.lang AND k.k0 = 'cts:' || pc.c
                LEFT JOIN keymap km ON km.lang = k.lang AND km.from_key = coalesce(pc.key, k.k0)""".format(
                s=side, kexpr=self.key_join("x", side + "_lang", side + "_lemma")), "translations: keys " + side)
            self.sql("""CREATE OR REPLACE TABLE tr_{s}_l AS
                SELECT a.wid, coalesce(lp.lexeme_id, lx.lexeme_id, lk.lexeme_id) AS lexeme_id
                FROM tr_{s} a
                LEFT JOIN posmap pm ON pm.lang = a.lang AND pm.key = a.key AND pm.from_pos = a.upos
                LEFT JOIN lexemes lp ON lp.lexeme_id = a.lang || ':' || a.key || '#' || coalesce(pm.to_pos, a.upos)
                                    AND a.upos <> 'X'
                LEFT JOIN lexemes lx ON lx.lexeme_id = a.lang || ':' || a.key || '#X'
                LEFT JOIN lexkey lk ON lk.lang = a.lang AND lk.key = a.key""".format(s=side))
            self.sql("ALTER TABLE tr0 ADD COLUMN {s}_wid VARCHAR".format(s=side))
            self.sql("UPDATE tr0 SET {s}_wid = {wid}".format(s=side, wid=wid))
            self.sql("DROP TABLE tr_{s}_w".format(s=side))
        self.sql("""CREATE OR REPLACE TABLE tr1 AS
            SELECT t.*, s.lexeme_id AS src_lexeme, g.lexeme_id AS tgt_lexeme,
                   try_cast(jget(t.extra, '$.dice') AS DOUBLE) AS dice
            FROM tr0 t JOIN tr_src_l s ON s.wid = t.src_wid JOIN tr_tgt_l g ON g.wid = t.tgt_wid""",
                 "translations: linked")
        self.sql("""CREATE OR REPLACE TABLE translations AS
            SELECT least(src_lexeme, tgt_lexeme) AS lexeme_a, greatest(src_lexeme, tgt_lexeme) AS lexeme_b,
                   mode(relation) AS relation, count(DISTINCT t.src) AS n_sources, count(*) AS n_rows,
                   list(DISTINCT s.etype) AS evidence, max(dice) AS max_dice,   -- source names only on lexemes
                   lname(min(lrank(layer))) AS layer
            FROM tr1 t JOIN srcinfo s USING (src)
            WHERE src_lexeme IS NOT NULL AND tgt_lexeme IS NOT NULL AND src_lexeme <> tgt_lexeme
            GROUP BY 1, 2""", "translations")
        self.sql("""CREATE OR REPLACE TABLE corpus_pairs AS
            SELECT src_lang, coalesce(src_lexeme, '') AS src_lexeme, src_lemma, src_lemma_norm, src_lemma_cts,
                   tgt_lang, coalesce(tgt_lexeme, '') AS tgt_lexeme, tgt_lemma, tgt_lemma_norm, tgt_lemma_cts,
                   count(DISTINCT t.src) AS n_sources, sum(coalesce(try_cast(jget(extra, '$.count')
                   AS BIGINT), 1)) AS count, max(dice) AS max_dice, list(DISTINCT s.etype) AS evidence,
                   lname(min(lrank(layer))) AS layer
            FROM tr1 t JOIN srcinfo s USING (src)
            WHERE s.corpus AND (src_lexeme IS NULL OR tgt_lexeme IS NULL)
            GROUP BY ALL""", "corpus pairs (unlinked)")
        # translation groups: the words of one sense-labelled translation box (Wiktionary, DBnary); step 2 gives each
        # group one concept. group label = the box's gloss / sense definition (the pivot string after word and POS)
        self.sql("""CREATE OR REPLACE TABLE translation_groups AS
            WITH m AS (
                SELECT src, pv, src_lexeme AS lexeme_id,
                       CASE WHEN tr_evidence LIKE 'box:%' THEN 'head' ELSE 'member' END AS role, layer
                FROM tr1 WHERE pv <> '' AND src_lexeme IS NOT NULL
                UNION ALL
                SELECT src, pv, tgt_lexeme, 'member', layer FROM tr1 WHERE pv <> '' AND tgt_lexeme IS NOT NULL)
            SELECT md5(src || '|' || pv) AS group_id, any_value(src) AS src,
                   any_value(regexp_replace(pv, '^([^:]*:){4}', '')) AS label, lexeme_id,
                   split_part(lexeme_id, ':', 1) AS lang, min(role) AS role, lname(min(lrank(layer))) AS layer
            FROM m GROUP BY group_id, lexeme_id""", "translation groups")
        for t in ("tr0", "tr_src", "tr_tgt", "tr_src_l", "tr_tgt_l", "tr1"):
            self.sql("DROP TABLE IF EXISTS " + t)

    # ----------------------------------------------------------------------------------------- forms
    FORM_BUCKETS = 16

    def forms(self):
        # ~5M listed forms with mode() aggregates: run in hash buckets of lexeme ids, written straight to Parquet,
        # so memory and temporary disk stay bounded (one big GROUP BY ran out of 15 GiB temp space)
        self.sql("""CREATE OR REPLACE TABLE forms_in AS
            SELECT em.lexeme_id, f.src, f.src_entry_id, f.form_norm, f.form_fixed, f.form_cts, f.form_uly, f.form_uey,
                   f.form_script, f.kind, f.tags, hash(em.lexeme_id) % {n} AS bucket
            FROM src_forms f JOIN entrymap em ON em.src = f.src AND em.src_entry_id = f.src_entry_id
            WHERE coalesce(f.form_norm, '') <> '' AND coalesce(f.form_flag, '') NOT IN ('junk:template', 'junk:marks')
            UNION ALL      -- inflected forms that had been lexemes (demote_forms): forms of the lexeme they inflect
            SELECT lexeme_id, src, src_entry_id, norm, fixed, cts, uly, uey, script, 'inflected', NULL,
                   hash(lexeme_id) % {n} FROM demoted_spellings""".format(n=self.FORM_BUCKETS), "forms (joined)")
        self.sql("""CREATE OR REPLACE TABLE entry_layer AS
            SELECT src, src_entry_id, any_value(layer) AS layer FROM src_entries GROUP BY 1, 2""")
        self.partitioned("forms", """
            SELECT f.lexeme_id, f.form_norm AS form_norm, mode(f.form_fixed) AS form, mode(f.form_cts) AS cts,
                   mode(f.form_uly) FILTER (WHERE coalesce(f.form_uly, '') <> '') AS uly,
                   mode(f.form_uey) FILTER (WHERE coalesce(f.form_uey, '') <> '') AS uey,
                   mode(f.form_script) AS script, list(DISTINCT f.kind) AS kinds,
                   list(DISTINCT f.tags) FILTER (WHERE coalesce(f.tags, '') <> '') AS tags,
                   count(DISTINCT f.src) AS n_sources,
                   lname(min(lrank(coalesce(e.layer, sl.layer)))) AS layer
            FROM forms_in f
            LEFT JOIN entry_layer e ON e.src = f.src AND e.src_entry_id = f.src_entry_id
            JOIN srcinfo s ON s.src = f.src
            LEFT JOIN src_layer sl ON sl.src = f.src
            WHERE f.bucket = CAST({part} AS UBIGINT)
            GROUP BY f.lexeme_id, f.form_norm""", "bucket",
            "SELECT CAST(range AS VARCHAR) FROM range({})".format(self.FORM_BUCKETS), "forms")
        for t in ("forms_in", "entry_layer"):
            self.sql("DROP TABLE IF EXISTS " + t)

    # ----------------------------------------------------------------------------------------- concepts and senses
    def concepts(self):
        # source synset -> ILI (from each source's concepts table), plus CILI / OEWN concepts themselves
        self.sql("""CREATE OR REPLACE TABLE cmap AS
            SELECT c.src, c.concept_key AS local, nullif(c.ili, '') AS ili, nullif(c.pwn30, '') AS pwn30,
                   nullif(c.wd_item, '') AS wd_item, c.definition_en, coalesce(sl.layer, 'eval') AS layer
            FROM src_concepts c LEFT JOIN src_layer sl ON sl.src = c.src""", "concepts: source maps")
        self.sql("""CREATE OR REPLACE TABLE senses0 AS
            SELECT s.src, em.lexeme_id, s.src_sense_id,
                   nullif(s.ili, '') AS ili, nullif(s.pwn30, '') AS pwn30, nullif(s.wd_item, '') AS wd_item,
                   nullif(jget(s.extra, '$.synset'), '') AS synset,
                   s.gloss, s.gloss_lang, s.examples, s.domain, s.layer
            FROM src_senses s JOIN entrymap em ON em.src = s.src AND em.src_entry_id = s.src_entry_id""",
                 "senses: linked to lexemes")
        self.sql("""CREATE OR REPLACE TABLE senses1 AS
            SELECT s.*,
                   CASE WHEN s.ili IS NOT NULL THEN 'ili:' || s.ili
                        WHEN c.ili IS NOT NULL THEN 'ili:' || c.ili
                        WHEN p30.ili IS NOT NULL THEN 'ili:' || p30.ili
                        WHEN s.wd_item IS NOT NULL THEN 'wd:' || s.wd_item
                        WHEN s.synset IS NOT NULL THEN s.src || ':' || s.synset
                        ELSE NULL END AS concept_id
            FROM senses0 s
            LEFT JOIN cmap c ON c.src = s.src AND c.local = s.synset
            LEFT JOIN ili30 p30 ON p30.off = s.pwn30""", "senses: concept ids")
        if self.base:
            # a synset without an ILI has a hashed identifier in the release: the same synset of a source read again keeps it
            self.sql("""UPDATE senses1 SET concept_id = b.concept_id FROM read_parquet({}) b
                        WHERE b.concept_id = 'tlx:c' || substr(md5(senses1.concept_id), 1, 12)""".format(q(os.path.join(self.base, "concepts.parquet"))))
        # Starlang: TUR10 synset -SYNONYM-> ENG31 offset gives an ILI for Turkish synsets without one
        self.sql("""CREATE OR REPLACE TABLE starlang_ili AS
            SELECT r.src, r.src_id AS local, any_value(i.ili) AS ili
            FROM src_relations r JOIN ili31 i ON i.off = regexp_replace(r.tgt_id, '^ENG31-', '')
            WHERE r.tgt_id LIKE 'ENG31-%' AND upper(r.relation) = 'SYNONYM'
            GROUP BY 1, 2""")
        self.sql("""UPDATE senses1 SET concept_id = 'ili:' || st.ili
                    FROM starlang_ili st WHERE senses1.src = st.src AND senses1.synset = st.local
                    AND senses1.concept_id NOT LIKE 'ili:%'""")
        self.sql("""CREATE OR REPLACE TABLE senses AS
            SELECT lexeme_id || '|' || concept_id AS sense_id, lexeme_id, concept_id,
                   list(DISTINCT {'lang': gloss_lang, 'text': gloss}) FILTER (WHERE coalesce(gloss, '') <> '') AS glosses,
                   list(DISTINCT examples) FILTER (WHERE coalesce(examples, '') <> '') AS examples,
                   list(DISTINCT domain) FILTER (WHERE coalesce(domain, '') <> '') AS domains,
                   count(DISTINCT x.src) AS n_sources,
                   list(DISTINCT si.ref) FILTER (WHERE si.ref IS NOT NULL) AS ref_sources,
                   lname(min(lrank(layer))) AS layer
            FROM senses1 x JOIN srcinfo si ON si.src = x.src
            WHERE concept_id IS NOT NULL GROUP BY lexeme_id, concept_id
            UNION ALL
            SELECT lexeme_id || '|g:' || md5(coalesce(gloss_lang, '') || '|' || lower(trim(gloss))) AS sense_id,
                   lexeme_id, NULL AS concept_id,
                   [{'lang': any_value(gloss_lang), 'text': any_value(gloss)}] AS glosses,
                   list(DISTINCT examples) FILTER (WHERE coalesce(examples, '') <> '') AS examples,
                   list(DISTINCT domain) FILTER (WHERE coalesce(domain, '') <> '') AS domains,
                   count(DISTINCT x.src) AS n_sources,
                   list(DISTINCT si.ref) FILTER (WHERE si.ref IS NOT NULL) AS ref_sources,
                   lname(min(lrank(layer))) AS layer
            FROM senses1 x JOIN srcinfo si ON si.src = x.src
            WHERE concept_id IS NULL AND coalesce(gloss, '') <> ''
            GROUP BY lexeme_id, coalesce(gloss_lang, ''), lower(trim(gloss))""", "senses")
        self.sql("""CREATE OR REPLACE TABLE concepts AS
            WITH ids AS (
                SELECT 'ili:' || ili AS concept_id, ili, pwn30, NULL AS wd_item, src, layer FROM cmap WHERE ili IS NOT NULL
                UNION ALL
                SELECT src || ':' || local, NULL, pwn30, wd_item, src, layer FROM cmap WHERE ili IS NULL AND wd_item IS NULL
                UNION ALL
                SELECT 'wd:' || wd_item, NULL, NULL, wd_item, src, layer FROM cmap WHERE ili IS NULL AND wd_item IS NOT NULL
                UNION ALL
                SELECT concept_id, CASE WHEN concept_id LIKE 'ili:%' THEN substr(concept_id, 5) END, NULL,
                       CASE WHEN concept_id LIKE 'wd:%' THEN substr(concept_id, 4) END, src, layer
                FROM senses1 WHERE concept_id IS NOT NULL)
            SELECT concept_id, any_value(ili) FILTER (WHERE ili IS NOT NULL) AS ili,
                   any_value(pwn30) FILTER (WHERE pwn30 IS NOT NULL) AS pwn30,
                   any_value(wd_item) FILTER (WHERE wd_item IS NOT NULL) AS wd_item,
                   count(DISTINCT ids.src) AS n_sources,
                   list(DISTINCT si.ref) FILTER (WHERE si.ref IS NOT NULL) AS ref_sources,
                   lname(min(lrank(layer))) AS layer
            FROM ids JOIN srcinfo si ON si.src = ids.src GROUP BY concept_id""", "concepts")
        # Wikidata items with an ILI (P8814) become the same concept: record the link on the ILI concept
        self.sql("""UPDATE concepts SET wd_item = c.wd_item FROM cmap c
                    WHERE concepts.concept_id = 'ili:' || c.ili AND c.wd_item IS NOT NULL AND concepts.wd_item IS NULL""")
        self.sql("""CREATE OR REPLACE TABLE definitions AS
            SELECT concept_id, lang, text, count(DISTINCT src) AS n_sources,
                   list(DISTINCT ref) FILTER (WHERE ref IS NOT NULL) AS ref_sources, lname(min(lrank(layer))) AS layer
            FROM (
                SELECT 'ili:' || c.ili AS concept_id, 'en' AS lang, c.definition_en AS text, c.src, si.ref, c.layer
                FROM cmap c JOIN srcinfo si USING (src) WHERE c.ili IS NOT NULL AND coalesce(c.definition_en, '') <> ''
                UNION ALL
                SELECT x.concept_id, x.gloss_lang, x.gloss, x.src, si.ref, x.layer
                FROM senses1 x JOIN srcinfo si USING (src)
                WHERE x.src IN ({wn}) AND x.concept_id IS NOT NULL AND coalesce(x.gloss, '') <> '')
            GROUP BY concept_id, lang, text""".format(wn=", ".join(q(w) for w in sorted(WORDNETS))), "definitions")
        for t in ("senses0",):
            self.sql("DROP TABLE IF EXISTS " + t)

    def partitioned(self, table, select_sql, part_col, parts_sql, label):
        """Large GROUP BYs (40M names, 24M descriptions, 15M word counts) run one language at a time and are
        written straight to Parquet, so memory and temporary disk stay bounded. select_sql has a {part} placeholder."""
        parts = [r[0] for r in self.db.execute(parts_sql).fetchall() if r[0] is not None]
        pdir = os.path.join(MERGED, "_parts_" + table)
        shutil.rmtree(pdir, ignore_errors=True)
        os.makedirs(pdir)
        t = time.time()
        for i, part in enumerate(parts):
            self.db.execute("COPY ({}) TO {} (FORMAT PARQUET, COMPRESSION ZSTD)".format(
                select_sql.replace("{part}", "'" + part.replace("'", "''") + "'"),
                q(os.path.join(pdir, "p{:04d}.parquet".format(i)))))
        out = os.path.join(MERGED, table + ".parquet")
        if parts:
            self.db.execute("COPY (SELECT * FROM read_parquet({})) TO {} (FORMAT PARQUET, COMPRESSION ZSTD, "
                            "ROW_GROUP_SIZE 200000)".format(q(os.path.join(pdir, "*.parquet")), q(out + ".part")))
            os.replace(out + ".part", out)
        else:
            self.db.execute("COPY ({}) TO {} (FORMAT PARQUET)".format(select_sql.replace("{part}", "NULL"), q(out)))
        shutil.rmtree(pdir, ignore_errors=True)
        self.db.execute("CREATE OR REPLACE VIEW {} AS SELECT * FROM read_parquet({})".format(table, q(out)))
        self.done_files.add(table)
        print("  {} ({} parts, {:.1f} s)".format(label, len(parts), time.time() - t), file=sys.stderr, flush=True)

    # ----------------------------------------------------------------------------------------- names
    def names(self):
        self.partitioned("names", """
            SELECT coalesce(nullif(e.wd_item, ''), '') AS wd_item, e.lang, e.name_norm,
                   min(e.name_fixed) AS name, max(e.name_cts) AS cts,
                   max(e.name_uly) AS uly, max(e.name_uey) AS uey,
                   min(e.name_script) AS script, list(DISTINCT e.kind) AS kinds,
                   list(DISTINCT e.site) FILTER (WHERE e.site LIKE '%wiki:%' AND coalesce(e.wd_item, '') = '') AS sites,
                   count(DISTINCT e.src) AS n_sources,
                   list(DISTINCT si.ref) FILTER (WHERE si.ref IS NOT NULL) AS ref_sources,
                   lname(min(lrank(e.layer))) AS layer
            FROM src_entities e JOIN srcinfo si ON si.src = e.src
            LEFT JOIN langinfo li ON li.lang = e.lang
            WHERE e.lang = {part}
              AND coalesce(e.name_norm, '') <> '' AND coalesce(e.name_script, '') <> ''   -- a name has letters
              AND NOT (coalesce(li.turkic, false) AND e.name_flag = 'script'
                       AND coalesce(e.name_script, '') NOT IN ('Latn', 'Cyrl', 'Arab'))
            GROUP BY 1, 2, 3""", "lang", "SELECT DISTINCT lang FROM src_entities", "names")
        self.notes.append("names: labels in a script the language does not use, other than Latin/Cyrillic/Arabic "
                          "(e.g. CJK character items labelled in every language), are dropped")
        self.partitioned("entity_descriptions", """
            SELECT d.wd_item, d.lang, d.text, count(DISTINCT d.src) AS n_sources,
                   list(DISTINCT si.ref) FILTER (WHERE si.ref IS NOT NULL) AS ref_sources,
                   lname(min(lrank(d.layer))) AS layer
            FROM src_descriptions d JOIN srcinfo si ON si.src = d.src
            WHERE d.lang = {part} AND coalesce(d.text, '') <> '' GROUP BY 1, 2, 3""",
                         "lang", "SELECT DISTINCT lang FROM src_descriptions", "entity descriptions")

    # ----------------------------------------------------------------------------------------- evidence
    def attestations(self):
        """Corpus word counts (tens of millions of rows once HPLT / FineWeb-2 / Wikipedia counts are in): one language
        at a time, and the matching key is computed once per distinct spelling, not per (source, spelling) row.
        All of it at once ran out of 15 GiB temporary space."""
        parts = [r[0] for r in self.db.execute(
            "SELECT DISTINCT lang FROM src_attestations WHERE lang IS NOT NULL").fetchall()]
        pdir = os.path.join(MERGED, "_parts_attestations")
        shutil.rmtree(pdir, ignore_errors=True)
        os.makedirs(pdir)
        t = time.time()
        wkey = ("coalesce({a}word_norm, '') || chr(31) || coalesce({a}word_script, '') || chr(31) || "
                "coalesce({a}word_cts, '') || chr(31) || coalesce({a}word_uey, '')")
        for i, part in enumerate(sorted(parts)):
            lit = "'" + part.replace("'", "''") + "'"
            self.link_table("attw", """SELECT lang, word_norm, any_value(word_script) AS word_script,
                    any_value(word_cts) AS word_cts, any_value(word_uey) AS word_uey, {w} AS wk
                FROM src_attestations
                WHERE lang = {p} AND coalesce(word_norm, '') <> '' GROUP BY lang, word_norm, wk""".format(
                p=lit, w=wkey.format(a="")), "lang", "word")
            if part in ("tur", "aze", "crh", "gag", "kaa"):
                # a sentence-initial capital I written for İ, lower-cased to ı by the dotless-i rule (Karakalpak
                # Ilimiy -> ılimiy, 76k occurrences unlinked): link to the word with i when that is a lexeme
                self.sql("""UPDATE attw_l SET key = lk.key, lexeme_id = lk.lexeme_id FROM lexkey lk
                    WHERE attw_l.lexeme_id IS NULL AND starts_with(attw_l.key, 'ı')
                      AND lk.lang = attw_l.lang AND lk.key = 'i' || substr(attw_l.key, 2)""")
            self.db.execute("""COPY (
                SELECT a.lang, w.key, min(w.lexeme_id) AS lexeme_id, min(a.word_fixed) AS word, max(a.word_cts) AS cts,
                       list(DISTINCT a.kind) AS kinds,
                       list(DISTINCT a.upos) FILTER (WHERE coalesce(a.upos, '') <> '') AS upos,
                       sum(coalesce(try_cast(a.freq AS BIGINT), 0)) AS freq, count(DISTINCT a.src) AS n_sources,
                       lname(min(lrank(a.layer))) AS layer
                FROM src_attestations a JOIN attw_l w ON w.lang = a.lang AND w.word_norm = a.word_norm AND w.wk = {wa}
                WHERE a.lang = {p} AND w.key IS NOT NULL GROUP BY a.lang, w.key)
                TO {out} (FORMAT PARQUET, COMPRESSION ZSTD)""".format(
                p=lit, wa=wkey.format(a="a."), out=q(os.path.join(pdir, "p{:04d}.parquet".format(i)))))
            self.sql("DROP TABLE attw_l")
        out = os.path.join(MERGED, "attestations.parquet")
        if parts:
            self.db.execute("COPY (SELECT * FROM read_parquet({})) TO {} (FORMAT PARQUET, COMPRESSION ZSTD, "
                            "ROW_GROUP_SIZE 200000)".format(q(os.path.join(pdir, "*.parquet")), q(out + ".part")))
            os.replace(out + ".part", out)
        else:
            self.db.execute("""COPY (SELECT NULL::VARCHAR AS lang, NULL::VARCHAR AS key, NULL::VARCHAR AS lexeme_id,
                NULL::VARCHAR AS word, NULL::VARCHAR AS cts, NULL::VARCHAR[] AS kinds, NULL::VARCHAR[] AS upos,
                NULL::BIGINT AS freq, NULL::BIGINT AS n_sources, NULL::VARCHAR AS layer WHERE false)
                TO {} (FORMAT PARQUET)""".format(q(out)))
        shutil.rmtree(pdir, ignore_errors=True)
        self.db.execute("CREATE OR REPLACE VIEW attestations AS SELECT * FROM read_parquet({})".format(q(out)))
        self.done_files.add("attestations")
        print("  attestations ({} languages, {:.1f} s)".format(len(parts), time.time() - t), file=sys.stderr, flush=True)

    def cognates(self):
        self.link_table("cog", "SELECT * FROM src_cognates WHERE coalesce(form_norm, '') <> '' AND coalesce(form_flag, '') NOT IN ('junk:notation', 'junk:marks', 'junk:letters', 'junk:number')", "lang", "form")
        self.sql("""CREATE OR REPLACE TABLE cognates AS
            SELECT CASE WHEN c.set_id LIKE '%:%' THEN c.set_id ELSE c.src || ':' || c.set_id END AS set_id,
                   c.lang, c.form_fixed AS form, c.form_cts AS cts, c.lexeme_id, nullif(c.concept, '') AS concept,
                   c.layer
            FROM cog_l c""", "cognates")
        self.sql("DROP TABLE cog_l")

    def relations(self):
        """Relations between source synsets/entries -> between concepts/lexemes. 'lang:word' ids -> lexeme by key."""
        rows = self.db.execute("""SELECT src, src_id, relation, tgt_id, layer FROM src_relations
                                  WHERE relation NOT LIKE 'wikilink:%' AND src NOT IN ('wikipedia')
                                    AND (src_id LIKE '___:%' OR tgt_id LIKE '___:%')""").fetchall()
        word_ids = set()
        for src, a, rel, b, layer in rows:
            for x in (a, b):
                m = re.match(r"^([a-z]{3}):(.+)$", x or "")
                if m and not x.startswith(("ili:", "wd:")):
                    word_ids.add((m.group(1), m.group(2)))
        recs = []
        for lang, w in word_ids:
            v = variants(w, lang)
            recs.append((lang + ":" + w, lang, normalize(v["fixed"], lang), v["script"], v["cts"], v.get("uey", "")))
        self.sql("CREATE OR REPLACE TABLE wordids(id VARCHAR, lang VARCHAR, w_norm VARCHAR, w_script VARCHAR, "
                 "w_cts VARCHAR, w_uey VARCHAR)")
        if recs:
            self.db.executemany("INSERT INTO wordids VALUES (?, ?, ?, ?, ?, ?)", recs)
        self.link_table("wid", "SELECT * FROM wordids", "lang", "w")
        self.sql("""CREATE OR REPLACE TABLE idmap AS
            SELECT src, local AS id, CASE WHEN ili IS NOT NULL THEN 'ili:' || ili
                                          WHEN wd_item IS NOT NULL THEN 'wd:' || wd_item ELSE src || ':' || local END AS target,
                   'concept' AS kind FROM cmap
            UNION ALL SELECT src, local, 'ili:' || ili, 'concept' FROM starlang_ili
            UNION ALL SELECT DISTINCT src, synset, concept_id, 'concept' FROM senses1 WHERE synset IS NOT NULL
            UNION ALL SELECT src, src_entry_id, lexeme_id, 'lexeme' FROM entrymap""")
        self.sql("""CREATE OR REPLACE TABLE relations AS
            WITH r AS (
                SELECT r.src, r.relation,
                       coalesce(a.target, wa.lexeme_id, CASE WHEN r.src_id LIKE 'ENG31-%' THEN 'ili:' || ia.ili END,
                                r.src || ':' || r.src_id) AS src_id,
                       coalesce(b.target, wb.lexeme_id, CASE WHEN r.tgt_id LIKE 'ENG31-%' THEN 'ili:' || ib.ili END,
                                r.src || ':' || r.tgt_id) AS tgt_id,
                       r.layer
                FROM src_relations r
                LEFT JOIN (SELECT src, id, any_value(target) AS target FROM idmap GROUP BY 1, 2) a
                       ON a.src = r.src AND a.id = r.src_id
                LEFT JOIN (SELECT src, id, any_value(target) AS target FROM idmap GROUP BY 1, 2) b
                       ON b.src = r.src AND b.id = r.tgt_id
                LEFT JOIN wid_l wa ON wa.id = r.src_id
                LEFT JOIN wid_l wb ON wb.id = r.tgt_id
                LEFT JOIN ili31 ia ON ia.off = regexp_replace(r.src_id, '^ENG31-', '')
                LEFT JOIN ili31 ib ON ib.off = regexp_replace(r.tgt_id, '^ENG31-', '')
                WHERE r.relation NOT LIKE 'wikilink:%' AND r.src <> 'wikipedia'
                  AND NOT (r.tgt_id LIKE 'ENG31-%' AND upper(r.relation) = 'SYNONYM'))
            SELECT src_id, lower(relation) AS relation, tgt_id, count(DISTINCT r.src) AS n_sources,
                   list(DISTINCT si.ref) FILTER (WHERE si.ref IS NOT NULL) AS ref_sources,
                   lname(min(lrank(layer))) AS layer
            FROM r JOIN srcinfo si ON si.src = r.src
            WHERE src_id IS NOT NULL AND tgt_id IS NOT NULL AND src_id <> tgt_id
            GROUP BY 1, 2, 3""", "relations")
        self.notes.append("relations: Wikipedia article links (wikilink:*) and Wikidata statements are not merged; "
                          "they stay in data/normalized/wikipedia and wikidata-slice")

    # ----------------------------------------------------------------------------------------- output
    OUT_TABLES = ["lexemes", "forms", "senses", "concepts", "definitions", "translations", "translation_groups",
                  "corpus_pairs", "names", "entity_descriptions", "attestations", "cognates", "relations", "keymap",
                  "posmap"]

    def write(self):
        for t in self.OUT_TABLES:
            if t in self.done_files:
                continue
            path = os.path.join(MERGED, t + ".parquet")
            tmp = path + ".part"
            self.sql("COPY {} TO {} (FORMAT PARQUET, COMPRESSION ZSTD, ROW_GROUP_SIZE 200000)".format(t, q(tmp)),
                     "write " + t)
            os.replace(tmp, path)

    def report(self):
        n = {t: self.one("SELECT count(*) FROM " + t) for t in self.OUT_TABLES}
        L = ["# TurkicLex merged tables (stage 4, step 0: no inference)", "",
             "_{} in {:.1f} min_".format(time.strftime("%Y-%m-%d %H:%M"), (time.time() - self.t0) / 60), "",
             "## Rows per table", "", "| table | rows |", "|---|---:|"]
        L += ["| {} | {:,} |".format(t, n[t]) for t in self.OUT_TABLES]
        L += ["", "## Per language", "",
              "| lang | lexemes | with concept sense | with any sense | forms | translation edges | names |",
              "|---|---:|---:|---:|---:|---:|---:|"]
        per = self.db.execute("""
            WITH lx AS (SELECT lang, count(*) AS n FROM lexemes GROUP BY lang),
                 sc AS (SELECT l.lang, count(DISTINCT s.lexeme_id) FILTER (WHERE s.concept_id IS NOT NULL) AS c,
                               count(DISTINCT s.lexeme_id) AS a
                        FROM senses s JOIN lexemes l USING (lexeme_id) GROUP BY l.lang),
                 fo AS (SELECT split_part(lexeme_id, ':', 1) AS lang, count(*) AS n FROM forms GROUP BY 1),
                 tr AS (SELECT lang, count(*) AS n FROM (
                           SELECT split_part(lexeme_a, ':', 1) AS lang FROM translations
                           UNION ALL SELECT split_part(lexeme_b, ':', 1) FROM translations) GROUP BY lang),
                 nm AS (SELECT lang, count(*) AS n FROM names GROUP BY lang)
            SELECT lx.lang, lx.n, coalesce(sc.c, 0), coalesce(sc.a, 0), coalesce(fo.n, 0), coalesce(tr.n, 0),
                   coalesce(nm.n, 0)
            FROM lx LEFT JOIN sc USING (lang) LEFT JOIN fo USING (lang) LEFT JOIN tr USING (lang)
            LEFT JOIN nm USING (lang) ORDER BY lx.n DESC""").fetchall()
        for row in per:
            if row[0] in TURKIC or row[1] > 50000:
                L.append("| {} | {:,} | {:,} | {:,} | {:,} | {:,} | {:,} |".format(*row))
        L += ["", "## Licence layers", "", "| table | " + " | ".join(LAYERS) + " |", "|---|" + "---:|" * len(LAYERS)]
        for t in ("lexemes", "senses", "translations", "forms", "names"):
            c = dict(self.db.execute("SELECT layer, count(*) FROM {} GROUP BY layer".format(t)).fetchall())
            L.append("| {} | ".format(t) + " | ".join("{:,}".format(c.get(l, 0)) for l in LAYERS) + " |")
        L += ["", "## Translation evidence", "", "| evidence | edges |", "|---|---:|"]
        for e, c in self.db.execute("""SELECT e, count(*) FROM (SELECT unnest(evidence) AS e FROM translations)
                                       GROUP BY e ORDER BY 2 DESC""").fetchall():
            L.append("| {} | {:,} |".format(e, c))
        L += ["", "## Examples", ""]
        for lang in ("kaz", "tuk", "uig", "kum", "kjh", "sah"):
            ex = self.db.execute("""SELECT lexeme_id, lemma, cts, uly, n_sources, ref_sources, layer FROM lexemes
                                    WHERE lang = ? AND n_sources >= 3 ORDER BY hash(lexeme_id) LIMIT 3""",
                                 [lang]).fetchall()
            for r in ex:
                L.append("- `{}` {} | CTS {} {}| {} sources {} | {}".format(
                    r[0], r[1], r[2], ("| ULY " + r[3] + " ") if r[3] else "", r[4], r[5], r[6]))
        if self.notes:
            L += ["", "## Notes", ""] + ["- " + x for x in self.notes]
        with open(os.path.join(MERGED, "MERGE.md"), "w", encoding="utf-8") as f:
            f.write("\n".join(L) + "\n")
        print("\n".join(L[:6 + len(self.OUT_TABLES) + 3]), file=sys.stderr)

    def run(self):
        self.setup()
        self.mentions()
        self.translations()
        self.forms()
        self.concepts()
        self.names()
        self.attestations()
        self.cognates()
        self.relations()
        self.write()
        if self.base:
            from .combine import combine
            combine(self, MERGED)
        self.report()
        shutil.rmtree(self.tmp, ignore_errors=True)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--memory", default="6GB", help="DuckDB memory limit (spills to data/merged/_duckdb_tmp)")
    ap.add_argument("--threads", type=int, default=4)
    ap.add_argument("--base", help="tables of an earlier release (converters.merge.base) to start from")
    a = ap.parse_args(argv)
    if a.base and not os.path.exists(os.path.join(a.base, "lexemes.parquet")):
        sys.exit("no tables in {}: run python3 -m converters.merge.base first".format(a.base))
    try:
        import duckdb  # noqa: F401
    except ImportError:
        sys.exit("duckdb is not installed: pip3 install duckdb")
    if not os.path.isdir(NORMALIZED):
        sys.exit("no data/normalized: run python3 -m converters.normalize.run first")
    b = Builder(a.memory, a.threads, a.base)
    try:
        b.run()
    finally:
        shutil.rmtree(b.tmp, ignore_errors=True)
        for d in os.listdir(MERGED):
            if d.startswith("_parts_"):
                shutil.rmtree(os.path.join(MERGED, d), ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
