"""Wikidata Lexemes -> unified tables.

    python3 -m converters.wikidata.lexemes

Input:  data/raw/wikidata-lexemes/latest-lexemes.json.bz2
Output: data/interim/wikidata-lexemes/ entries, forms, senses, translations
Layer cc0.

A lexeme is Turkic when one of its lemma language codes maps to a language in config/languages.json
(kk, kk-latn, uz-cyrl, tt ...); no item->language table is needed.
  entries       one per lexeme (src_entry_id = L-id), canonical lemma in the language's default script
  forms         every lemma variant (script variants -> kind variant) and every form representation
                (kind inflected, tags = Wikidata grammatical-feature QIDs, mapped to UniMorph in stage 3)
  senses        one per sense; gloss in English if present, else the lexeme's language, else any;
                all glosses in `extra`; P5137 (item for this sense) -> wd_item
  translations  P5972 (translation) in either direction between a Turkic sense and any other sense.
                Two passes: pass 1 reads Turkic lexemes and the sense ids they point to; pass 2 resolves
                those ids (any language) and also catches non-Turkic senses that point to Turkic ones.
"""
import argparse
import bz2
import re
import sys
import time

from ..common.io import Output, raw_path, loads, progress
from ..common.langs import BY_CODE, WIKT, TURKIC, from_wiki_code
from ..common.pos import WIKIDATA
from ..common.text import script_of, normalize

SRC = "wikidata-lexemes"
PATH = raw_path(SRC, "latest-lexemes.json.bz2")


LIMIT = 0   # input lines per pass (test runs)


def lexeme_lines(prefilter=None):
    with bz2.open(PATH, "rb") as f:
        for i, line in enumerate(f):
            if LIMIT and i >= LIMIT:
                break
            line = line.strip()
            if len(line) < 3:
                continue
            if prefilter is not None and not prefilter(line):
                continue
            if line.endswith(b","):
                line = line[:-1]
            yield line


def lemma_langs(lex):
    """[(iso, script, value, code)] for Turkic lemma keys."""
    out = []
    for code, v in (lex.get("lemmas") or {}).items():
        lang, script = from_wiki_code(code)
        if lang in TURKIC:
            out.append((lang, script or script_of(v["value"]), v["value"], code))
    return out


def any_lemma(lex):
    for code, v in (lex.get("lemmas") or {}).items():
        lang, _ = from_wiki_code(code)
        return (lang if lang and lang != "mul" else code.split("-")[0]), v["value"]
    return "", ""


def sense_targets(sense, prop):
    out = []
    for st in (sense.get("claims") or {}).get(prop, []):
        dv = (st.get("mainsnak") or {}).get("datavalue") or {}
        v = dv.get("value")
        if isinstance(v, dict) and v.get("id"):
            out.append(v["id"])
    return out


def main(argv=None):
    global LIMIT
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--limit", type=int, default=0, help="read only the first N dump lines in each pass (test)")
    LIMIT = ap.parse_args(argv).limit
    codes = sorted({c for c, iso in WIKT.items() if iso in TURKIC}, key=len, reverse=True)
    rx = re.compile(rb'"language":\s*"(?:' + b"|".join(re.escape(c.encode()) for c in codes) + rb')(?:-[a-z]+)?"')
    desc = "Wikidata Lexemes (dump latest-lexemes.json.bz2). CC0."
    with Output(SRC, layer="cc0", description=desc) as out:
        out.input(PATH)
        if LIMIT:
            out.note("TEST RUN: only the first {:,} dump lines per pass (--limit)".format(LIMIT))
        t0 = time.time()
        turkic_sense = {}   # sense id -> (lang, lemma, upos)
        wanted = {}         # target sense id -> list of (turkic sense id)
        n = 0
        # ---- pass 1: Turkic lexemes
        for line in lexeme_lines(rx.search):
            n += 1
            progress(n, 50000, "candidate lexemes (pass 1)", t0)
            try:
                lex = loads(line)
            except ValueError:
                out.drop("unparseable line")
                continue
            ll = lemma_langs(lex)
            if not ll:
                continue
            lang = ll[0][0]
            default = (BY_CODE.get(lang) or {}).get("default_script")
            ll.sort(key=lambda x: (x[1] != default, x[3]))
            _, script, lemma, _ = ll[0]
            cat = lex.get("lexicalCategory") or ""
            upos = WIKIDATA.get(cat, "X")
            lid = lex["id"]
            out.add("entries", {"src_entry_id": lid, "lang": lang, "script": script, "lemma": lemma,
                                "lemma_norm": normalize(lemma, lang), "upos": upos, "src_pos": cat,
                                "quality": "silver", "extra": {"language_item": lex.get("language", "")}})
            out.add("forms", {"src_entry_id": lid, "form": lemma, "script": script, "kind": "canonical"})
            seen = {lemma}
            for _, sc, val, code in ll[1:]:
                if val not in seen:
                    seen.add(val)
                    out.add("forms", {"src_entry_id": lid, "form": val, "script": sc, "kind": "variant",
                                      "extra": {"code": code}})
            for fm in lex.get("forms") or []:
                feats = fm.get("grammaticalFeatures") or []
                for code, rep in (fm.get("representations") or {}).items():
                    val = rep.get("value", "")
                    if not val:
                        continue
                    _, sc = from_wiki_code(code)
                    out.add("forms", {"src_entry_id": lid, "form": val, "script": sc or script_of(val),
                                      "kind": "inflected", "tags": feats, "extra": {"form_id": fm.get("id"), "code": code}})
            for s in lex.get("senses") or []:
                gl = {k: v.get("value", "") for k, v in (s.get("glosses") or {}).items()}
                pref = [k for k in ("en", ll[0][3], ll[0][3].split("-")[0]) if gl.get(k)]
                gk = pref[0] if pref else (next(iter(gl)) if gl else "")
                items = sense_targets(s, "P5137")
                out.add("senses", {"src_sense_id": s["id"], "src_entry_id": lid, "gloss": gl.get(gk, ""),
                                   "gloss_lang": gk, "wd_item": items[0] if items else "",
                                   "extra": {"glosses": gl} if len(gl) > 1 else ""})
                turkic_sense[s["id"]] = (lang, lemma, upos)
                for t in sense_targets(s, "P5972"):
                    wanted.setdefault(t, []).append(s["id"])
        out.note("pass 1: {:,} candidate lexemes, {:,} Turkic senses, {:,} translation targets".format(
            n, len(turkic_sense), len(wanted)))
        # ---- pass 2: resolve targets, and catch reverse links
        t1 = time.time()
        pairs = set()
        wanted_lex = {sid.split("-")[0] for sid in wanted}
        idrx = re.compile(rb'"id":\s*"(L\d+)"')
        n2 = 0
        for line in lexeme_lines():
            n2 += 1
            progress(n2, 200000, "lexemes (pass 2)", t1)
            if b"P5972" not in line:
                m = idrx.search(line)
                if not m or m.group(1).decode() not in wanted_lex:
                    continue
            try:
                lex = loads(line)
            except ValueError:
                continue
            tlang, tlemma = any_lemma(lex)
            tupos = WIKIDATA.get(lex.get("lexicalCategory") or "", "X")
            for s in lex.get("senses") or []:
                sid = s["id"]
                for src in wanted.get(sid, []):
                    pairs.add((src, sid, tlang, tlemma, tupos))
                if sid in turkic_sense:
                    continue
                for t in sense_targets(s, "P5972"):
                    if t in turkic_sense:
                        pairs.add((t, sid, tlang, tlemma, tupos))
        for src, tsid, tlang, tlemma, tupos in sorted(pairs):
            slang, slemma, supos = turkic_sense[src]
            if slang == tlang and slemma == tlemma:
                continue
            out.add("translations", {"src_lang": slang, "src_lemma": slemma, "src_upos": supos, "src_sense_id": src,
                                     "tgt_lang": tlang, "tgt_lemma": tlemma, "tgt_upos": tupos, "tgt_sense_id": tsid,
                                     "relation": "equivalent", "direction": "both", "evidence": "P5972"})
        out.note("pass 2: {:,} lexemes read, {:,} translation pairs".format(n2, len(pairs)))


if __name__ == "__main__":
    sys.exit(main())
