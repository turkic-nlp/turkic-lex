# Register https://w3id.org/turkiclex/

One registration covers everything: the vocabulary (`ns#`), the dataset and the identifiers of all entries, concepts, links and cognate sets.
The name `turkiclex` was free in the W3ID repository on 24 December 2026.

## 1. Put the pages online (they must work before the pull request)

```sh
cd ~/Work/Projects/turkic-lex
cp -R ~/Work/Projects/turkic-nlp/turkic-lex/w3id/1_turkic-lex_repository/ .
git status      # new: docs/index.html, style.css, void.ttl, .nojekyll, ns/, resource/, pipeline/ontology/build_site.py; changed: pipeline/ontology/turkiclex.ttl
```

Commit and push. Then on GitHub: turkic-lex > Settings > Pages > Source "Deploy from a branch", branch `main`, folder `/docs`. After a few minutes, check:

```sh
curl -sI https://turkic-nlp.github.io/turkic-lex/ns/turkiclex.ttl | grep -iE "^HTTP|content-type"     # 200 and text/turtle
curl -sI "https://turkic-nlp.github.io/turkic-lex/resource/?id=tuk/entry/suw_NOUN" | head -1           # 200
```

## 2. Pull request to W3ID

First replace `YOUR-GITHUB-USERNAME` in `.htaccess` and `README.md` (both in `2_w3id_pull_request/ids/turkiclex/`). Fork https://github.com/perma-id/w3id.org on GitHub, then:

```sh
git clone --depth 1 https://github.com/YOUR-GITHUB-USERNAME/w3id.org.git && cd w3id.org
git checkout -b turkiclex
cp -R ~/Work/Projects/turkic-nlp/turkic-lex/w3id/2_w3id_pull_request/ids/turkiclex ids/
(cd tools/check && npm ci) && node tools/check/bin/w3id-check.js ids/turkiclex     # optional, needs Node
git add ids/turkiclex && git commit -m "turkiclex: add redirects for vocabulary and data" && git push -u origin turkiclex
```

Open the pull request with the title "turkiclex: add redirects for vocabulary and data" and this text:

> Adds permanent identifiers for TurkicLex, an open lexical knowledge graph for the Turkic languages (University of Potsdam).
> `ns` serves the vocabulary (HTML, Turtle, JSON-LD, RDF/XML), the root and `dataset` the dataset description, and the other paths a page about the single identifier. The targets are on GitHub Pages: https://turkic-nlp.github.io/turkic-lex/

## 3. After the merge

```sh
curl -sIL -H "Accept: text/turtle" https://w3id.org/turkiclex/ns
curl -sIL https://w3id.org/turkiclex/tuk/entry/suw_NOUN
```

Then remove the note "Not yet resolvable" from `docs/DATA.md` and the point "Identifiers" from the Limitations of the paper.

## Later releases

After a change of the vocabulary or of `void.ttl`: `python3 pipeline/ontology/build_site.py pipeline/ontology/turkiclex.ttl data/<release>/metadata/void.ttl docs/` (needs `rdflib`).
