# Changes between releases

## 2026-12-23

The same sources and the same method again. A scan of all entries for wrong characters, scripts and languages found these errors:

| | 2026-12-22 | 2026-12-23 |
|---|---:|---:|
| Turkic entries | 1,913,158 | 1,904,186 |
| entries in all languages | 3,740,127 | 3,731,153 |
| forms (all languages) | 13,459,933 | 13,452,803 |
| inferred Turkic–Turkic translations | 472,649 | 465,174 |
| triples | 234,578,621 | 234,187,658 |

- **Words of other languages in Kazakh (3,151 removed).** Kazakh Wiktionary also describes foreign words, such as *Alabamo* or *Ярославская область*. They had been filed as Kazakh.
- **English in Kazakh (2,303 removed).** Cross-references and labels of an English–Kazakh dictionary, such as *= fridge* or *pp of shear*.
- **Karakalpak in Uyghur (1,047 removed).** The Uyghur side of Apertium's Kazakh–Uyghur dictionary is Karakalpak, such as *gu'mansız*. The same words had also come in through PanLex.
- **Marks on words (2,339 entries).** Dictionary, markup and software marks, such as *бочка \**, *=ма*, *w:tr:Fırat* or a homograph number (*otar II*). The word was repaired, and joined the entry with the same spelling if there was one. 281 entries without a usable word are gone.
- **Notation of cognate lists (552 entries).** *? sez* is now *sez*, *bi:r* is *biːr*. 11 entries are gone. The members of cognate sets were repaired in the same way.
- **Wrong letters (386 entries).** Look-alike letters of another script (Chuvash *вǎл*, now *вӑл*), broken font encodings (Tatar *кыяфђт*, now *кыяфәт*) and *ș* for *ş*. 24 entries could not be repaired and are gone.
- **Plain numbers (640 removed).** Symbols such as *₺* stay.
- **Empty places of inflection templates (6,324 forms removed),** such as `{{{15}}}`.
- **Uyghur WordNet (45,017 meanings removed).** It was built automatically. The 2,012 words that it gives more than ten concepts lost these meanings, and 4,164 inferred translations that had rested on them are no longer accepted.
- **Confidence of inferred senses:** 0.65, 0.75 and 0.72 for tiers A, B and W (before: 0.61, 0.74 and 0.73). The old values had been measured with links of an inference round that was rolled back.
- **Names without a Wikidata item (114,239).** They all hung on one empty entity. Each now has an entity of its own.

Identifiers of removed, joined and repaired entries no longer exist. All other identifiers are the same.

All numbers in the TurkicLex paper refer to this release.

## 2026-12-22

The same sources and the same method as 2026-12-21, with four repairs. They were found while building the word look-up of the TurkicNLP toolkit.

| | 2026-12-21 | 2026-12-22 |
|---|---:|---:|
| Turkic entries | 1,922,739 | 1,913,158 |
| entries in all languages | 3,749,708 | 3,740,127 |
| forms (all languages) | 13,460,941 | 13,459,933 |
| inferred Turkic–Turkic translations | 475,841 | 472,649 |
| triples | 234,854,366 | 234,578,621 |

- **Entries in the wrong script (6,736).** Entries known only in a script other than the language's main one, such as Kazakh words from Latin-script word lists or Karakalpak words in Cyrillic, joined the main-script entry with the same Common Turkic spelling. Most are Karakalpak (4,660) and Kazakh (1,096). An entry joined only if exactly one word fits.
- **English and Russian words (2,813).** English words filed under Kazakh, Tatar, Kyrgyz and Chuvash (1,952) and Russian dictionary words filed under Turkmen (861) are gone.
- **Capital letters (32).** Entries that differed only in capitals (or in dotted and dotless i, like Crimean Tatar *Iraq* and *İraq*) became one. A name and a common noun with the same spelling, such as Kazakh *Арман* and *арман*, are two words and stay two entries.
- **Karakalpak ў** is *v* in the Common Turkic form, like Latin *w*. It was *ö*.

Identifiers of the removed and joined entries no longer exist. All other identifiers are the same.
