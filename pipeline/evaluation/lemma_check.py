"""Check the lexemes already in the graph with the TurkicNLP analysers: is each lemma a lemma, or an inflected form?

    .venv-turkicnlp/bin/python -m evaluation.lemma_check --langs kaz,tur      # needs turkicnlp[hfst]
    .venv-turkicnlp/bin/python -m evaluation.lemma_check --langs all

For every lexeme of the language (one word, in the analyser's script, not PROPN, not corpus-only) the Apertium FST
(through TurkicNLP; analyses cached in data/interim/_turkicnlp_cache/<lang>.jsonl, shared with step 1b) gives its
readings. Verdicts:
  lemma          a reading has the lexeme itself as lemma (a verb stem is first put in the language's dictionary
                 form, config/corpus_rules.json verb_citation); pos_ok says whether one of those readings has its POS
  form-of        no reading has it as lemma, but a reading's lemma is another lexeme of the language, and the rest of
                 the word is an inflectional ending seen in the graph's own paradigms (forms table): very likely an
                 inflected form stored as a lexeme (Turkish bitirirsin -> bitirmek, güreşmeyiz -> güreşmek)
  form-of?       the same, but the rest of the word is not a known inflectional ending: often a derived word that the
                 analyser takes apart (Kazakh тәрбиешілік -> тәрбие); these are lexemes of their own and stay
  other-lemma    the analyser's lemma is not a lexeme of the language (a gap, or an analyser error)
  unknown        no reading
Outputs: data/eval/lemma_check.parquet (one row per checked lexeme), data/eval/LEMMA_CHECK.md (counts per language,
examples), data/eval/lemma_check_<lang>_review.tsv (form-of sample with a judgement column). Nothing in the graph
is changed: the merge can act on judged verdicts later.
"""
import argparse
import collections
import datetime
import os
import random
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
MERGED = os.environ.get("TURKICLEX_MERGED") or os.path.join(ROOT, "data", "merged")
EVAL = os.environ.get("TURKICLEX_EVAL") or os.path.join(ROOT, "data", "eval")

from converters.common.text import normalize, script_of            # noqa: E402
from converters.corpora import corpus_lexemes as cl                 # noqa: E402

VERDICTS = ["lemma", "form-of", "form-of?", "other-lemma", "unknown"]
# derivational endings: a word made with one is a lexeme of its own even when the analyser takes it apart (the
# graph's paradigm tables hold some of them, e.g. Wiktionary 'derived' rows): Turkish titreşim-li, sessiz-ce,
# yorumla-ma; Kazakh өнер-сіз, дифференциал-ды; Kyrgyz жаз-гы, түлкү-чү
DERIVATIONAL = set("""li lı lu lü siz sız suz süz ce ca çe ça ma me mak mek maq mək moq lik lık luk lük liq lıq luq
lüq çi çı ci cı cu cü çu çü chi daş deş taş teş ki gi gı gu gü ish iş ış uş üş laş leş las les ly lyk ýan ýän
malı meli malu malü ынан інен лай лей
лы лі лу лү ли сыз сіз суз сүз сез лық лік лук лүк лык дық дік дук дүк дык тық тік тук түк тык шы ші чы чи чу чү
чә ша ше ча че гы гі гу гү ғы кы кі қы ку кү лаш леш лау леу лоо лөө тай тей дай дей мақ мек мак ман мен
һыҙ һеҙ сыҙ сеҙ""".split())
# endings that start a derivation even when a case ending follows (titreşimsiz-lik, өнерсіз-дік, кітапшы-лар)
DERIVATIONAL_START = ("lık", "lik", "luk", "lük", "lığ", "liğ", "luğ", "lüğ", "lyk", "liq", "lıq", "siz", "sız", "suz", "süz", "лық", "лік",
                      "лык", "лик", "лук", "лүк", "сыз", "сіз", "суз", "сүз", "шы", "ші", "чы", "чи", "çı", "çi",
                      "cı", "ci", "chi")


def p(t):
    return "'{}'".format(os.path.join(MERGED, t + ".parquet"))


def lexemes(db, lang, scripts):
    rows = db.execute("""SELECT lexeme_id, key, lemma, upos, n_sources FROM {l}
        WHERE lang = ? AND upos <> 'PROPN' AND position(' ' IN lemma) = 0 AND length(key) >= 2
          AND NOT coalesce(evidence, []) = ['corpus']""".format(l=p("lexemes")), [lang]).fetchall()
    return [r for r in rows if not scripts or script_of(r[2]) in scripts]


def inflection_endings(db, lang, min_count=20):
    """Endings that turn a lemma into one of its listed forms in the graph's paradigms (Wiktionary, Apertium ...):
    form = lemma (or lemma minus its last letter) + ending."""
    c = collections.Counter()
    for key, form in db.execute("""SELECT l.key, f.form_norm FROM {f} f JOIN {l} l USING (lexeme_id)
            WHERE l.lang = ? AND f.form_norm <> l.key AND position(' ' IN f.form_norm) = 0
              AND NOT coalesce(f.kinds, []) = ['corpus']""".format(f=p("forms"), l=p("lexemes")), [lang]).fetchall():
        for stem in (key, key[:-1], key[:-2]):
            if len(stem) >= 2 and form.startswith(stem) and 0 < len(form) - len(stem) <= 8:
                c[form[len(stem):]] += 1
                break
    return {e for e, n in c.items() if n >= min_count}


def check(lang, an, db, a):
    R = cl.rules(lang)
    rows = lexemes(db, lang, R["scripts"])
    if a.limit:
        rows = rows[:a.limit]
    lemma_ids = {}
    for lid, key, *_ in db.execute("SELECT lexeme_id, key FROM {} WHERE lang = ?".format(p("lexemes")),
                                   [lang]).fetchall():
        lemma_ids.setdefault(key, lid)
    endings = R["verb_citation"] if R.get("verb_citation") is not None else []
    infl = inflection_endings(db, lang)
    out = []
    for lid, key, lemma, upos, nsrc in rows:
        readings = an.fst_readings(lemma.lower())
        readings = [r for r in readings if not (r[1] in ("X", "", None) and normalize(r[0], lang) == key)]
        if not readings:
            out.append((lid, lang, "unknown", "", "", "", "", int(nsrc or 0)))
            continue
        cands = []
        for lem, pos in readings:
            k = normalize(lem, lang)
            if pos == "VERB" and endings:
                k = normalize(cl.cite_verb(lem, endings, lemma_ids, {}, lang), lang)
            cands.append((k, pos, normalize(lem, lang)))
        own = [c for c in cands if c[0] == key]
        if not own and endings:
            # the lexeme is the dictionary form of a reading's stem under any POS tag (Turkish incelmek: the
            # analyser's reading of the infinitive is a verbal noun of incel-)
            for k, pos, stem in cands:
                if key in {normalize(x, lang) for x in cl.citation_candidates(
                        stem, endings, bool(R.get("voice_before_vowel")))}:
                    own = [(key, "VERB", stem)]
                    break
        if own:
            pos_ok = upos in ("X", "") or any(c[1] == upos for c in own)
            out.append((lid, lang, "lemma", ",".join(sorted({c[0] for c in cands})), "", "", "pos_ok" if pos_ok
                        else "pos:" + "/".join(sorted({c[1] for c in own})), int(nsrc or 0)))
            continue
        targets = [(k, pos, stem) for k, pos, stem in cands if k in lemma_ids]
        if targets:
            k, pos, stem = targets[0]
            rest = key[len(stem):] if key.startswith(stem) else ""
            derived = rest in DERIVATIONAL or rest.startswith(DERIVATIONAL_START)
            verdict = "form-of" if rest and rest in infl and not derived else "form-of?"
            out.append((lid, lang, verdict, ",".join(sorted({c[0] for c in cands})), lemma_ids[k], rest, "",
                        int(nsrc or 0)))
        else:
            out.append((lid, lang, "other-lemma", ",".join(sorted({c[0] for c in cands})), "", "", "",
                        int(nsrc or 0)))
    if hasattr(an, "save"):
        an.save()
    return out, len(infl)


DEMOTE = os.environ.get("TURKICLEX_DEMOTE_LIST") or os.path.join(EVAL, "demote_forms.parquet")


def update_demote_list(rows, langs_checked):
    """data/eval/demote_forms.parquet (lexeme_id, lang, form_of, ending, n_sources): what the merge turns into forms
    of their lemma. Cumulative: a lexeme demoted by an earlier rebuild is no longer a lexeme, so a later check cannot
    see it; it stays on the list unless the new check finds it a lemma again. Only verdict form-of with an ending of
    2+ letters (a one-letter rest is too often a different word: Kazakh бойла-й, Tatar у-а)."""
    import pyarrow as pa
    import pyarrow.parquet as pq
    keep = {}
    if os.path.exists(DEMOTE):
        t = pq.read_table(DEMOTE).to_pylist()
        for r in t:
            keep[r["lexeme_id"]] = r
    for r in rows:
        lid, lang, verdict, _, form_of, ending, _, nsrc = r
        if verdict == "form-of" and len(ending or "") >= 2 and form_of:
            keep[lid] = {"lexeme_id": lid, "lang": lang, "form_of": form_of, "ending": ending, "n_sources": nsrc}
        elif lid in keep and lang in langs_checked:
            del keep[lid]                                # now a lemma, derived word, or unknown: not demoted
    out = list(keep.values())
    cols = ["lexeme_id", "lang", "form_of", "ending", "n_sources"]
    pq.write_table(pa.table({c: [r.get(c) for r in out] for c in cols},
                            schema=pa.schema([("lexeme_id", pa.string()), ("lang", pa.string()),
                                              ("form_of", pa.string()), ("ending", pa.string()),
                                              ("n_sources", pa.int64())])), DEMOTE)
    return len(out)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--langs", default="all")
    ap.add_argument("--limit", type=int, default=0, help="only the first N lexemes per language (a quick look)")
    ap.add_argument("--memory", default=os.environ.get("TURKICLEX_MEMORY", "4GB"))
    ap.add_argument("--sample", type=int, default=150, help="form-of lexemes per language in the review file")
    a = ap.parse_args(argv)
    import duckdb
    import pyarrow as pa
    import pyarrow.parquet as pq
    db = duckdb.connect()
    db.execute("SET memory_limit='{}'".format(a.memory))
    langs = cl.languages_with_rules() if a.langs == "all" else a.langs.split(",")
    all_rows, summary = [], []
    for lang in langs:
        if not cl.rules(lang).get("analyser", True):
            continue
        an = cl.CachedAnalyser(lang, lambda lang=lang: cl.Analyser(lang, neural=False, lid=False))
        try:
            rows, n_infl = check(lang, an, db, a)
        except Exception as e:                       # one language failing must not stop the others
            print("{}: FAILED ({}: {})".format(lang, type(e).__name__, e), file=sys.stderr, flush=True)
            continue
        c = collections.Counter(r[2] for r in rows)
        pos_bad = sum(1 for r in rows if r[2] == "lemma" and r[6].startswith("pos:"))
        summary.append((lang, len(rows), c, pos_bad, n_infl))
        print("{}: {:,} lexemes; {}; POS differs for {:,} lemmas; {} inflectional endings learned".format(
            lang, len(rows), ", ".join("{} {:,}".format(v, c[v]) for v in VERDICTS), pos_bad, n_infl),
            file=sys.stderr, flush=True)
        all_rows += rows
        forms = [r for r in rows if r[2] == "form-of"]
        random.Random(7).shuffle(forms)
        ids = [r[0] for r in forms[:a.sample]]
        lem = dict(db.execute("SELECT lexeme_id, lemma FROM {} WHERE lexeme_id IN (SELECT unnest(?))".format(
            p("lexemes")), [ids + [r[4] for r in forms[:a.sample]]]).fetchall()) if ids else {}
        os.makedirs(EVAL, exist_ok=True)
        with open(os.path.join(EVAL, "lemma_check_{}_review.tsv".format(lang)), "w", encoding="utf-8") as f:
            f.write("lexeme\tlemma\tis a form of\tending\tsources\t"
                    "judgement (form = an inflected form, not a lexeme / lexeme = keep it)\n")
            for r in forms[:a.sample]:
                f.write("{}\t{}\t{}\t{}\t{}\t\n".format(r[0], lem.get(r[0], ""), lem.get(r[4], r[4]), r[5], r[7]))
    cols = ["lexeme_id", "lang", "verdict", "fst_lemmas", "form_of", "ending", "note", "n_sources"]
    tbl = pa.table({c: [r[i] for r in all_rows] for i, c in enumerate(cols)})
    pq.write_table(tbl, os.path.join(EVAL, "lemma_check.parquet"))
    n_dem = update_demote_list(all_rows, {s[0] for s in summary})
    print("demote list: {:,} inflected forms stored as lexemes (data/eval/demote_forms.parquet)".format(n_dem),
          file=sys.stderr)
    with open(os.path.join(EVAL, "LEMMA_CHECK.md"), "w", encoding="utf-8") as f:
        f.write("# Lemma check with the TurkicNLP analysers\n\n_{}_ (see evaluation/lemma_check.py)\n\n".format(
            datetime.date.today()))
        f.write("| lang | checked | " + " | ".join(VERDICTS) + " | lemma, other POS | form-of, 1 source |\n")
        f.write("|---|---:|" + "---:|" * (len(VERDICTS) + 2) + "\n")
        for lang, n, c, pos_bad, _ in summary:
            one = sum(1 for r in all_rows if r[1] == lang and r[2] == "form-of" and r[7] <= 1)
            f.write("| {} | {:,} | {} | {:,} | {:,} |\n".format(
                lang, n, " | ".join("{:,} ({:.0%})".format(c[v], c[v] / n if n else 0) for v in VERDICTS),
                pos_bad, one))
    print("report: data/eval/LEMMA_CHECK.md", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
