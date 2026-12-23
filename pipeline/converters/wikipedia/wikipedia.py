"""Turkic Wikipedias -> redirects, glosses, link graph, categories.

    python3 -m converters.wikipedia.wikipedia                 # all 18 Turkic Wikipedias
    python3 -m converters.wikipedia.wikipedia --wiki kkwiki   # one
    python3 -m converters.wikipedia.wikipedia --no-links      # skip the (large) link graph

Input:  data/raw/wikipedia/<wiki>/<wiki>-latest-{page,page_props,redirect,linktarget,pagelinks,
        categorylinks}.sql.gz and -pages-articles-multistream.xml.bz2
Output: data/interim/wikipedia/                                         layer core (CC BY-SA 4.0)
  entities      kind 'redirect': every redirect to an article with a Wikidata item becomes an
                alternative name of that item (BabelNet's WIKIRED, ~13% of its Turkic senses);
                kind 'title' for articles without a Wikidata item (wd_item empty, site = wiki:page id)
  descriptions  the first sentence of each article (BabelNet's Wikipedia glosses), lang = wiki language
  relations     article -> article links between items, src_id/tgt_id 'wd:Q..', relation 'wikilink:<wiki>'
                (BabelNet's relations are ~99% Wikipedia links); links via redirects are resolved
  statements    article categories: prop 'category:<wiki>', value = category title

Article titles themselves are already in the Wikidata slice (sitelinks), so they are not repeated here.
"""
import argparse
import bz2
import html
import os
import re
import sys
import time
import xml.etree.ElementTree as ET

from ..common.io import Output, raw_path
from ..common.langs import site_lang
from ..common.sqldump import sql_rows, int_rows, first_last_int_rows, title
from ..common.text import script_of, normalize

WIKIS = ["trwiki", "ttwiki", "uzwiki", "azwiki", "azbwiki", "kkwiki", "bawiki", "kaawiki", "cvwiki", "kywiki",
         "crhwiki", "sahwiki", "tkwiki", "ugwiki", "krcwiki", "tyvwiki", "gagwiki", "altwiki"]
NS = "{http://www.mediawiki.org/xml/export-0.11/}"


def f(wiki, table):
    return raw_path("wikipedia", wiki, "{}-latest-{}".format(wiki, table))


# ---------------------------------------------------------------- lead sentence
_COMMENT = re.compile(r"<!--.*?-->", re.S)
_REF = re.compile(r"<ref[^>]*/>|<ref[^>]*>.*?</ref>", re.S | re.I)
_TAG = re.compile(r"<[^>]+>")
_TEMPLATE = re.compile(r"\{\{[^{}]*\}\}")
_TABLE = re.compile(r"\{\|.*?\|\}", re.S)
_NSLINK = re.compile(r"\[\[[^\[\]|]*:[^\[\]]*\]\]")           # [[File:..]], [[Category:..]], [[Файл:..]]
_LINK = re.compile(r"\[\[(?:[^\[\]|]*\|)?([^\[\]]*)\]\]")
_EXT = re.compile(r"\[https?://\S+\s*([^\]]*)\]")
_SENT = re.compile(r"(.{25,}?[.!?։።।؟])(?:\s|$)")


def lead_sentence(wikitext):
    t = wikitext[:20000]
    t = _COMMENT.sub("", t)
    t = _REF.sub("", t)
    for _ in range(6):                       # nested templates, innermost first
        t2 = _TEMPLATE.sub("", t)
        if t2 == t:
            break
        t = t2
    t = _TABLE.sub("", t)
    for _ in range(3):
        t = _NSLINK.sub("", t)
    t = _LINK.sub(r"\1", t)
    t = _EXT.sub(r"\1", t)
    t = _TAG.sub("", t).replace("'''", "").replace("''", "")
    for para in t.split("\n"):
        p = para.strip()
        if len(p) < 25 or p[0] in "*#:;|!={}<[_" or p.startswith("__"):
            continue
        p = re.sub(r"\(\s*[,;]?\s*\)", "", html.unescape(p))
        p = re.sub(r"\s+", " ", p).strip()
        m = _SENT.match(p)
        s = m.group(1) if m else p
        return s[:400]
    return ""


# ---------------------------------------------------------------- one wiki
def convert_wiki(out, wiki, links=True):
    if not os.path.exists(f(wiki, "page.sql.gz")):
        out.note("{}: dump not found".format(wiki))
        return
    lang = site_lang(wiki)
    t0 = time.time()
    # pages: ns 0 articles and redirects, ns 14 categories
    art_id = {}         # title -> page id (ns 0, incl. redirects)
    is_redirect = set()
    for r in sql_rows(f(wiki, "page.sql.gz")):
        if len(r) < 4 or r[1] != 0:
            continue
        art_id[title(r[2])] = r[0]
        if r[3] == 1:
            is_redirect.add(r[0])
    out.input(f(wiki, "page.sql.gz"))
    qid = {}            # page id -> Q-number (int)
    for r in sql_rows(f(wiki, "page_props.sql.gz")):
        if len(r) >= 3 and r[1] == b"wikibase_item" and isinstance(r[2], bytes) and r[2][:1] == b"Q":
            try:
                qid[r[0]] = int(r[2][1:])
            except ValueError:
                pass
    # redirects: redirect page id -> target article id
    target = {}
    redirect_title = {}
    id_title = None
    for r in sql_rows(f(wiki, "redirect.sql.gz")):
        if len(r) >= 3 and r[1] == 0 and r[0] in is_redirect and not r[3]:
            t = art_id.get(title(r[2]))
            if t is not None:
                target[r[0]] = t
    if target:
        id_title = {v: k for k, v in art_id.items() if v in target}
    n_red = 0
    for rid, tid in target.items():
        q = qid.get(tid)
        name = id_title.get(rid, "")
        if not q or not name:
            continue
        out.add("entities", {"wd_item": "Q{}".format(q), "lang": lang, "script": script_of(name), "name": name,
                             "name_norm": normalize(name, lang), "kind": "redirect", "site": wiki, "quality": "bronze"})
        n_red += 1
    n_noq = 0
    for name, pid in art_id.items():
        if pid not in is_redirect and pid not in qid:
            out.add("entities", {"wd_item": "", "lang": lang, "script": script_of(name), "name": name,
                                 "name_norm": normalize(name, lang), "kind": "title",
                                 "site": "{}:{}".format(wiki, pid), "quality": "bronze"})
            n_noq += 1

    def resolve(pid):
        return qid.get(target.get(pid, pid))

    # link targets: lt_id -> Q (ns 0) or category title (ns 14)
    lt_q, lt_cat = {}, {}
    if os.path.exists(f(wiki, "linktarget.sql.gz")):
        for r in sql_rows(f(wiki, "linktarget.sql.gz")):
            if len(r) < 3:
                continue
            if r[1] == 0:
                pid = art_id.get(title(r[2]))
                q = resolve(pid) if pid is not None else None
                if q:
                    lt_q[r[0]] = q
            elif r[1] == 14:
                lt_cat[r[0]] = title(r[2])
    del art_id
    n_links = 0
    if links and os.path.exists(f(wiki, "pagelinks.sql.gz")):
        for pl_from, ns_from, lt in int_rows(f(wiki, "pagelinks.sql.gz"), 3):
            if ns_from != 0 or pl_from in is_redirect:
                continue
            a, b = qid.get(pl_from), lt_q.get(lt)
            if a and b and a != b:
                out.add("relations", {"src_id": "wd:Q{}".format(a), "relation": "wikilink:" + wiki,
                                      "tgt_id": "wd:Q{}".format(b)})
                n_links += 1
    n_cat = 0
    if os.path.exists(f(wiki, "categorylinks.sql.gz")):
        for cl_from, cl_type, lt in first_last_int_rows(f(wiki, "categorylinks.sql.gz")):
            if cl_type != "page":
                continue
            q, cat = qid.get(cl_from), lt_cat.get(lt)
            if q and cat:
                out.add("statements", {"wd_item": "Q{}".format(q), "prop": "category:" + wiki, "value": cat})
                n_cat += 1
    # first sentences
    n_gloss = 0
    xml_path = f(wiki, "pages-articles-multistream.xml.bz2")
    if os.path.exists(xml_path):
        out.input(xml_path)
        with bz2.open(xml_path, "rb") as fh:
            pid = ns = None
            for ev, el in ET.iterparse(fh, events=("end",)):
                tag = el.tag
                if tag == NS + "ns":
                    ns = el.text
                elif tag == NS + "id" and pid is None:
                    pid = int(el.text)
                elif tag == NS + "page":
                    q = qid.get(pid)
                    if ns == "0" and q and pid not in is_redirect:
                        rev = el.find(NS + "revision")
                        txt = rev.find(NS + "text").text if rev is not None else None
                        s = lead_sentence(txt or "")
                        if s:
                            out.add("descriptions", {"wd_item": "Q{}".format(q), "lang": lang,
                                                     "script": script_of(s), "text": s})
                            n_gloss += 1
                    pid = ns = None
                    el.clear()
    out.note("{}: {:,} items, {:,} redirects -> items, {:,} articles without item, {:,} links, {:,} category "
             "memberships, {:,} first-sentence glosses ({:.1f} min)".format(
                 wiki, len(qid), n_red, n_noq, n_links, n_cat, n_gloss, (time.time() - t0) / 60))
    print("  {} done in {:.1f} min".format(wiki, (time.time() - t0) / 60), file=sys.stderr, flush=True)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--wiki", default="all", help="comma-separated, e.g. kkwiki,ttwiki (default all 18)")
    ap.add_argument("--no-links", action="store_true", help="skip the page-link graph")
    a = ap.parse_args(argv)
    todo = WIKIS if a.wiki == "all" else a.wiki.split(",")
    desc = ("Turkic Wikipedias ({} wikis): redirects, first-sentence glosses, article links, categories. "
            "CC BY-SA 4.0.".format(len(todo)))
    with Output("wikipedia", layer="core", description=desc) as out:
        for w in todo:
            convert_wiki(out, w, links=not a.no_links)


if __name__ == "__main__":
    sys.exit(main())
