# TurkicLex compared with BabelNet 5.3

This document compares the TurkicLex release of 23 December 2026 with the Turkic part of BabelNet 5.3. The numbers are those of the TurkicLex paper.

BabelNet is non-commercial. We use it for evaluation only, and nothing from it enters TurkicLex.

## How words are matched

| | BabelNet side | TurkicLex side |
|---|---|---|
| Words | Concept senses, with named entities left out (1.29 M rows, 27 Turkic languages) | Lexemes |
| Concept-level tests | Senses in synsets that map to a WordNet 3.0 offset (345 k rows) | Wordnet senses and accepted concept links |

Our extraction maps BabelNet synsets to WordNet only through their Turkish WordNet senses. This underestimates BabelNet in the concept-level tests (Sections 1 to 3). The word pairs in Section 4 are complete.

Both sides use the same matching key:

- lower case with the Turkish I/İ rule;
- hyphen equals space;
- apostrophe variants unified.

## 1. Basic vocabulary: the Swadesh 100 list

We match WordNet senses to the Swadesh 100 list. 91 items have one, of which BabelNet's extraction maps 55. These 55 are the test set. The columns count how many of them have a word in each language:

- **sources:** a TurkicLex word is linked to the concept by an input resource;
- **concept:** the same, with inferred links;
- **any:** also counting direct translations of the English word. This is a weaker signal, because the English word may have other senses (*bark*, *lie*).

| language | BabelNet | TurkicLex: sources | TurkicLex: concept | TurkicLex: any |
|---|---:|---:|---:|---:|
| Turkish | 55 | 51 | 52 | 55 |
| Uzbek | 31 | 46 | 52 | 55 |
| Kazakh | 36 | 36 | 51 | 55 |
| Uyghur | 29 | 33 | 51 | 55 |
| Azerbaijani (North) | 34 | 37 | 50 | 55 |
| Tatar | 32 | 35 | 50 | 55 |
| Bashkir | 31 | 25 | 50 | 55 |
| Kyrgyz | 44 | 32 | 49 | 54 |
| Turkmen | 26 | 33 | 46 | 55 |
| Chuvash | 28 | 17 | 45 | 54 |
| Crimean Tatar | 21 | 17 | 45 | 54 |
| Yakut (Sakha) | 27 | 18 | 44 | 55 |
| Ottoman Turkish | 9 | 2 | 39 | 55 |
| Tuvan | 16 | 14 | 38 | 54 |
| Karachay-Balkar | 15 | 18 | 38 | 50 |
| Kumyk | 8 | 17 | 38 | 55 |
| Gagauz | 12 | 13 | 37 | 49 |
| Southern Altai | 9 | 16 | 37 | 52 |
| Khakas | 10 | 16 | 35 | 51 |
| Shor | 8 | 13 | 33 | 46 |
| Nogai | 6 | 10 | 30 | 55 |
| Karakalpak | 10 | 11 | 28 | 54 |
| Old Turkic | 2 | 0 | 23 | 43 |
| Dolgan | 8 | 10 | 22 | 46 |
| South Azerbaijani | 21 | 0 | 11 | 28 |
| Karaim | 1 | 0 | 7 | 33 |
| Chagatai | 3 | 1 | 6 | 31 |

By concept links, the median language has 38 of the 55 concepts in TurkicLex and 16 in BabelNet. TurkicLex is ahead in all languages except Turkish and South Azerbaijani. Inference makes the difference: the sources alone cover a median of 17.

This test measures coverage, not correctness.

## 2. Test cases: one concept across all languages

| concept | languages with a word in BabelNet | in TurkicLex | only in TurkicLex | only in BabelNet |
|---|---:|---:|---:|---:|
| water (14845743-n) | 14 | 24 | 10 | 0 |
| eat (01168468-v) | 5 | 17 | 12 | 0 |
| bird (01503061-n) | 14 | 26 | 12 | 0 |
| tongue, organ (05301072-n) | 17 | 15 | 0 | 2 |
| fire (13480848-n) | 17 | 16 | 2 | 3 |

*Stone* (09416076-n) is left out: the extraction maps it only for Turkish and Kyrgyz, so a comparison would be unfair.

### *water*

TurkicLex has the word in ten languages where BabelNet has none:

| language | TurkicLex | | language | TurkicLex |
|---|---|---|---|---|
| Altai | суу | | Karachay-Balkar | суу |
| Chagatai | سو | | Kumyk | сув |
| Shor | суғ | | Nogai | сув |
| Dolgan | уу | | Ottoman | صو |
| Khakas | суғ | | Tuvan | суг |

BabelNet's extra Turkish and Tatar lemmas for *water* are encyclopaedic: *h₂o*, *su molekülü*, *водород оксиды*.

### *eat*

BabelNet has the verb only for five languages: Turkish *yemek*, Crimean Tatar *aşamaq*, Kazakh *жеу*, Kyrgyz *же-* and Uzbek *yemoq*. TurkicLex also has:

| language | TurkicLex | | language | TurkicLex |
|---|---|---|---|---|
| Azerbaijani | yemək | | Uyghur | يېمەك |
| Bashkir | ашау | | Karachay-Balkar | ашаргъа |
| Tatar | ашарга | | Kumyk | ашамакъ |
| Turkmen | iýmek | | Sakha | аһаа, сиэ |
| Tuvan | чиир | | Dolgan | аһаа |

### *tongue*

This is a case where BabelNet is ahead. It has Dolgan *тыл* and Kumyk *тил*, which TurkicLex does not link to this concept.

### Where TurkicLex errs

The Uyghur entries are noisy. For *water*, for example, Uyghur in TurkicLex also lists the words for *rain* and *urine*. The main source is the automatically built Uyghur WordNet. BabelNet confirmed only 10 % of its links, and 22 % since the release of 23 December, which drops the meanings of its 2,012 most ambiguous words (Section 5).

## 3. Word senses on WordNet concepts

For each language, the table counts (word, WordNet concept) pairs: BabelNet's WordNet-mapped senses against TurkicLex's wordnet senses plus accepted concept links.

| language | BabelNet pairs | BabelNet concepts | TurkicLex pairs | TurkicLex concepts | in both |
|---|---:|---:|---:|---:|---:|
| Turkish | 171,379 | 64,656 | 74,783 | 35,923 | 22,727 |
| Uzbek | 42,354 | 11,042 | 70,900 | 32,220 | 4,776 |
| Tatar | 16,017 | 7,535 | 21,839 | 10,421 | 2,899 |
| Uyghur | 4,492 | 2,592 | 20,107 | 12,883 | 906 |
| Azerbaijani (North) | 36,681 | 15,965 | 16,653 | 11,475 | 5,944 |
| Kazakh | 19,316 | 12,724 | 16,284 | 11,496 | 6,112 |
| Kyrgyz | 10,746 | 8,209 | 9,871 | 6,994 | 3,472 |
| Turkmen | 3,073 | 2,408 | 6,678 | 4,717 | 1,547 |
| Bashkir | 8,260 | 5,316 | 6,397 | 5,145 | 2,245 |
| Ottoman Turkish | 1,042 | 778 | 5,161 | 3,533 | 0 |
| Chuvash | 6,522 | 5,012 | 4,557 | 3,924 | 1,758 |
| Yakut (Sakha) | 4,291 | 2,934 | 4,336 | 3,452 | 1,182 |
| Crimean Tatar | 2,321 | 1,798 | 3,371 | 2,617 | 873 |
| Southern Altai | 459 | 370 | 2,332 | 1,663 | 215 |
| Kumyk | 247 | 215 | 2,074 | 1,550 | 200 |
| Karachay-Balkar | 983 | 600 | 1,851 | 1,380 | 277 |
| Tuvan | 936 | 779 | 1,568 | 1,257 | 355 |
| Karakalpak | 1,466 | 1,051 | 1,277 | 1,153 | 345 |
| Gagauz | 745 | 630 | 1,202 | 1,025 | 178 |
| Nogai | 108 | 106 | 843 | 756 | 87 |
| Old Turkic | 41 | 39 | 766 | 489 | 0 |
| Shor | 105 | 98 | 752 | 605 | 75 |
| Khakas | 115 | 107 | 663 | 556 | 88 |
| South Azerbaijani | 9,776 | 6,902 | 250 | 249 | 125 |
| Dolgan | 45 | 41 | 194 | 184 | 29 |
| Karaim | 23 | 17 | 116 | 95 | 17 |
| Chagatai | 18 | 14 | 116 | 96 | 0 |
| **all** | **341,561** |  | **274,941** |  | **56,432** |

- **TurkicLex has more** in 19 of the 27 languages, for example 8 times as many in Kumyk. As BabelNet's side counts only synsets mapped through Turkish WordNet, these counts favour TurkicLex.
- **BabelNet has more** in Turkish, Azerbaijani, Kazakh, Kyrgyz, Bashkir, Chuvash, Karakalpak and South Azerbaijani, mostly from Wikipedia redirects and Wikidata labels.

Few pairs are in both, so the two resources are largely complementary.

## 4. Turkic–Turkic word pairs

BabelNet links two words when they share a synset. TurkicLex links them through attested translations and accepted inferred translations.

| pairs | BabelNet | of which different spelling | TurkicLex | of which different spelling |
|---|---:|---:|---:|---:|
| All | 4,212,539 | 2,175,326 | 1,928,246 | 1,737,496 |
| attested | – | – | 1,481,796 | 1,366,441 |
| inferred only | – | – | 446,450 | 371,055 |
| In both | 227,225 | 206,692 | 227,225 | 206,692 |

Almost half of BabelNet's pairs join identical strings, against 10 % in TurkicLex. Identical words can be valid translations between related languages, but many come from labels copied unchanged into many languages, such as surnames and numbers. In the next table, *copied* means the same spelling in the same synset in six or more Turkic languages.

| language | BabelNet concept lemmas | of which copied | TurkicLex lexemes (no names) | BabelNet lemmas also in TurkicLex |
|---|---:|---:|---:|---:|
| Turkish | 419,413 | 5.0 % | 431,172 | 12.7 % |
| Azerbaijani (North) | 142,207 | 14.8 % | 48,371 | 8.4 % |
| Kazakh | 115,621 | 18.3 % | 74,654 | 13.2 % |
| Uzbek | 109,135 | 19.4 % | 79,828 | 10.8 % |
| Tatar | 89,483 | 21.3 % | 78,861 | 6.7 % |
| Kyrgyz | 55,620 | 30.7 % | 48,734 | 13.6 % |
| Bashkir | 38,946 | 48.6 % | 74,569 | 12.2 % |
| Chuvash | 36,235 | 58.2 % | 34,257 | 8.8 % |
| South Azerbaijani | 35,627 | 7.0 % | 1,094 | 0.6 % |
| Yakut (Sakha) | 25,676 | 65.7 % | 38,315 | 10.1 % |
| Turkmen | 22,735 | 82.2 % | 35,586 | 10.6 % |
| Uyghur | 21,545 | 77.5 % | 408,914 | 7.9 % |
| Karakalpak | 19,557 | 86.2 % | 94,053 | 3.2 % |
| Gagauz | 18,698 | 89.9 % | 5,140 | 1.4 % |
| Tuvan | 18,548 | 90.2 % | 22,477 | 4.3 % |
| Karachay-Balkar | 17,612 | 94.9 % | 8,006 | 2.6 % |
| Crimean Tatar | 11,042 | 42.4 % | 28,318 | 12.0 % |
| Ottoman Turkish | 4,115 | 69.1 % | 37,553 | 0.5 % |
| Kumyk | 1,285 | 76.1 % | 9,595 | 24.0 % |
| Southern Altai | 619 | 3.2 % | 4,871 | 63.3 % |
| Khakas | 175 | 3.4 % | 18,392 | 94.9 % |
| Shor | 169 | 1.2 % | 3,117 | 100.0 % |
| Nogai | 154 | 3.2 % | 3,736 | 98.1 % |
| Dolgan | 72 | 1.4 % | 695 | 97.2 % |
| Old Turkic | 60 | 0.0 % | 32,917 | 3.3 % |
| Karaim | 35 | 5.7 % | 8,095 | 91.4 % |
| Chagatai | 28 | 0.0 % | 10,877 | 0.0 % |

For Gagauz, Tuvan, Karachay-Balkar, Karakalpak and Turkmen, more than 80 % of BabelNet's concept lemmas are such copies.

The number of words that are linked to another Turkic language:

| | Old Turkic | Chagatai | Altai | Kumyk | Nogai |
|---|---:|---:|---:|---:|---:|
| TurkicLex | 29,798 | 9,023 | 4,067 | 4,831 | 2,847 |
| BabelNet | 59 | 27 | 555 | 1,284 | 153 |

## 5. Agreement of inferred links with BabelNet

We measure how often BabelNet confirms an inferred link, and do the same for curated and other resources. This is agreement on the links that can be checked, not precision. Only links whose words BabelNet covers count: 40 k of the 134 k concept links and 42 k of the 465 k translations, few of them in the smallest languages.

**Concept links.** The last column leaves out BabelNet's Wiktionary senses, because TurkicLex uses Wiktionary, too.

|  | links | confirmed | without Wiktionary |
|---|---|---:|---:|
| inferred | tier A (translation table; 2+ pivot languages) | 64.5 % | 49.1 % |
| inferred | tier B (translation table; 1 pivot language) | 75.4 % | 68.1 % |
| inferred | tier W (label of a Wikidata item) | 71.6 % | 72.8 % |
| inferred | all | 68.8 % | 65.7 % |
| curated | Open Multilingual Wordnet | 69.7 % | 63.8 % |
| curated | TatWordNet | 54.0 % | 54.8 % |
| curated | BalkaNet Turkish WordNet | 46.7 % | 47.0 % |
| curated | KeNet | 46.2 % | 46.6 % |
| curated | UZWORDNET | 17.2 % | 21.8 % |
| curated | Uyghur WordNet | 21.5 % | 21.5 % |

**Turkic–Turkic translations:**

|  | links | confirmed |
|---|---|---:|
| inferred | similar spelling | 66.4 % |
| inferred | similar spelling and shared concept | 66.1 % |
| inferred | shared concept and 4+ pivot languages | 40.8 % |
| inferred | learned correspondences | 64.5 % |
| inferred | all | 57.6 % |
| attested | Wiktionary | 74.7 % |
| attested | Apertium | 43.4 % |
| attested | other dictionaries | 39.9 % |
| attested | parallel text | 23.7 % |
| attested | word alignment | 19.3 % |

**Per language.** A translation counts for both of its languages. Shares on fewer than 50 links are left out.

| language | inferred concept links | checked | confirmed | inferred translations | checked | confirmed |
|---|---:|---:|---:|---:|---:|---:|
| Kazakh | 13,849 | 5,958 | 74.8 % | 72,653 | 10,339 | 56.6 % |
| Tatar | 5,994 | 1,982 | 62.6 % | 65,613 | 7,562 | 58.7 % |
| Turkish | 23,600 | 11,417 | 60.1 % | 65,223 | 12,303 | 54.5 % |
| Azerbaijani (North) | 15,063 | 6,196 | 70.8 % | 61,826 | 8,805 | 59.4 % |
| Bashkir | 5,745 | 2,416 | 70.3 % | 60,809 | 6,095 | 64.4 % |
| Kyrgyz | 7,859 | 3,014 | 75.3 % | 60,436 | 7,446 | 56.4 % |
| Karakalpak | 1,146 | 255 | 78.4 % | 59,446 | 2,093 | 59.0 % |
| Uzbek | 8,550 | 3,254 | 74.1 % | 58,311 | 9,332 | 55.9 % |
| Crimean Tatar | 2,547 | 594 | 70.4 % | 56,338 | 2,859 | 61.1 % |
| Chuvash | 4,097 | 1,603 | 67.7 % | 54,327 | 5,304 | 66.3 % |
| Uyghur | 3,547 | 364 | 72.5 % | 49,828 | 1,883 | 58.5 % |
| Turkmen | 5,128 | 1,057 | 73.9 % | 46,193 | 2,906 | 46.1 % |
| Yakut (Sakha) | 3,883 | 1,045 | 73.1 % | 25,609 | 2,993 | 60.5 % |
| Kumyk | 1,731 | 155 | 87.7 % | 23,433 | 461 | 37.3 % |
| Tuvan | 1,348 | 325 | 72.9 % | 20,813 | 1,181 | 54.8 % |
| Southern Altai | 2,168 | 207 | 76.3 % | 18,263 | 485 | 34.8 % |
| Karachay-Balkar | 1,601 | 172 | 72.1 % | 18,114 | 1,081 | 64.7 % |
| Gagauz | 1,069 | 74 | 71.6 % | 14,965 | 489 | 54.2 % |
| Nogai | 653 | 70 | 91.4 % | 14,765 | 206 | 43.2 % |
| Khakas | 489 | 59 | 84.7 % | 11,270 | 185 | 23.2 % |
| Shor | 676 | 68 | 79.4 % | 9,328 | 241 | 25.7 % |
| Dolgan | 166 | – | – | 2,480 | 127 | 39.4 % |
| South Azerbaijani | 250 | – | – | 2,408 | 465 | 72.5 % |

**Acceptance rules against simpler methods.** All rows use the same 749,183 candidate pairs that BabelNet can check, of which it confirms 10.5 %. The last four rows rank the candidates by one score and keep as many pairs as our rules accept. Our thresholds were set with BabelNet, which favours our rules.

| rule or ranking | pairs | confirmed |
|---|---:|---:|
| TurkicLex rules | 42,446 | 57.6 % |
| without spelling | 18,078 | 47.6 % |
| without concepts | 18,874 | 63.4 % |
| without step 4 | 41,322 | 57.4 % |
| Shared concept and a pivot | 62,148 | 49.7 % |
| Pivots in 4+ languages | 50,124 | 25.7 % |
| Spelling similarity | 42,446 | 50.3 % |
| Inverse consultation (pooled) | 42,446 | 40.8 % |
| Inverse consultation (best) | 42,446 | 34.8 % |
| Number of pivot languages | 42,446 | 26.4 % |

## 6. What BabelNet does not provide

BabelNet has no:

- inflected forms;
- spellings across the scripts of a language, or Common Turkic forms;
- cognate sets;
- corpus frequencies;
- sizeable vocabularies for languages such as Khakas, Nogai and Chagatai.

In return, BabelNet has glosses, images and a much larger Wikipedia-derived vocabulary for the large languages.

BabelNet is non-commercial as a whole. In TurkicLex, only the NC add-on is.

## Caveats

- **No human evaluation.** The inferred links have not been judged by speakers of the languages.
- **Matching.** Matching is by spelling key only. A word written in another script on the BabelNet side (for example Uzbek Cyrillic) is not matched to its main-script lexeme.
- **WordNet mapping.** Concepts without a Turkish WordNet sense in BabelNet are missing from the concept-level tests on its side.
