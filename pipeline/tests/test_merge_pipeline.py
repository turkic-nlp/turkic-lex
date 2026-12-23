"""End-to-end test of stage 3a (normalisation) + stage 4 step 0 (merge) on a small synthetic data set.

Builds data/interim-like Parquet tables for a handful of sources in a temporary folder, runs
`converters.normalize.run` and `converters.merge.build` as subprocesses (with TURKICLEX_* paths pointing there),
and checks what the merge must guarantee:
  * one lexeme per word across sources and scripts (kaz су = su, uig سۇ = su = су), unknown POS joins the POS entry
  * translation edges are deduplicated across sources, with support counts, evidence types and least restrictive layer
  * source names appear only for reference graphs (Wiktionary, Apertium, KeNet, Wikidata ...), never for flat sources
  * corpus pairs never create lexemes; unresolved ones go to corpus_pairs
  * senses get ILI concepts (directly, through the source's concepts table, and through Starlang ENG31 links)
  * forms, names (CJK labels dropped, Latin names kept), descriptions, attestations, cognates and relations are linked

    python3 -m pytest tests/test_merge_pipeline.py -q        (needs pyarrow and duckdb)
"""
import os
import subprocess
import sys

import pytest

pa = pytest.importorskip("pyarrow")
pq = pytest.importorskip("pyarrow.parquet")
duckdb = pytest.importorskip("duckdb")

from converters.common.schema import TABLES  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def write(base, src, table, rows):
    d = os.path.join(base, src)
    os.makedirs(d, exist_ok=True)
    cols = TABLES[table]
    data = {c: [str(r.get(c, "")) for r in rows] for c in cols}
    pq.write_table(pa.table({c: pa.array(v, type=pa.string()) for c, v in data.items()}),
                   os.path.join(d, table + ".parquet"))


def tr(src, sl, sw, su, tl, tw, tu, layer, extra=""):
    return {"src_lang": sl, "src_lemma": sw, "src_upos": su, "tgt_lang": tl, "tgt_lemma": tw, "tgt_upos": tu,
            "relation": "equivalent", "direction": "both", "source": src, "evidence": src, "layer": layer,
            "extra": extra}


@pytest.fixture(scope="module")
def merged(tmp_path_factory):
    base = tmp_path_factory.mktemp("tl")
    interim, normalized, out, cili = (str(base / x) for x in ("interim", "normalized", "merged", "cili"))
    os.makedirs(cili)
    with open(os.path.join(cili, "ili-map-pwn30.tab"), "w") as f:
        f.write("i1234\t14845743-n\n")
    with open(os.path.join(cili, "ili-map-pwn31.tab"), "w") as f:
        f.write("i999\t00001740-n\n")

    # reference graph: Wiktionary (core)
    write(interim, "wiktextract-en", "entries", [
        {"src_entry_id": "e1", "lang": "kaz", "lemma": "су", "upos": "NOUN", "layer": "core", "quality": "silver"},
        {"src_entry_id": "e2", "lang": "uig", "lemma": "سۇ", "upos": "NOUN", "layer": "core", "quality": "silver"}])
    write(interim, "wiktextract-en", "forms", [{"src_entry_id": "e1", "form": "суы", "kind": "inflected",
                                                "tags": "poss.3sg"}])
    write(interim, "wiktextract-en", "senses", [{"src_sense_id": "e1#s1", "src_entry_id": "e1", "gloss": "water",
                                                 "gloss_lang": "en", "pwn30": "14845743-n", "layer": "core"}])
    write(interim, "wiktextract-en", "translations", [tr("wiktextract-en", "kaz", "су", "NOUN", "en", "water",
                                                         "NOUN", "core")])
    # flat dictionary (eval): Latin Kazakh, Latin and Cyrillic Uyghur, same pair as Wiktionary with unknown POS
    write(interim, "flatdict", "entries", [
        {"src_entry_id": "f1", "lang": "kaz", "lemma": "su", "upos": "X", "layer": "nc"},
        {"src_entry_id": "f2", "lang": "uig", "lemma": "су", "upos": "X", "layer": "nc"}])
    write(interim, "flatdict", "translations", [
        tr("flatdict", "kaz", "су", "X", "en", "water", "X", "nc"),
        tr("flatdict", "en", "water", "X", "uig", "su", "X", "nc")])
    write(interim, "flatdict", "relations", [{"src_id": "kaz:су", "relation": "synonym", "tgt_id": "kaz:сулар",
                                              "layer": "nc"}])
    # Apertium (gpl): Turkic-Turkic pair
    write(interim, "apertium-bidix", "translations", [tr("apertium-bidix", "kaz", "су", "NOUN", "tat", "су",
                                                         "NOUN", "gpl")])
    # corpus alignment (core): one pair of existing lexemes, one of inflected forms
    write(interim, "align-test", "translations", [
        tr("align-test", "kaz", "су", "", "en", "water", "", "core", '{"count": 9, "dice": 0.8}'),
        tr("align-test", "kaz", "сулар", "", "ru", "воды", "", "core", '{"count": 4, "dice": 0.5}')])
    # wordnet with its own synset ids, one mapped to ILI in its concepts table, one not
    write(interim, "kenet", "entries", [{"src_entry_id": "k1", "lang": "tur", "lemma": "su", "upos": "NOUN",
                                         "layer": "gpl", "quality": "gold"}])
    write(interim, "kenet", "senses", [{"src_sense_id": "k1#1", "src_entry_id": "k1", "gloss": "Renksiz sıvı",
                                        "gloss_lang": "tur", "layer": "gpl", "extra": '{"synset": "TUR10-1-n"}'}])
    write(interim, "kenet", "concepts", [{"concept_key": "TUR10-1-n", "ili": "i1234"},
                                         {"concept_key": "TUR10-2-n", "ili": ""}])
    write(interim, "kenet", "relations", [{"src_id": "TUR10-1-n", "relation": "hypernym", "tgt_id": "TUR10-2-n",
                                           "layer": "gpl"}])
    # Starlang: synset without ILI, linked to PWN 3.1 by a SYNONYM relation
    write(interim, "starlang-wordnets", "entries", [{"src_entry_id": "s1", "lang": "tur", "lemma": "akarsu",
                                                     "upos": "NOUN", "layer": "gpl"}])
    write(interim, "starlang-wordnets", "senses", [{"src_sense_id": "s1#1", "src_entry_id": "s1", "gloss": "akan su",
                                                    "gloss_lang": "tur", "layer": "gpl",
                                                    "extra": '{"synset": "TUR10-9"}'}])
    write(interim, "starlang-wordnets", "relations", [{"src_id": "TUR10-9", "relation": "SYNONYM",
                                                       "tgt_id": "ENG31-00001740-n", "layer": "gpl"}])
    # Wikidata: label, CJK character label (dropped), Latin label in Russian (kept), description
    write(interim, "wikidata-slice", "entities", [
        {"wd_item": "Q1", "lang": "kaz", "name": "Су", "kind": "label", "site": "kaz", "layer": "cc0"},
        {"wd_item": "Q1", "lang": "kaz", "name": "水", "kind": "label", "site": "kaz", "layer": "cc0"},
        {"wd_item": "Q2", "lang": "ru", "name": "Westwood Associates", "kind": "label", "site": "ru",
         "layer": "cc0"},
        {"wd_item": "Q9", "lang": "ru", "name": "Вода", "kind": "label", "site": "ru", "layer": "cc0"},
        {"wd_item": "Q9", "lang": "ru", "name": "H2O", "kind": "redirect", "site": "ru", "layer": "cc0"}])
    write(interim, "wikidata-slice", "concepts", [{"concept_key": "Q9", "ili": "i1234", "wd_item": "Q9",
                                                   "source": "wikidata-slice"}])
    write(interim, "wikidata-slice", "descriptions", [{"wd_item": "Q1", "lang": "kaz", "text": "сұйықтық",
                                                       "layer": "cc0"}])
    # a Russian dictionary with inflected forms, and Kazakh words whose forms teach the suffix inventory
    write(interim, "rusdict", "entries", [
        {"src_entry_id": "r1", "lang": "ru", "lemma": "вода", "upos": "NOUN", "layer": "core"},
        {"src_entry_id": "r2", "lang": "ru", "lemma": "книга", "upos": "NOUN", "layer": "core"}])
    write(interim, "rusdict", "forms", [{"src_entry_id": "r1", "form": "воды", "kind": "inflected"},
                                        {"src_entry_id": "r2", "form": "книги", "kind": "inflected"}])
    write(interim, "kazforms", "entries", [
        {"src_entry_id": "b1", "lang": "kaz", "lemma": "бала", "upos": "NOUN", "layer": "core"},
        {"src_entry_id": "b2", "lang": "kaz", "lemma": "кітап", "upos": "NOUN", "layer": "core"},
        {"src_entry_id": "b3", "lang": "kaz", "lemma": "мектеп", "upos": "NOUN", "layer": "core"},
        {"src_entry_id": "b4", "lang": "kaz", "lemma": "тарап", "upos": "NOUN", "layer": "core"},
        {"src_entry_id": "v1", "lang": "kaz", "lemma": "оқу", "upos": "VERB", "layer": "core"},
        {"src_entry_id": "v2", "lang": "kaz", "lemma": "оқ", "upos": "VERB", "layer": "core"},
        {"src_entry_id": "v3", "lang": "tur", "lemma": "görmek", "upos": "VERB", "layer": "core"},
        {"src_entry_id": "v4", "lang": "tur", "lemma": "gör", "upos": "VERB", "layer": "core"},
        {"src_entry_id": "v5", "lang": "kaz", "lemma": "ту", "upos": "VERB", "layer": "core"}])
    write(interim, "kazforms", "forms", [{"src_entry_id": "b1", "form": "балалар", "kind": "inflected"},
                                         {"src_entry_id": "b3", "form": "мектебі", "kind": "inflected"},
                                         {"src_entry_id": "b4", "form": "тарабы", "kind": "inflected"}])
    # pivot-language wordnets on the same ILI (OdeNet, WOLF) and UniMorph tables for an irregular English plural
    write(interim, "odenet", "entries", [{"src_entry_id": "o1", "lang": "de", "lemma": "Wasser", "upos": "NOUN",
                                          "layer": "core"}])
    write(interim, "odenet", "senses", [{"src_sense_id": "o1#1", "src_entry_id": "o1", "ili": "i1234"}])
    write(interim, "wolf", "entries", [{"src_entry_id": "w1", "lang": "fr", "lemma": "eau", "upos": "NOUN",
                                        "layer": "gpl"}])
    write(interim, "wolf", "senses", [{"src_sense_id": "w1#1", "src_entry_id": "w1", "ili": "i1234"}])
    write(interim, "unimorph-pivots", "entries", [{"src_entry_id": "u1", "lang": "en", "lemma": "goose",
                                                   "upos": "NOUN", "layer": "core"}])
    write(interim, "unimorph-pivots", "forms", [{"src_entry_id": "u1", "form": "geese", "kind": "inflected"}])
    write(interim, "align-test4", "translations", [
        tr("align-test4", "kaz", "қаз", "", "en", "geese", "", "core", '{"count": 5, "dice": 0.6}')])
    # step 2: an English wordnet anchor with two senses, a sense-labelled translation box, plain translations
    write(interim, "oewn", "entries", [{"src_entry_id": "o1", "lang": "en", "lemma": "bank", "upos": "NOUN",
                                        "layer": "core"},
                                       {"src_entry_id": "o2", "lang": "en", "lemma": "water", "upos": "NOUN",
                                        "layer": "core"}])
    write(interim, "oewn", "senses", [{"src_sense_id": "o1#1", "src_entry_id": "o1", "ili": "i500"},
                                      {"src_sense_id": "o1#2", "src_entry_id": "o1", "ili": "i501"},
                                      {"src_sense_id": "o2#1", "src_entry_id": "o2", "ili": "i1234"}])
    write(interim, "oewn", "concepts", [
        {"concept_key": "oewn-1", "ili": "i500", "definition_en": "sloping land beside a river", "source": "oewn"},
        {"concept_key": "oewn-2", "ili": "i501", "definition_en": "financial institution that accepts deposits",
         "source": "oewn"}])
    box = {"pivot": "en:en:bank:noun:land along a river", "source": "wiktextract-fr", "layer": "core",
           "relation": "equivalent", "direction": "both"}
    write(interim, "wiktextract-fr", "translations", [
        dict(box, src_lang="en", src_lemma="bank", src_upos="NOUN", tgt_lang="kum", tgt_lemma="ягъа",
             tgt_upos="NOUN", evidence="box:en"),
        dict(box, src_lang="en", src_lemma="bank", src_upos="NOUN", tgt_lang="tat", tgt_lemma="яр",
             tgt_upos="NOUN", evidence="box:en"),
        dict(box, src_lang="kum", src_lemma="ягъа", src_upos="NOUN", tgt_lang="tat", tgt_lemma="яр",
             tgt_upos="NOUN", evidence="box-pivot:en"),
        dict(box, pivot="en:en:water:noun:clear liquid", src_lang="en", src_lemma="water", src_upos="NOUN",
             tgt_lang="kum", tgt_lemma="суу", tgt_upos="NOUN", evidence="box:en")])
    # a headword with one wordnet concept but two boxes decides neither box
    write(interim, "odenet", "concepts", [{"concept_key": "od-9", "ili": "i777"}])
    write(interim, "kenet2", "entries", [{"src_entry_id": "k1", "lang": "de", "lemma": "Krise", "upos": "NOUN",
                                          "layer": "core"}])
    write(interim, "kenet2", "senses", [{"src_sense_id": "k1#1", "src_entry_id": "k1", "ili": "i777"}])
    box2 = dict(box, source="wiktextract-de", src_lang="de", src_lemma="Krise", src_upos="NOUN", tgt_upos="NOUN",
                evidence="box:de")
    write(interim, "wiktextract-de", "translations", [
        dict(box2, pivot="de:de:Krise:noun:in mathematics", tgt_lang="kum", tgt_lemma="кризис"),
        dict(box2, pivot="de:de:Krise:noun:Notlage", tgt_lang="kum", tgt_lemma="тарлыкъ")])
    write(interim, "flatdict2", "translations", [
        tr("flatdict2", "kum", "суу", "NOUN", "en", "water", "NOUN", "core"),
        tr("flatdict2", "kum", "суу", "NOUN", "kaz", "су", "NOUN", "core"),
        tr("flatdict2", "nog", "банк", "NOUN", "en", "bank", "NOUN", "core")])
    # POS tie (one source each for NOUN and VERB): a word with unknown POS must always join the same lexeme
    write(interim, "tiedict1", "entries", [{"src_entry_id": "t1", "lang": "tuk", "lemma": "ýaz", "upos": "VERB",
                                            "layer": "core"}])
    write(interim, "tiedict2", "entries", [{"src_entry_id": "t1", "lang": "tuk", "lemma": "ýaz", "upos": "NOUN",
                                            "layer": "core"}])
    write(interim, "tiedict3", "translations", [tr("tiedict3", "tuk", "ýaz", "", "en", "summer", "", "core")])
    # a variety without an ISO code
    write(interim, "tofadict", "entries", [{"src_entry_id": "g1", "lang": "glottolog:tofa1248", "lemma": "ata", "upos": "NOUN",
                                            "layer": "core"}])
    write(interim, "tofadict", "senses", [{"src_sense_id": "g1#1", "src_entry_id": "g1", "gloss": "father", "gloss_lang": "en"}])
    write(interim, "kaadict", "entries", [
        {"src_entry_id": "q1", "lang": "kaa", "lemma": "қала", "upos": "NOUN", "layer": "nc"},
        {"src_entry_id": "q2", "lang": "kaa", "lemma": "бала", "upos": "NOUN", "layer": "nc"},
        {"src_entry_id": "q3", "lang": "en", "lemma": "city", "upos": "NOUN", "layer": "nc"}])
    write(interim, "kaadict", "forms", [{"src_entry_id": "q2", "form": "балада", "kind": "inflected"}])
    write(interim, "align-test3", "translations", [
        tr("align-test3", "kaa", "qalada", "", "en", "cities", "", "core", '{"count": 7, "dice": 0.5}')])
    write(interim, "align-test2", "translations", [
        tr("align-test2", "kaz", "кітабы", "", "ru", "книги", "", "core", '{"count": 6, "dice": 0.6}'),
        tr("align-test2", "kaz", "zzzz", "", "ru", "книги", "", "core", '{"count": 2, "dice": 0.2}'),
        tr("align-test2", "kaz", "суы", "", "en", "water", "", "core", '{"count": 5, "dice": 0.7}')])
    write(interim, "news-corpus", "attestations", [
        {"lang": "kaz", "word": "су", "kind": "form", "freq": "10", "layer": "nc"},
        {"lang": "kaz", "word": "сулар", "kind": "form", "freq": "3", "layer": "nc"}])
    write(interim, "gh-tonga-starling", "cognates", [
        {"set_id": "starling:turcet:1", "lang": "trk-pro", "form": "*sub", "concept": "water", "layer": "nc"},
        {"set_id": "starling:turcet:1", "lang": "kaz", "form": "су", "concept": "water", "layer": "nc"},
        {"set_id": "starling:turcet:1", "lang": "tur", "form": "su", "concept": "water", "layer": "nc"}])

    # audit fixes: spelling variants joined, junk left out, dictionary noise tidied
    def ent(i, lang, lemma, upos="NOUN"):
        return {"src_entry_id": i, "lang": lang, "lemma": lemma, "upos": upos, "layer": "core"}
    for fx in ("fx-a", "fx-b"):
        write(interim, fx, "entries", [ent("a1", "kaz", "қол"), ent("a2", "tur", "ibranice"), ent("a3", "tuk", "ýok", "ADV"),
                                       ent("a4", "kaz", "ёлка"), ent("a5", "tur", "iç-güdü")])
    write(interim, "fx-c", "entries", [ent("c1", "kaz", "кол"), ent("c2", "tur", "Ibranice"), ent("c3", "tuk", "yok", "ADV"),
                                       ent("c4", "kaz", "елка"), ent("c5", "tur", "iç güdü"), ent("c6", "tur", "kevgir."),
                                       ent("c7", "tur", "(huk.) harp halinde bir devletin tarafsız bir gemiye verdiği izin."), ent("c8", "chv", "тарăнăш"),
                                       ent("c9", "kum", "къатун, алгъан")])
    write(interim, "fx-c", "translations", [tr("fx-c", "en", "vial", "NOUN", "tur", "(bak.) vial.", "NOUN", "core"),
                                            tr("fx-c", "en", "colander", "NOUN", "tur", "(mut.) kevgir.", "NOUN", "core")])

    # step 1b output (converters.corpora.corpus_lexemes): a new word and new forms of a known one
    write(interim, "corpus-lexemes-tuk", "entries", [
        {"src_entry_id": "cl1", "lang": "tuk", "lemma": "planşet", "upos": "NOUN", "layer": "core", "quality": "bronze"},
        {"src_entry_id": "cl2", "lang": "tuk", "lemma": "ýok", "upos": "ADV", "layer": "core", "quality": "bronze"}])
    write(interim, "corpus-lexemes-tuk", "forms", [{"src_entry_id": "cl1", "form": "planşetde", "kind": "corpus"},
                                                   {"src_entry_id": "cl2", "form": "ýoklugy", "kind": "corpus"}])

    # an inflected form stored as a lexeme (one source) that evaluation.lemma_check found: merged into its lemma
    write(interim, "demote-a", "entries", [ent("d1", "tur", "kitap"), ent("d2", "tur", "kalem")])
    write(interim, "demote-b", "entries", [ent("d1", "tur", "kitap"), ent("d3", "tur", "kitaplardan"),
                                           ent("d4", "tur", "kalemler")])
    write(interim, "demote-b", "translations", [tr("demote-b", "tur", "kitaplardan", "NOUN", "en", "from books",
                                                   "", "core")])
    # duplicates the merge joins: written apart vs together; POS splits (case, a single dictionary's minority POS)
    def pe(i, lemma, upos, lang="tur", layer="core"):
        return {"src_entry_id": i, "lang": lang, "lemma": lemma, "upos": upos, "layer": layer, "quality": "silver"}
    write(interim, "dup-a", "entries", [pe("a1", "iş birliği", "NOUN"), pe("a2", "tovus", "NOUN", "uzb"),
                                        pe("a3", "burada", "ADV"), pe("a4", "Esvatini", "PROPN")])
    write(interim, "dup-b", "entries", [pe("b1", "iş birliği", "NOUN"), pe("b2", "tovus", "PROPN", "uzb"),
                                        pe("b3", "burada", "ADV"), pe("b4", "Esvatini", "NOUN"),
                                        pe("b5", "zümrüt", "NOUN"), pe("b6", "bak", "VERB")])
    write(interim, "dup-c", "entries", [pe("c1", "işbirliği", "NOUN"), pe("c2", "burada", "ADV"),
                                        pe("c3", "burada", "NOUN"), pe("c4", "Zümrüt", "PROPN"),
                                        pe("c5", "bak", "NOUN")])
    write(interim, "dup-d", "entries", [pe("d1", "bak", "VERB"), pe("d2", "bak", "VERB")])
    write(interim, "dup-e", "entries", [pe("e1", "bak", "VERB")])
    write(interim, "dup-c", "translations", [tr("dup-c", "tur", "burada", "NOUN", "en", "here", "ADV", "core")])
    # licence-layer decisions (config/layer_overrides.json): an unlicensed source -> nc, a no-derivatives one -> eval
    write(interim, "unlicensed-dict", "entries", [pe("u1", "jüzüm", "NOUN", "gag", "eval")])
    write(interim, "noderiv-dict", "entries", [pe("n1", "armut", "NOUN", "gag")])
    write(interim, "own-dict", "entries", [pe("o1", "erik", "NOUN", "gag", "eval")])
    import json as _json
    lo = os.path.join(str(base), "layer_overrides.json")
    with open(lo, "w") as f:
        _json.dump({"nc": ["unlicensed-dict"], "eval": ["noderiv-dict"], "core": ["own-dict"]}, f)
    import pyarrow as _pa, pyarrow.parquet as _pq
    lc = os.path.join(str(base), "lemma_check.parquet")
    _pq.write_table(_pa.table({"lexeme_id": ["tur:kitaplardan#NOUN"], "lang": ["tur"],
                               "form_of": ["tur:kitap#NOUN"], "ending": ["lardan"], "n_sources": [1]}), lc)

    env = dict(os.environ, TURKICLEX_INTERIM=interim, TURKICLEX_NORMALIZED=normalized, TURKICLEX_MERGED=out,
               TURKICLEX_CILI=cili, TURKICLEX_FORMAT="parquet", TURKICLEX_DEMOTE_LIST=lc,
               TURKICLEX_LAYER_OVERRIDES=lo)
    for mod, args in (("converters.normalize.run", []),
                      ("converters.merge.build", ["--memory", "1GB", "--threads", "2"]),
                      ("converters.merge.lemmatize", ["--memory", "1GB", "--threads", "2", "--min-suffix-count", "1"]),
                      ("converters.merge.concepts", ["--memory", "1GB", "--threads", "2"]),
                      ("converters.merge.translate", ["--memory", "1GB", "--threads", "2"]),
                      ("converters.merge.cognates", ["--memory", "1GB", "--threads", "2", "--min-letters", "1"]),
                      ("converters.merge.rounds", ["--round", "1", "--min-new", "0"]),
                      # round 2 builds on round 1 (the loop of run.sh)
                      ("converters.merge.concepts", ["--memory", "1GB", "--threads", "2", "--round", "2"]),
                      ("converters.merge.translate", ["--memory", "1GB", "--threads", "2", "--round", "2"]),
                      ("converters.merge.cognates", ["--memory", "1GB", "--threads", "2", "--min-letters", "1"]),
                      ("converters.merge.rounds", ["--round", "2", "--min-new", "0"])):
        r = subprocess.run([sys.executable, "-m", mod] + args, cwd=ROOT, env=env, capture_output=True, text=True)
        assert r.returncode == 0, r.stderr[-3000:]
    db = duckdb.connect()

    def q(sql):
        return db.execute(sql.replace("@", out + "/")).fetchall()
    q.env, q.dir = env, str(base)
    return q


def test_tables_written(merged):
    for t in ("lexemes", "forms", "senses", "concepts", "definitions", "translations", "corpus_pairs", "names",
              "entity_descriptions", "attestations", "cognates", "relations"):
        assert merged("SELECT count(*) FROM '@{}.parquet'".format(t))[0][0] >= 0


def test_kazakh_cyrillic_and_latin_are_one_lexeme(merged):
    rows = merged("SELECT lexeme_id, spellings, n_sources, layer FROM '@lexemes.parquet' WHERE lang = 'kaz' "
                  "AND key = 'су'")
    assert [r[0] for r in rows] == ["kaz:су#NOUN"]                 # X (unknown POS) joined the NOUN entry
    forms = {s["form"] for s in rows[0][1]}
    assert {"су", "su"} <= forms
    assert rows[0][3] == "core"                                     # least restrictive of core (Wiktionary) + nc


def test_uyghur_scripts_are_one_lexeme(merged):
    rows = merged("SELECT lexeme_id, uly, uey, spellings FROM '@lexemes.parquet' WHERE lang = 'uig'")
    assert [r[0] for r in rows] == ["uig:سۇ#NOUN"]                  # Arabic, Latin (ULY) and Cyrillic joined
    assert rows[0][1] == "su" and rows[0][2] == "سۇ"
    assert {s["script"] for s in rows[0][3]} == {"Arab", "Latn", "Cyrl"}


def test_translation_edge_deduplicated(merged):
    rows = merged("""SELECT n_sources, evidence, layer, max_dice FROM '@translations.parquet'
                     WHERE lexeme_a = 'en:water#NOUN' AND lexeme_b = 'kaz:су#NOUN'""")
    assert len(rows) == 1
    n, ev, layer, dice = rows[0]
    assert n == 3                                                   # Wiktionary + flat dictionary + alignment
    assert set(ev) == {"wiktionary", "dictionary", "alignment"}
    assert layer == "core" and abs(dice - 0.8) < 1e-9


def test_reference_names_only(merged):
    allowed = {"OEWN", "CILI", "KeNet", "BalkaNet", "Starlang", "TatWordNet", "UZWORDNET", "Uyghur WordNet", "OMW",
               "Wikidata", "Wikipedia", "GeoNames", "Wiktionary", "Apertium", "OdeNet", "WOLF", "DBnary"}
    for t in ("lexemes", "senses", "concepts", "names"):
        for (refs,) in merged("SELECT ref_sources FROM '@{}.parquet'".format(t)):
            assert set(refs or []) <= allowed, (t, refs)


def test_corpus_pairs_do_not_create_lexemes(merged):
    assert merged("SELECT count(*) FROM '@lexemes.parquet' WHERE key IN ('сулар', 'воды')")[0][0] == 0
    rows = merged("SELECT src_lemma, tgt_lemma, count FROM '@corpus_pairs.parquet'")
    assert ("сулар", "воды", 4) in rows


def test_apertium_turkic_pair(merged):
    rows = merged("SELECT evidence, layer FROM '@translations.parquet' WHERE lexeme_a = 'kaz:су#NOUN' "
                  "AND lexeme_b = 'tat:су#NOUN'")
    assert rows == [(["apertium"], "gpl")]


def test_senses_get_ili_concepts(merged):
    s = dict(merged("SELECT lexeme_id, concept_id FROM '@senses.parquet' WHERE concept_id IS NOT NULL"))
    assert s["kaz:су#NOUN"] == "ili:i1234"                          # via pwn30 -> ILI map
    assert s["tur:su#NOUN"] == "ili:i1234"                          # via KeNet concepts table
    assert s["tur:akarsu#NOUN"] == "ili:i999"                       # via Starlang SYNONYM -> ENG31 -> ILI
    concepts = {r[0] for r in merged("SELECT concept_id FROM '@concepts.parquet'")}
    assert {"ili:i1234", "ili:i999", "kenet:TUR10-2-n"} <= concepts


def test_definitions_from_wordnet_glosses(merged):
    rows = merged("SELECT lang, text, ref_sources FROM '@definitions.parquet' WHERE concept_id = 'ili:i1234'")
    assert ("tur", "Renksiz sıvı", ["KeNet"]) in rows


def test_relations_mapped(merged):
    rows = set(merged("SELECT src_id, relation, tgt_id FROM '@relations.parquet'"))
    assert ("ili:i1234", "hypernym", "kenet:TUR10-2-n") in rows      # synset ids -> concept ids
    assert ("kaz:су#NOUN", "synonym", "flatdict:kaz:сулар") in rows   # 'lang:word' -> lexeme; unknown word kept raw
    assert not any(r[1] == "synonym" and "ENG31" in r[2] for r in rows)   # Starlang ILI links are not relations


def test_forms_attached(merged):
    rows = merged("SELECT form, kinds, tags FROM '@forms.parquet' WHERE lexeme_id = 'kaz:су#NOUN'")
    assert any(r[0] == "суы" and "inflected" in r[1] for r in rows)


def test_names_filtered_and_kept(merged):
    names = {(r[0], r[1], r[2]) for r in merged("SELECT wd_item, lang, name FROM '@names.parquet'")}
    assert ("Q1", "kaz", "Су") in names
    assert ("Q1", "kaz", "水") not in names                          # CJK label in a Kazakh slot: dropped
    assert ("Q2", "ru", "Westwood Associates") in names              # Latin name in Russian: kept
    assert merged("SELECT text FROM '@entity_descriptions.parquet' WHERE wd_item = 'Q1'") == [("сұйықтық",)]


def test_attestations_linked(merged):
    rows = dict((r[0], (r[1], r[2])) for r in merged("SELECT key, lexeme_id, freq FROM '@attestations.parquet' "
                                                     "WHERE lang = 'kaz'"))
    assert rows["су"] == ("kaz:су#NOUN", 10)
    assert rows["сулар"][0] is None and rows["сулар"][1] == 3


def test_cognates_linked(merged):
    rows = {(r[0], r[1]) for r in merged("SELECT lang, lexeme_id FROM '@cognates.parquet'")}
    assert ("kaz", "kaz:су#NOUN") in rows and ("tur", "tur:su#NOUN") in rows
    assert ("trk-pro", None) in rows


def test_no_dangling_lexeme_references(merged):
    for t, col in (("translations", "lexeme_a"), ("translations", "lexeme_b"), ("senses", "lexeme_id"),
                   ("forms", "lexeme_id")):
        n = merged("SELECT count(*) FROM '@{t}.parquet' x LEFT JOIN '@lexemes.parquet' l ON l.lexeme_id = x.{c} "
                   "WHERE l.lexeme_id IS NULL".format(t=t, c=col))[0][0]
        assert n == 0, (t, col)


# ------------------------------------------------------------------------------------------------- step 1
def test_lemmatize_outputs_written(merged):
    for t in ("form_lemma", "translations_corpus", "corpus_pairs_open", "lexeme_freq", "lexeme_links"):
        assert merged("SELECT count(*) FROM '@{}.parquet'".format(t))[0][0] >= 0


def test_listed_form_and_suffix_resolution(merged):
    fl = {(r[0], r[1]): (r[2], r[3]) for r in merged("SELECT lang, word, lexeme_id, method FROM '@form_lemma.parquet'")}
    assert fl[("ru", "воды")] == ("ru:вода#NOUN", "form")                # listed form (dictionary)
    assert fl[("kaz", "сулар")] == ("kaz:су#NOUN", "suffix")             # су + лар (learned from балалар)
    assert fl[("kaz", "кітабы")] == ("kaz:кітап#NOUN", "alternation")    # п -> б + ы (learned from тарап -> тарабы)
    assert ("kaz", "zzzz") not in fl


def test_corpus_pairs_become_lexeme_edges(merged):
    rows = {(r[0], r[1]): (r[2], r[3]) for r in merged(
        "SELECT lexeme_a, lexeme_b, corpus_count, in_dictionary FROM '@translations_corpus.parquet'")}
    assert rows[("kaz:су#NOUN", "ru:вода#NOUN")] == (4, False)          # new edge from сулар <-> воды
    assert rows[("kaz:кітап#NOUN", "ru:книга#NOUN")] == (6, False)
    assert rows[("en:water#NOUN", "kaz:су#NOUN")] == (5, True)          # суы (listed form) <-> water: confirms
                                                                        # the dictionary pair


def test_unresolved_pairs_stay_open(merged):
    rows = merged("SELECT src_lemma FROM '@corpus_pairs_open.parquet'")
    assert ("zzzz",) in rows and ("сулар",) not in rows


def test_lexeme_freq_sums_forms(merged):
    assert merged("SELECT freq FROM '@lexeme_freq.parquet' WHERE lexeme_id = 'kaz:су#NOUN'") == [(13,)]


def test_step0_tables_unchanged_by_step1(merged):
    # lemmatize writes new tables only; step-0 corpus_pairs still holds the unlinked pair
    assert ("сулар",) in merged("SELECT src_lemma FROM '@corpus_pairs.parquet'")


def test_verb_citation_forms_linked(merged):
    links = set(merged("SELECT lexeme_a, lexeme_b, relation FROM '@lexeme_links.parquet'"))
    assert ("kaz:оқу#VERB", "kaz:оқ#VERB", "verb-citation-form") in links
    assert ("tur:görmek#VERB", "tur:gör#VERB", "verb-citation-form") in links
    assert not any(a == "kaz:ту#VERB" for a, _, _ in links)     # no VERB stem "т": not linked


def test_cross_script_lemmatisation_and_english(merged):
    fl = {(r[0], r[1]): (r[2], r[3]) for r in merged("SELECT lang, word, lexeme_id, method FROM '@form_lemma.parquet'")}
    # Latin Karakalpak corpus word -> Cyrillic dictionary entry, via CTS spelling and a CTS ending learned from балада
    assert fl[("kaa", "qalada")] == ("kaa:cts:qala#NOUN", "suffix-cts")
    assert fl[("en", "cities")] == ("en:city#NOUN", "suffix")
    rows = {(r[0], r[1]) for r in merged("SELECT lexeme_a, lexeme_b FROM '@translations_corpus.parquet'")}
    assert ("en:city#NOUN", "kaa:cts:qala#NOUN") in rows


def test_pivot_wordnets_and_unimorph(merged):
    s = {(r[0], r[1]) for r in merged("SELECT lexeme_id, concept_id FROM '@senses.parquet'")}
    assert ("de:wasser#NOUN", "ili:i1234") in s and ("fr:eau#NOUN", "ili:i1234") in s
    refs = {r[0] for r in merged("SELECT unnest(ref_sources) FROM '@senses.parquet' WHERE lexeme_id = 'de:wasser#NOUN'")}
    assert "OdeNet" in refs
    fl = {(r[0], r[1]): r[2] for r in merged("SELECT lang, word, lexeme_id FROM '@form_lemma.parquet'")}
    assert fl[("en", "geese")] == "en:goose#NOUN"      # irregular: only the UniMorph table gives this


def test_translation_groups(merged):
    rows = merged("SELECT lexeme_id, role, label FROM '@translation_groups.parquet' WHERE label = 'land along a river'")
    assert {(r[0], r[1]) for r in rows} == {("en:bank#NOUN", "head"), ("kum:ягъа#NOUN", "member"),
                                            ("tat:яр#NOUN", "member")}


def test_step2_concept_links(merged):
    links = {(r[0], r[1]): (r[2], r[3]) for r in merged(
        "SELECT lexeme_id, concept_id, tier, accepted FROM '@concept_links.parquet'")}
    # box label 'land along a river' matches the river-bank definition -> the group's members get that concept,
    # as a candidate: box (1) + polysemous headword (1/2) scores 1.5 < 2
    assert links[("kum:ягъа#NOUN", "ili:i500")] == ("C", False)
    assert links[("tat:яр#NOUN", "ili:i500")] == ("C", False)
    assert ("kum:ягъа#NOUN", "ili:i501") not in links
    # a box (English water, one concept, one box) + two pivot languages (English water, Kazakh су) -> tier A
    assert links[("kum:суу#NOUN", "ili:i1234")] == ("A", True)
    # a single polysemous pivot: both concepts kept as candidates, none accepted
    assert links[("nog:банк#NOUN", "ili:i500")] == ("C", False)
    assert links[("nog:банк#NOUN", "ili:i501")] == ("C", False)
    assert not any(v[1] for k, v in links.items() if k[0] in ("kum:кризис#NOUN", "kum:тарлыкъ#NOUN"))
    # a word that already has the concept gets no link
    assert ("kaz:су#NOUN", "ili:i1234") not in links


def test_pos_ties_are_deterministic(merged):
    rows = merged("SELECT lexeme_b FROM '@translations.parquet' WHERE lexeme_b LIKE 'tuk:ýaz%'")
    assert rows == [("tuk:ýaz#NOUN",)]                        # NOUN and VERB tie on sources: alphabetical first


def test_step3_inferred_translations(merged):
    inf = {(r[0], r[1]): r[2:] for r in merged(
        "SELECT lexeme_a, lexeme_b, n_pivot_langs, n_concepts, cts_sim, score FROM '@translations_inferred.parquet'")}
    # Kumyk суу got the water concept in step 2; Turkish su has it from KeNet -> a pair through the shared concept
    assert inf[("kum:суу#NOUN", "tur:su#NOUN")][1] >= 1
    # Kazakh су and Uyghur سۇ both translate English water: a pivot path; identical CTS spelling
    p = inf[("kaz:су#NOUN", "uig:سۇ#NOUN")]
    assert p[0] >= 1 and p[2] == 1.0
    # pairs that are already translations are not repeated
    assert ("kaz:су#NOUN", "kum:суу#NOUN") not in inf


def test_step4_cognate_scores(merged):
    rows = {(r[0], r[1]): r[2:] for r in merged(
        "SELECT lexeme_a, lexeme_b, cog_sim, accepted, accepted_by FROM '@translations_inferred.parquet'")}
    cog, accepted, by = rows[("kaz:су#NOUN", "uig:سۇ#NOUN")]
    assert cog == 1.0 and accepted and by == "spelling"
    assert not any(k[0].startswith("trk-pro") or k[1].startswith("trk-pro") for k in rows)


def test_learned_correspondences():
    import collections
    from converters.merge.cognates import align, Costs, weighted_sim, raw_sim
    c = collections.Counter()
    for a, b in [("xər", "qız"), ("tor", "tuz"), ("kür", "küz"), ("sər", "sız")]:   # Chuvash r ~ Turkic z
        c.update(align(a, b))
    m = Costs(c)
    assert m.get("r", "z") < 0.2 and m.get("r", "k") == 1.0
    assert weighted_sim("pər", "bız", m) > raw_sim("pər", "bız")


def test_rounds_keep_earlier_results(merged):
    # round 1's accepted links survive round 2 with their round number; nothing is listed twice
    cl = merged("SELECT lexeme_id, concept_id, round, accepted FROM '@concept_links.parquet'")
    assert ("kum:суу#NOUN", "ili:i1234", 1, True) in cl
    assert len({(r[0], r[1]) for r in cl}) == len(cl)
    ti = merged("SELECT lexeme_a, lexeme_b, round FROM '@translations_inferred.parquet' WHERE accepted")
    assert ("kaz:су#NOUN", "uig:سۇ#NOUN", 1) in ti
    assert len({(r[0], r[1]) for r in ti}) == len(ti)
    text = merged("SELECT content FROM read_text('@ROUNDS.md')")[0][0]
    assert "| 1 |" in text and "| 2 |" in text


def test_zz_rollback(merged):
    """runs last: un-accepting round 2 keeps round 1 and flags round 2 as rolled back"""
    out = merged("SELECT '@'")[0][0].rstrip("/")
    env = dict(os.environ, TURKICLEX_MERGED=out)
    r = subprocess.run([sys.executable, "-m", "converters.merge.rounds", "--rollback-from", "2"], cwd=ROOT, env=env,
                       capture_output=True, text=True)
    assert r.returncode == 0, r.stderr[-2000:]
    for t in ("concept_links", "translations_inferred"):
        rows = merged("SELECT round, accepted, rolled_back FROM '@{}.parquet'".format(t))
        assert not any(acc for rnd, acc, rb in rows if rnd >= 2)
        assert any(acc for rnd, acc, rb in rows if rnd == 1)


def test_wikidata_label_anchors(merged):
    rows = merged("SELECT lexeme_id, concept_id, tier, accepted, layer FROM '@concept_links.parquet' WHERE tier = 'W'")
    assert ("ru:вода#NOUN", "ili:i1234", "W", True, "cc0") in rows
    assert not any(r[0].startswith("ru:h2o") for r in rows)          # redirects are not labels


def test_audit_runs(merged, tmp_path):
    out = merged("SELECT '@'")[0][0].rstrip("/")
    env = dict(os.environ, TURKICLEX_MERGED=out, TURKICLEX_EVAL=str(tmp_path))
    r = subprocess.run([sys.executable, "-m", "evaluation.audit", "--memory", "1GB"], cwd=ROOT, env=env,
                       capture_output=True, text=True)
    assert r.returncode == 0, r.stderr[-2000:]
    text = (tmp_path / "AUDIT.md").read_text(encoding="utf-8")
    assert "## Catalogue of error types" in text and "DUP-CAP-I" in text


def test_audit_fix_variant_spellings_joined(merged):
    lx = {r[0]: r[1] for r in merged("SELECT lexeme_id, n_sources FROM '@lexemes.parquet' WHERE lexeme_id LIKE 'kaz:%' "
                                       "OR lexeme_id LIKE 'tur:%' OR lexeme_id LIKE 'tuk:%'")}
    assert lx.get("kaz:қол#NOUN") == 3 and "kaz:кол#NOUN" not in lx          # Russian-letter typing joined
    assert lx.get("tur:ibranice#NOUN") == 3 and "tur:ıbranice#NOUN" not in lx  # capital I for İ
    assert lx.get("tuk:ýok#ADV") == 3 and "tuk:yok#ADV" not in lx             # ASCII typing
    assert lx.get("kaz:елка#NOUN") == 3                                        # ё = е
    assert lx.get("tur:iç güdü#NOUN") == 3                                     # hyphen = space
    rules = dict(merged("SELECT rule, count(*) FROM '@keymap.parquet' GROUP BY 1"))
    assert rules.get("cyrillic") and rules.get("capital-I") and rules.get("latin")


def test_audit_fix_junk_and_tidy(merged):
    ids = {r[0] for r in merged("SELECT lexeme_id FROM '@lexemes.parquet'")}
    assert "tur:kevgir#NOUN" in ids and not any(i.startswith("tur:kevgir.") for i in ids)
    assert not any("gemiye" in i for i in ids) and not any("bak." in i for i in ids)
    assert "chv:тарӑнӑш#NOUN" in ids and "kum:къатун#NOUN" in ids
    tr = merged("SELECT lexeme_a, lexeme_b FROM '@translations.parquet' WHERE lexeme_a LIKE 'en:vial%' "
                "OR lexeme_b LIKE 'en:vial%'")
    assert tr == []                                                           # the cross-reference is not a translation
    assert merged("SELECT count(*) FROM '@translations.parquet' WHERE lexeme_a = 'en:colander#NOUN' "
                  "AND lexeme_b = 'tur:kevgir#NOUN'")[0][0] == 1


def test_corpus_lexemes_in_merge(merged):
    lx = {r[0]: (r[1], list(r[2]), r[3]) for r in merged(
        "SELECT lexeme_id, n_sources, evidence, quality FROM '@lexemes.parquet' WHERE lang = 'tuk'")}
    assert lx["tuk:planşet#NOUN"][:2] == (1, ["corpus"]) and lx["tuk:planşet#NOUN"][2] == "bronze"
    assert lx["tuk:ýok#ADV"][0] == 3 and "corpus" in lx["tuk:ýok#ADV"][1]       # not counted as an extra source
    forms = {r[0] for r in merged("SELECT form_norm FROM '@forms.parquet' WHERE lexeme_id = 'tuk:ýok#ADV'")}
    assert "ýoklugy" in forms


def test_corpus_lexemes_rerun_not_known(merged, monkeypatch):
    """A re-run of step 1b must not treat its own earlier output as already known."""
    import converters.corpora.corpus_lexemes as cl
    out = merged("SELECT '@'")[0][0].rstrip("/")
    monkeypatch.setattr(cl, "MERGED", out)
    known, lemma_ids, english, other = cl.known_words("tuk")
    assert "planşet" not in known and "planşetde" not in known        # step-1b-only word and form
    assert "ýok" in known and "ýoklugy" not in known                   # known lemma; its corpus-only form is not


def test_inflected_form_lexeme_merged_into_lemma(merged):
    """lemma_check verdict form-of (one source): no lexeme of its own, a form of the lemma, its translation follows;
    form-of? (often a derived word) stays a lexeme."""
    assert merged("SELECT count(*) FROM '@lexemes.parquet' WHERE lexeme_id = 'tur:kitaplardan#NOUN'") == [(0,)]
    assert merged("SELECT count(*) FROM '@lexemes.parquet' WHERE lexeme_id = 'tur:kalemler#NOUN'") == [(1,)]
    assert merged("""SELECT count(*) FROM '@forms.parquet' WHERE lexeme_id = 'tur:kitap#NOUN'
                     AND form_norm = 'kitaplardan'""") == [(1,)]
    assert merged("""SELECT count(*) FROM '@translations.parquet' WHERE 'tur:kitap#NOUN' IN (lexeme_a, lexeme_b)
                     AND (lexeme_a LIKE 'en:from books%' OR lexeme_b LIKE 'en:from books%')""") == [(1,)]


def test_duplicates_joined_written_together_and_pos_splits(merged):
    lx = {r[0]: r[1] for r in merged("SELECT lexeme_id, n_sources FROM '@lexemes.parquet' WHERE lang IN ('tur', 'uzb')")}
    assert lx.get("tur:iş birliği#NOUN") == 3 and "tur:işbirliği#NOUN" not in lx       # written together joined
    sp = merged("SELECT spellings FROM '@lexemes.parquet' WHERE lexeme_id = 'tur:iş birliği#NOUN'")[0][0]
    assert "işbirliği" in {x["form"] for x in sp}                                        # stays a spelling
    assert lx.get("uzb:tovus#NOUN") == 2 and "uzb:tovus#PROPN" not in lx                # lower-case PROPN -> NOUN
    assert lx.get("tur:esvatini#PROPN") == 2 and "tur:esvatini#NOUN" not in lx          # capitalised NOUN -> PROPN
    assert "tur:zümrüt#NOUN" in lx and "tur:zümrüt#PROPN" in lx                         # written differently: kept
    assert lx.get("tur:burada#ADV") == 3 and "tur:burada#NOUN" not in lx                # one dictionary's NOUN
    assert "tur:bak#NOUN" in lx and "tur:bak#VERB" in lx                                 # never across VERB
    assert merged("""SELECT count(*) FROM '@translations.parquet' WHERE 'tur:burada#ADV' IN (lexeme_a, lexeme_b)""")[0][0] >= 1
    rules = dict(merged("SELECT rule, count(*) FROM '@posmap.parquet' GROUP BY 1"))
    assert rules.get("case") == 2 and rules.get("minority") == 1
    assert dict(merged("SELECT rule, count(*) FROM '@keymap.parquet' GROUP BY 1")).get("joined")


def test_layer_overrides(merged):
    lay = dict(merged("SELECT lexeme_id, layer FROM '@lexemes.parquet' WHERE lang = 'gag'"))
    assert lay.get("gag:jüzüm#NOUN") == "nc"          # licence not stated: eval -> nc
    assert "gag:armut#NOUN" not in lay                # known restriction: eval, left out of the graph
    assert lay.get("gag:erik#NOUN") == "core"         # own data: forced to core


def test_inferred_links_are_open(merged):
    assert merged("SELECT DISTINCT layer FROM '@translations_inferred.parquet'") in ([("core",)], [])
    assert {r[0] for r in merged("SELECT DISTINCT layer FROM '@concept_links.parquet'")} <= {"core", "cc0"}


def test_no_eval_rows_in_graph(merged):
    # (senses of the fixture's wordnets carry no layer and fall back to 'eval' from the source table: not checked)
    for t in ("lexemes", "translations", "cognates"):
        assert merged("SELECT count(*) FROM '@{}.parquet' WHERE layer = 'eval'".format(t)) == [(0,)]


def test_no_source_names_on_translations_forms_cognates(merged):
    for t in ("translations", "forms", "cognates"):
        cols = {r[0] for r in merged("DESCRIBE SELECT * FROM '@{}.parquet'".format(t))}
        assert not cols & {"ref_sources", "ref_source"}, t
