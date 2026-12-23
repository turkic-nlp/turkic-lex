"""Pack TurkicLex as look-up files for the TurkicNLP toolkit: one zip per language and licence layer.

    python3 scripts/build_turkicnlp_lexicon.py --version 2026-12-22                 # all languages
    python3 scripts/build_turkicnlp_lexicon.py --version 2026-12-22 --langs kaz,tyv
    python3 scripts/build_turkicnlp_lexicon.py --version 2027-06-01 --previous <folder with the zips of the last version>

The files also hold corpus words that suffix rules lead to an entry (table corpus). A build from scratch finds them in its
corpora; the N-Quads do not have them, so a build that extends a release takes them over from the last files (--previous).

Reads data/merged (the tables of the last build). Writes to data/release/turkicnlp/:
    <lang>.lexicon.<open|gpl|nc>.zip    a SQLite file, its licence and a README; upload these to the GitHub release
    catalog.json                        entries for turkicnlp/resources/catalog.json (--catalog writes them there)
    stats.csv, SHA256SUMS

A row goes into the layer of the least restrictive licence that supports it, but never into a freer one than the entry
it describes, as in the N-Quads release; inferred links go with their entry. The gpl and nc files are add-ons to the open
one: they hold further entries and further facts about open entries, under the same entry numbers.
The look-up key is turkicnlp.lexicon.fold_key, so the toolkit (--toolkit) must be the version the files are made for.
"""
import argparse
import csv
import hashlib
import json
import os
import re
import sqlite3
import sys
import time
import zipfile

import duckdb

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LAYERS = ("open", "gpl", "nc")
LICENCE = {"open": ("CC-BY-SA-4.0", "CC-BY-SA-4.0.txt"), "gpl": ("GPL-3.0-only", "GPL-3.0-only.txt"),
           "nc": ("CC-BY-NC-SA-4.0", "CC-BY-NC-SA-4.0.txt")}
URL = "https://github.com/turkic-nlp/turkic-lex/releases/download/{tag}/{name}"
RANK = "CASE {} WHEN 'cc0' THEN 0 WHEN 'core' THEN 1 WHEN 'gpl' THEN 2 ELSE 3 END"
SCHEMA = """
CREATE TABLE meta(key TEXT PRIMARY KEY, value TEXT) WITHOUT ROWID;
CREATE TABLE entry(id INTEGER PRIMARY KEY, key TEXT, lemma TEXT, cts TEXT, upos TEXT, nsrc INT, freq INT, spellings TEXT, form_of INT);
CREATE TABLE tagset(id INTEGER PRIMARY KEY, tags TEXT, feats TEXT);
CREATE TABLE form(key TEXT, entry INT, tags INT, form TEXT, PRIMARY KEY(key, entry)) WITHOUT ROWID;
CREATE TABLE corpus(key TEXT, entry INT, PRIMARY KEY(key, entry)) WITHOUT ROWID;
CREATE TABLE tr(entry INT, lang TEXT, word TEXT, status INT, conf REAL, nsrc INT, PRIMARY KEY(entry, lang, word)) WITHOUT ROWID;
CREATE TABLE concept(id INTEGER PRIMARY KEY, ili TEXT, wikidata TEXT, definition TEXT);
CREATE TABLE sense(entry INT, concept INT, gloss TEXT, examples TEXT, status INT);
CREATE TABLE cognate(entry INT, set_id INT, PRIMARY KEY(entry, set_id)) WITHOUT ROWID;
CREATE TABLE cognate_member(set_id INT, lang TEXT, form TEXT, PRIMARY KEY(set_id, lang, form)) WITHOUT ROWID;
"""
INDEXES = """
CREATE INDEX entry_key ON entry(key);
CREATE INDEX form_entry ON form(entry);
CREATE INDEX sense_entry ON sense(entry);
"""


def tier(rank):
    return "open" if rank <= 1 else "gpl" if rank == 2 else "nc"


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--version", required=True)
    ap.add_argument("--tag", help="tag of the GitHub release (default: v<version with dots>)")
    ap.add_argument("--langs", default="")
    ap.add_argument("--merged", default=os.environ.get("TURKICLEX_MERGED") or os.path.join(ROOT, "data", "merged"))
    ap.add_argument("--out", default=os.path.join(ROOT, "data", "release", "turkicnlp"))
    ap.add_argument("--toolkit", default=os.path.join(ROOT, "..", "..", "turkicnlp"))
    ap.add_argument("--catalog", action="store_true", help="also write the entries into the toolkit's catalog.json")
    ap.add_argument("--previous", help="folder with <lang>.lexicon.<layer>.zip of the last version: keep their corpus words")
    ap.add_argument("--memory", default="1500MB")
    a = ap.parse_args()
    tag = a.tag or "v" + a.version.replace("-", ".")
    sys.path.insert(0, os.path.abspath(a.toolkit))
    from turkicnlp.lexicon.keys import KEY_VERSION, fold_key, ud_features
    from turkicnlp.scripts import Script, get_script_config, uzbek
    from turkicnlp.scripts.transliterator import Transliterator
    sys.path.insert(0, ROOT)
    from scripts.export_kg import CONCEPT_TIER_CONF, EVIDENCE_CONF, INFERRED_CONF

    catalog = json.load(open(os.path.join(a.toolkit, "turkicnlp", "resources", "catalog.json"), encoding="utf-8"))
    langs = a.langs.split(",") if a.langs else list(catalog)
    os.makedirs(a.out, exist_ok=True)
    tmp = os.path.join(os.environ.get("TMPDIR", "/tmp"), "tlx_lexicon")
    os.makedirs(tmp, exist_ok=True)
    db = duckdb.connect()
    db.execute("SET memory_limit='{}'; SET preserve_insertion_order=false; SET temp_directory='{}'".format(a.memory, tmp + "/duck"))

    def m(t):
        """table t; columns that only some builds have (rolled_back, conf) are there in any case"""
        path = os.path.join(a.merged, t + ".parquet")
        have = {r[0] for r in db.execute("DESCRIBE SELECT * FROM read_parquet('{}')".format(path)).fetchall()}
        add = ["NULL AS " + c for c in ("rolled_back", "conf") if t in ("concept_links", "translations_inferred") and c not in have]
        return "(SELECT *, {} FROM read_parquet('{}'))".format(", ".join(add), path) if add else "read_parquet('{}')".format(path)

    def rows(sql, size=50000):
        cur = db.cursor()
        cur.execute(sql)
        while True:
            part = cur.fetchmany(size)
            if not part:
                return
            yield from part

    # inflected forms that are listed as words, found by evaluation.lemma_check (optional)
    check = os.path.join(ROOT, "data", "eval", "lemma_check.parquet")
    db.execute("CREATE TABLE form_of(a VARCHAR, b VARCHAR)")
    if os.path.exists(check):
        db.execute("INSERT INTO form_of SELECT lexeme_id, form_of FROM read_parquet('{}') WHERE verdict = 'form-of'".format(check))
    else:
        print("no {}: inflected forms listed as words are not marked (python3 -m evaluation.lemma_check --langs all)".format(os.path.relpath(check, ROOT)))
    # lemma and layer of every word, for the translations
    db.execute("CREATE TABLE word AS SELECT lexeme_id, lemma, {} AS r FROM {}".format(RANK.format("layer"), m("lexemes")))
    show = {"uzb": uzbek.from_model}

    for lang in langs:
        t0 = time.time()
        fold = lambda s: fold_key(s, lang)
        shown = show.get(lang, lambda s: s)
        cfg = get_script_config(lang)
        primary = str(cfg.primary)
        bridges = {}
        for s in cfg.available:
            if s != cfg.primary:
                try:
                    bridges[str(s)] = Transliterator(lang, s, cfg.primary)
                except ValueError:
                    pass
        like = "lexeme_id LIKE '{}:%'".format(lang)
        db.execute("CREATE OR REPLACE TABLE e AS SELECT lexeme_id, row_number() OVER (ORDER BY lexeme_id) AS id, {} AS r FROM {} WHERE {}".format(
            RANK.format("layer"), m("lexemes"), like))
        files, con, tagsets, stats = {}, {}, {}, {}
        for y in LAYERS:
            files[y] = os.path.join(tmp, "{}.lexicon.{}.sqlite".format(lang, y))
            if os.path.exists(files[y]):
                os.remove(files[y])
            con[y] = sqlite3.connect(files[y])
            con[y].executescript("PRAGMA page_size=4096; PRAGMA journal_mode=OFF; PRAGMA synchronous=OFF; PRAGMA cache_size=-100000;" + SCHEMA)
            tagsets[y] = {}

        def tagset(y, tags, upos):
            k = (tags, upos if tags else "")
            t = tagsets[y].get(k)
            if t is None:
                t = tagsets[y][k] = len(tagsets[y]) + 1
                con[y].execute("INSERT INTO tagset VALUES (?, ?, ?)", (t, "\t".join(tags), ud_features(tags, upos)))
            return t

        FORM = "INSERT OR IGNORE INTO form VALUES (?, ?, ?, ?)"
        upos_of = {}
        for (lid, i, r, lemma, cts, upos, n, freq, sp, uly, uey, of) in rows("""
                SELECT e.lexeme_id, e.id, e.r, l.lemma, l.cts, l.upos, l.n_sources, coalesce(round(f.freq), 0)::BIGINT, l.spellings, l.uly, l.uey,
                       (SELECT min(x.id) FROM form_of o JOIN e x ON x.lexeme_id = o.b WHERE o.a = e.lexeme_id)
                FROM e JOIN {} l USING (lexeme_id) LEFT JOIN {} f USING (lexeme_id) ORDER BY e.id""".format(m("lexemes"), m("lexeme_freq"))):
            y = tier(r)
            upos_of[i] = upos
            forms = [lemma] + [s["form"] for s in sp or [] if s["form"]] + [x for x in (uly, uey) if x]
            by_script = {s["script"]: s["form"] for s in sp or [] if s["form"]}
            if primary not in by_script:
                for s, form in by_script.items():      # known in another script only: show it in the main one
                    if s in bridges:
                        try:
                            lemma = bridges[s].transliterate(form)
                        except Exception:              # noqa: BLE001
                            break
                        forms.insert(0, lemma)
                        break
            else:
                own = [x["form"] for x in sp if x["form"] and x["script"] == primary]
                if fold(lemma) not in {fold(x) for x in own}:
                    lemma = own[0]
                if set(lemma) & set(" -"):              # sha-har: a dictionary's hyphenation of shahar
                    plain = fold(lemma).replace(" ", "").replace("-", "")
                    lemma = next((x for x in own if fold(x) == plain), lemma)
            lemma = shown(lemma)
            uniq = list(dict.fromkeys([lemma] + [shown(f) for f in forms]))
            key = fold(lemma)
            con[y].execute("INSERT INTO entry VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                           (i, key, lemma, cts, upos, n, freq, "\t".join(uniq) if len(uniq) > 1 else None, of))
            t = tagset(y, (), upos)
            for f in uniq + ([cts] if cts and cts.isascii() is False and lang == "kaa" else []):
                k = fold(f)
                if k:
                    con[y].execute(FORM, (k, i, t, None if k == f else f))
            if of:                                     # an inflected form listed as a word is also a form of its base
                con[y].execute(FORM, (key, of, t, None if key == lemma else lemma))
            stats[y, "entries"] = stats.get((y, "entries"), 0) + 1

        n = 0
        for i, form, tags, r in rows("""SELECT e.id, f.form, f.tags, greatest(e.r, {}) FROM {} f JOIN e USING (lexeme_id)
                                        WHERE f.kinds <> ['canonical'] AND f.{}""".format(RANK.format("f.layer"), m("forms"), like)):
            y = tier(r)
            tags = tuple(sorted(x for x in tags or [] if x and not x.startswith("freq=")))
            f = shown(form)
            k = fold(f)
            if k:
                con[y].execute(FORM, (k, i, tagset(y, tags, upos_of[i]), None if k == f else f))
                stats[y, "forms"] = stats.get((y, "forms"), 0) + 1
        # corpus words that suffix rules lead to an entry, where no form is listed
        listed = set()
        for y in LAYERS:
            listed.update(x[0] for x in con[y].execute("SELECT DISTINCT key FROM form"))
        for w, i, r in rows("""SELECT f.word, e.id, e.r FROM {} f JOIN e USING (lexeme_id)
                               WHERE f.lang = '{}' AND f.method NOT IN ('form', 'form-cts') AND f.n_candidates <= 3""".format(m("form_lemma"), lang)):
            k = fold(w)
            if k and k not in listed:
                con[tier(r)].execute("INSERT OR IGNORE INTO corpus VALUES (?, ?)", (k, i))
                stats[tier(r), "corpus"] = stats.get((tier(r), "corpus"), 0) + 1
        if a.previous:
            now = {}
            for y in LAYERS:
                for i, k, lemma, upos in con[y].execute("SELECT id, key, lemma, upos FROM entry"):
                    now[k, lemma, upos] = i, y
            for y in LAYERS:
                z = os.path.join(a.previous, "{}.lexicon.{}.zip".format(lang, y))
                if not os.path.exists(z):
                    print("not found: " + z)
                    continue
                with zipfile.ZipFile(z) as fz:
                    name = next(x for x in fz.namelist() if x.endswith(".sqlite"))
                    old_path = fz.extract(name, os.path.join(tmp, "previous"))
                old = sqlite3.connect(old_path)
                for w, k, lemma, upos in old.execute("SELECT c.key, e.key, e.lemma, e.upos FROM corpus c JOIN entry e ON e.id = c.entry"):
                    hit = now.get((k, lemma, upos))
                    if hit and w not in listed:
                        n = con[hit[1]].execute("INSERT OR IGNORE INTO corpus VALUES (?, ?)", (w, hit[0])).rowcount
                        stats[hit[1], "corpus"] = stats.get((hit[1], "corpus"), 0) + n
                old.close()
                os.remove(old_path)
        del listed
        # translations
        for inferred, sql in ((0, """SELECT e.id, o.lexeme_id, o.lemma, greatest(e.r, o.r, {r}), t.n_sources, t.evidence, NULL, NULL, NULL, NULL, NULL
                                     FROM {t} t JOIN e ON e.lexeme_id = t.{a} JOIN word o ON o.lexeme_id = t.{b}"""),
                              (1, """SELECT e.id, o.lexeme_id, o.lemma, e.r, 1, NULL, t.n_pivot_langs, t.n_concepts, t.cts_sim, t.accepted_by, t.conf
                                     FROM {t} t JOIN e ON e.lexeme_id = t.{a} JOIN word o ON o.lexeme_id = t.{b}
                                     WHERE t.accepted AND NOT coalesce(t.rolled_back, false)""")):
            for x, z in (("lexeme_a", "lexeme_b"), ("lexeme_b", "lexeme_a")):
                q = sql.format(r=RANK.format("t.layer"), t=m("translations_inferred" if inferred else "translations"), a=x, b=z)
                for i, other, word, r, n, ev, pv, nc, sim, by, known in rows(q):
                    if inferred:
                        s = sim or 0
                        conf = known if known is not None else 0.63 if by == "cognate" else INFERRED_CONF.get(
                            (min(pv or 0, 4), int((nc or 0) > 0), "similar" if s >= .75 else "mid" if s >= .5 else "different"), 0.3)
                    else:
                        conf = max((EVIDENCE_CONF.get(v, 0.5) for v in ev or []), default=0.5)
                    ol = other.split(":", 1)[0]
                    y = tier(r)
                    con[y].execute("""INSERT INTO tr VALUES (?, ?, ?, ?, ?, ?) ON CONFLICT DO UPDATE SET status = min(status, excluded.status),
                                      conf = max(conf, excluded.conf), nsrc = max(nsrc, excluded.nsrc)""",
                                   (i, ol, show.get(ol, lambda s: s)(word), inferred, round(conf, 2), n))
                    stats[y, "translations"] = stats.get((y, "translations"), 0) + 1
        # senses
        cid = {}
        for i, gl, ex, c, ili, wd, r, status in rows("""
                SELECT e.id, s.glosses, s.examples, s.concept_id, c.ili, c.wd_item, greatest(e.r, {}, coalesce({}, 0)), 0
                FROM {} s JOIN e USING (lexeme_id) LEFT JOIN {} c USING (concept_id) WHERE s.{like}
                UNION ALL SELECT e.id, NULL, NULL, l.concept_id, c.ili, c.wd_item, greatest(e.r, coalesce({}, 0)), 1
                FROM {} l JOIN e USING (lexeme_id) JOIN {} c USING (concept_id)
                WHERE l.accepted AND NOT coalesce(l.rolled_back, false) AND l.{like} ORDER BY 1, 8""".format(
                    RANK.format("s.layer"), RANK.format("c.layer"), m("senses"), m("concepts"), RANK.format("c.layer"),
                    m("concept_links"), m("concepts"), like=like)):
            y = tier(r)
            gloss = "; ".join(dict.fromkeys(g["text"].strip() for g in gl or [] if g["text"] and g["text"].strip())) or None
            if not gloss and not c:
                continue
            n = None
            if c:
                n = cid.setdefault(c, len(cid) + 1)
                con[y].execute("INSERT OR IGNORE INTO concept VALUES (?, ?, ?, NULL)", (n, ili or None, wd or None))
            con[y].execute("INSERT INTO sense VALUES (?, ?, ?, ?, ?)", (i, n, gloss, "\t".join(x for x in (ex or [])[:3] if x) or None, status))
            stats[y, "senses"] = stats.get((y, "senses"), 0) + 1
        for c, text, r in rows("SELECT concept_id, arg_max(text, n_sources), min({}) FROM {} WHERE lang = 'en' GROUP BY 1".format(
                RANK.format("layer"), m("definitions"))):
            if c in cid:
                for y in LAYERS[LAYERS.index(tier(r)):]:
                    con[y].execute("UPDATE concept SET definition = ? WHERE id = ?", (text, cid[c]))
        # cognate sets with this language, with their Turkic members
        sets = {}
        db.execute("""CREATE OR REPLACE TABLE cs AS SELECT DISTINCT c.set_id, e.id, greatest(e.r, {}) AS r FROM {} c JOIN e USING (lexeme_id)""".format(
            RANK.format("c.layer"), m("cognates")))
        for s, i, r in rows("SELECT * FROM cs"):
            con[tier(r)].execute("INSERT OR IGNORE INTO cognate VALUES (?, ?)", (i, sets.setdefault(s, len(sets) + 1)))
        turkic = tuple(catalog) + ("chg", "trk-pro", "slr", "ybe", "cjs", "dlg", "kdr", "atv", "kim", "jct", "clw")
        for s, ol, f, r in rows("""SELECT DISTINCT c.set_id, c.lang, c.form, max(greatest({}, cs.r)) FROM {} c JOIN cs USING (set_id)
                                   WHERE c.lang IN {} AND coalesce(c.form, '') <> '' GROUP BY 1, 2, 3""".format(RANK.format("c.layer"), m("cognates"), turkic)):
            con[tier(r)].execute("INSERT OR IGNORE INTO cognate_member VALUES (?, ?, ?)", (sets[s], ol, show.get(ol, lambda x: x)(f)))

        for y in LAYERS:
            c = con[y]
            ne = c.execute("SELECT count(*) FROM entry").fetchone()[0]
            c.executemany("INSERT INTO meta VALUES (?, ?)", [
                ("lang", lang), ("layer_" + y, LICENCE[y][0]), ("version", a.version), ("key_version", str(KEY_VERSION)), ("entries", str(ne))])
            c.commit()
            c.executescript(INDEXES + "ANALYZE; VACUUM;")
            c.close()
            name = "{}.lexicon.{}.zip".format(lang, y)
            readme = ("TurkicLex {v}: word look-up for {n} ({l}), layer '{y}'\nLicence: {c}\n\nMade for the TurkicNLP toolkit "
                      "(turkicnlp.download('{l}', processors=['lexicon'])).\nSource, full graph and list of the resources it is built "
                      "from: https://github.com/turkic-nlp/turkic-lex\n").format(v=a.version, n=catalog[lang]["name"], l=lang, y=y, c=LICENCE[y][0])
            z0 = os.path.join(tmp, name)
            with zipfile.ZipFile(z0, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as z:
                z.write(files[y], os.path.basename(files[y]))
                for arc, data in (("README.{}.txt".format(y), readme),
                                  ("LICENSE.{}.txt".format(y), open(os.path.join(ROOT, "..", "LICENSES", LICENCE[y][1]), encoding="utf-8").read())):
                    z.writestr(zipfile.ZipInfo(arc, (2026, 1, 1, 0, 0, 0)), data)
            stats[y, "sqlite_mb"] = round(os.path.getsize(files[y]) / 1e6, 1)
            stats[y, "zip_mb"] = round(os.path.getsize(z0) / 1e6, 1)
            with open(z0, "rb") as src, open(os.path.join(a.out, name), "wb") as dst:
                h = hashlib.sha256()
                for block in iter(lambda: src.read(1 << 20), b""):
                    h.update(block)
                    dst.write(block)
            stats[y, "sha256"] = h.hexdigest()
            os.remove(z0)
            os.remove(files[y])
        with open(os.path.join(a.out, "_{}.json".format(lang)), "w") as fh:
            json.dump({y: {k: v for (yy, k), v in stats.items() if yy == y} for y in LAYERS}, fh)
        print(lang, round(time.time() - t0), "s", {y: (stats.get((y, "entries"), 0), stats[y, "zip_mb"]) for y in LAYERS}, flush=True)

    # catalog, table and checksums over every language that is there
    cat, table, sums = {}, [], []
    for lang in catalog:
        p = os.path.join(a.out, "_{}.json".format(lang))
        if not os.path.exists(p):
            continue
        s = json.load(open(p))
        info = {}
        for y in LAYERS:
            name = "{}.lexicon.{}.zip".format(lang, y)
            info[y] = {"url": URL.format(tag=tag, name=name), "sha256": s[y]["sha256"], "license": LICENCE[y][0],
                       "entries": s[y].get("entries", 0), "size_mb": s[y]["zip_mb"]}
            table.append([lang, catalog[lang]["name"], y] + [s[y].get(k, 0) for k in ("entries", "forms", "corpus", "translations", "senses", "sqlite_mb", "zip_mb")])
            sums.append("{}  {}".format(s[y]["sha256"], name))
        cat[lang] = {"type": "turkiclex", "version": a.version, "source": "https://github.com/turkic-nlp/turkic-lex", "layers": info}
    json.dump(cat, open(os.path.join(a.out, "catalog.json"), "w"), indent=2)
    with open(os.path.join(a.out, "stats.csv"), "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["lang", "name", "layer", "entries", "forms", "corpus_words", "translations", "senses", "sqlite_mb", "zip_mb"])
        w.writerows(table)
    open(os.path.join(a.out, "SHA256SUMS"), "w").write("\n".join(sums) + "\n")
    if a.catalog:
        for lang, info in cat.items():
            catalog[lang]["lexicon"] = info
        path = os.path.join(a.toolkit, "turkicnlp", "resources", "catalog.json")
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(catalog, fh, indent=2, ensure_ascii=False)
            fh.write("\n")
        print("catalog written:", path)


if __name__ == "__main__":
    main()
