"""Build the web pages behind https://w3id.org/turkiclex/ (needs rdflib).

    python3 build_site.py turkiclex.ttl <release>/metadata/void.ttl <clone of turkic-nlp.github.io>/turkic-lex

Writes ns/ (vocabulary as HTML, Turtle, JSON-LD and RDF/XML) and void.ttl. index.html, resource/index.html and style.css are written by hand.
The pages are in the repository turkic-nlp/turkic-nlp.github.io, folder turkic-lex.
"""
import html
import os
import re
import sys

from rdflib import DCTERMS, OWL, RDF, RDFS, SKOS, Graph, URIRef

NS = "https://w3id.org/turkiclex/ns#"


def main(ttl, void, out):
    os.makedirs(os.path.join(out, "ns"), exist_ok=True)
    text = open(ttl, encoding="utf-8").read()
    g = Graph().parse(data=text, format="turtle")
    open(os.path.join(out, "ns", "turkiclex.ttl"), "w", encoding="utf-8").write(text)
    g.serialize(os.path.join(out, "ns", "turkiclex.jsonld"), format="json-ld", auto_compact=True, encoding="utf-8")
    g.serialize(os.path.join(out, "ns", "turkiclex.rdf"), format="pretty-xml", encoding="utf-8")
    onto = URIRef(NS)
    esc = lambda x: html.escape(str(x or ""))

    def short(x):
        if str(x).startswith(NS):
            t = str(x)[len(NS):]
            return '<a href="#{0}">tlx:{0}</a>'.format(esc(t))
        return '<a href="{}">{}</a>'.format(esc(x), esc(g.namespace_manager.normalizeUri(x)))

    groups = (("Classes", OWL.Class), ("Object properties", OWL.ObjectProperty), ("Data properties", OWL.DatatypeProperty), ("Concepts", SKOS.Concept))
    toc, body = [], []
    for title, kind in groups:
        terms = sorted(t for t in g.subjects(RDF.type, kind) if str(t).startswith(NS))
        toc.append("<li>{}: {}</li>".format(title, ", ".join('<a href="#{0}">{0}</a>'.format(esc(str(t)[len(NS):])) for t in terms)))
        body.append("<h2>{}</h2>".format(title))
        for t in terms:
            name = esc(str(t)[len(NS):])
            rows = [("Identifier", "<code>{}</code>".format(esc(t))), ("Label", esc(g.value(t, RDFS.label)))]
            for label, p in (("Subclass of", RDFS.subClassOf), ("Subproperty of", RDFS.subPropertyOf), ("Domain", RDFS.domain), ("Range", RDFS.range)):
                v = sorted(g.objects(t, p))
                if v:
                    rows.append((label, ", ".join(map(short, v))))
            if g.value(t, RDFS.comment):
                rows.append(("Definition", esc(g.value(t, RDFS.comment))))
            body.append('<section id="{0}"><h3>tlx:{0}</h3><dl>{1}</dl></section>'.format(name, "".join("<dt>{}</dt><dd>{}</dd>".format(*r) for r in rows)))
    page = """<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>TurkicLex vocabulary</title>
  <meta name="description" content="The vocabulary (tlx:) of the TurkicLex knowledge graph." />
  <link rel="preconnect" href="https://fonts.googleapis.com" />
  <link rel="preconnect" href="https://fonts.gstatic.com" crossorigin />
  <link href="https://fonts.googleapis.com/css2?family=Space+Grotesk:wght@400;600;700&family=Spectral:wght@400;600&display=swap" rel="stylesheet" />
  <link rel="stylesheet" href="/assets/site.css" />
  <link rel="stylesheet" href="/turkic-lex/style.css" />
  <link rel="canonical" href="https://turkic-nlp.github.io/turkic-lex/ns/" />
  <link rel="alternate" type="text/turtle" href="turkiclex.ttl" />
  <link rel="alternate" type="application/ld+json" href="turkiclex.jsonld" />
  <link rel="alternate" type="application/rdf+xml" href="turkiclex.rdf" />
</head>
<body>
  <div class="page">
    <nav class="nav">
      <a class="brand" href="/">
        <img src="/images/cover.png" alt="Turkic NLP" />
        Turkic NLP
      </a>
      <div class="nav-links">
        <a href="/toolkit/">Toolkit</a>
        <a href="/turkic-lex/">TurkicLex</a>
        <a href="/textbook/">Book</a>
        <a href="https://github.com/turkic-nlp/turkic-lex" target="_blank" rel="noopener">GitHub</a>
      </div>
    </nav>
    <main class="section lex">
<h1>TurkicLex vocabulary</h1>
<p>{desc}</p>
<dl><dt>Namespace</dt><dd><code>{ns}</code></dd><dt>Prefix</dt><dd><code>tlx:</code></dd><dt>Version</dt><dd>{version}</dd>
<dt>Creator</dt><dd>{creator}</dd><dt>Licence</dt><dd><a href="{lic}">CC BY-SA 4.0</a></dd>
<dt>Formats</dt><dd><a href="turkiclex.ttl">Turtle</a>, <a href="turkiclex.jsonld">JSON-LD</a>, <a href="turkiclex.rdf">RDF/XML</a></dd></dl>
<ul>{toc}</ul>
{body}
    </main>
    <footer class="footer">
      <div>© 2026 Sherzod Hakimov · Open part of the data CC BY-SA 4.0</div>
      <div class="footer-links">
        <a href="/">Home</a>
        <a href="/turkic-lex/">TurkicLex</a>
        <a href="https://github.com/turkic-nlp/turkic-lex" target="_blank" rel="noopener">GitHub</a>
        <a href="https://doi.org/10.5281/zenodo.25563645" target="_blank" rel="noopener">Zenodo</a>
      </div>
    </footer>
  </div>
</body>
</html>
""".format(desc=esc(g.value(onto, DCTERMS.description)), ns=NS, version=esc(g.value(onto, OWL.versionInfo)), creator=esc(g.value(onto, DCTERMS.creator)),
           lic=esc(g.value(onto, DCTERMS.license)), toc="".join(toc), body="\n".join(body))
    open(os.path.join(out, "ns", "index.html"), "w", encoding="utf-8").write(page)
    # The data files are on Zenodo and not next to this copy, so the relative void:dataDump links are left out.
    v = re.sub(r";\s*void:dataDump\s+[^;.]*?(?:<[^>]*>\s*,?\s*)+\.", ".", open(void, encoding="utf-8").read())
    v = v.replace("foaf:homepage <https://github.com/turkic-nlp> ;", "foaf:homepage <https://github.com/turkic-nlp/turkic-lex> ;\n    dcat:landingPage <https://doi.org/10.5281/zenodo.25563645> ;")
    n = len(Graph().parse(data=v, format="turtle"))
    assert "dataDump" not in v and "landingPage" in v
    open(os.path.join(out, "void.ttl"), "w", encoding="utf-8").write(v)
    print(len(g), "triples in the vocabulary,", n, "in void.ttl")


if __name__ == "__main__":
    main(*sys.argv[1:])
