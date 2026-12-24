# Building TurkicLex: from open resources to a connected lexical graph of the Turkic languages

*How TurkicLex is built, from the input resources to the released graph. Figures: [pipeline overview](figures/pipeline-overview.svg), [worked example](figures/example-su-water.svg). Evaluation against BabelNet: [EVALUATION.md](EVALUATION.md). Data model and files: [DATA.md](DATA.md). The counts in Section 7 refer to the release of 23 December 2026, all others to the build of 21 December.*

## 1. Overview

TurkicLex is an open lexical knowledge graph for 32 Turkic language varieties. Each word is stored once per language, with its spellings in every script the language is written in and a transliteration into the Common Turkic Alphabet (CTS). Each word is linked to:

- its inflected forms;
- its corpus frequency;
- its senses and language-independent concepts;
- its translations in the other Turkic languages and in English, Russian, German and French;
- its cognates.

Every link records how many independent sources support it, what kind of evidence it rests on, and the licence tier it is released in.

The graph is built in four stages:

![TurkicLex construction pipeline](figures/pipeline-overview.svg)


1. Open lexical resources and corpora are converted into one table format.
2. Every word is normalised and transliterated.
3. All sources are merged into one graph.
4. Rounds of inference add new links by combining evidence across resources: corpus lemmatisation, concepts, translations and cognates. An agreement gate decides whether each round is kept.

## 2. Data sources

We use only resources that can be downloaded and processed automatically. Each source is assigned a licence layer:

| layer | meaning |
|---|---|
| `cc0` | public domain |
| `core` | open licences such as CC BY and CC BY-SA |
| `gpl` | copyleft software licences |
| `nc` | non-commercial, or no licence stated / licence unclear |

The open release contains `cc0` and `core` (CC BY-SA 4.0), with `gpl` as a separate GPL add-on. The `nc` layer is a separate non-commercial add-on (CC BY-NC-SA). Every resource is listed under its release part in [ATTRIBUTION.md](ATTRIBUTION.md).

### 2.1 Lexical resources (entries, senses, translations)

| resource | contribution | licence (layer) |
|---|---|---|
| English Wiktionary via Kaikki/wiktextract; Turkish, Russian, German and French Wiktionary extractions (wiktextract) | entries, inflection tables, glosses, sense-labelled translation tables | CC BY-SA 4.0 (core) |
| DBnary, Turkish and Russian editions | sense-disambiguated Wiktionary translations (OntoLex) | CC BY-SA (core) |
| Turkic-language Wiktionaries (XML dumps) | native entries | CC BY-SA 4.0 (core) |
| Wikidata: Lexemes dump; Turkic slice of the full dump (labels, aliases, descriptions, sitelinks, statements) | lexemes and senses; item labels as concept anchors and names | CC0 (cc0) |
| Turkic Wikipedias (18 wikis) and Russian Wikipedia | titles, redirects, links between languages, article text for word counts | CC BY-SA 4.0 (core) |
| Open English WordNet 2025; Collaborative Interlingual Index (CILI) | concept inventory and English senses; ILI identifiers | CC BY 4.0 (core) |
| Open Multilingual Wordnet, Wiktionary-derived (Bond & Foster 2013) | senses in many Turkic languages | CC BY-SA 3.0 (core) |
| KeNet and Starlang Turkish wordnets | Turkish senses | GPL-3.0 (gpl) |
| TatWordNet; UZWORDNET | Tatar and Uzbek senses | CC BY-SA 4.0 (core) |
| OdeNet (German); WOLF (French) | pivot-language senses | CC BY-SA 4.0 (core); CeCILL-C (gpl) |
| Uyghur WordNet (Abiderexiti & Sun 2019) | Uyghur senses | CC BY-NC-SA 4.0 (nc) |
| BalkaNet Turkish WordNet | Turkish senses | no licence stated (nc) |
| Apertium bilingual and monolingual dictionaries (Turkic–Turkic, Turkic–English, Turkic–Russian) | translations, lemmas with POS | GPL-3.0 (gpl) |
| FreeDict English–Turkish | translations | GPL (gpl) |
| PanLex meanings (dump of 2024-03-01) | translations through shared meanings | CC0 on the dataset card, CC BY-NC-SA 4.0 on panlex.org (nc) |
| Open Turkic dictionaries and word lists: Uyghur headword lists, Wilkens' Old Uyghur dictionary, Kazakh–Russian–English (AnmiTali), English–Kazakh IT terms, Kazakh CEFR lexicon, uzbek-lemma-pos lexicon, Turkmen Hunspell list | headwords with POS, translations | CC0 / CC BY / CC BY-SA / Apache / MIT (cc0, core) |
| GPL word lists (Tatar, Bashkir, Uzbek) | headwords | GPL (gpl) |
| TurkicNLP closed-class lexicons (22 languages) | pronouns, postpositions, conjunctions, particles | Apache-2.0 (core) |
| Russian lexical resources: OpenCorpora dictionary, UniMorph Russian, Russian Wiktionary tables | Russian lemmas and forms, used as a pivot | CC BY-SA (core) |

### 2.2 Comparative and morphological resources

| resource | contribution | licence (layer) |
|---|---|---|
| Lexibank Savelyev Turkic; NorthEuraLex; Intercontinental Dictionary Series; ASJP; Glottolog; Concepticon (all CLDF) | basic-vocabulary word lists, cognate sets, concept links, language codes | CC BY 4.0 (core) |
| CogNet; StarLing Turkic etymology; turk-tili Old Turkic dictionary | cognate sets | unclear (nc) |
| UniMorph (Turkic languages and the pivot languages English, German, French) | inflection tables | CC BY-SA 3.0 (core) |
| Universal Dependencies treebanks for Turkic languages | lemma–form pairs with POS | CC BY-SA 4.0 (core); Turkish-IMST CC BY-NC-SA (nc) |
| Apertium finite-state analysers via TurkicNLP | morphological analysis for lemmatisation and new-lexeme checks | GPL-3.0 (tool) |

### 2.3 Corpora (word counts and word alignments only)

From corpora we derive only word counts and aligned word pairs. No text is redistributed.

| resource | contribution | licence (layer) |
|---|---|---|
| FineWeb-2 (Turkic subsets) | word counts | ODC-By 1.0 (core) |
| HPLT 3.0 (Turkic subsets) | word counts | CC0 packaging (core) |
| Leipzig Corpora Collection | word counts | CC BY 4.0 (core) |
| Turkic Wikipedia text | word counts | CC BY-SA 4.0 (core) |
| TurkicNLP news-scraper corpus (our own) | word counts | counts only, no text (core) |
| Hugging Face monolingual sets (Sakha, Karakalpak) | word counts | CC BY 4.0 / not stated (nc) |
| FrequencyWords (OpenSubtitles 2018) | frequency lists | MIT (core) |
| OPUS parallel corpora and word-alignment dictionaries | aligned word pairs | per corpus (cc0, core, gpl; unknown licence: nc) |
| KazParC | aligned pairs | CC BY 4.0 (core) |
| Tatoeba | aligned pairs | CC BY 2.0 FR (core) |
| Dilmash (Karakalpak) | aligned pairs | MIT (core) |
| Open Russian–Turkic corpora: Bashkir, Chuvash, Crimean Tatar, Tuvan, Sakha | aligned pairs | CC BY / CC0 (core) |
| Karakalpak–English and Tatar–English pairs | aligned pairs | MIT (core) |
| GeoNames | place names | CC BY 4.0 (core) |

### 2.4 Sources without a clear licence (non-commercial add-on)

Many sources for the smaller languages state no licence, or only a licence for their code. These go to the `nc` layer, beside the sources that are non-commercial by their own terms (PanLex meanings, Uyghur WordNet, the Çağatay-Sama lexicons, Turkish-IMST):

- **Web and GitHub dictionaries:**
  - Uyghur–Chinese (gheyret), Uyghur and Uzbek explanatory dictionaries;
  - Tuvan–Russian, Crimean Tatar–Russian (Lugat), Karakalpak, Kazakh–Russian;
  - eng-kaz.kz, uighurdictionary.com, sostik.info and dict.khakbooks.ru (Khakas);
  - Living Dictionaries (Kumyk), the Karaim word list;
  - the Turkmen sozluk1, Enedilim and Peace Corps dictionaries, Straughn's Sakha–English dictionary;
  - the Yudakhin Russian–Kyrgyz sample.
- **Cognate and wordnet data:** CogNet, StarLing (via Tonga), turk-tili, BalkaNet.
- **Parallel data:** YaTURK, the BGPU Bashkir phrasebooks, the Khakas–Russian and Sakha–Russian corpora, OPUS corpora of unknown licence.
- **Word counts:** the Hugging Face monolingual sets for Sakha and Karakalpak.

Several of these dictionaries were digitised from printed works, and their terms of use are not known.

## 3. Conversion and normalisation

### Conversion

Each source has a converter that writes the same set of tables:

- entries (lemma, language, POS);
- forms;
- senses with concept identifiers;
- translations (word pairs with POS, relation and evidence type);
- cognate sets;
- word counts.

The original spelling is never changed. Normalisation adds columns beside it.

### Normalisation

Every word is processed in four steps:

1. **Repair:** usage labels, stress marks and homoglyphs (Latin letters inside Cyrillic words and the reverse) are removed. Old orthographies and Arabic presentation forms are mapped to the current standard.
2. **Script detection:** a word in a script the language is not written in is flagged.
3. **Transliteration** into the Common Turkic Alphabet (CTS). Uyghur is also transliterated into its Latin (ULY) and Arabic (UEY) standards.
4. **Matching key:** a language-aware lower-case key, for example Turkish I/ı and İ/i.

Strings that cannot be lemmas are flagged and left out of the graph. These include sentences, definitions, markup and cross-references.

## 4. Merging into one graph

All normalised sources are merged into tables modelled on OntoLex-Lemon:

- lexemes;
- forms;
- senses;
- concepts;
- translations;
- cognates;
- corpus attestations.

### Lexemes

A lexeme is one (language, matching key, POS). Words from different sources and scripts are joined as follows:

- **Main script:** the key is the spelling in the language's main script.
- **Other scripts:** a word in another script is joined through its CTS spelling to the main-script word that holds at least 80 % of that CTS key's mentions. For example, Kazakh *su* joins *су*, and Uzbek Cyrillic *қандай* joins *qanday*.
- **Unknown POS:** a word without a POS joins the entry of the same spelling with the most sources.
- **Degraded spellings:** these are joined to the full spelling. Examples are Kazakh letters typed as Russian look-alikes, Latin diacritics dropped, and capital *I* written for *İ*. A word written apart or hyphenated is joined to the same word written together.
- **POS splits:** one dictionary's isolated POS label is joined to the POS that three or more sources give.

### Concepts

Concepts come from WordNet through CILI identifiers and from Wikidata items. A word with a wordnet sense of a concept is an *anchor* for that concept.

### Translations

A translation is one row per unordered lexeme pair. It records the number of independent sources, the evidence types (dictionary, Wiktionary, Apertium, alignment, cognate, …) and the least restrictive licence layer among its sources.

Released rows name no sources: each resource is credited once, in [ATTRIBUTION.md](ATTRIBUTION.md). Entries and concepts that also exist in Wikidata, the Interlingual Index, GeoNames or Concepticon are linked to them.

### Corpus pairs

Corpus word pairs and cognate lists never create lexemes. They link only to words that a lexical source attests.

## 5. Corpus-based enrichment

### 5.1 Word counts

Word-form counts are taken from the monolingual corpora. A document is dropped before counting in two cases:

- **Wrong language:** GlotLID assigns it to another language.
- **Spam or neighbour language:** it contains three or more spam markers, or three or more words that are typical of a neighbouring Turkic language but not of the target language. Examples are Kazakh Arabic-script words in Uyghur text, Kazakh Latin words in Crimean Tatar text, and Kyrgyz words in Gagauz text.

### 5.2 Step 1: from word forms to lexemes

Corpus word forms and the words of aligned pairs are mapped to lexemes in four ways:

- the form is a lexeme;
- the form is listed as an inflected form in a source;
- suffix stripping;
- suffix stripping with the stem-final consonant alternation that the language shows, for example Turkish *kitap → kitabı*.

Each method is also tried on the CTS spelling, so that a Latin corpus word finds a Cyrillic dictionary entry.

The suffix inventory is learned from the language's own listed forms. An ending is kept when it turns a lexeme into one of its forms at least 20 times. Because the inventory is learned per language, suffix stripping follows that language's vowel harmony without hand-written rules.

Aligned pairs whose both sides resolve become lexeme-level translation evidence. Pairs with an unresolved side are kept for later rounds.

### 5.3 Step 1b: new lexemes from corpora

Frequent corpus forms that no source knows are analysed with TurkicNLP. Two analyses are combined: the Apertium finite-state analyser and a Glot500-based neural lemmatiser. When they agree, the finite-state reading wins.

The frequency threshold depends on the corpus size:

| running words in the corpus | minimum frequency |
|---|---|
| fewer than 20 M | 5 |
| 20 M to 200 M | 10 |
| more | 20, or 0.1 per million running words if that is higher |

A candidate is rejected when it is:

- in the wrong script or alphabet;
- an English or Russian word;
- a name;
- a compound of known words;
- an inflected form of a known lexeme.

Each remaining lemma gets a logistic evidence score. Its features are:

- whether the finite-state analyser accepts it;
- the number of distinct corpus forms;
- whether the lemma itself is attested in the corpus;
- support from held-back translation pairs;
- presence in Wikipedia;
- the number of corpora it appears in.

The acceptance threshold for each language is calibrated on samples judged by an LLM (Claude Opus 5.5), not by speakers of the languages, with a target precision of 0.85. Calibrated thresholds:

| language | threshold |
|---|---:|
| Uzbek | 0.97 |
| Turkmen | 0.85 |
| Kyrgyz | 0.73 |
| Tatar | 0.55 |
| Azerbaijani | 0.52 |

A fixed rule applies until a language has a judged sample. The LLM judged 64–91 % of the accepted lemmas in the samples as correct, depending on the language and the round.

Accepted lemmas enter the next rebuild as lexemes with their corpus forms.

### 5.4 Quality control of lemmas

An analyser-based check classifies each single-word lexeme as one of:

- a lemma;
- an inflected form of another lexeme;
- unknown.

An inflected form is merged into its lemma, and its spelling becomes a form of that lemma, when two conditions hold. It must be supported by one source only, and its ending must be inflectional, at least two letters long and not derivational.

## 6. Inference rounds

After the merge, rounds of three inference steps extend the graph. Each step combines evidence from different resources. A round reads the links that earlier rounds accepted.

### Thresholds come from a fixed reference

Every acceptance threshold was set against a fixed reference: BabelNet 5.3, used for evaluation only. Its *confirmed share* is agreement on the links that BabelNet can check, not precision. Each inferred tier is therefore compared with the curated resources measured the same way:

- **Concepts:** a (word, concept) link counts as confirmed when BabelNet lists the word in a synset mapped to that concept's WordNet offset.
- **Translations:** a word pair counts as confirmed when the two words share a BabelNet synset.

### Step 2: words to concepts

A word without a concept gets candidate concepts from two kinds of evidence.

**Translation groups.** A sense-labelled translation table in Wiktionary or DBnary describes one meaning. Its concept is chosen from the concepts of the anchor words in it:

- Each anchor votes 1/k for each of its k concepts.
- The overlap between the table's sense label and the concept's English definition adds double weight.
- The choice must be supported by anchors in at least two languages, or by the headword itself.
- The runner-up must score less than two thirds of the winner.

**Direct translation edges.** An edge to an anchor with k concepts gives each of those concepts a weight of 1/k.

Candidates must agree in POS. A link is accepted in three tiers:

| tier | rule |
|---|---|
| A | weight ≥ 2, supported by a translation group, pivots in at least two languages |
| B | weight ≥ 2, supported by a translation group, one pivot language |
| W | the word is the label or article title of the concept's Wikidata item |

Two rules keep weak evidence out:

- Links from direct edges alone stay candidates: they were confirmed only 16–22 % of the time.
- A PanLex meaning group alone cannot carry a link: such links were confirmed 26 % of the time.

Confirmed shares, inferred tiers against curated anchors:

| inferred tier | confirmed | curated anchor | confirmed |
|---|---:|---|---:|
| A | 64.5 % | Open Multilingual Wordnet | 69.7 % |
| B | 75.4 % | TatWordNet | 54.0 % |
| W | 71.6 % | BalkaNet | 46.7 % |
| | | KeNet | 46.2 % |

### Step 3: translations between Turkic languages

A pair of words in two Turkic languages that is not yet a translation gets two kinds of evidence.

**Pivot paths.** A path *a – p – b* runs through a translation edge to a pivot word *p* in any third language. A pair is counted by its distinct pivot words and pivot languages. Hub words give no paths: a word with more than 6 translations into one language, or more than 120 Turkic translations in all.

**Shared concepts.** The two words share a wordnet sense or an accepted step-2 link.

A pair is accepted in three cases. The shares are those measured when the thresholds were set; [EVALUATION.md](EVALUATION.md) has the shares of the accepted links.

| case | confirmed share |
|---|---:|
| similar CTS spelling (normalised edit similarity ≥ 0.75) plus any pivot or shared concept | 59–80 % |
| moderately similar spelling (≥ 0.5) plus a shared concept plus a pivot | 47–56 % |
| a shared concept plus pivots in at least four languages | 27 % |

In the third case, most unconfirmed pairs that we inspected were correct translations that BabelNet lacks.

For comparison, existing translations from Wiktionary were confirmed 75 % of the time, from Apertium 43 % and from other dictionaries 40 %. Pivot paths alone, with different spellings, stay candidates: they were confirmed only 4–15 % of the time, because pivot words are often ambiguous.

### Step 4: cognates with learned sound correspondences

Raw spelling similarity misses regular sound changes, such as Chuvash *r* for common Turkic *z* (*хӗр* / *qız*) or Sakha *s* for *ş*. For every pair of Turkic languages we learn which CTS letters correspond.

**Training data:**

- forms in the same cognate set;
- existing translations whose CTS spellings are already fairly similar (similarity ≥ 0.4).

**Model:**

1. Each training pair is aligned with Levenshtein distance.
2. Letter correspondence probabilities are estimated with add-0.1 smoothing. A language pair with fewer than 3,000 aligned letters backs off to its rarer language.
3. A substitution costs 1 − p(y|x) / max_z p(z|x), so a regular correspondence costs almost nothing.

Candidates from step 3 are scored with this weighted edit distance. A pair is accepted as a cognate translation when its score is at least 0.75 and the two words share a concept (50–61 % confirmed). Without a shared concept the confirmed share was 29–34 %, below curated Apertium pairs, so such pairs stay candidates.

### Rounds and the agreement gate

Each round runs steps 2–4 and is measured against BabelNet in the same way as above.

- **Rollback:** a round is rolled back if its concept links or its translations fall below 75 % of round 1's confirmed share. Its links then stay in the tables as candidates, not accepted, and the loop stops.
- **Stop:** the loop also stops when a round, from the second on, adds fewer than 2,000 accepted links.

In the build of 21 December 2026:

- **Round 1** added 134,735 concept links (68.9 % confirmed) and 488,616 Turkic–Turkic translations (58.0 % confirmed). By reason, the translations were:

  | reason | translations |
  |---|---:|
  | spelling | 345,721 |
  | concept | 112,062 |
  | spelling + concept | 24,755 |
  | cognate | 6,078 |

- **Round 2** reached only 24.9 % and 11.4 % and was rolled back.

## 7. Result

The release of 23 December 2026 contains (after the repairs listed in [CHANGES](../CHANGES.md); the counts are those of the paper):

- 1.90 million Turkic lexemes in 33 varieties, out of 3.73 million lexemes in 148 languages in all. The pivot languages are included in the total.
- 8.74 million Turkic inflected and variant forms.
- 319,505 concepts.
- 4.91 million direct translation edges and 465,174 inferred Turkic–Turkic translations.
- 134,007 inferred concept links.
- 12,287 cognate sets.

By release tier (rows):

| | Open (CC BY-SA 4.0) | GPL add-on | NC add-on (CC BY-NC-SA) |
|---|---:|---:|---:|
| Turkic lexemes | 744,739 | 437,601 | 721,846 |
| translations (direct) | 1,983,604 | 375,928 | 2,550,612 |
| inferred translations | 465,174 | 0 | 0 |
| inferred concept links | 134,007 | 0 | 0 |

Entries and their forms cover 89–95 % of the running words in the corpora of Turkish, Kazakh, Azerbaijani, Bashkir, Chuvash, Sakha, Turkmen and Tuvan, and 77–88 % for eight other languages, among them Uzbek, Tatar and Kyrgyz. Coverage is lower for Gagauz (71 %), Khakas and Southern Altai (64–67 %) and Uyghur (53 %), and very low for South Azerbaijani (10 %).

The figure below follows one word, Turkmen *suw* 'water':

![Turkmen suw 'water' in TurkicLex](figures/example-su-water.svg)


- **The lexeme:** 23 supporting sources and 115 forms.
- **Its concept:** WordNet 14845743-n, ILI i115069, Wikidata Q283.
- **Its translations:** 24 Turkic languages, plus English, Russian, German and French.
- **Inference:** no new link is accepted, because the sources already link *suw* to its translations.
- **A rejected candidate:** Tatar *дәрья* 'river'. It is reached through eight ambiguous pivots but shares no concept with *suw*.

## 8. Release

The graph is released as OntoLex-Lemon RDF in three parts: the open part (`cc0` and `core`, CC BY-SA 4.0), a GPL add-on (`gpl`) and a non-commercial add-on (`nc`: PanLex, Uyghur WordNet and the sources without a clear licence, Section 2.4). Every link carries its support count and evidence type. All inferred links (concept links and translations) are in the open part, whatever the parts of the evidence they were inferred from, and are marked as inferred, with the round and reason that accepted them. The files are described in [DATA.md](DATA.md).

## References (resources)

- Wiktionary extractions: Ylonen (2022), wiktextract, <https://kaikki.org>; DBnary, Sérasset (2015), <https://kaiko.getalp.org/about-dbnary/>
- Wikidata, <https://www.wikidata.org>; Wikimedia dumps, <https://dumps.wikimedia.org>
- Open English WordNet, <https://github.com/globalwordnet/english-wordnet>; CILI, Bond et al. (2016), <https://github.com/globalwordnet/cili>; Open Multilingual Wordnet, Bond & Foster (2013), <https://github.com/omwn/omw-data>
- KeNet / Starlang Turkish WordNet, <https://github.com/StarlangSoftware/TurkishWordNet>; TatWordNet, <https://github.com/LLOD-Ru/TatWordNet>; UZWORDNET, <https://github.com/LDKR-Group/UzWordnet>; OdeNet, <https://github.com/hdaSprachtechnologie/odenet>; WOLF via OMW; Uyghur WordNet, Abiderexiti & Sun (2019)
- Apertium, <https://github.com/apertium>; FreeDict, <https://freedict.org>; PanLex, Kamholz et al. (2014), <https://panlex.org>
- Lexibank / CLDF: Savelyev Turkic, NorthEuraLex, IDS, ASJP, Glottolog, Concepticon, <https://github.com/lexibank>, <https://concepticon.clld.org>
- UniMorph, <https://unimorph.github.io>; Universal Dependencies, <https://universaldependencies.org>; OpenCorpora, <http://opencorpora.org>
- TurkicNLP (analysers, closed-class lexicons), <https://github.com/turkic-nlp/turkicnlp>; GlotLID, Kargaran et al. (2023)
- FineWeb-2, <https://huggingface.co/datasets/HuggingFaceFW/fineweb-2>; HPLT 3.0, <https://hplt-project.org>; Leipzig Corpora Collection, <https://wortschatz.uni-leipzig.de>; OPUS, Tiedemann (2012), <https://opus.nlpl.eu>; KazParC, <https://huggingface.co/datasets/issai/kazparc>; Tatoeba, <https://tatoeba.org>
- BabelNet 5.3, Navigli & Ponzetto (2012), <https://babelnet.org> (used as an evaluation reference; not part of TurkicLex)
