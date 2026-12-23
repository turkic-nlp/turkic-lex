# TurkicLex

TurkicLex is an open lexical knowledge graph of the Turkic languages. It covers 1.90 million words in 33 Turkic language varieties. Each word has:

- its spellings in every script, plus a Common Turkic Alphabet form;
- its inflected forms;
- its senses and concepts;
- its translations into the other Turkic languages and into English, Russian, German and French;
- its cognates.

Concepts and named entities are linked to WordNet (ILI), Wikidata, GeoNames and Concepticon. The data uses [OntoLex-Lemon](https://www.w3.org/2016/05/ontolex/) and comes as gzipped N-Quads: 234 million triples.

![One word in TurkicLex: Turkmen suw 'water'](docs/figures/example-su-water.svg)

## Quick start

```bash
git clone <this repository> turkiclex && cd turkiclex
python3 -m pip install -r requirements.txt     # pyoxigraph, a SPARQL database in Python

python3 scripts/load.py --sample               # load the small sample in data/sample/ (a few seconds)
python3 scripts/test_queries.py                # run the example queries and check their results
python3 scripts/serve.py                       # query in the browser: http://localhost:7878
```

The sample covers eight basic concepts (water, fire, stone, bird, bread, mother, tongue, eat). It includes every word for them in every language, with their forms, translations, cognates and links. It is enough to see what the data looks like.

## The full data

1. **Download** the release (3.6 GB) and unpack it into `data/`, so that you have `data/turkiclex-<date>/open/…`. Download link: [10.5281/zenodo.25495881](https://zenodo.org/doi/10.5281/zenodo.25495881)
2. **Load** it into a local store, then test and serve it as above:

```bash
python3 scripts/load.py --quick                # open tier + links, without forms and named entities (~50 M triples)
python3 scripts/load.py --tiers open,links     # the open tier with everything (~180 M triples)
python3 scripts/load.py --tiers open,gpl,nc,links   # all tiers
python3 scripts/test_queries.py && python3 scripts/serve.py
```

- **Disk space:** the store takes about 14 times the size of the `.nq.gz` files it loads (measured on the sample). That is roughly 12 GB for `--quick`, 40 GB for `open,links` and 50 GB for all tiers.
- **Load time:** the sample loads in about a second; the full data takes much longer, depending on the machine.
- **Store location:** the store goes into `tlx-store/`; pass `--store` to put it elsewhere, and start from an empty folder.
- **Other databases:** any SPARQL database that reads N-Quads can load the same files, for example QLever, Virtuoso, GraphDB or Apache Jena.

## Word look-up in Python

The [TurkicNLP](https://github.com/turkic-nlp/turkicnlp) toolkit (0.6.0 and later) uses this data for word look-up and lemmatization in 24 languages, without a triple store:

```python
from turkicnlp import Lexicon
Lexicon("kaz").lookup("кітаптарды")[0].translations("eng")
```

It downloads small SQLite files, one per language and licence tier, from the [GitHub releases](https://github.com/turkic-nlp/turkic-lex/releases) of this repository.

## What is in the data

| part | file | licence |
|---|---|---|
| Open lexicon: entries, forms, senses, concepts, translations (attested and inferred), cognate sets, wordnet relations | `data/<release>/open/` | CC BY-SA 4.0 |
| Named entities: names and descriptions of Wikidata items in Turkic languages | `data/<release>/open/entities.nq.gz` | CC BY-SA 4.0 |
| GPL add-on: data built from GPL sources (Apertium, KeNet) | `data/<release>/gpl/` | GPL-3.0 |
| NC add-on: data from non-commercial sources and sources without a clear licence | `data/<release>/nc/` | CC BY-NC-SA 4.0 |
| Links to ILI, Wikidata, GeoNames, Concepticon | `data/<release>/links/` | CC BY-SA 4.0 |

Every resource has an identifier under `https://w3id.org/turkiclex/`. For example, the Turkmen word *suw* is `…/tuk/entry/suw_NOUN` and the concept 'water' is `…/concept/i115069`.

```sparql
PREFIX vartrans: <http://www.w3.org/ns/lemon/vartrans#>
PREFIX rdfs:     <http://www.w3.org/2000/01/rdf-schema#>
SELECT ?label WHERE {
  <https://w3id.org/turkiclex/tuk/entry/suw_NOUN> vartrans:translatableAs ?other .
  ?other rdfs:label ?label .
}
```

More examples are in [`queries/`](queries/), and the server lists them in a drop-down.

![How TurkicLex is built](docs/figures/pipeline-overview.svg)

## Build the next version

[`pipeline/`](pipeline/) holds the code that builds the graph. It can start from a published release and add new dictionaries, corpora or languages to it, or rebuild everything from the sources:

```bash
cd pipeline && python3 -m pip install -r requirements.txt
VERSION=2027-06-01 ./run.sh extend ../data/turkiclex-2026-12-23     # published release + new sources
```

[pipeline/README.md](pipeline/README.md) shows how to add a source.

## Documentation

- [docs/DATA.md](docs/DATA.md): data model, files, identifiers, licence tiers, confidence values.
- [docs/METHOD.md](docs/METHOD.md): how TurkicLex is built, from the input resources to the graph.
- [docs/EVALUATION.md](docs/EVALUATION.md): comparison with BabelNet, with coverage and test cases.
- [CHANGES.md](CHANGES.md): what changed between releases.
- [docs/ATTRIBUTION.md](docs/ATTRIBUTION.md): every input resource with its licence.

## Repository layout

```
README.md  CHANGES.md  LICENSE  LICENSES/  requirements.txt
scripts/   load.py (load into a local store), serve.py (SPARQL endpoint + editor), test_queries.py, make_sample.py
pipeline/  code that builds the graph: converters, merging, inference, export, tests
queries/   example SPARQL queries (*.rq) with the results they are expected to give
data/      sample/ (small sample, in the repository); turkiclex-<date>/ (full release, downloaded separately)
docs/      DATA.md, METHOD.md, EVALUATION.md, ATTRIBUTION.md, figures/
```

## Licence

- **Data:** CC BY-SA 4.0 (open tier and links), GPL-3.0 (gpl tier) or CC BY-NC-SA 4.0 (nc tier).
- **Code:** Apache-2.0.
- **Documentation:** CC BY 4.0.

See [LICENSE](LICENSE). The data is derived from the resources in [docs/ATTRIBUTION.md](docs/ATTRIBUTION.md); please cite TurkicLex, and the resources you rely on.
