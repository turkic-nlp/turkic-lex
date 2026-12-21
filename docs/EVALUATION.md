# TurkicLex compared with BabelNet 5.3

This document compares the 21 December 2026 TurkicLex build with the BabelNet 5.3 Turkic extraction. BabelNet is non-commercial: we use it for evaluation only, and nothing from it enters TurkicLex. The tables were computed in the TurkicLex build repository (`data/eval/babelnet_comparison/`) from the merged tables and the BabelNet extraction, which is not redistributed.

## How words are matched

| | BabelNet side | TurkicLex side |
|---|---|---|
| Words | Concept senses, with named entities left out (1.29 M rows, 27 Turkic languages) | Lexemes |
| Concept-level tests | Senses in synsets that BabelNet maps to a WordNet 3.0 offset (345 k rows) | Wordnet senses and accepted concept links |

Both sides use the same matching key:

- lower case with the Turkish I/İ rule;
- hyphen equals space;
- apostrophe variants unified.

## 1. Basic vocabulary: the Swadesh 100 list

The test asks, for each language, whether it has a word for each concept of the Swadesh 100 list. The concepts are those of the English word in WordNet. Five pronouns and determiners have no WordNet synset, which leaves 95 words. We use only the 84 of them for which BabelNet has a WordNet-mapped synset at all, so that BabelNet is not penalised for its mapping gaps.

The TurkicLex count includes a word linked to the concept or translated directly from the English word.

| lang | BabelNet | TurkicLex | TurkicLex only | BabelNet only |
|---|---:|---:|---:|---:|
| aze | 53 | 84 | 31 | 0 |
| bak | 46 | 84 | 38 | 0 |
| kaz | 52 | 84 | 32 | 0 |
| sah | 40 | 84 | 44 | 0 |
| tat | 46 | 84 | 38 | 0 |
| tuk | 37 | 84 | 47 | 0 |
| tur | 84 | 84 | 0 | 0 |
| uig | 44 | 84 | 40 | 0 |
| uzb | 48 | 84 | 36 | 0 |
| chv | 45 | 83 | 38 | 0 |
| crh | 33 | 83 | 50 | 0 |
| kir | 57 | 83 | 26 | 0 |
| kum | 12 | 83 | 71 | 0 |
| nog | 7 | 83 | 76 | 0 |
| ota | 22 | 83 | 61 | 0 |
| alt | 13 | 82 | 69 | 0 |
| kaa | 15 | 82 | 67 | 0 |
| tyv | 26 | 81 | 55 | 0 |
| krc | 23 | 80 | 57 | 0 |
| kjh | 15 | 77 | 62 | 0 |
| gag | 17 | 75 | 58 | 0 |
| cjs | 10 | 70 | 60 | 0 |
| dlg | 13 | 70 | 57 | 0 |
| otk | 7 | 68 | 61 | 0 |
| chg | 3 | 47 | 44 | 0 |
| kdr | 6 | 47 | 42 | 1 |
| azb | 34 | 41 | 19 | 12 |

TurkicLex covers at least 80 of the 84 concepts in 19 languages; BabelNet does so only for Turkish. The median coverage is 83 for TurkicLex and 26 for BabelNet. BabelNet has a basic word that TurkicLex lacks only in South Azerbaijani (12 concepts) and Karaim (1).

This test measures coverage, not correctness. A direct translation of an ambiguous English word (*bark*, *lie*) can be a different sense.

## 2. Test cases: one concept across all languages

For each concept, the table lists the lemmas each resource has for that WordNet synset. The full lists are in `concept_test_cases.csv`.

| concept | languages with a word in BabelNet | in TurkicLex | only in TurkicLex |
|---|---:|---:|---:|
| water (14845743-n) | 14 | 24 | 10 |
| eat (01168468-v) | 5 | 17 | 12 |
| bird (01503061-n) | 14 | 26 | 12 |
| tongue, organ (05301072-n) | 17 | 15 | 0 |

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

The Uyghur entries are noisy. For *water*, *bird* and *tongue*, Uyghur in TurkicLex also lists wrong words such as *rain*, *urine* and *key* (of a keyboard). For *water*, all eleven wrong Uyghur senses come from Uyghur WordNet, which BabelNet confirms only 10 % of the time (Section 5). These anchors are a known weak source.

Two concepts were left out of the table above because BabelNet has no mapped Turkish sense for them, which would make the comparison unfair:

- *fire* (14842847-n): no mapped Turkish sense at all;
- *stone* (09416076-n): only Turkish *kaya* and Kyrgyz *таш* are mapped.

## 3. Word senses on WordNet concepts

For each language, the table counts (word, WordNet concept) pairs: BabelNet's WordNet-mapped senses against TurkicLex's wordnet senses plus accepted concept links.

| lang | BabelNet pairs | BabelNet concepts | TurkicLex pairs | TurkicLex concepts | in both |
|---|---:|---:|---:|---:|---:|
| tur | 171,381 | 64,656 | 76,361 | 36,301 | 23,199 |
| uzb | 42,355 | 11,042 | 71,201 | 32,316 | 4,770 |
| uig | 4,492 | 2,592 | 63,030 | 21,185 | 888 |
| tat | 16,017 | 7,535 | 21,949 | 10,455 | 2,813 |
| aze | 36,681 | 15,965 | 17,003 | 11,742 | 6,085 |
| kaz | 19,316 | 12,724 | 16,700 | 11,792 | 6,262 |
| kir | 10,750 | 8,209 | 10,013 | 7,124 | 3,497 |
| tuk | 3,073 | 2,408 | 6,639 | 4,704 | 1,471 |
| bak | 8,260 | 5,316 | 6,389 | 5,139 | 2,208 |
| ota | 1,042 | 778 | 5,074 | 3,458 | 0 |
| chv | 6,655 | 5,012 | 4,558 | 3,909 | 1,248 |
| sah | 4,291 | 2,934 | 4,319 | 3,452 | 1,141 |
| crh | 2,321 | 1,798 | 3,359 | 2,608 | 847 |
| alt | 459 | 370 | 2,328 | 1,655 | 202 |
| kum | 247 | 215 | 2,072 | 1,542 | 184 |
| krc | 983 | 600 | 1,858 | 1,385 | 255 |
| tyv | 936 | 779 | 1,548 | 1,238 | 329 |
| kaa | 1,466 | 1,051 | 1,249 | 1,130 | 323 |
| gag | 745 | 630 | 1,174 | 1,004 | 154 |
| nog | 108 | 106 | 829 | 744 | 85 |
| cjs | 105 | 98 | 770 | 612 | 74 |
| otk | 41 | 39 | 764 | 489 | 0 |
| kjh | 115 | 107 | 674 | 562 | 82 |
| azb | 9,776 | 6,902 | 245 | 244 | 121 |
| dlg | 45 | 41 | 191 | 181 | 29 |
| kdr | 23 | 17 | 113 | 92 | 7 |
| chg | 18 | 14 | 102 | 85 | 0 |
| **all** | **341,701** | | **320,512** | | **56,274** |

**Where TurkicLex has more:** 19 of the 27 languages. It has 6 to 8 times as many pairs in Nogai, Shor, Khakas and Kumyk, and 14 times as many in Uyghur.

**Where BabelNet has more:** Turkish, Azerbaijani, Kazakh, Kyrgyz, Bashkir, Chuvash, Karakalpak and South Azerbaijani. Much of this comes from Wikipedia redirects and Wikidata labels attached to WordNet concepts, for example *su (molekül)* and *avifauna*. The two resources are complementary there.

## 4. Turkic–Turkic word pairs

BabelNet links two words when they share a synset. TurkicLex links them through direct translations plus accepted inferred translations.

| | BabelNet | TurkicLex |
|---|---:|---:|
| Turkic–Turkic word pairs | 4,219,507 | 1,977,927 |
| of which with different spellings | 2,181,616 | |
| from dictionaries | | 1,498,650 |
| inferred only | | 479,277 |
| pairs in both | 223,205 | 223,205 |

Half of BabelNet's pairs join identical strings. Most of these come from labels copied unchanged into many languages, such as surnames, numbers and Chinese characters typed as "concepts". The next table shows how much of each language's BabelNet vocabulary is copied this way. "Copied" means the same spelling in the same synset in six or more Turkic languages.

| lang | BabelNet concept lemmas | of which copied | TurkicLex lexemes (no names) | BabelNet lemmas also in TurkicLex |
|---|---:|---:|---:|---:|
| tur | 419,442 | 5.0 % | 457,890 | 14.0 % |
| aze | 142,208 | 14.8 % | 53,147 | 9.0 % |
| kaz | 115,625 | 18.3 % | 88,992 | 14.4 % |
| uzb | 109,150 | 19.4 % | 86,027 | 11.8 % |
| tat | 89,485 | 21.3 % | 81,258 | 8.8 % |
| kir | 55,652 | 30.7 % | 54,516 | 14.8 % |
| bak | 38,947 | 48.6 % | 74,987 | 15.3 % |
| chv | 36,496 | 58.0 % | 34,420 | 9.6 % |
| sah | 25,676 | 65.7 % | 38,808 | 10.9 % |
| tuk | 22,735 | 82.2 % | 36,794 | 10.8 % |
| uig | 21,545 | 77.5 % | 412,057 | 8.9 % |
| kaa | 19,557 | 86.2 % | 97,800 | 4.0 % |
| gag | 18,698 | 89.9 % | 5,204 | 3.0 % |
| tyv | 18,548 | 90.2 % | 22,691 | 5.1 % |
| krc | 17,612 | 94.9 % | 8,575 | 3.0 % |
| crh | 11,042 | 42.9 % | 28,880 | 12.7 % |
| kjh | 175 | 3.4 % | 18,505 | 98.9 % |
| alt | 620 | 3.2 % | 4,907 | 64.2 % |
| nog | 154 | 3.2 % | 3,763 | 100 % |

For Gagauz, Tuvan, Karachay-Balkar, Karakalpak and Turkmen, more than 80 % of BabelNet's "concept" lemmas are such copies. Examples are *smollett*, *lohmeyer*, *u+8a9e* and *了*. Their genuine vocabulary in BabelNet is a few thousand words or fewer.

For the smallest languages (Khakas, Nogai, Shor, Dolgan, Karaim), BabelNet's few hundred words come from Wiktionary, and TurkicLex contains all or almost all of them.

The low overlap in the large languages (9–15 %) has two causes. BabelNet's lemmas are mostly multi-word Wikipedia titles. TurkicLex's lexemes are dictionary words plus corpus-attested words.

The words that each language has linked to another Turkic language (from `turkic_turkic_pairs_per_language.csv`):

| | Old Turkic | Chagatai | Altai | Kumyk | Nogai |
|---|---:|---:|---:|---:|---:|
| TurkicLex | 30,214 | 9,015 | 4,109 | 4,880 | 2,861 |
| BabelNet | 59 | 27 | 556 | 1,284 | 153 |

## 5. Precision against BabelNet, as a lower bound

BabelNet is incomplete, so the share of TurkicLex links that it confirms is a lower bound on precision. We compare each inferred tier with curated data measured the same way.

**Concept links:**

| link type | confirmed |
|---|---:|
| inferred, tier A | 60.8 % |
| inferred, tier B | 74.4 % |
| inferred, tier W | 72.8 % |
| round 1 overall | 69.8 % |
| curated: Open Multilingual Wordnet | 74.5 % |
| curated: TatWordNet | 54.3 % |
| curated: BalkaNet | 47.8 % |
| curated: KeNet | 46.3 % |
| curated: Uyghur WordNet | 10.3 % |

**Turkic–Turkic translations:**

| link type | confirmed |
|---|---:|
| inferred, round 1 | 58.9 % of 44,224 evaluable |
| existing, from Wiktionary | 75.7 % |
| existing, from flat dictionaries | 42.4 % |
| existing, from Apertium | 45.2 % |
| existing, from corpus alignment | 21.4 % |

Inferred links are therefore at the level of the curated resources that the graph is built from. They are not perfect: a lower bound of 59–70 % means at least that share is right.

## 6. What BabelNet does not provide

BabelNet has no:

- inflected forms (TurkicLex: 8.6 M Turkic forms);
- CTS transliteration or links between scripts within a language;
- cognate sets or sound correspondences;
- corpus frequencies;
- coverage of Shor, Khakas, Nogai, Altai, Dolgan, Karaim or Chagatai beyond a few hundred Wiktionary words.

In return, BabelNet has named entities, glosses, images and a much larger Wikipedia-derived Turkish vocabulary. TurkicLex keeps names in a separate `names` table, which this comparison does not count.

BabelNet is non-commercial as a whole. Most of TurkicLex is open (CC BY-SA 4.0, with a GPL add-on); only the NC add-on is non-commercial.

## Caveats

- **Data version.** All numbers are from the 21 December 2026 build, before the final rebuild that merges more inflected forms and duplicates. Re-run the comparison after that build.
- **Matching.** Matching is by spelling key only. A word written in another script on the BabelNet side (for example Uzbek Cyrillic) is not matched to its main-script lexeme.
- **WordNet mapping.** The extraction maps BabelNet synsets to WordNet only through Turkish WordNet senses. Concepts without one are invisible to the concept-level tests on both sides. This is why the Swadesh test uses the 84 mapped words.
