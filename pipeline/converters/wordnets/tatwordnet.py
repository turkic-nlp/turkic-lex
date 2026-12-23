"""TatWordNet (OntoLex Turtle) -> unified tables.

    python3 -m converters.wordnets.tatwordnet

Input:  data/raw/tatwordnet/tatwordnet.ttl.zip (120 MB Turtle, CC BY-SA 4.0)
Output: data/interim/tatwordnet/ entries, forms, senses, concepts, relations
Layer core, quality gold.

The file is regular (one subject block per resource, ' .' at the end), so a small block parser is enough
and no RDF library is needed:
  ontolex:LexicalEntry  -> entries (+ canonical form)          original IRI kept in extra.iri
  ontolex:LexicalSense  -> senses; gloss = the synset's Russian prefLabel (RuThes concept name, gloss_lang ru),
                           ili from the synset's wn:ili
  ontolex:LexicalConcept-> concepts (synsets with an ILI) and relations (wn:hypernym, wn:domain_topic, ...)
"""
import io
import re
import sys
import zipfile

from ..common.io import Output, raw_path
from ..common.text import script_of, normalize

TOKEN = re.compile(r'<[^>]*>|"(?:[^"\\]|\\.)*"(?:@[\w-]+|\^\^\S+)?|[\[\];,.]|[^\s\[\];,"<>]+')
POS = {"lexinfo:noun": "NOUN", "lexinfo:verb": "VERB", "lexinfo:adjective": "ADJ", "lexinfo:adverb": "ADV",
       "wn:noun": "NOUN", "wn:verb": "VERB", "wn:adjective": "ADJ", "wn:adverb": "ADV"}
SKIP_REL = {"wn:partOfSpeech", "wn:ili"}


def blocks(fh):
    buf, depth = [], 0
    for line in fh:
        s = line.rstrip("\n")
        if not buf and (not s.strip() or s.lstrip().startswith("#") or s.startswith("@prefix")):
            continue
        buf.append(s)
        depth += s.count("[") - s.count("]")
        if depth <= 0 and s.rstrip().endswith("."):
            yield "\n".join(buf)
            buf, depth = [], 0


def parse_block(text):
    """-> (subject, {predicate: [objects]}) ; blank nodes become dicts."""
    toks = [t for t in TOKEN.findall(text)]
    pos = 0

    def obj():
        nonlocal pos
        t = toks[pos]
        if t == "[":
            pos += 1
            d = props("]")
            pos += 1
            return d
        pos += 1
        return t

    def props(end):
        nonlocal pos
        d = {}
        while pos < len(toks) and toks[pos] != end:
            pred = toks[pos]
            pos += 1
            vals = [obj()]
            while pos < len(toks) and toks[pos] == ",":
                pos += 1
                vals.append(obj())
            d.setdefault(pred, []).extend(vals)
            if pos < len(toks) and toks[pos] == ";":
                pos += 1
        return d

    subj = toks[0]
    pos = 1
    return subj, props(".")


def lit(v):
    """'"су"@tt' -> ('су', 'tt')"""
    if not isinstance(v, str) or not v.startswith('"'):
        return None, None
    m = re.match(r'"((?:[^"\\]|\\.)*)"(?:@([\w-]+))?', v)
    return (m.group(1).encode().decode("unicode_escape").encode("latin-1").decode("utf-8")
            if "\\" in m.group(1) else m.group(1)), m.group(2)


def iri(v):
    return v[1:-1] if isinstance(v, str) and v.startswith("<") else v


def main(argv=None):
    path = raw_path("tatwordnet", "tatwordnet.ttl.zip")
    entries, senses, synsets = {}, {}, {}
    with zipfile.ZipFile(path) as z:
        name = [n for n in z.namelist() if n.endswith(".ttl")][0]
        with io.TextIOWrapper(z.open(name), encoding="utf-8") as fh:
            for b in blocks(fh):
                try:
                    s, p = parse_block(b)
                except IndexError:
                    continue
                types = set(p.get("a", []))
                if "ontolex:LexicalEntry" in types:
                    entries[iri(s)] = p
                elif "ontolex:LexicalSense" in types:
                    senses[iri(s)] = p
                elif "ontolex:LexicalConcept" in types:
                    synsets[iri(s)] = p
    desc = "TatWordNet 1.1 (OntoLex/Turtle). CC BY-SA 4.0. Synsets derived from RuThes (RuWordNet) concepts."
    with Output("tatwordnet", layer="core", description=desc) as out:
        out.input(path)
        syn_info = {}
        for sid, p in synsets.items():
            ili = ""
            for v in p.get("wn:ili", []):
                ili = iri(v).rsplit("/", 1)[-1]
            ru = [lit(v)[0] for v in p.get("skos:prefLabel", []) if lit(v)[1] == "ru"]
            defs = [lit(v)[0] for v in p.get("skos:definition", []) if lit(v)[0]]
            syn_info[sid] = (ili, (defs[0] if defs else (ru[0] if ru else "")), "ru")
            if ili:
                out.add("concepts", {"concept_key": sid, "ili": ili, "source": "tatwordnet", "pwn30": "", "oewn": "",
                                     "wd_item": "", "definition_en": ""})
            for pred, vals in p.items():
                if pred.startswith("wn:") and pred not in SKIP_REL:
                    for v in vals:
                        if isinstance(v, str) and v.startswith("<"):
                            out.add("relations", {"src_id": sid, "relation": pred[3:], "tgt_id": iri(v)})
        for eid, p in entries.items():
            word = None
            for cf in p.get("ontolex:canonicalForm", []):
                if isinstance(cf, dict):
                    for v in cf.get("ontolex:writtenRep", []):
                        word = lit(v)[0]
            if not word:
                labels = [lit(v)[0] for v in p.get("rdfs:label", [])]
                word = labels[0] if labels else None
            if not word:
                out.drop("entry without written form")
                continue
            pos_v = (p.get("lexinfo:partOfSpeech") or p.get("wn:partOfSpeech") or [""])[0]
            upos = POS.get(pos_v, "X")
            script = script_of(word)
            mwe = "ontolex:MultiwordExpression" in p.get("a", [])
            out.add("entries", {"src_entry_id": eid, "lang": "tat", "script": script, "lemma": word,
                                "lemma_norm": normalize(word, "tat"), "upos": upos, "src_pos": pos_v,
                                "quality": "gold", "extra": {"iri": eid, "mwe": mwe} if mwe else {"iri": eid}})
            out.add("forms", {"src_entry_id": eid, "form": word, "script": script, "kind": "canonical"})
            for sv in p.get("ontolex:sense", []):
                sense_iri = iri(sv)
                sp = senses.get(sense_iri, {})
                syn = iri((sp.get("ontolex:reference") or p.get("ontolex:evokes") or [""])[0])
                ili, gloss, gl = syn_info.get(syn, ("", "", ""))
                out.add("senses", {"src_sense_id": sense_iri, "src_entry_id": eid, "gloss": gloss,
                                   "gloss_lang": gl if gloss else "", "ili": ili, "extra": {"synset": syn}})
        out.note("{:,} entries, {:,} senses, {:,} synsets ({:,} with ILI)".format(
            len(entries), len(senses), len(synsets), sum(1 for v in syn_info.values() if v[0])))


if __name__ == "__main__":
    sys.exit(main())
