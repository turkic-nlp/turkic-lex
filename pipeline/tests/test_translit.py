"""Unit tests for spelling repair and Common Turkic Alphabet (CTS) transliteration (converters/common/translit.py).

    python3 -m pytest tests/test_translit.py -q
"""
import pytest
import os
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

from converters.common.translit import cts, fix, uyghur_uey, uyghur_uly, variants

CTS_CASES = [
    # (word, lang, expected CTS)
    ("су", "kaz", "su"), ("ғылым", "kaz", "ğılım"), ("ұлт", "kaz", "ūlt"), ("жол", "kaz", "jol"),
    ("жол", "kir", "col"), ("суу", "kir", "suu"),
    ("suw", "tuk", "suv"), ("ýaşyl", "tuk", "yaşıl"), ("äňňit", "tuk", "əññit"),
    ("suv", "uzb", "suv"), ("oʻzbek", "uzb", "özbek"), ("ўзбек", "uzb", "özbek"), ("ёшлик", "uzb", "yoşlik"),
    ("кагыз", "tat", "qağız"), ("китап", "tat", "kitap"), ("сув", "tat", "suv"),
    ("ҡала", "bak", "qala"), ("ҙур", "bak", "zur"),
    ("шыв", "chv", "şıv"), ("ҫул", "chv", "şul"),
    ("уу", "sah", "uu"), ("дьиэ", "sah", "cie"),
    ("къарагъай", "kum", "qarağay"), ("къырым", "crh", "qırım"), ("qırım", "crh", "qırım"),
    ("коьплик", "nog", "köplik"), ("јол", "alt", "col"), ("ӌол", "kjh", "col"), ("суғ", "kjh", "suğ"),
    ("çeşme", "tur", "çeşme"), ("şəhər", "aze", "şəhər"), ("ǵárezsizlik", "kaa", "ğərezsizlik"),
    ("ئۇيغۇر", "uig", "uyğur"), ("مەڭگۈ", "uig", "məñgü"), ("kemlik", "uig", "kəmlik"),
    ("ḳāmat", "chg", "qamat"), ("teñri", "otk", "teñri"), ("yaŋ", "otk", "yañ"), ("*Āb", "trk-pro", "*ab"),
]


@pytest.mark.parametrize("word,lang,expected", CTS_CASES)
def test_cts(word, lang, expected):
    assert cts(word, lang) == expected


def test_cts_only_for_turkic():
    assert cts("вода", "ru") == ""
    assert cts("water", "en") == ""


def test_cts_unsupported_scripts_are_empty():
    assert cts("آب", "ota") == ""          # Ottoman Arabic script: vowels unwritten
    assert cts("𐱅𐰇𐰼𐰜", "otk") == ""        # runic


def test_cts_case_per_word():
    assert cts("Тӱндӱк Ирландия", "alt") == "Tündük İrlandiya"
    assert cts("ТҮРКІСТАН", "kaz") == "TÜRKİSTAN"
    assert cts("İstanbul", "tur") == "İstanbul"


def test_cts_keeps_latin_parts_of_cyrillic_titles():
    assert cts("Ӱлекер:Taxonomy/Jamesomyia", "alt") == "Üleker:Taxonomy/Jamesomyia"


@pytest.mark.parametrize("word,lang,expected", [
    ("пло́щадь", "ru", "площадь"),                 # stress mark removed (Cyrillic only)
    ("ýaşyl", "tuk", "ýaşyl"),                    # Latin acute letters are kept
    ("ÿaşyl", "tuk", "ýaşyl"),                    # 1990s Turkmen Latin
    ("o'zbek", "uzb", "oʻzbek"),                  # apostrophe variants -> U+02BB
    ("O‘zbekiston", "uzb", "Oʻzbekiston"),
    ("iкi", "kjh", "ікі"),                        # Latin i in a Khakas word
    ("кoмпьютeр", "kaz", "компьютер"),            # Latin o/e look-alikes inside a Cyrillic word
    ("cобака", "ru", "собака"),
    ("Ӱлекер:Taxonomy/Jamesomyia", "alt", "Ӱлекер:Taxonomy/Jamesomyia"),   # a Latin word is not a homoglyph
    ("ویکی‌پدیا", "azb", "ویکی‌پدیا"),  # zero-width non-joiner kept in Persian-Arabic script
    ("Westwood Associates", "ru", "Westwood Associates"),
])
def test_fix(word, lang, expected):
    assert fix(word, lang) == expected


@pytest.mark.parametrize("arabic,uly", [
    ("ئۇيغۇر", "uyghur"), ("مەڭگۈ", "menggü"), ("ئانا", "ana"), ("مەسئۇل", "mes'ul"), ("ئىنگلىز", "in'gliz"),
    ("قۇرئان", "qur'an"), ("دېڭىز", "déngiz"),
])
def test_uyghur_arabic_to_latin(arabic, uly):
    assert uyghur_uly(arabic) == uly


@pytest.mark.parametrize("uly", ["kemlik", "chümülixor", "buzulghan", "shinjang", "ana", "uyghur", "déngiz"])
def test_uyghur_latin_roundtrip(uly):
    assert uyghur_uly(uyghur_uey(uly)) == uly


def test_variants_uyghur_both_directions():
    v = variants("سۇ", "uig")
    assert v["uly"] == "su" and v["uey"] == "سۇ" and v["cts"] == "su"
    v = variants("buzulghan", "uig")
    assert v["uey"] == "بۇزۇلغان" and v["cts"] == "buzulğan"


def test_variants_keeps_original():
    v = variants("ÿaşyl", "tuk")
    assert v["orig"] == "ÿaşyl" and v["fixed"] == "ýaşyl" and v["script"] == "Latn"


# ------------------------------------------------------------------------------------------------- suffix stripping
def test_strip_lemma():
    from converters.merge.lemmatize import strip_lemma
    keys = {"kitap", "su", "ev", "bala"}
    suffixes = {"lar", "ı", "ım", "da", "ları"}
    alternations = {"b": {("p", "ı"), ("p", "ım")}}
    assert strip_lemma("balalar", keys, suffixes, alternations) == ("bala", "suffix")
    assert strip_lemma("kitabı", keys, suffixes, alternations) == ("kitap", "alternation")
    assert strip_lemma("kitaplar", keys, suffixes, alternations) == ("kitap", "suffix")
    assert strip_lemma("sular", keys, suffixes, alternations) == ("su", "suffix")
    assert strip_lemma("evlerde", keys, suffixes, alternations) is None      # 'lerde' not a known suffix
    assert strip_lemma("kitapxyz", keys, suffixes, alternations) is None
    assert strip_lemma("sudalar", keys, {"dalar"}, {}) is None                # stem shorter than half the word


def test_english_candidates():
    from converters.merge.lemmatize import english_candidates
    assert "city" in english_candidates("cities")
    assert "economist" in english_candidates("economists")
    assert "run" in english_candidates("running")
    assert "stop" in english_candidates("stopped")
    assert "make" in english_candidates("making")
    assert "happy" in english_candidates("happier")
    assert "manager" in english_candidates("manager's")


def test_dbnary_parsing(tmp_path):
    import bz2
    from converters.wiktionary.dbnary import blocks, get, our_lang, RE_TYPE
    ttl = ('@prefix rus: <http://kaiko.getalp.org/dbnary/rus/> .\n\n'
           'rus:__tr_tt.lat_1_вода__сущ__1\n        rdf:type                   dbnary:Translation;\n'
           '        dbnary:isTranslationOf     rus:вода__сущ__1;\n        dbnary:targetLanguageCode  "tt.lat";\n'
           '        dbnary:writtenForm         "su" .\n\n'
           'rus:__ws_1_вода__сущ__1\n        rdf:type            ontolex:LexicalSense;\n'
           '        dbnary:senseNumber  "1";\n        skos:definition     [ rdf:value  "влага, \\"прозрачная\\""@ru ] .\n')
    p = tmp_path / "x.ttl.bz2"
    p.write_bytes(bz2.compress(ttl.encode("utf-8")))
    bl = list(blocks(str(p)))
    assert len(bl) == 2
    assert RE_TYPE.search(bl[0]).group(1) == "dbnary:Translation"
    assert get(bl[0], "of") == "rus:вода__сущ__1" and get(bl[0], "written", True) == "su"
    assert our_lang(code=get(bl[0], "tcode", True)) == ("tat", "Latn")
    assert get(bl[1], "def", True) == 'влага, "прозрачная"'
    assert our_lang("kaz") == ("kaz", None) and our_lang("eng") == ("en", None) and our_lang("azj") == ("aze", None)


def test_panlex_converter(tmp_path):
    import os, subprocess, sys, duckdb
    raw = tmp_path / "raw" / "panlex-meanings" / "x"
    raw.mkdir(parents=True)
    (raw / "kaz.csv").write_text("id,langvar,txt,txt_degr,meaning,langvar_uid\n1,1,су,су,7,kaz-000\n"
                                 "2,1,ит,ит,8,kaz-000\n", encoding="utf-8")
    (raw / "kum.csv").write_text("id,langvar,txt,txt_degr,meaning,langvar_uid\n3,2,суу,суу,7,kum-000\n",
                                 encoding="utf-8")
    (raw / "eng.csv").write_text("id,langvar,txt,txt_degr,meaning,langvar_uid\n4,3,water,water,7,eng-000\n"
                                 "5,3,dog,dog,8,eng-000\n6,3,cat,cat,9,eng-000\n", encoding="utf-8")
    (raw / "azj.csv").write_text("id,langvar,txt,txt_degr,meaning,langvar_uid\n7,4,su,su,7,azj-000\n",
                                 encoding="utf-8")
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    env = dict(os.environ, TURKICLEX_RAW=str(tmp_path / "raw"), TURKICLEX_INTERIM=str(tmp_path / "interim"),
               TURKICLEX_FORMAT="parquet")
    r = subprocess.run([sys.executable, "-m", "converters.dictionaries.panlex"], cwd=root, env=env,
                       capture_output=True, text=True)
    assert r.returncode == 0, r.stderr[-2000:]
    rows = set(duckdb.connect().execute('SELECT src_lang, src_lemma, tgt_lang, tgt_lemma, "pivot" FROM \'{}\''.format(
        tmp_path / "interim" / "panlex-meanings" / "translations.parquet")).fetchall())
    assert ("kaz", "су", "kum", "суу", "panlex:meaning:7::") in rows
    assert ("kaz", "су", "en", "water", "panlex:meaning:7::") in rows
    assert ("aze", "su", "kaz", "су", "panlex:meaning:7::") in rows          # azj -> aze
    assert not any(r[3] == "cat" for r in rows)                            # no Turkic word in meaning 9


def test_turkmen_capital_i():
    from converters.common.text import normalize
    assert normalize("Italiýa", "tuk") == "italiýa"          # Turkmen has no ı
    assert normalize("It", "tuk") == "it"
    assert normalize("Irmak", "tur") == "ırmak"              # Turkish keeps the dotless rule


def test_opus_moses_reader(tmp_path, monkeypatch):
    import zipfile
    import converters.common.io as cio
    import converters.parallel.bitext as bx
    d = tmp_path / "opus" / "wikimedia" / "v1" / "moses"
    d.mkdir(parents=True)
    with zipfile.ZipFile(d / "en-tk.txt.zip", "w") as z:
        z.writestr("wikimedia.en-tk.en", "Hello world.\nBook\n")
        z.writestr("wikimedia.en-tk.tk", "Salam dünýä.\nKitap\n")
    monkeypatch.setattr(cio, "RAW", str(tmp_path))
    monkeypatch.setattr(bx, "raw_path", lambda *p: str(tmp_path.joinpath(*p)))
    assert list(bx.opus_corpora()) == ["opus-wikimedia"]
    got = []

    class BT:
        langs = None

        class out:
            input = note = staticmethod(lambda *a: None)
        add = staticmethod(lambda *a: got.append(a))
    bx.opus_reader("wikimedia")(BT)
    assert got == [("en", "Hello world.\n", "tuk", "Salam dünýä.\n"), ("en", "Book\n", "tuk", "Kitap\n")]
    assert bx.opus_code("tk") == "tuk" and bx.opus_layer("opus:NLLB") == "eval"


def test_mono_corpora(tmp_path, monkeypatch):
    import bz2, gzip, io as _io, json as _json, tarfile
    import converters.corpora.mono as mono
    monkeypatch.setattr(mono, "raw_path", lambda *p: str(tmp_path.joinpath(*p)))
    (tmp_path / "hplt" / "tuk_Latn").mkdir(parents=True)
    with gzip.open(tmp_path / "hplt" / "tuk_Latn" / "1.jsonl.gz", "wt") as f:
        f.write(_json.dumps({"text": "Kitap okaýaryn. Kitap gowy."}) + "\n")
        f.write(_json.dumps({"text": "и в на что с по не для из к как о от это за его"}) + "\n")   # Russian -> skipped
    (tmp_path / "wikipedia").mkdir()
    xml = ("<page><ns>0</ns><text xml:space=\"preserve\">'''Aşgabat''' [[Türkmenistan|Türkmenistanyň]] "
           "paýtagty {{Şablon|x}} [[Kategoriýa:Şäherler]]</text></page>\n"
           "<page><ns>10</ns><text>Şablon sözi</text></page>\n")
    (tmp_path / "wikipedia" / "tkwiki-latest-pages-articles-multistream.xml.bz2").write_bytes(bz2.compress(xml.encode()))
    (tmp_path / "leipzig").mkdir()
    data = "1\tKitap\t5\n2\t!\t3\n".encode()
    with tarfile.open(tmp_path / "leipzig" / "tuk_community_2017.tar.gz", "w:gz") as t:
        ti = tarfile.TarInfo("tuk_community_2017/tuk_community_2017-words.txt"); ti.size = len(data)
        t.addfile(ti, _io.BytesIO(data))

    class Out:
        input = note = staticmethod(lambda *a: None)
    c = mono.Counter(0)
    mono.hplt(c, Out, set())
    assert c.freq["tuk"]["kitap"] == 2 and c.ndocs["tuk"] == 1 and c.skipped["tuk"] == 1
    c = mono.Counter(0)
    mono.wikitext(c, Out, set())
    assert c.freq["tuk"]["türkmenistanyň"] == 1 and "şablon" not in c.freq["tuk"] and "kategoriýa" not in c.freq["tuk"]
    c = mono.Counter(0)
    mono.leipzig(c, Out, set())
    assert dict(c.freq["tuk"]) == {"kitap": 5}
    assert mono.lang_of("tuk_Latn") == mono.lang_of("tk") == "tuk"


def test_manual_parallel(tmp_path, monkeypatch):
    import converters.parallel.bitext as bx
    d = tmp_path / "parallel-manual" / "til" / "en-tk"
    d.mkdir(parents=True)
    (d / "train.tk").write_text("Kitap\nSuw\n")
    (d / "train.en").write_text("Book\nWater\n")
    (tmp_path / "parallel-manual" / "til" / "tk-ru.tsv").write_text("Suw\tвода\n")
    monkeypatch.setattr(bx, "raw_path", lambda *p: str(tmp_path.joinpath(*p)))
    got = []

    class BT:
        class out:
            input = note = staticmethod(lambda *a: None)
        add = staticmethod(lambda *a: got.append(tuple(x.strip() for x in a)))
    assert list(bx.manual_corpora()) == ["manual-til"]
    bx.manual_corpora()["manual-til"][1](BT)
    assert ("tuk", "Suw", "ru", "вода") in got and ("en", "Book", "tuk", "Kitap") in got and len(got) == 3


def test_clean_tidy_and_junk():
    from converters.common.clean import tidy, junk_kind
    cases = {"kevgir.": ("kevgir", ""), "(müz.) etud.": ("etud", ""), "muayyen ( )": ("muayyen", ""),
             "къатун, алгъан": ("къатун", ""), "O&amp;S": ("O&S", ""), "gram. passive voice": ("passive voice", ""),
             "1) yazmak": ("yazmak", ""), "Laponca - Güney (Norveç)": ("Laponca - Güney", ""),
             "(bak.) vial.": (None, "xref"), "ispanya}}": (None, "markup"), "миля/сағат": (None, "alt"),
             "törö)": (None, "bracket"), "∼ smth тізу": (None, "placeholder"), "Ş.": ("Ş.", ""),
             "geniş bir alana yayılmak üzere. broadcaster radyo ile yayın": (None, "long"),
             "bir anlamda. başka bir şey": (None, "sentence"), "سېزىمىنى يوقاتماق؛ ھوشيارلىقىنى": (None, "list"),
             "St. Louis": ("St. Louis", ""), "Washington, D.C.": ("Washington, D.C.", "")}
    for w, (t, j) in cases.items():
        got = tidy(w, "tur")
        if t is not None:
            assert got == t, (w, got)
        assert junk_kind(got, "tur") == j, (w, got, junk_kind(got, "tur"))
    assert junk_kind("*kel-", "uig") == "reconstructed" and junk_kind("*kel-", "trk-pro") == ""


def test_fix_audit_repairs():
    from converters.common.translit import fix
    from converters.common.text import normalize
    assert fix("тарăнăш", "chv") == "тарӑнӑш" and fix("тытма çÿре", "chv") == "тытма ҫӳре"
    assert fix("тöжек", "cjs") == "тӧжек" and fix("кӊҷ", "kjh") == "кңӌ" and fix("ҝѳрүнүш", "aze") == "ҝөрүнүш"
    assert fix("i̇plik", "tur") == "iplik" and fix("гордый‎", "ru") == "гордый"
    assert fix("үнді iнжipi", "kaz") == "үнді інжірі"
    assert normalize("iç-güdü", "tur") == normalize("iç güdü", "tur") and normalize("-lar", "tur") == "-lar"
    assert normalize("ёлка", "kaz") == "елка" and normalize("işlamoq", "uzb") == "ishlamoq"


def test_corpus_lexemes_step(tmp_path):
    import subprocess, sys as _sys
    pa = pytest.importorskip("pyarrow")
    pq = pytest.importorskip("pyarrow.parquet")
    pytest.importorskip("duckdb")
    merged, interim, ev = tmp_path / "merged", tmp_path / "interim", tmp_path / "eval"
    (interim / "mono-test").mkdir(parents=True)
    merged.mkdir()
    lx = [("tuk:kitap#NOUN", "tuk", "kitap", "kitap"), ("tuk:görkezmek#VERB", "tuk", "görkezmek", "görkezmek"),
          ("tuk:ýazmak#VERB", "tuk", "ýazmak", "yazmak"), ("en:windows#NOUN", "en", "windows", ""),
          ("kaz:бастап#ADV", "kaz", "бастап", "bastap"),
          ("tuk:täze#ADJ", "tuk", "täze", "täze")]           # added by an earlier run of the step: not 'known'
    ev_ = [["dictionary"]] * 5 + [["corpus"]]
    pq.write_table(pa.table({"lexeme_id": [r[0] for r in lx], "lang": [r[1] for r in lx], "key": [r[2] for r in lx],
                             "lemma": [r[2] for r in lx], "cts": [r[3] for r in lx], "evidence": ev_}),
                   str(merged / "lexemes.parquet"))
    pq.write_table(pa.table({"lexeme_id": ["tuk:kitap#NOUN", "tuk:täze#ADJ"], "form_norm": ["kitaby", "täzesi"],
                             "kinds": [["inflected"], ["corpus"]]}), str(merged / "forms.parquet"))
    words = {"kitap": (500, 0), "kitaplary": (50, 0), "täzeje": (30, 0), "täzesi": (40, 0), "täzeler": (25, 0), "täze": (60, 0), "görkezdi": (30, 0),
             "ýekeje": (60, 0), "kóshirý": (100, 0), "windows": (80, 0), "seýrek": (5, 0), "rejepow": (90, 88),
             "bastap": (100, 0), "görkezýär": (40, 0), "ýazandygy": (30, 0), "ýazandyr": (25, 0),
             "otyrys": (50, 0), "otyrystar": (40, 0), "otyrysynda": (30, 0), "otyrystary": (30, 0)}
    pq.write_table(pa.table({"lang": ["tuk"] * len(words), "word": list(words),
                             "freq": [str(v[0]) for v in words.values()],
                             "extra": ['{"docs": 5, "cap": %d}' % v[1] for v in words.values()]}),
                   str(interim / "mono-test" / "attestations.parquet"))
    code = """
import argparse
from converters.corpora import corpus_lexemes as cl
class Fake:
    def fst_readings(self, w): return {"kitaplary": [("kitap", "NOUN")]}.get(w, [])
    def neural_batch(self, ws):
        d = {"täzeje": ("täze", "ADJ"), "täzesi": ("täze", "ADJ"), "täzeler": ("täze", "ADJ"), "ýekeje": ("ýeke", "ADJ"),
             "görkezýär": ("görkez", "VERB"), "görkezdi": ("görkez", "VERB"), "ýazandygy": ("ýazan", "ADJ"),
             "ýazandyr": ("ýazan", "ADJ"), "otyrystar": ("otyrys", "NOUN"), "otyrysynda": ("otyrys", "NOUN"),
             "otyrystary": ("otyrys", "NOUN")}
        return {w: d[w] for w in ws if w in d}
    def other_language(self, w, p): return ""
a = argparse.Namespace(min_freq=20, min_docs=1, min_forms=3, lid_reject=0.9, limit=0, no_neural=False, no_lid=False,
                       name_share=0.8, min_lemma_freq=20)
st, en = cl.run("tuk", a, analyser=Fake())
print(sorted((e["lemma"], e["method"]) for e in en))
print(st["rejected: alphabet"], st["rejected: English"], st["lemmas not accepted (neural)"],
      st["rejected: inflection of a related language"],
      st["rejected: a word of a related language"], sum(v for k, v in st.items() if k.startswith("skipped: names")))
"""
    # the fixed acceptance rule is tested here: a calibrated threshold in config/corpus_rules.json (accept_score,
    # set from judged samples) must not change the outcome of this test
    import json as _json
    rules = _json.load(open(os.path.join(ROOT, "config", "corpus_rules.json"), encoding="utf-8"))
    for v in rules.values():
        if isinstance(v, dict):
            v.pop("accept_score", None)
    (tmp_path / "rules.json").write_text(_json.dumps(rules, ensure_ascii=False), encoding="utf-8")
    env = dict(os.environ, TURKICLEX_MERGED=str(merged), TURKICLEX_INTERIM=str(interim), TURKICLEX_EVAL=str(ev),
               TURKICLEX_CORPUS_RULES=str(tmp_path / "rules.json"))
    r = subprocess.run([_sys.executable, "-c", code], cwd=ROOT, env=env, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr[-2000:]
    lines = r.stdout.strip().splitlines()
    assert lines[0] == ("[('görkezmek', 'known-lemma'), ('kitap', 'known-lemma'), ('täze', 'neural'), "
                        "('ýazmak', 'known-lemma')]"), lines[0]
    assert lines[1] == "1 1 1 1 1 1", lines[1]
    from converters.corpora.corpus_lexemes import alphabet_ok
    assert not alphabet_ok("dunya", "tuk") and not alphabet_ok("redaksiya", "tuk") and alphabet_ok("syýasat", "tuk")
    assert (interim / "corpus-lexemes-tuk" / "entries.parquet").exists()
    assert (ev / "corpus_lexemes_tuk_review.tsv").read_text(encoding="utf-8").count("\n") == 2


def test_audit_round2():
    from converters.common.translit import fix
    from converters.common.clean import tidy, junk_kind
    assert fix("еcеpcoқ", "kaz") == "есерсоқ" and fix("әpi-бері", "kaz") == "әрі-бері"
    assert fix("нарумя́нить pf transitive", "ru") == "нарумянить pf transitive" and fix("ْBestätigung", "de") == "Bestätigung"
    assert tidy("alyans.") == "alyans" and tidy("bütünleyici şey.") == "bütünleyici şey" and tidy("usw.") == "usw."
    assert junk_kind("tertip: hile") == "label" and junk_kind("diamond алмаз") == "mixed"
    assert junk_kind("клавиша Delete") == "" and junk_kind("скорость PCR") == ""
    assert junk_kind("bir iki üç dört beş altı") == "long"


def test_turkicnlp_cache(tmp_path):
    from converters.corpora.corpus_lexemes import CachedAnalyser
    calls = []

    class Fake:
        def fst_readings(self, w):
            calls.append(("fst", w))
            return [("kitap", "NOUN")] if w == "kitaby" else []

        def neural_batch(self, ws):
            calls.append(("neural", tuple(ws)))
            return {w: ("täze", "ADJ") for w in ws if w.startswith("täze")}

        def lid_raw(self, w):
            calls.append(("lid", w))
            return ("__label__kaz_Latn", 0.95) if w == "jastar" else ("__label__tuk_Latn", 0.9)

    path = str(tmp_path / "c.jsonl")
    for run in range(2):
        c = CachedAnalyser("tuk", Fake, path=path)
        assert c.fst_readings("kitaby") == [("kitap", "NOUN")] and c.fst_readings("täzesi") == []
        assert c.neural_batch(["täzesi", "kitaby"]) == {"täzesi": ("täze", "ADJ")}
        assert c.other_language("jastar", 0.9) == "kaz_Latn" and c.other_language("täzesi", 0.9) == ""
        c.save()
        if run == 0:
            n_first = len(calls)
    assert len(calls) == n_first, "the second run must come entirely from the cache"


def test_extension_readers(tmp_path, monkeypatch):
    """parhf-* parallel datasets, monohf-* monolingual datasets, corpus codes azj/uzn."""
    pa = pytest.importorskip("pyarrow")
    pq = pytest.importorskip("pyarrow.parquet")
    import converters.parallel.bitext as bx
    import converters.corpora.mono as mono
    (tmp_path / "parhf-tyv-ru" / "data").mkdir(parents=True)
    pq.write_table(pa.table({"tyv": ["Суг", "Ном"], "ru": ["Вода", "Книга"]}),
                   str(tmp_path / "parhf-tyv-ru" / "data" / "train.parquet"))
    (tmp_path / "parhf-sah-ru").mkdir()
    (tmp_path / "parhf-sah-ru" / "x.jsonl").write_text('{"src": "Уу", "tgt": "Вода"}\n', encoding="utf-8")
    (tmp_path / "monohf-sah-test").mkdir()
    pq.write_table(pa.table({"text": ["Уу уонна ас. Уу."]}), str(tmp_path / "monohf-sah-test" / "a.parquet"))
    monkeypatch.setattr(bx, "raw_path", lambda *p: str(tmp_path.joinpath(*p)))
    monkeypatch.setattr(mono, "raw_path", lambda *p: str(tmp_path.joinpath(*p)))
    got = []

    class BT:
        class out:
            input = note = staticmethod(lambda *a: None)
        add = staticmethod(lambda *a: got.append(a))
    corp = bx.parhf_corpora()
    assert sorted(corp) == ["parhf-sah-ru", "parhf-tyv-ru"]
    for k in corp:
        corp[k][1](BT)
    assert ("tyv", "Суг", "ru", "Вода") in got and ("sah", "Уу", "ru", "Вода") in got
    c = mono.Counter(0)

    class Out:
        input = note = staticmethod(lambda *a: None)
    mono.hfmono(c, Out, set())
    assert c.freq["sah"]["уу"] == 2
    assert mono.lang_of("azj_Latn") == "aze" and mono.lang_of("uzn_Cyrl") == "uzb" and mono.lang_of("kaa_Latn") == "kaa"


def test_mono_lid_with_glotlid_like_object(monkeypatch, tmp_path):
    """LID() must work with the real LanguageDetection layout: labels = all model labels, language_indices into them."""
    import sys, types
    import converters.corpora.mono as mono
    fake = types.ModuleType("turkicnlp")

    class LD:
        def __init__(self, languages=None):
            self.labels = ["__label__eng_Latn", "__label__rus_Cyrl", "__label__kaz_Cyrl", "__label__tuk_Latn"]
            self.language_indices = [0, 1, 2, 3, 3000]          # out-of-range index like the real model's 2,000+ labels

        def predict(self, text, k=1):
            return (("__label__kaz_Cyrl",), [0.9]) if "қ" in text else (("__label__tuk_Latn",), [0.9])
    fake.LanguageDetection = LD
    lid_mod = types.ModuleType("turkicnlp.language_id")
    lid_mod.glotlid_label_for = lambda l, s: "__label__{}_{}".format({"uzb": "uzn", "aze": "azj"}.get(l, l), s)
    sc = types.ModuleType("turkicnlp.scripts")
    sc.LANGUAGE_SCRIPTS = {}
    monkeypatch.setitem(sys.modules, "turkicnlp", fake)
    monkeypatch.setitem(sys.modules, "turkicnlp.language_id", lid_mod)
    monkeypatch.setitem(sys.modules, "turkicnlp.scripts", sc)
    lid = mono.LID()
    assert lid.keep("tuk", "salam dünýä") and not lid.keep("tuk", "қазақ тілі")
    assert lid.keep("cjs", "any text")          # no Shor label in the model: kept, not dropped


def test_corpus_rules_all_languages():
    import random
    from converters.corpora import corpus_lexemes as cl
    langs = cl.languages_with_rules()
    assert {"tuk", "kaz", "uzb", "kir", "sah", "tyv", "uig"} <= set(langs) and "cjs" not in langs
    assert cl.rules("nog")["scripts"] == {"Cyrl"} and "kaz" not in cl.rules("nog")["neighbours"]
    assert cl.rules("tur")["neighbours"] == [] and cl.rules("tuk")["foreign_pattern"].search("dunya")
    # verb citation endings learned from verbs in the graph: the morpheme boundary, not the longest common tail
    random.seed(1)
    st = sorted({random.choice("бвгджзклмнпрстшқғң") + random.choice("аоыұеіөү") + random.choice("бвгджзклмнпрстшқғң")
                 + random.choice(["", "ла", "ле"]) for _ in range(800)})
    assert cl.learn_verb_citation([x + "у" for x in st]) == ["у"]
    assert sorted(cl.learn_verb_citation([x + ("mak" if i % 2 else "mek") for i, x in enumerate(st)])) == ["mak", "mek"]
    assert sorted(cl.learn_verb_citation([x + ["уу", "үү", "оо", "өө"][i % 4] for i, x in enumerate(st)])) == \
        sorted(["уу", "үү", "оо", "өө"])
    assert cl.learn_verb_citation(st) == []
    # dictionary form: graph > corpus > harmony
    assert cl.cite_verb("görkez", ["mak", "mek"], {}, {}, "tuk") == "görkezmek"
    assert cl.cite_verb("кара", ["уу", "үү", "оо", "өө"], {}, {"кароо": [30]}, "kir") == "кароо"
    assert cl.cite_verb("укы", ["у", "ү"], {}, {}, "tat") == "уку" and cl.cite_verb("эшлә", ["у", "ү"], {}, {}, "tat") == "эшләү"
    assert cl.cite_verb("бар", ["ыу", "еү", "у", "ү"], {}, {}, "bak") == "барыу"
    assert cl.cite_verb("isle", ["ıw", "iw"], {}, {}, "kaa") == "islew"
    assert cl.cite_verb("өткер", ["у"], {"өткер": "kaz:өткер#VERB"}, {}, "kaz") == "өткер"
    assert cl.cite_verb("кай", [], {}, {}, "chv") == "кай"
    # Uzbek Cyrillic counts join the Latin ones
    from converters.common.text import normalize
    assert normalize(cl.uzb_cyr_lat("Ўзбекистон"), "uzb") == normalize("Oʻzbekiston", "uzb")
    assert cl.uzb_cyr_lat("еттита") == "yettita" and cl.uzb_cyr_lat("маъно") == "maʼno"


def test_corpus_new_lemma_checks():
    from converters.corpora import corpus_lexemes as cl
    assert cl.mixed_script("мұғалiм") and not cl.mixed_script("мұғалім")
    assert cl.fold("goturmek", "tur") == cl.fold("götürmek", "tur")
    assert cl.fold("катысу", "kaz") == cl.fold("қатысу", "kaz") and cl.fold("яшэу", "tat") == cl.fold("яшәү", "tat")
    assert cl.fold("xamma", "uzb") == cl.fold("hamma", "uzb")
    R = cl.rules("kaz")
    folded = {cl.fold("қатысу", "kaz"): {"қатысу"}}
    assert cl.new_lemma_problem("катысу", "kaz", R, set(), set(), folded) == "misspelling of a known word"
    assert cl.new_lemma_problem("км²", "tyv", cl.rules("tyv"), set(), set(), {}) == "not a word (digits, symbols)"
    assert cl.new_lemma_problem("водитель", "chv", cl.rules("chv"), set(), {"водитель"}, {}) == "Russian"
    assert cl.new_lemma_problem("өспірім", "kaz", R, set(), set(), {}) == ""
    # Kazakh in Arabic script inside Uyghur web text
    U = cl.rules("uig")
    assert not cl.alphabet_ok("ٴتىل", "uig") and not cl.alphabet_ok("اتقارماق", "uig")
    assert cl.new_lemma_problem("قىزمەتكەر", "uig", U, set(), set(), {}) == "none of the language's own letters"
    assert cl.new_lemma_problem("ھۆكىمەت", "uig", U, set(), set(), {}) == ""
    assert cl.cite_verb("көбей", ["у"], {}, {}, "kaz") == "көбею"
    assert not cl.rules("ota")["analyser"] and not cl.rules("tur")["neural_new"]


def test_corpus_lexemes_score_and_pairs(tmp_path):
    pa = pytest.importorskip("pyarrow")
    pq = pytest.importorskip("pyarrow.parquet")
    pytest.importorskip("duckdb")
    from converters.corpora import corpus_lexemes as cl
    # held-back parallel pairs: the word without a lexeme on one side, a lexeme on the other
    p = str(tmp_path / "cpo.parquet")
    pq.write_table(pa.table({
        "src_lang": ["tyv", "tyv", "ru", "tyv"], "src_lexeme": ["", "", "", "tyv:x#NOUN"],
        "src_lemma_norm": ["өөредиинге", "ном", "книга", "x"],
        "tgt_lang": ["ru", "ru", "tyv", "ru"], "tgt_lexeme": ["ru:учение#NOUN", "", "", ""],
        "tgt_lemma_norm": ["учению", "книга", "номнар", "y"],
        "count": [3.0, 5.0, 2.0, 1.0], "max_dice": [0.4, 0.9, 0.3, 0.1],
        "evidence": [["alignment"], ["alignment"], ["parallel"], ["alignment"]]}), p)
    ev = cl.pair_evidence("tyv", p)
    assert dict(ev) == {"өөредиинге": {"ru:учение#NOUN": (3.0, 0.4)}}
    # the score: a paradigm with the lemma attested beats a single form; a translation helps
    base = {"fst": 0, "forms": 1, "lemma_freq": 50, "lemma_need": 20, "translations": 0, "translation_count": 0,
            "wiki": 0, "corpora": 1, "related_word": 0}
    one = cl.score_lemma(base)
    four = cl.score_lemma(dict(base, forms=4))
    tr = cl.score_lemma(dict(base, forms=2, translations=1, translation_count=3))
    assert one < 0.5 < four and tr > cl.score_lemma(dict(base, forms=2)) and cl.score_lemma(dict(base, fst=1)) > 0.8
    # calibration: the lowest cut with the wanted precision
    from evaluation.calibrate_corpus_lexemes import calibrate
    rows = [(0.95, True)] * 30 + [(0.8, True)] * 15 + [(0.8, False)] * 2 + [(0.6, False)] * 10 + [(0.6, True)] * 3
    best, table = calibrate(rows, 0.85, 40)
    assert best == 0.8 and table[0][0] == 0.95


def test_corpus_lexemes_calibrated_threshold():
    """With a calibrated accept_score, new lemmas are accepted by their evidence score alone."""
    from converters.corpora import corpus_lexemes as cl
    three_forms = {"fst": 0, "forms": 3, "lemma_freq": 60, "lemma_need": 20, "translations": 0, "translation_count": 0,
                   "wiki": 0, "corpora": 1, "related_word": 0}
    assert cl.score_lemma(three_forms) < 0.85 <= cl.score_lemma(dict(three_forms, forms=5, wiki=1, corpora=2))


def test_fix_mixed_script_tokens():
    from converters.common import translit
    assert translit.fix("kуни", "uzb") == "куни"
    assert translit.fix("униng", "uzb") == "унинг"
    assert translit.fix("jе", "alt") == "је"
    for keep in ("iPhone", "Delete", "SMS-хабар"):
        assert translit.fix(keep, "uzb") == keep


def test_demote_list_is_cumulative(tmp_path, monkeypatch):
    import pyarrow.parquet as pq
    import evaluation.lemma_check as lc
    monkeypatch.setattr(lc, "DEMOTE", str(tmp_path / "d.parquet"))
    r1 = [("tur:kitaplardan#NOUN", "tur", "form-of", "kitap", "tur:kitap#NOUN", "lardan", "", 1),
          ("tur:evi#NOUN", "tur", "form-of", "ev", "tur:ev#NOUN", "i", "", 1)]
    assert lc.update_demote_list(r1, {"tur"}) == 1          # one-letter ending: not demoted
    assert lc.update_demote_list([], {"tur"}) == 1          # merged away, so not checked again: kept
    r3 = [("tur:kitaplardan#NOUN", "tur", "lemma", "", "", "", "", 1)]
    assert lc.update_demote_list(r3, {"tur"}) == 0          # a lemma after all: dropped
    assert pq.read_table(str(tmp_path / "d.parquet")).num_rows == 0
