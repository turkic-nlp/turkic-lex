"""Russian Wikipedia -> Russian names of Turkic-linked articles (titles + redirects) and title pairs.

    python3 -m converters.wikipedia.ruwiki

Input:  data/raw/wikipedia-ru/ruwiki/ruwiki-latest-{langlinks,page,page_props,redirect}.sql.gz
Output: data/interim/ruwiki/                                                  layer core (CC BY-SA 4.0)
  entities      Russian names of every article that has an interlanguage link to a Turkic Wikipedia:
                kind 'title' (the article title) and kind 'redirect' (every redirect to it = Russian synonyms,
                spelling variants, short forms), keyed by the article's Wikidata item
  translations  Russian title <-> Turkic article title from the interlanguage link (evidence 'ruwiki:langlink'),
                for articles WITHOUT a Wikidata item (those with an item are already paired through the Wikidata slice)

Memory: keeps only the ~1M Russian articles with a Turkic link (a few GB of RAM at most).
"""
import argparse
import os
import sys
import time

from ..common.io import Output, raw_path
from ..common.langs import WIKT, site_lang
from ..common.sqldump import sql_rows, title
from ..common.text import script_of, normalize

TURKIC_WIKIS = {"tr", "tt", "uz", "az", "azb", "kk", "ba", "kaa", "cv", "ky", "crh", "sah", "tk", "ug", "krc", "tyv",
                "gag", "alt", "kum", "kjh", "nog"}


def f(table):
    return raw_path("wikipedia-ru", "ruwiki", "ruwiki-latest-{}.sql.gz".format(table))


def main(argv=None):
    argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter).parse_args(argv)
    with Output("ruwiki", layer="core", description="Russian Wikipedia: Russian titles and redirects of articles "
                "linked to Turkic Wikipedias; title pairs for articles without a Wikidata item. CC BY-SA 4.0.") as out:
        for t in ("langlinks", "page", "page_props", "redirect"):
            if not os.path.exists(f(t)):
                return out.note("ruwiki-latest-{}.sql.gz not on disk".format(t))
            out.input(f(t))
        t0 = time.time()
        links = {}                                   # ru page id -> [(lang, title)]
        for r in sql_rows(f("langlinks")):
            if len(r) >= 3 and isinstance(r[1], bytes):
                wl = r[1].decode()
                if wl in TURKIC_WIKIS and r[2]:
                    links.setdefault(r[0], []).append((wl, title(r[2])))
        print("  langlinks: {:,} Russian pages with a Turkic link ({:.1f} min)".format(
            len(links), (time.time() - t0) / 60), file=sys.stderr, flush=True)
        qid = {}
        for r in sql_rows(f("page_props")):
            if len(r) >= 3 and r[0] in links and r[1] == b"wikibase_item" and isinstance(r[2], bytes):
                qid[r[0]] = r[2].decode()
        # page table: titles of linked articles; ids of all redirects (titles fetched in a second pass)
        art_title, title_id, redirects = {}, {}, set()
        for r in sql_rows(f("page")):
            if len(r) < 4 or r[1] != 0:
                continue
            if r[0] in links:
                t = title(r[2])
                art_title[r[0]] = t
                title_id[t] = r[0]
            elif r[3] == 1:
                redirects.add(r[0])
        red_target = {}                              # redirect page id -> article id
        for r in sql_rows(f("redirect")):
            if len(r) >= 3 and r[0] in redirects and r[1] == 0:
                tid = title_id.get(title(r[2]))
                if tid is not None:
                    red_target[r[0]] = tid
        del redirects, title_id
        red_title = {}
        for r in sql_rows(f("page")):
            if len(r) >= 4 and r[1] == 0 and r[0] in red_target:
                red_title[r[0]] = title(r[2])
        print("  pages read ({:.1f} min)".format((time.time() - t0) / 60), file=sys.stderr, flush=True)

        def entity(q, name, kind, pid):
            out.add("entities", {"wd_item": q, "lang": "ru", "script": script_of(name), "name": name,
                                 "name_norm": normalize(name, "ru"), "kind": kind, "site": "ruwiki:{}".format(pid),
                                 "quality": "silver" if kind == "title" else "bronze"})

        n_t = n_r = n_p = 0
        for pid, t in art_title.items():
            q = qid.get(pid, "")
            entity(q, t, "title", pid)
            n_t += 1
            if not q:
                for wl, tt in links.get(pid, []):
                    lang = site_lang(wl + "wiki") or WIKT.get(wl)
                    if lang:
                        out.add("translations", {"src_lang": "ru", "src_lemma": t, "tgt_lang": lang, "tgt_lemma": tt,
                                                 "relation": "equivalent", "direction": "both",
                                                 "evidence": "ruwiki:langlink"})
                        n_p += 1
        for rid, tid in red_target.items():
            name = red_title.get(rid)
            if name and tid in art_title:
                entity(qid.get(tid, ""), name, "redirect", tid)
                n_r += 1
        out.note("{:,} Russian articles linked to Turkic Wikipedias ({:,} with a Wikidata item), {:,} redirects to them, "
                 "{:,} title pairs for articles without an item ({:.1f} min)".format(
                     n_t, len(qid), n_r, n_p, (time.time() - t0) / 60))


if __name__ == "__main__":
    sys.exit(main())
