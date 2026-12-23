# TurkicLex data: model, files, identifiers

*Release 2026-12-23. The data files are in `data/turkiclex-2026-12-23/` (see the [README](../README.md) for how to download, load and query them).*

TurkicLex is an open lexical knowledge graph of the Turkic languages. It holds 1.90 million lexical entries in 33 Turkic language varieties. Each entry has its spellings in every script plus a Common Turkic Alphabet (CTS) form. The graph also holds inflected forms, senses, concepts, translations, cognate sets and named entities. English, Russian, German and French entries serve as pivot languages. In total there are 3.73 million entries in 148 languages.

The data is modelled with [OntoLex-Lemon](https://www.w3.org/2016/05/ontolex/) and published as gzipped N-Quads: 234 million triples.

## Self-contained, linked to well-known graphs

- **One namespace.** Every resource has a TurkicLex IRI under `https://w3id.org/turkiclex/`.
- **No per-row sources.** Entries, senses and links do not say which input resource they came from. Section "Sources and attribution" covers attribution.
- **Links out.** Items that also exist in well-known graphs point to them with `skos:exactMatch`, or `skos:closeMatch` for Concepticon. These links sit in separate link graphs:

| link graph | file | links | target |
|---|---|---:|---|
| `graph/links-ili` | `links/ili.nq.gz` | 117,659 | Global WordNet Interlingual Index (concepts) |
| `graph/links-wikidata` | `links/wikidata.nq.gz` | 5,568,008 | Wikidata items (concepts and named entities) |
| `graph/links-wikidata` | `links/wikidata-lexemes.nq.gz` | 3,198 | Wikidata Lexemes (lexical entries) |
| `graph/links-geonames` | `links/geonames.nq.gz` | 101,821 | GeoNames (places) |
| `graph/links-concepticon` | `links/concepticon.nq.gz` | 900 | Concepticon concept sets (cognate sets) |

## Licence tiers

Each row is in exactly one tier. The tier is the least restrictive licence among the resources that support the row. A row that describes an entry is placed in that entry's tier, or in a more restrictive one, so every tier describes only its own entries.

| tier | licence | folder | triples | Turkic entries |
|---|---|---|---:|---:|
| Open | CC BY-SA 4.0 | `open/` (except `entities`) | 119,675,686 | 744,739 |
| Open, named entities | CC BY-SA 4.0 | `open/entities.nq.gz` | 54,888,381 | — |
| GPL add-on | GPL-3.0 | `gpl/` | 12,687,052 | 437,601 |
| NC add-on | CC BY-NC-SA 4.0 | `nc/` | 41,144,953 | 721,846 |
| Links | CC BY-SA 4.0 | `links/` | 5,791,586 | — |

- **Inferred links are open.** All inferred translations and concept links are in the open tier (`open/inferred.nq.gz`), whatever the tier of the words they connect. An inferred link can therefore name an entry that only the GPL or NC files describe. Load those tiers as well if you need every entry described.
- **NC sources.** The NC add-on contains sources whose licence is non-commercial, and sources whose licence is not stated or unclear.

## Files

Every file is gzipped N-Quads. The fourth element of each line is the named graph: `graph/open`, `graph/gpl`, `graph/nc`, `graph/entities` or `graph/links-*`.

| file (per tier folder) | contents |
|---|---|
| `lexicon.nq.gz` | `lime:Lexicon` per language; lexical entries (`ontolex:Word`, `ontolex:MultiwordExpression`); part of speech; label; canonical form with its written forms per script and CTS; support count; quality tier; corpus frequency |
| `forms.nq.gz` | inflected and variant forms (`ontolex:otherForm`), with morphological tags |
| `senses.nq.gz` | `ontolex:LexicalSense`; link to its concept; glosses (`skos:definition`); examples |
| `concepts.nq.gz` | `ontolex:LexicalConcept`; definitions; WordNet 3.0 offsets |
| `relations.nq.gz` | wordnet relations between concepts (hypernym, hyponym, …) in the Global WordNet schema |
| `translations.nq.gz` | attested translations: `vartrans:translatableAs` in both directions, plus a `vartrans:LexicalRelation` node with status, support count, evidence and confidence |
| `inferred.nq.gz` (open only) | inferred translations, in the same shape with status `inferred`; inferred senses (word → concept) |
| `cognates.nq.gz` | `tlx:CognateSet` with member entries, or member forms where a member is not an entry (e.g. Proto-Turkic) |
| `entities.nq.gz` | named entities: labels in Turkic languages and descriptions |

The folder also contains:

| file | contents |
|---|---|
| `ontology/turkiclex.ttl` | the small TurkicLex vocabulary (`tlx:`) for what OntoLex, LexInfo and SKOS lack |
| `metadata/void.ttl` | dataset description: subsets, licences, triple counts, linksets |
| `metadata/counts.json` | triples per file |
| `metadata/syntax_check.json` | lines per file that failed the N-Quads syntax check (all 0) |
| [`ATTRIBUTION.md`](ATTRIBUTION.md) | every input resource with its licence |

## Identifiers

| resource | IRI pattern | example |
|---|---|---|
| lexicon | `…/{lang}/lexicon` | `https://w3id.org/turkiclex/tuk/lexicon` |
| entry | `…/{lang}/entry/{key}_{UPOS}` | `https://w3id.org/turkiclex/tuk/entry/suw_NOUN` |
| canonical form | `{entry}#canonical` | `…/tuk/entry/suw_NOUN#canonical` |
| other form | `{entry}#f-{hash}` | |
| sense | `…/{lang}/sense/{hash}` | inferred senses: `…/sense/i{hash}` |
| concept | `…/concept/{ILI id}`, else `…/concept/c{hash}` | `https://w3id.org/turkiclex/concept/i115069` |
| translation link | `…/link/t{hash}`, inferred `…/link/i{hash}` | |
| cognate set | `…/cognate/{hash}` | |
| named entity | `…/entity/{Wikidata Q-id}`; names without a Wikidata item: `…/entity/n{hash}` | `https://w3id.org/turkiclex/entity/Q283` |

Notes on the patterns:

- **Entry keys.** `{key}` is the normalised spelling in the language's main script. A key that starts with `cts:` or `norm:` belongs to a word known only in another script.
- **Language tags.** Language tags are BCP 47 with a script subtag, for example `"суу"@ky-Cyrl`. The CTS form uses `-Latn-x-cts`, for example `"suu"@ky-Latn-x-cts`.
- **Not yet resolvable.** The `w3id.org/turkiclex` redirect is not registered yet, so the IRIs are stable names but do not resolve.

## Confidence

`tlx:confidence` is the share of links with the same kind of evidence that BabelNet 5.3 confirms, measured on Turkic–Turkic pairs when the graph was built. It is agreement with BabelNet, not precision; [EVALUATION.md](EVALUATION.md) has the shares measured on the finished graph.

**Attested translations** take the best value among their evidence types:

| evidence type | confidence |
|---|---:|
| Wiktionary | 0.76 |
| cognate lists | 0.77 |
| Apertium | 0.45 |
| other dictionaries | 0.42 |
| parallel text | 0.24 |
| word alignment | 0.21 |

**Inferred translations** take the confirmed share for their number of pivot languages, shared concept and spelling similarity. Cognate acceptances get 0.63. **Inferred senses** get 0.65 (tier A), 0.75 (tier B) or 0.72 (Wikidata label, tier W).

`tlx:evidence` gives the kind of evidence:

- `lexicon`: dictionaries, Wiktionary, wordnets;
- `corpus`: parallel text, word alignment;
- `cognate`.

## Loading and querying

See the [README](../README.md) and the example queries in [`queries/`](../queries/).

## Sources and attribution

Rows do not name their sources. The release as a whole is derived from the resources listed in [`ATTRIBUTION.md`](ATTRIBUTION.md): Wiktionary, Wikidata, Wikipedia, wordnets, Apertium, open dictionaries, comparative word lists, corpora and more, each with its licence.

The ShareAlike terms of those resources apply to the respective tiers. If you use a part substantially, cite TurkicLex and the resources it comes from.

## Build

The release was exported from the merged TurkicLex tables of 21 December 2026, cleaned on 22 and 23 December ([CHANGES](../CHANGES.md)), with `export_kg.py`. The code is in the folder `pipeline/` of the [TurkicLex repository](https://github.com/turkic-nlp/turkic-lex/tree/main/pipeline); it can also extend this release with new sources. How the merged tables are built is described in [METHOD.md](METHOD.md).
