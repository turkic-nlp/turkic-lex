# Converters

Each converter reads one source from `data/raw/` and writes the same tables (`common/schema.py`) to `data/interim/<source>/`,
with a `REPORT.md`: rows per table and language, dropped records with reasons, random examples. Nothing after this stage
reads a raw format again. How to add a source is described in [../README.md](../README.md).

```bash
./converters/run_all.sh                        # every source that is in data/raw/, about an hour
./converters/run_all.sh wordnets apertium      # groups: wiktionary wikidata apertium wordnets wikipedia geonames comparative
                                               #   opus dictionaries morphology russian corpora parallel align
python3 -m converters.wiktionary.wiktextract --edition en --limit 200000     # any converter, quick test
```

## Overview

| Folder | Script | Source(s) → `data/interim/` | Tables | Layer |
|---|---|---|---|---|
| `wiktionary/` | `wiktextract.py --edition en/tr/ru/fr/de` | `wiktextract-<ed>` | entries, forms, senses, translations | core |
| | `dbnary.py` | `dbnary-ru`, `dbnary-tr` (DBnary OntoLex dumps + enhancement: translations grouped by the word sense they translate) | entries, senses, translations | core |
| | `native.py` | 8 Turkic Wiktionaries → `wiktionary-native` | entries, senses, translations | core |
| | `ruwikt.py` | Russian Wiktionary translation tables (raw dump) → `ruwikt-tables` | translations (Russian ↔ Turkic, Turkic ↔ Turkic) | core |
| `wikidata/` | `slice.py` | `wikidata-slice` | entities, descriptions, statements, concepts | cc0 |
| | `lexemes.py` | `wikidata-lexemes` | entries, forms, senses, translations | cc0 |
| `apertium/` | `bidix.py` | `apertium-bidix` (28 pairs), `apertium-rus-bidix` (3) | translations | gpl |
| | `monolingual.py` | `apertium-mono` (20 Turkic lexc), `apertium-rus-mono` | entries, forms, senses | gpl |
| `wordnets/` | `lmf.py` | `kenet` (gpl), `uzwordnet`, `oewn`, `odenet` (German, ILI-linked) | entries, forms, senses, concepts, relations | gpl / core |
| | `tatwordnet.py` | `tatwordnet` | entries, forms, senses, concepts, relations | core |
| | `omw_cili.py` | `omw-wikt`, `wolf` (French, CeCILL-C), `cili` | entries, senses / concepts | core / gpl (wolf) |
| | `visdic.py` | Starlang domain + historical Turkish wordnets → `starlang-wordnets` (gpl); BalkaNet Turkish WordNet → `balkanet-twn` (PWN 2.0 → ILI) | entries, senses, relations, attestations / concepts | gpl / eval |
| | `uyghur_wordnet.py` | English–Uyghur WordNet → `uyghur-wordnet` (NLTK synset names → PWN 3.0 → ILI) | entries, senses | nc |
| `wikipedia/` | `wikipedia.py` | 18 Turkic Wikipedias → `wikipedia` | entities (redirects; titles without item), descriptions (first sentences), relations (article links), statements (categories) | core |
| `geonames/` | `geonames.py` | `geonames` | entities (Turkic place names), statements (feature, country, population) | core |
| `comparative/` | `cldf.py` | Savelyev, NorthEuraLex, IDS, ASJP → `cldf` | entries, senses, cognates, concepts (Concepticon) | core |
| `opus/` | `dic.py` | 208 OPUS word-alignment dictionaries → `opus-dic` | translations (bronze; layer per corpus licence) | core / cc0 / gpl / eval |
| `dictionaries/` | `open_dicts.py` | FreeDict eng↔tur, Uyghur headwords, Kazakh CC0 dictionary, English–Kazakh IT terms, TurkicNLP closed classes | entries, forms, senses, translations | gpl / core / cc0 |
| | `wilkens.py` (needs `pip3 install pymupdf`) | Wilkens 2021 Old Uyghur dictionary (PDF) → `wilkens-old-uyghur` | entries, forms, senses, translations | core |
| `morphology/` | `forms.py` | UniMorph → `unimorph`; UniMorph English/German/French → `unimorph-pivots` (resolves inflected pivot words in the lemmatize step); UD treebanks → `ud`; frequency lists, word lists, Hunspell → `wordlists` | entries + forms; attestations | core / gpl / eval |
| `russian/` | `opencorpora.py` | OpenCorpora → `opencorpora` | Russian entries, forms | core |
| `common/` | `schema.py` `io.py` `langs.py` `text.py` `pos.py` | shared schema, writer + report, language maps, normalisation + script detection, POS maps | | |

The licence column gives the layer a converter writes; `config/layer_overrides.json` has the final word.

### Further dictionaries and corpora

| Module | Raw folder(s) | Output folder(s) | Layer |
|---|---|---|---|
| `dictionaries/github_dicts.py` | `dict-eval-github/*_unpacked` | `gh-tyv-rus`, `gh-lugat-crh`, `gh-izohli-uzb`, `gh-uyghur-chinese`, `gh-karakalpak`, `gh-kkru`, `gh-cagatay`, `gh-tonga-starling`, `gh-wordlists` | eval (cagatay: nc) |
| `dictionaries/explanatory.py` | `enedilim-tk`, `uyghur-advanced-dict` (OCR text) | `enedilim-tk`, `uyghur-advanced-dict` | eval |
| `dictionaries/misc_lexicons.py` | `parallel-eval/murat__structured_yudakhin_ru_ky_small`, `muse-tur`, `qazan` | `yudakhin-ru-ky`, `muse-tur`, `qazan` | eval / nc |
| `dictionaries/pdf_dicts.py` (PyMuPDF) | `peacecorps-tuk`, `krc-vocabulary` | `peacecorps-tuk`, `krc-vocabulary` | eval |
| `comparative/cognet.py` | `cognet` | `cognet` (cognates, senses with ILI, translations) | nc |
| `wikipedia/ruwiki.py` | `wikipedia-ru` | `ruwiki` (Russian titles + redirects of Turkic-linked articles) | core |
| `morphology/treebanks_extra.py` | `tuecl-parallel`, `generated-ud` | `treebanks-extra` (attestations) | eval |
| `corpora/news.py` | `news-corpus` | `news-corpus` (word-form frequencies; Russian-language articles skipped) | eval |
| `parallel/bitext.py` | `dilmash`, `kazparc`, `tatoeba`, `parallel-open`, `parallel-eval`, `yaturk` | `bitext-<corpus>`: `<l1>-<l2>.tsv.gz` sentence pairs, short pairs as translations, attestations | from sources.json |
| `parallel/align.py` (eflomal) | `data/interim/bitext-*` | `align-<corpus>`: word pairs from intersected eflomal alignments (count, Dice) | as the bitext |
| `dictionaries/table.py` | any TSV / CSV | the name you give | as given |
| `dictionaries/web_dicts.py` | `sakha_dictionaries`, `turkmen-dictionaries`, `web-dictionaries` | one folder per dictionary | eval, nc in the merge |
| `dictionaries/panlex.py` | `panlex-meanings` | `panlex-meanings` | nc |
| `corpora/mono.py` | `fineweb2`, `hplt`, `leipzig`, `wikipedia`, `monohf-*` | `mono-*` (word counts only) | from the corpus |
| `corpora/corpus_lexemes.py` | word counts, merged graph | `corpus-lexemes-<lang>` (new entries, needs TurkicNLP) | core |

## Conventions

- **Languages:** ISO 639-3 for Turkic languages (`kaz`, `tat` …); pivot languages keep the short code used by the sources (`en`, `ru`, `de`, `fr`).
- **IDs:** `src_entry_id` / `src_sense_id` are source-local and readable: `en:kaz:су:noun`, `L12345-S1`, `apertium-kaz:су:NOUN`, the original IRI for TatWordNet. The merge maps them to TurkicLex identifiers.
- **Matching key:** `lemma_norm` = NFC (NFKC for Arabic-script languages), Turkish-type i/ı lowercasing, unified apostrophes (`common/text.py`).
- **Quality:** gold = curated wordnets (KeNet, TatWordNet, OEWN); silver = Wiktionary, Apertium, Wikidata labels; bronze = UZWORDNET, OMW-wikt, Wikidata aliases/`mul`, native Turkic Wiktionaries.
- **Translation evidence** (`translations.evidence`): `box:<ed>` (Wiktionary translation table, headword ↔ target), `box-pivot:<ed>` (two Turkic words in the same table), `gloss:<ed>` (short gloss of a Turkic entry), `native:<wiki>` / `native-pivot:<wiki>`, `apertium:<file>`, `P5972` (Wikidata lexeme translation).
- **Extra columns and tables** are described in `common/schema.py`.

## Known limits

- The Russian wiktextract has **no translation tables**; `ruwikt.py` reads them from the raw dump instead. Russian is
  also taken from the English/French/German translation tables (paired with the Turkic words of the same table).
- Form-of entries ("plural of X") become forms of `X` with the record's POS, which is occasionally wrong (a verbal noun pointing to the verb). The merge resolves the target by lemma.
- The Wikipedia link graph is large (17M links for kkwiki alone; Turkish several times more). Use
  `python3 -m converters.wikipedia.wikipedia --no-links` if disk space is short.
- `wilkens.py` reconstructs entries from the PDF layout (no bold headwords): a line at the column edge starts an
  entry when the previous one is complete and the word continues the alphabetical order. Multi-word main
  headwords that are not personal names are split after the first word (e.g. *tört bältir*); ~535 main entries
  have no gloss pair (mostly cross-references with notes). Check `wilkens-old-uyghur/REPORT.md`.
- `attestations` (UD, frequency lists, word lists) are usage evidence only; they never create entries.
- `native.py` is generic: it relies on a few templates per edition. Uzbek, Kyrgyz and Azerbaijani give the most; Karakalpak gives headwords only.
- Wikidata lexeme grammatical features and Wikidata/lexc POS stay as source codes in `tags` / `src_pos`.
