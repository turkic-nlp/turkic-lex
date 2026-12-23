"""Export the merged TurkicLex tables (data/merged/) as an RDF knowledge graph (N-Quads) for release.

    python3 scripts/export_kg.py                                  # -> data/release/turkiclex-<date>/
    python3 scripts/export_kg.py --version 2027-06-01 --memory 4GB --threads 4
    python3 scripts/export_kg.py --only links,entities            # some parts only

Everything is minted under https://w3id.org/turkiclex/ ; well-known items are linked to their equivalents in other
graphs (skos:exactMatch) in separate link graphs: ILI (Global WordNet), Wikidata items and lexemes, GeoNames,
Concepticon. No source names are written per row: attribution is per release
(ATTRIBUTION.md). A build that starts from an earlier release (converters.merge.build --base) keeps the identifiers of
that release. Rows are split by licence tier: open (cc0 + core, CC BY-SA 4.0), gpl (GPL-3.0), nc (CC BY-NC-SA 4.0);
'eval' rows are not in the merged tables. Inferred links are open. A row that describes a lexeme goes into the tier of
that lexeme or a more restrictive one, so that every tier only describes its own entries.

Output (one gzipped N-Quads file per part; the graph IRI is the 4th element of each line):
  open/ gpl/ nc/      lexicon.nq.gz (lexicons, entries, canonical forms, frequencies), forms.nq.gz, senses.nq.gz,
                      concepts.nq.gz, translations.nq.gz, relations.nq.gz, cognates.nq.gz
  open/               inferred.nq.gz (inferred translations and concept links), entities.nq.gz (names, descriptions)
  links/              ili.nq.gz, wikidata.nq.gz, wikidata-lexemes.nq.gz, geonames.nq.gz, concepticon.nq.gz
  ontology/turkiclex.ttl, metadata/void.ttl, metadata/counts.json, README.md, ATTRIBUTION.md
"""
import argparse
import datetime
import json
import os
import shutil
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MERGED = os.environ.get("TURKICLEX_MERGED") or os.path.join(ROOT, "data", "merged")
NORMALIZED = os.environ.get("TURKICLEX_NORMALIZED") or os.path.join(ROOT, "data", "normalized")

BASE = "https://w3id.org/turkiclex/"
NS = {
    "rdf": "http://www.w3.org/1999/02/22-rdf-syntax-ns#", "rdfs": "http://www.w3.org/2000/01/rdf-schema#",
    "xsd": "http://www.w3.org/2001/XMLSchema#", "ontolex": "http://www.w3.org/ns/lemon/ontolex#",
    "lime": "http://www.w3.org/ns/lemon/lime#", "vartrans": "http://www.w3.org/ns/lemon/vartrans#",
    "lexinfo": "http://www.lexinfo.net/ontology/3.0/lexinfo#", "skos": "http://www.w3.org/2004/02/skos/core#",
    "dct": "http://purl.org/dc/terms/", "wn": "https://globalwordnet.github.io/schemas/wn#",
    "tlx": BASE + "ns#", "ili": "http://ili.globalwordnet.org/ili/", "wd": "http://www.wikidata.org/entity/",
    "void": "http://rdfs.org/ns/void#", "dcat": "http://www.w3.org/ns/dcat#", "owl": "http://www.w3.org/2002/07/owl#",
    "prov": "http://www.w3.org/ns/prov#",
}
TIERS = {"open": "CC BY-SA 4.0", "gpl": "GPL-3.0", "nc": "CC BY-NC-SA 4.0"}
LICENCE_IRI = {"open": "https://creativecommons.org/licenses/by-sa/4.0/",
               "gpl": "https://www.gnu.org/licenses/gpl-3.0.html",
               "nc": "https://creativecommons.org/licenses/by-nc-sa/4.0/"}
UPOS_LEXINFO = {"NOUN": "noun", "PROPN": "properNoun", "VERB": "verb", "AUX": "verb", "ADJ": "adjective",
                "ADV": "adverb", "PRON": "pronoun", "DET": "determiner", "ADP": "adposition", "NUM": "numeral",
                "CCONJ": "coordinatingConjunction", "SCONJ": "subordinatingConjunction", "PART": "particle",
                "INTJ": "interjection", "SYM": "symbol", "PUNCT": "punctuation"}
# confidence of attested translations: the BabelNet-confirmed share of Turkic-Turkic pairs with that evidence type
# (data/eval/BABELNET_STEP3.md, a lower bound on precision); a pair takes the best of its evidence types
EVIDENCE_CONF = {"wiktionary": 0.76, "cognate": 0.77, "apertium": 0.45, "dictionary": 0.42, "parallel": 0.24,
                 "alignment": 0.21, "wikidata": 0.5}
EVIDENCE_GENERIC = {"wiktionary": "lexicon", "dictionary": "lexicon", "apertium": "lexicon", "wikidata": "lexicon",
                    "wordnet": "lexicon", "alignment": "corpus", "parallel": "corpus", "corpus": "corpus",
                    "cognate": "cognate"}
# inferred translations: confirmed share by (pivot languages 1-4+, shared concept, CTS spelling) from
# BABELNET_STEP3.md; cognate acceptances (learned similarity >= 0.75 with a shared concept): 0.63
INFERRED_CONF = {
    (0, 1, "different"): .20, (0, 1, "mid"): .57, (0, 1, "similar"): .83,
    (1, 0, "different"): .03, (1, 0, "mid"): .15, (1, 0, "similar"): .42,
    (1, 1, "different"): .33, (1, 1, "mid"): .66, (1, 1, "similar"): .87,
    (2, 0, "different"): .07, (2, 0, "mid"): .20, (2, 0, "similar"): .48,
    (2, 1, "different"): .37, (2, 1, "mid"): .67, (2, 1, "similar"): .86,
    (3, 0, "different"): .08, (3, 0, "mid"): .21, (3, 0, "similar"): .50,
    (3, 1, "different"): .35, (3, 1, "mid"): .63, (3, 1, "similar"): .87,
    (4, 0, "different"): .11, (4, 0, "mid"): .25, (4, 0, "similar"): .50,
    (4, 1, "different"): .35, (4, 1, "mid"): .57, (4, 1, "similar"): .84,
}
CONCEPT_TIER_CONF = {"A": 0.65, "B": 0.75, "W": 0.72}       # data/eval/review_checks/concept_agreement.csv, without the rolled-back round


README = """# TurkicLex knowledge graph — data release {v}

An open lexical knowledge graph of the Turkic languages:

- **Entries:** {e:.2f} million lexical entries in {nl} languages, {t:.2f} million of them in {nt} Turkic varieties;
- **With them:** their forms, senses, concepts, translations, cognate sets and named entities;
- **Format and size:** OntoLex-Lemon, gzipped N-Quads, {q:.0f} million triples.

| folder | licence | contents |
|---|---|---|
| `open/` | CC BY-SA 4.0 | lexicon, forms, senses, concepts, wordnet relations, attested and inferred translations, cognate sets, named entities |
| `gpl/` | GPL-3.0 | the same kinds of data built from GPL sources |
| `nc/` | CC BY-NC-SA 4.0 | the same kinds of data from non-commercial sources and sources without a clear licence |
| `links/` | CC BY-SA 4.0 | `skos:exactMatch` / `skos:closeMatch` links to ILI, Wikidata, GeoNames, Concepticon |
| `ontology/` | CC BY-SA 4.0 | the TurkicLex vocabulary (`tlx:`) |
| `metadata/` | CC BY-SA 4.0 | `void.ttl` (dataset description), triple counts per file, syntax check |

The data is derived from the resources listed in `ATTRIBUTION.md`.

Loading scripts, a local SPARQL server, example queries and full documentation (data model, identifiers, confidence values, how the graph is built, evaluation) are in the TurkicLex repository. See its `README.md` and `docs/DATA.md`.
"""
VOID_HEAD = r"""@prefix void: <http://rdfs.org/ns/void#> .
@prefix dct:  <http://purl.org/dc/terms/> .
@prefix dcat: <http://www.w3.org/ns/dcat#> .
@prefix xsd:  <http://www.w3.org/2001/XMLSchema#> .
@prefix foaf: <http://xmlns.com/foaf/0.1/> .
@prefix tlx:  <https://w3id.org/turkiclex/> .

tlx:dataset a void:Dataset , dcat:Dataset ;
    dct:title "TurkicLex: an open lexical knowledge graph of the Turkic languages"@en ;
    dct:description "Lexical entries, forms, senses, concepts, translations, cognate sets and named entities for the Turkic language varieties, with English, Russian, German and French as pivot languages. Modelled with OntoLex-Lemon; linked to the Global WordNet ILI, Wikidata, GeoNames and Concepticon."@en ;
    dct:issued "{date}"^^xsd:date ;
    dct:creator "Sherzod Hakimov" ;
    foaf:homepage <https://github.com/turkic-nlp> ;
    void:uriSpace "https://w3id.org/turkiclex/" ;
    void:vocabulary <http://www.w3.org/ns/lemon/ontolex#> , <http://www.w3.org/ns/lemon/lime#> ,
        <http://www.w3.org/ns/lemon/vartrans#> , <http://www.lexinfo.net/ontology/3.0/lexinfo#> ,
        <http://www.w3.org/2004/02/skos/core#> , <https://globalwordnet.github.io/schemas/wn#> ,
        <https://w3id.org/turkiclex/ns#> ;
    void:triples {n} ;
    void:subset tlx:graph\/open , tlx:graph\/entities , tlx:graph\/gpl , tlx:graph\/nc ,
        tlx:linkset\/ili , tlx:linkset\/wikidata , tlx:linkset\/geonames , tlx:linkset\/concepticon .

"""


def q(path):
    return "'" + path.replace("'", "''") + "'"


class Exporter:
    def __init__(self, out, memory, threads, version):
        import duckdb
        self.out, self.version = out, version
        self.db = duckdb.connect()
        self.db.execute("SET memory_limit='{}'; SET threads={}; SET preserve_insertion_order=false".format(memory, threads))
        self.db.execute("SET temp_directory={}".format(q(os.path.join(os.environ.get("TMPDIR", "/tmp"), "turkiclex_export"))))
        self.macros()

    def sql(self, s):
        return self.db.execute(s)

    def m(self, t, *optional):
        """table t; optional columns (kept identifiers and confidences of an earlier release) are NULL where a build has none"""
        path = q(os.path.join(MERGED, t + ".parquet"))
        have = {r[0] for r in self.db.execute("DESCRIBE SELECT * FROM read_parquet({})".format(path)).fetchall()} if optional else set()
        add = ["NULL AS " + c for c in optional if c not in have]
        return "(SELECT *, {} FROM read_parquet({}))".format(", ".join(add), path) if add else "read_parquet({})".format(path)

    def macros(self):
        d = self.db
        # IRI path segment: keep Unicode, escape what an IRI or a path segment cannot hold
        rep = [("%", "%25"), (" ", "%20"), ('"', "%22"), ("<", "%3C"), (">", "%3E"), ("\\", "%5C"), ("^", "%5E"),
               ("`", "%60"), ("{", "%7B"), ("|", "%7C"), ("}", "%7D"), ("#", "%23"), ("?", "%3F"), ("/", "%2F")]
        e = "regexp_replace(coalesce(s, ''), '[\\x00-\\x1F\\x7F]', '', 'g')"
        for a, b in rep:
            e = "replace({}, '{}', '{}')".format(e, a.replace("'", "''"), b)
        d.execute("CREATE MACRO seg(s) AS " + e)
        # N-Quads string literal body
        d.execute(r"""CREATE MACRO esc(s) AS replace(replace(replace(replace(replace(
                        regexp_replace(coalesce(s, ''), '[\x00-\x08\x0B\x0C\x0E-\x1F\x7F]', '', 'g'),
                        '\', '\\'), '"', '\"'), chr(10), '\n'), chr(13), '\r'), chr(9), '\t')""")
        d.execute("CREATE MACRO lit(s, tag) AS '\"' || esc(s) || '\"' || CASE WHEN coalesce(tag, '') <> '' "
                  "THEN '@' || tag ELSE '' END")
        d.execute("CREATE MACRO typed(v, t) AS '\"' || CAST(v AS VARCHAR) || '\"^^<{}' || t || '>'".format(NS["xsd"]))
        d.execute("CREATE MACRO iri(x) AS '<' || x || '>'")
        d.execute("CREATE MACRO quad(s, p, o, g) AS s || ' ' || p || ' ' || o || ' <{}graph/' || g || '> .'"
                  .format(BASE))
        d.execute("CREATE MACRO tier(layer) AS CASE layer WHEN 'gpl' THEN 'gpl' WHEN 'nc' THEN 'nc' "
                  "WHEN 'eval' THEN 'eval' ELSE 'open' END")
        d.execute("CREATE MACRO lrank(layer) AS CASE layer WHEN 'cc0' THEN 0 WHEN 'core' THEN 1 WHEN 'gpl' THEN 2 "
                  "WHEN 'nc' THEN 3 WHEN 'eval' THEN 4 ELSE 1 END")
        d.execute("CREATE MACRO worst(a, b) AS CASE WHEN lrank(a) >= lrank(b) THEN a ELSE b END")
        d.execute("CREATE MACRO entry_iri(lexeme_id) AS '<{}' || seg(split_part(lexeme_id, ':', 1)) || '/entry/' || "
                  "seg(regexp_extract(lexeme_id, '^[^:]+:(.*)#[^#]*$', 1)) || '_' || "
                  "seg(regexp_extract(lexeme_id, '#([^#]*)$', 1)) || '>'".format(BASE))
        d.execute("CREATE MACRO concept_iri(cid) AS '<{}concept/' || CASE WHEN starts_with(cid, 'ili:') "
                  "THEN seg(substr(cid, 5)) WHEN starts_with(cid, 'tlx:') THEN substr(cid, 5) ELSE 'c' || substr(md5(cid), 1, 12) END || '>'".format(BASE))
        d.execute("CREATE MACRO set_iri(x) AS '<{}cognate/' || CASE WHEN starts_with(x, 'tlx:') THEN substr(x, 5) ELSE substr(md5(x), 1, 12) END || '>'".format(BASE))
        # a named entity is a Wikidata item, or a name of its own when it has none (Wikipedia articles without an item)
        d.execute("CREATE MACRO entity_iri(item, lang, name) AS '<{}entity/' || CASE WHEN coalesce(item, '') <> '' THEN seg(item) "
                  "ELSE 'n' || substr(md5(lang || '|' || name), 1, 12) END || '>'".format(BASE))
        d.execute("CREATE MACRO lexicon_iri(lang) AS '<{}' || seg(lang) || '/lexicon>'".format(BASE))
        d.execute("CREATE MACRO P(x) AS '<' || x || '>'")
        # language tags
        langs = json.load(open(os.path.join(ROOT, "config", "languages.json"), encoding="utf-8"))["languages"]
        case = " ".join("WHEN '{}' THEN '{}'".format(l["code"], l.get("bcp47") or l["code"]) for l in langs)
        d.execute("CREATE MACRO tag_of(x) AS CASE x {} ELSE CASE WHEN regexp_matches(coalesce(x, ''), '^[a-z]{{2,3}}$') "
                  "THEN x ELSE 'und' END END".format(case))
        d.execute("""CREATE MACRO stag(tg, script) AS CASE WHEN position('-x-' IN tg) > 0
                        OR NOT regexp_matches(coalesce(script, ''), '^[A-Z][a-z]{3}$') OR script = 'Zyyy' THEN tg
                        ELSE tg || '-' || script END""")
        d.execute("CREATE MACRO ctstag(tg) AS CASE WHEN position('-x-' IN tg) > 0 THEN NULL ELSE tg || '-Latn-x-cts' END")
        d.execute("CREATE TABLE upos_lexinfo(upos VARCHAR, li VARCHAR)")
        d.executemany("INSERT INTO upos_lexinfo VALUES (?, ?)", list(UPOS_LEXINFO.items()))
        d.execute("CREATE TABLE inf_conf(pv INT, sc INT, sp VARCHAR, conf DOUBLE)")
        d.executemany("INSERT INTO inf_conf VALUES (?, ?, ?, ?)", [(a, b, c, v) for (a, b, c), v in INFERRED_CONF.items()])
        ev = " ".join("WHEN '{}' THEN {}".format(k, v) for k, v in EVIDENCE_CONF.items())
        d.execute("CREATE MACRO ev_conf(e) AS CASE e {} ELSE 0.5 END".format(ev))
        eg = " ".join("WHEN '{}' THEN '{}'".format(k, v) for k, v in EVIDENCE_GENERIC.items())
        d.execute("CREATE MACRO ev_generic(e) AS CASE e {} ELSE 'lexicon' END".format(eg))
        # lexeme layer and language tag, used by every part
        d.execute("""CREATE TABLE lx AS SELECT lexeme_id, lang, layer, tag_of(lang) AS tag FROM {}""".format(self.m("lexemes")))

    def write(self, rel, selects):
        """UNION ALL of SELECTs that each yield (line, g) -> <out>/<rel> for every tier g present."""
        path = os.path.join(self.out, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        t0 = time.time()
        part = path + ".part"
        self.sql("COPY (SELECT line FROM ({}) WHERE line IS NOT NULL) TO {} (FORMAT CSV, HEADER false, DELIMITER '\x01', QUOTE '', "
                 "ESCAPE '', COMPRESSION gzip)".format(" UNION ALL ".join("(" + x + ")" for x in selects), q(part)))
        os.replace(part, path)
        print("  {} ({:.0f} s)".format(rel, time.time() - t0), file=sys.stderr, flush=True)

    def per_tier(self, name, build):
        """build(tier) -> list of SELECTs yielding `line` for that tier's graph"""
        for tr in TIERS:
            sels = build(tr)
            if sels:
                self.write("{}/{}.nq.gz".format(tr, name), sels)

    # ------------------------------------------------------------------------------------------- lexicon
    def lexicon(self):
        R = NS
        def build(tr):
            g = "'{}'".format(tr)
            e = "WITH x AS (SELECT l.*, t.tag, li.li, entry_iri(l.lexeme_id) AS e FROM {lex} l JOIN lx t USING (lexeme_id) " \
                "LEFT JOIN upos_lexinfo li USING (upos) WHERE tier(l.layer) = {g})".format(lex=self.m("lexemes"), g=g)
            sel = []
            # lexicons of this tier
            sel.append("""SELECT quad(lexicon_iri(lang), P('{rdf}type'), P('{lime}Lexicon'), {g}) AS line FROM
                          (SELECT DISTINCT lang FROM lx WHERE tier(layer) = {g})""".format(g=g, **R))
            sel.append("""SELECT quad(lexicon_iri(lang), P('{lime}language'), lit(tag_of(lang), NULL), {g}) FROM
                          (SELECT DISTINCT lang FROM lx WHERE tier(layer) = {g})""".format(g=g, **R))
            sel.append("""SELECT quad(lexicon_iri(lang), P('{dct}language'),
                              P('http://lexvo.org/id/iso639-' || CASE WHEN length(lang) = 2 THEN '1' ELSE '3' END || '/' || lang), {g})
                          FROM (SELECT DISTINCT lang FROM lx WHERE tier(layer) = {g}) WHERE regexp_matches(lang, '^[a-z]{{2,3}}$')"""
                       .format(g=g, **R))
            body = [
                "quad(e, P('{rdf}type'), P('{ontolex}LexicalEntry'), {g})",
                "quad(e, P('{rdf}type'), CASE WHEN mwe THEN P('{ontolex}MultiwordExpression') ELSE P('{ontolex}Word') END, {g})",
                "quad(lexicon_iri(lang), P('{lime}entry'), e, {g})",
                "quad(e, P('{rdfs}label'), lit(lemma, tag), {g})",
                "quad(e, P('{tlx}upos'), lit(upos, NULL), {g})",
                "quad(e, P('{tlx}supportCount'), typed(n_sources, 'integer'), {g})",
                "quad(e, P('{ontolex}canonicalForm'), '<' || substr(e, 2, length(e) - 2) || '#canonical>', {g})",
                "quad('<' || substr(e, 2, length(e) - 2) || '#canonical>', P('{rdf}type'), P('{ontolex}Form'), {g})",
            ]
            for b in body:
                sel.append(e + " SELECT " + b.format(g=g, **R) + " FROM x")
            sel.append(e + " SELECT quad(e, P('{lexinfo}partOfSpeech'), P('{lexinfo}' || li), {g}) FROM x WHERE li IS NOT NULL"
                       .format(g=g, **R))
            sel.append(e + " SELECT quad(e, P('{tlx}qualityTier'), lit(quality, NULL), {g}) FROM x WHERE coalesce(quality, '') <> ''"
                       .format(g=g, **R))
            # written representations: every spelling in its script, the CTS form, Uyghur ULY
            sel.append(e + """ SELECT DISTINCT quad('<' || substr(e, 2, length(e) - 2) || '#canonical>', P('{ontolex}writtenRep'),
                                    lit(s.form, stag(tag, s.script)), {g})
                              FROM (SELECT e, tag, unnest(spellings) AS s FROM x) WHERE coalesce(s.form, '') <> ''"""
                       .format(g=g, **R))
            sel.append(e + """ SELECT quad('<' || substr(e, 2, length(e) - 2) || '#canonical>', P('{ontolex}writtenRep'),
                                    lit(cts, ctstag(tag)), {g}) FROM x WHERE coalesce(cts, '') <> '' AND ctstag(tag) IS NOT NULL"""
                       .format(g=g, **R))
            sel.append(e + """ SELECT quad('<' || substr(e, 2, length(e) - 2) || '#canonical>', P('{ontolex}writtenRep'),
                                    lit(uly, 'ug-Latn'), {g}) FROM x WHERE coalesce(uly, '') <> ''""".format(g=g, **R))
            # corpus frequency
            sel.append("""SELECT quad(entry_iri(f.lexeme_id), P('{tlx}corpusFrequency'), typed(CAST(round(f.freq) AS BIGINT), 'integer'), {g})
                          FROM {fq} f JOIN lx USING (lexeme_id) WHERE tier(lx.layer) = {g} AND f.freq > 0"""
                       .format(g=g, fq=self.m("lexeme_freq"), **R))
            return sel
        self.per_tier("lexicon", build)

    def forms(self):
        R = NS
        def build(tr):
            g = "'{}'".format(tr)
            x = """WITH x AS (SELECT f.*, entry_iri(f.lexeme_id) AS e, t.tag,
                          '<' || substr(entry_iri(f.lexeme_id), 2, length(entry_iri(f.lexeme_id)) - 2) || '#f-' || substr(md5(f.form_norm), 1, 12) || '>' AS fi
                   FROM {fo} f JOIN lx t USING (lexeme_id)
                   WHERE tier(worst(f.layer, t.layer)) = {g} AND NOT (len(f.kinds) = 1 AND f.kinds[1] = 'canonical'))""".format(
                fo=self.m("forms"), g=g)
            out = [x + " SELECT quad(e, P('{ontolex}otherForm'), fi, {g}) AS line FROM x",
                   x + " SELECT quad(fi, P('{rdf}type'), P('{ontolex}Form'), {g}) FROM x",
                   x + " SELECT quad(fi, P('{ontolex}writtenRep'), lit(form, stag(tag, script)), {g}) FROM x",
                   x + " SELECT quad(fi, P('{ontolex}writtenRep'), lit(cts, ctstag(tag)), {g}) FROM x WHERE coalesce(cts, '') <> '' AND ctstag(tag) IS NOT NULL",
                   x + " SELECT quad(fi, P('{tlx}formKind'), lit(k, NULL), {g}) FROM (SELECT fi, unnest(kinds) AS k FROM x)",
                   x + " SELECT quad(fi, P('{tlx}morphTags'), lit(tg, NULL), {g}) FROM (SELECT fi, unnest(tags) AS tg FROM x) WHERE coalesce(tg, '') <> ''"]
            return [s.format(g=g, **R) for s in out]
        self.per_tier("forms", build)

    def senses(self):
        R = NS
        def build(tr):
            g = "'{}'".format(tr)
            x = """WITH x AS (SELECT s.*, entry_iri(s.lexeme_id) AS e, t.tag, t.lang,
                          '<{base}' || seg(t.lang) || '/sense/' || coalesce(s.iri, substr(md5(s.sense_id), 1, 16)) || '>' AS si
                   FROM {se} s JOIN lx t USING (lexeme_id) WHERE tier(worst(s.layer, t.layer)) = {g})""".format(
                base=BASE, se=self.m("senses", "iri"), g=g)
            out = [x + " SELECT quad(e, P('{ontolex}sense'), si, {g}) AS line FROM x",
                   x + " SELECT quad(si, P('{rdf}type'), P('{ontolex}LexicalSense'), {g}) FROM x",
                   x + " SELECT quad(si, P('{ontolex}isLexicalizedSenseOf'), concept_iri(concept_id), {g}) FROM x WHERE concept_id IS NOT NULL",
                   x + " SELECT quad(si, P('{tlx}supportCount'), typed(n_sources, 'integer'), {g}) FROM x",
                   x + """ SELECT quad(si, P('{skos}definition'), lit(gl.text, tag_of(gl.lang)), {g})
                           FROM (SELECT si, unnest(glosses) AS gl FROM x) WHERE coalesce(gl.text, '') <> ''""",
                   x + """ SELECT quad(si, P('{skos}example'), lit(ex, tag), {g})
                           FROM (SELECT si, tag, unnest(examples) AS ex FROM x) WHERE coalesce(ex, '') <> ''"""]
            return [s.format(g=g, **R) for s in out]
        self.per_tier("senses", build)

    def concepts(self):
        R = NS
        def build(tr):
            g = "'{}'".format(tr)
            x = "WITH x AS (SELECT c.*, concept_iri(c.concept_id) AS ci FROM {co} c WHERE tier(c.layer) = {g})".format(
                co=self.m("concepts"), g=g)
            out = [x + " SELECT quad(ci, P('{rdf}type'), P('{ontolex}LexicalConcept'), {g}) AS line FROM x",
                   x + " SELECT quad(ci, P('{rdf}type'), P('{skos}Concept'), {g}) FROM x",
                   x + " SELECT quad(ci, P('{tlx}wn30Offset'), lit(pwn30, NULL), {g}) FROM x WHERE coalesce(pwn30, '') <> ''",
                   """SELECT quad(concept_iri(concept_id), P('{skos}definition'), lit(text, tag_of(lang)), {g})
                      FROM {df} WHERE tier(layer) = {g} AND coalesce(text, '') <> ''""".format(df=self.m("definitions"), g=g, **R)]
            return [s.format(g=g, **R) for s in out]
        self.per_tier("concepts", build)

    def relations(self):
        R = NS
        def build(tr):
            g = "'{}'".format(tr)
            node = ("CASE WHEN regexp_matches({c}, '^[^:]+:.*#[A-Z]+$') AND NOT starts_with({c}, 'ili:') "
                    "THEN entry_iri({c}) ELSE concept_iri({c}) END")
            return ["""SELECT quad({s}, P('{wn}' || regexp_replace(relation, '[^A-Za-z_]', '_', 'g')), {o}, {g}) AS line
                       FROM {re} WHERE tier(layer) = {g} AND coalesce(relation, '') <> ''""".format(
                s=node.format(c="src_id"), o=node.format(c="tgt_id"), re=self.m("relations"), g=g, **R)]
        self.per_tier("relations", build)

    def translations(self):
        R = NS
        def build(tr):
            g = "'{}'".format(tr)
            x = """WITH x AS (SELECT t.*, entry_iri(t.lexeme_a) AS ea, entry_iri(t.lexeme_b) AS eb,
                          '<{base}link/t' || substr(md5(t.lexeme_a || '|' || t.lexeme_b), 1, 16) || '>' AS li,
                          coalesce(list_max(list_transform(t.evidence, lambda v: ev_conf(v))), 0.5) AS conf
                   FROM {tt} t JOIN lx a ON a.lexeme_id = t.lexeme_a JOIN lx b ON b.lexeme_id = t.lexeme_b
                   WHERE tier(worst(t.layer, worst(a.layer, b.layer))) = {g})""".format(base=BASE, tt=self.m("translations"), g=g)
            out = [x + " SELECT quad(ea, P('{vartrans}translatableAs'), eb, {g}) AS line FROM x",
                   x + " SELECT quad(eb, P('{vartrans}translatableAs'), ea, {g}) FROM x",
                   x + " SELECT quad(li, P('{rdf}type'), P('{vartrans}LexicalRelation'), {g}) FROM x",
                   x + " SELECT quad(li, P('{vartrans}category'), P('{tlx}translation'), {g}) FROM x",
                   x + " SELECT quad(li, P('{vartrans}source'), ea, {g}) FROM x",
                   x + " SELECT quad(li, P('{vartrans}target'), eb, {g}) FROM x",
                   x + " SELECT quad(li, P('{tlx}linkStatus'), lit('attested', NULL), {g}) FROM x",
                   x + " SELECT quad(li, P('{tlx}supportCount'), typed(n_sources, 'integer'), {g}) FROM x",
                   x + " SELECT quad(li, P('{tlx}confidence'), typed(round(conf, 2), 'decimal'), {g}) FROM x",
                   x + " SELECT quad(li, P('{tlx}relationType'), lit(relation, NULL), {g}) FROM x WHERE coalesce(relation, 'equivalent') <> 'equivalent'",
                   x + """ SELECT DISTINCT quad(li, P('{tlx}evidence'), lit(ev_generic(v), NULL), {g})
                           FROM (SELECT li, unnest(evidence) AS v FROM x)"""]
            return [s.format(g=g, **R) for s in out]
        self.per_tier("translations", build)

    def inferred(self):
        R = NS
        g = "'open'"
        x = """WITH x AS (SELECT t.*, entry_iri(t.lexeme_a) AS ea, entry_iri(t.lexeme_b) AS eb,
                      '<{base}link/i' || substr(md5(t.lexeme_a || '|' || t.lexeme_b), 1, 16) || '>' AS li,
                      coalesce(t.conf, CASE WHEN t.accepted_by = 'cognate' THEN 0.63 ELSE coalesce(c.conf, 0.3) END) AS cf
               FROM {ti} t
               JOIN lx a ON a.lexeme_id = t.lexeme_a JOIN lx b ON b.lexeme_id = t.lexeme_b
               LEFT JOIN inf_conf c ON c.pv = least(t.n_pivot_langs, 4) AND c.sc = (t.n_concepts > 0)::INT
                    AND c.sp = CASE WHEN coalesce(t.cts_sim, 0) >= 0.75 THEN 'similar' WHEN coalesce(t.cts_sim, 0) >= 0.5 THEN 'mid' ELSE 'different' END
               WHERE t.accepted AND NOT coalesce(t.rolled_back, false))""".format(base=BASE, ti=self.m("translations_inferred", "conf", "rolled_back"))
        out = [x + " SELECT quad(ea, P('{vartrans}translatableAs'), eb, {g}) AS line FROM x",
               x + " SELECT quad(eb, P('{vartrans}translatableAs'), ea, {g}) FROM x",
               x + " SELECT quad(li, P('{rdf}type'), P('{vartrans}LexicalRelation'), {g}) FROM x",
               x + " SELECT quad(li, P('{vartrans}category'), P('{tlx}translation'), {g}) FROM x",
               x + " SELECT quad(li, P('{vartrans}source'), ea, {g}) FROM x",
               x + " SELECT quad(li, P('{vartrans}target'), eb, {g}) FROM x",
               x + " SELECT quad(li, P('{tlx}linkStatus'), lit('inferred', NULL), {g}) FROM x",
               x + " SELECT quad(li, P('{tlx}inferredBy'), lit(accepted_by, NULL), {g}) FROM x",
               x + " SELECT quad(li, P('{tlx}confidence'), typed(round(cf, 2), 'decimal'), {g}) FROM x",
               x + " SELECT quad(li, P('{tlx}pivotLanguages'), typed(n_pivot_langs, 'integer'), {g}) FROM x",
               x + " SELECT quad(li, P('{tlx}spellingSimilarity'), typed(round(cts_sim, 3), 'decimal'), {g}) FROM x WHERE cts_sim IS NOT NULL",
               x + " SELECT quad(li, P('{tlx}cognateSimilarity'), typed(round(cog_sim, 3), 'decimal'), {g}) FROM x WHERE cog_sim IS NOT NULL"]
        sels = [s.format(g=g, **R) for s in out]
        # inferred concept links: an inferred sense of the word
        y = """WITH y AS (SELECT c.*, entry_iri(c.lexeme_id) AS e,
                      '<{base}' || seg(split_part(c.lexeme_id, ':', 1)) || '/sense/' || coalesce(c.iri, 'i' || substr(md5(c.lexeme_id || '|' || c.concept_id), 1, 16)) || '>' AS si
               FROM {cl} c JOIN lx USING (lexeme_id) WHERE c.accepted AND NOT coalesce(c.rolled_back, false))""".format(
            base=BASE, cl=self.m("concept_links", "conf", "iri", "rolled_back"))
        out = [y + " SELECT quad(e, P('{ontolex}sense'), si, {g}) FROM y",
               y + " SELECT quad(si, P('{rdf}type'), P('{ontolex}LexicalSense'), {g}) FROM y",
               y + " SELECT quad(si, P('{ontolex}isLexicalizedSenseOf'), concept_iri(concept_id), {g}) FROM y",
               y + " SELECT quad(si, P('{tlx}linkStatus'), lit('inferred', NULL), {g}) FROM y",
               y + " SELECT quad(si, P('{tlx}confidence'), typed(coalesce(conf, CASE tier WHEN 'A' THEN {a} WHEN 'B' THEN {b} ELSE {w} END), 'decimal'), {g}) FROM y"]
        sels += [s.format(g=g, a=CONCEPT_TIER_CONF["A"], b=CONCEPT_TIER_CONF["B"], w=CONCEPT_TIER_CONF["W"], **R) for s in out]
        self.write("open/inferred.nq.gz", sels)

    def cognates(self):
        R = NS
        def build(tr):
            g = "'{}'".format(tr)
            x = """WITH x AS (SELECT c.*, set_iri(c.set_id) AS ci, tag_of(c.lang) AS tag
                   FROM {cg} c LEFT JOIN lx USING (lexeme_id) WHERE tier(worst(c.layer, coalesce(lx.layer, 'core'))) = {g})""".format(
                base=BASE, cg=self.m("cognates"), g=g)
            out = [x + " SELECT DISTINCT quad(ci, P('{rdf}type'), P('{tlx}CognateSet'), {g}) AS line FROM x",
                   x + " SELECT quad(ci, P('{tlx}member'), entry_iri(lexeme_id), {g}) FROM x WHERE lexeme_id IS NOT NULL",
                   x + " SELECT quad(ci, P('{tlx}memberForm'), lit(form, tag), {g}) FROM x WHERE lexeme_id IS NULL AND coalesce(form, '') <> ''",
                   x + """ SELECT DISTINCT quad(ci, P('{tlx}wn30Offset'), lit(concept, NULL), {g}) FROM x
                           WHERE regexp_matches(coalesce(concept, ''), '^[0-9]{{8}}-[nvar]$')""",
                   x + """ SELECT DISTINCT quad(ci, P('{skos}note'), lit(concept, NULL), {g}) FROM x
                           WHERE coalesce(concept, '') <> '' AND NOT regexp_matches(concept, '^[0-9]{{8}}-[nvar]$')
                             AND NOT starts_with(concept, 'concepticon:')"""]
            return [s.format(g=g, **R) for s in out]
        self.per_tier("cognates", build)

    def entities(self):
        R = NS
        sels = []
        for tr, cond in (("open", "layer IN ('cc0', 'core')"), ("nc", "layer = 'nc'")):
            g = "'entities'" if tr == "open" else "'nc'"
            e = "entity_iri(wd_item, lang, name)"
            e2 = "entity_iri(wd_item, '', '')"
            s = ["""SELECT quad({e}, P('{rdfs}label'), lit(name, stag(tag_of(lang), script)), {g}) AS line
                    FROM {nm} WHERE {cond} AND coalesce(name, '') <> ''""".format(e=e, nm=self.m("names"), cond=cond, g=g, **R),
                 """SELECT DISTINCT quad({e}, P('{rdf}type'), P('{tlx}NamedEntity'), {g}) FROM {nm} WHERE {cond}""".format(
                     e=e, nm=self.m("names"), cond=cond, g=g, **R),
                 """SELECT quad({e}, P('{dct}description'), lit(text, tag_of(lang)), {g})
                    FROM {ds} WHERE {cond} AND coalesce(text, '') <> '' AND coalesce(wd_item, '') <> ''""".format(e=e2, ds=self.m("entity_descriptions"),
                                                                              cond=cond, g=g, **R)]
            if tr == "open":
                self.write("open/entities.nq.gz", s)
            else:
                self.write("nc/entities.nq.gz", s[:2])

    # ------------------------------------------------------------------------------------------- links
    def links(self):
        R = NS
        self.write("links/ili.nq.gz", ["""SELECT DISTINCT quad(concept_iri(concept_id), P('{skos}exactMatch'),
                P('{ili}' || ili), 'links-ili') AS line FROM {co} WHERE coalesce(ili, '') <> '' AND tier(layer) <> 'eval'""".format(co=self.m("concepts"), **R)])
        self.write("links/wikidata.nq.gz", [
            """SELECT DISTINCT quad(concept_iri(concept_id), P('{skos}exactMatch'), P('{wd}' || wd_item), 'links-wikidata') AS line
               FROM {co} WHERE regexp_matches(coalesce(wd_item, ''), '^Q[0-9]+$') AND tier(layer) <> 'eval'""".format(co=self.m("concepts"), **R),
            """SELECT DISTINCT quad('<{base}entity/' || seg(wd_item) || '>', P('{skos}exactMatch'), P('{wd}' || wd_item), 'links-wikidata')
               FROM {nm} WHERE regexp_matches(coalesce(wd_item, ''), '^Q[0-9]+$')""".format(base=BASE, nm=self.m("names"), **R)])
        # links that need the converted sources, and those of an earlier release that the build started from
        old = os.path.join(MERGED, "links.parquet")
        old = "read_parquet({})".format(q(old)) if os.path.exists(old) else None
        sel = []
        wl = os.path.join(NORMALIZED, "wikidata-lexemes", "entries.parquet")
        if os.path.exists(wl):
            sel.append("""SELECT quad(entry_iri(l.lexeme_id), P('{skos}exactMatch'), P('{wd}' || w.src_entry_id), 'links-wikidata') AS line
                FROM read_parquet({wl}) w JOIN {lex} l ON l.lang = w.lang AND l.key = w.lemma_norm
                     AND (l.upos = w.upos OR coalesce(w.upos, 'X') = 'X')
                WHERE regexp_matches(coalesce(w.src_entry_id, ''), '^L[0-9]+$')""".format(wl=q(wl), lex=self.m("lexemes"), **R))
        if old:
            sel.append("SELECT quad(entry_iri(id), P('{skos}exactMatch'), P(target), 'links-wikidata') AS line FROM {o} WHERE part = 'wikidata-lexemes'".format(o=old, **R))
        if sel:
            self.write("links/wikidata-lexemes.nq.gz", ["SELECT DISTINCT line FROM ({})".format(" UNION ALL ".join(sel))])
        sel = []
        gn = os.path.join(NORMALIZED, "geonames", "entities.parquet")
        if os.path.exists(gn):
            sel.append("""SELECT quad(entity_iri(wd_item, '', ''), P('{skos}exactMatch'),
                    P('https://sws.geonames.org/' || substr(site, 10) || '/'), 'links-geonames') AS line
                FROM read_parquet({gn}) WHERE starts_with(coalesce(site, ''), 'geonames:') AND regexp_matches(coalesce(wd_item, ''), '^Q[0-9]+$')
                  AND wd_item IN (SELECT DISTINCT wd_item FROM {nm})""".format(gn=q(gn), nm=self.m("names"), **R))
        if old:
            sel.append("SELECT quad(entity_iri(id, '', ''), P('{skos}exactMatch'), P(target), 'links-geonames') AS line FROM {o} WHERE part = 'geonames'".format(o=old, **R))
        if sel:
            self.write("links/geonames.nq.gz", ["SELECT DISTINCT line FROM ({})".format(" UNION ALL ".join(sel))])
        self.write("links/concepticon.nq.gz", ["""SELECT DISTINCT quad(set_iri(set_id),
                P('{skos}closeMatch'), P('https://concepticon.clld.org/parameters/' || substr(concept, 13)), 'links-concepticon') AS line
            FROM {cg} WHERE starts_with(coalesce(concept, ''), 'concepticon:')""".format(base=BASE, cg=self.m("cognates"), **R)])

    def metadata(self):
        """lines per file, a syntax check of every line, void.ttl, README.md, the vocabulary and the attribution"""
        import gzip
        import re
        ok = re.compile(rb'^<[^<>"{}|^`\\\x00-\x20]*> <[^<>"{}|^`\\\x00-\x20]*> (?:<[^<>"{}|^`\\\x00-\x20]*>|"(?:[^"\\\n\r]|\\[tbnrf"\'\\]|\\u[0-9A-Fa-f]{4}|\\U[0-9A-Fa-f]{8})*"'
                        rb'(?:@[A-Za-z]{1,8}(?:-[A-Za-z0-9]{1,8})*|\^\^<[^<>" ]*>)?) <[^<> ]*> \.$')
        counts, bad = {}, {}
        for root, _, files in os.walk(self.out):
            for f in sorted(files):
                if f.endswith(".nq.gz"):
                    p = os.path.join(root, f)
                    n = wrong = 0
                    with gzip.open(p, "rb") as fh:
                        for line in fh:
                            n += 1
                            wrong += ok.match(line.rstrip(b"\n")) is None
                    rel = os.path.relpath(p, self.out).replace(os.sep, "/")
                    counts[rel], bad[rel] = n, wrong
        meta = os.path.join(self.out, "metadata")
        json.dump(dict(sorted(counts.items())), open(os.path.join(meta, "counts.json"), "w"), indent=1)
        json.dump(dict(sorted(bad.items())), open(os.path.join(meta, "syntax_check.json"), "w"), indent=1)
        if any(bad.values()):
            print("SYNTAX ERRORS: " + ", ".join("{} {:,}".format(k, v) for k, v in bad.items() if v), file=sys.stderr)
        self.void(counts, meta)
        turkic = {l["code"] for l in json.load(open(os.path.join(ROOT, "config", "languages.json"), encoding="utf-8"))["languages"]}
        per = dict(self.db.execute("SELECT lang, count(*) FROM lx GROUP BY 1").fetchall())
        tk = {k: v for k, v in per.items() if k in turkic}
        with open(os.path.join(self.out, "README.md"), "w", encoding="utf-8") as fh:
            fh.write(README.format(v=self.version, e=sum(per.values()) / 1e6, nl=len(per), t=sum(tk.values()) / 1e6, nt=len(tk), q=sum(counts.values()) / 1e6))
        os.makedirs(os.path.join(self.out, "ontology"), exist_ok=True)
        shutil.copy(os.path.join(ROOT, "ontology", "turkiclex.ttl"), os.path.join(self.out, "ontology"))
        att = os.path.join(ROOT, "scripts", "write_attribution.py")
        os.system('"{}" "{}" "{}"'.format(sys.executable, att, self.out))
        print("{:,} triples, {:,} Turkic entries, {:,} entries in all".format(sum(counts.values()), sum(tk.values()), sum(per.values())), file=sys.stderr)

    def void(self, counts, meta):
        total = lambda *fs: sum(v for k, v in counts.items() if any(k.startswith(f) for f in fs))
        dumps = lambda *fs: " , ".join("<{}>".format(k) for k in sorted(counts) if any(k.startswith(f) for f in fs))
        L = [VOID_HEAD.format(date=self.version, n=sum(counts.values()))]
        graphs = [("open", "TurkicLex open lexicon", "open", [k for k in counts if k.startswith("open/") and "entities" not in k]),
                  ("entities", "TurkicLex named entities (names and descriptions)", "open", ["open/entities"]),
                  ("gpl", "TurkicLex GPL add-on", "gpl", ["gpl/"]), ("nc", "TurkicLex non-commercial add-on", "nc", ["nc/"])]
        for g, title, lic, fs in graphs:
            L.append('tlx:graph\\/{} a void:Dataset ;\n    dct:title "{}"@en ;\n    dct:license <{}> ;\n    void:triples {} ;\n    void:dataDump {} .\n'.format(
                g, title, LICENCE_IRI[lic], total(*fs), dumps(*fs)))
        for g, target, pred, fs in (("ili", "http://ili.globalwordnet.org/", "exactMatch", ["links/ili"]), ("wikidata", "http://www.wikidata.org/", "exactMatch", ["links/wikidata"]),
                                    ("geonames", "https://www.geonames.org/", "exactMatch", ["links/geonames"]), ("concepticon", "https://concepticon.clld.org/", "closeMatch", ["links/concepticon"])):
            L.append("tlx:linkset\\/{} a void:Linkset ;\n    void:subjectsTarget tlx:dataset ; void:objectsTarget <{}> ;\n    void:linkPredicate <{}{}> ;\n"
                     "    dct:license <{}> ;\n    void:triples {} ; void:dataDump {} .\n".format(g, target, NS["skos"], pred, LICENCE_IRI["open"], total(*fs), dumps(*fs)))
        open(os.path.join(meta, "void.ttl"), "w", encoding="utf-8").write("\n".join(L))


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--version", default=datetime.date.today().isoformat(), help="date of the release")
    ap.add_argument("--out", help="default: data/release/turkiclex-<version>")
    ap.add_argument("--memory", default=os.environ.get("TURKICLEX_MEMORY", "4GB"))
    ap.add_argument("--threads", type=int, default=4)
    ap.add_argument("--only", default="", help="comma list of parts: lexicon,forms,senses,concepts,relations,"
                                                "translations,inferred,cognates,entities,links,metadata")
    a = ap.parse_args(argv)
    a.out = a.out or os.path.join(ROOT, "data", "release", "turkiclex-" + a.version)
    os.makedirs(os.path.join(a.out, "metadata"), exist_ok=True)
    x = Exporter(a.out, a.memory, a.threads, a.version)
    parts = ["lexicon", "forms", "senses", "concepts", "relations", "translations", "inferred", "cognates",
             "entities", "links", "metadata"]
    want = [p for p in parts if not a.only or p in a.only.split(",")]
    for p in want:
        print("== " + p, file=sys.stderr, flush=True)
        getattr(x, p)()
    print("done: " + a.out, file=sys.stderr)


if __name__ == "__main__":
    main()
