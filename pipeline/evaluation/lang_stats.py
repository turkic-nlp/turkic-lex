"""Coverage numbers for one or more languages from data/merged (lexemes, English links, concepts, corpus evidence).

    python3 -m evaluation.lang_stats --langs tuk,tur
    python3 -m evaluation.lang_stats --langs tuk --label "after sozluk1 + OPUS" --append data/eval/LANGUAGE_STATS.md

with_concept / concepts: ILI or Wikidata concepts from source senses plus accepted step-2 links (tiers A, B, W).
with_en_inferred: accepted step-3 inferred translations. attested: lexemes with a corpus frequency > 0.
--append adds a dated row per language to the table under '## Results log' in that file (created if missing),
so every rebuild leaves a before/after record.
"""
import argparse
import datetime
import os
import sys

import duckdb

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
M = os.path.join(ROOT, "data", "merged")

COLS = ["lexemes", "with_en", "with_en_dict", "with_en_corpus", "with_en_inferred", "with_ru", "with_concept",
        "concepts", "attested", "multi_source"]


def stats(con, lang):
    p = lambda t: "'{}'".format(os.path.join(M, t + ".parquet"))
    have = lambda t: os.path.exists(os.path.join(M, t + ".parquet"))
    q = {}
    q["lexemes"] = "SELECT count(*) FROM {} WHERE lang = $l".format(p("lexemes"))
    q["multi_source"] = "SELECT count(*) FROM {} WHERE lang = $l AND n_sources >= 2".format(p("lexemes"))

    def linked(table, other, extra=""):
        return """SELECT count(DISTINCT x) FROM (
                    SELECT lexeme_a AS x FROM {t} WHERE starts_with(lexeme_a, $l || ':') AND starts_with(lexeme_b, '{o}:') {e}
                    UNION ALL
                    SELECT lexeme_b FROM {t} WHERE starts_with(lexeme_b, $l || ':') AND starts_with(lexeme_a, '{o}:') {e})
               """.format(t=p(table), o=other, e=extra)
    q["with_en_dict"] = linked("translations", "en")
    q["with_ru"] = linked("translations", "ru")
    if have("translations_corpus"):
        q["with_en_corpus"] = linked("translations_corpus", "en")
    if have("translations_inferred"):
        q["with_en_inferred"] = linked("translations_inferred", "en", "AND accepted")
    parts = ["SELECT lexeme_a AS x FROM {t} WHERE starts_with(lexeme_a, $l || ':') AND starts_with(lexeme_b, 'en:') "
             "UNION ALL SELECT lexeme_b FROM {t} WHERE starts_with(lexeme_b, $l || ':') AND starts_with(lexeme_a, 'en:')"
             .format(t=p("translations"))]
    if have("translations_corpus"):
        parts.append(parts[0].replace(p("translations"), p("translations_corpus")))
    if have("translations_inferred"):
        parts.append("SELECT lexeme_a FROM {t} WHERE accepted AND starts_with(lexeme_a, $l || ':') AND "
                     "starts_with(lexeme_b, 'en:') UNION ALL SELECT lexeme_b FROM {t} WHERE accepted AND "
                     "starts_with(lexeme_b, $l || ':') AND starts_with(lexeme_a, 'en:')".format(t=p("translations_inferred")))
    q["with_en"] = "SELECT count(DISTINCT x) FROM ({})".format(" UNION ALL ".join(parts))
    cparts = ["SELECT lexeme_id, concept_id FROM {} WHERE lang = $l AND (concept_id LIKE 'ili:%' OR concept_id LIKE 'wd:%')".format(p("senses")
              ).replace("WHERE lang = $l", "WHERE starts_with(lexeme_id, $l || ':')")]
    if have("concept_links"):
        cparts.append("SELECT lexeme_id, concept_id FROM {} WHERE lang = $l AND accepted".format(p("concept_links")))
    c = " UNION ALL ".join(cparts)
    q["with_concept"] = "SELECT count(DISTINCT lexeme_id) FROM ({})".format(c)
    q["concepts"] = "SELECT count(DISTINCT concept_id) FROM ({})".format(c)
    if have("lexeme_freq"):
        q["attested"] = ("SELECT count(*) FROM {} f WHERE starts_with(f.lexeme_id, $l || ':') AND f.freq > 0"
                         .format(p("lexeme_freq")))
    out = {}
    for k in COLS:
        out[k] = con.execute(q[k], {"l": lang}).fetchone()[0] if k in q else None
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--langs", default="tuk,tur")
    ap.add_argument("--label", default="")
    ap.add_argument("--append", default="", help="markdown file to log the numbers to")
    ap.add_argument("--memory", default="4GB")
    a = ap.parse_args(argv)
    con = duckdb.connect()
    con.execute("SET memory_limit = '{}'".format(a.memory))
    rows = []
    for lang in a.langs.split(","):
        s = stats(con, lang)
        rows.append((lang, s))
        print(lang + ": " + ", ".join("{} {:,}".format(k, v) for k, v in s.items() if v is not None))
    if a.append:
        path = a.append if os.path.isabs(a.append) else os.path.join(ROOT, a.append)
        text = open(path, encoding="utf-8").read() if os.path.exists(path) else ""
        head = "| date | label | lang | " + " | ".join(COLS) + " |"
        if "## Results log" not in text:
            text = text.rstrip("\n") + "\n\n## Results log\n\n" + head + "\n|" + "---|" * (len(COLS) + 3) + "\n"
        date = datetime.datetime.now().strftime("%Y-%m-%d %H:%M")
        new = "".join("| {} | {} | {} | {} |\n".format(date, a.label, lang, " | ".join(
            "" if s[k] is None else "{:,}".format(s[k]) for k in COLS)) for lang, s in rows)
        i = text.index("## Results log")
        j = text.find("\n## ", i + 5)
        text = (text[:j].rstrip("\n") + "\n" + new + text[j:]) if j > 0 else text.rstrip("\n") + "\n" + new
        open(path, "w", encoding="utf-8").write(text)


if __name__ == "__main__":
    sys.exit(main())
