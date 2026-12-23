"""Unified table schema. Every converter writes only these tables and columns.

Notes:
  entries.extra      free JSON-ish text for source-specific attributes (inflection class, IRIs, flags)
  forms.extra        same
  senses.extra       same (e.g. sense labels of translation boxes, wordnet synset ids)
  translations.extra same (e.g. Apertium tag strings, Wiktionary page)
  entities           + script, name_norm, kind (label/alias/sitelink/mul), quality
  descriptions       wd_item, lang, script, text, layer                     (Wikidata descriptions = short glosses)
  statements         wd_item, prop, value, layer                            (Wikidata P31/P279/P361/P527/P1566/P8814)
  relations          src_id, relation, tgt_id, source, layer                (wordnet synset/sense relations)
  attestations       lang, word, word_norm, kind (lemma|form|stem), upos, freq   (usage evidence for confidence scores)
"""

TABLES = {
    "entries": ["src_entry_id", "lang", "script", "lemma", "lemma_norm", "upos", "src_pos", "etym_no",
                "source", "layer", "quality", "extra"],
    "forms": ["src_entry_id", "form", "script", "kind", "tags", "source", "extra"],
    "senses": ["src_sense_id", "src_entry_id", "gloss", "gloss_lang", "examples", "domain", "ili", "pwn30",
               "wd_item", "source", "layer", "extra"],
    "translations": ["src_lang", "src_lemma", "src_upos", "src_sense_id", "tgt_lang", "tgt_lemma", "tgt_upos",
                     "tgt_sense_id", "pivot", "relation", "direction", "source", "evidence", "layer", "extra"],
    "concepts": ["concept_key", "ili", "pwn30", "oewn", "wd_item", "definition_en", "source"],
    "cognates": ["set_id", "lang", "form", "concept", "source", "layer"],
    "entities": ["wd_item", "lang", "script", "name", "name_norm", "kind", "site", "quality", "layer"],
    "descriptions": ["wd_item", "lang", "script", "text", "layer"],
    "statements": ["wd_item", "prop", "value", "layer"],
    "relations": ["src_id", "relation", "tgt_id", "source", "layer"],
    # evidence that a word is in use: corpus/treebank counts, frequency lists, spelling dictionaries, word lists
    "attestations": ["lang", "word", "word_norm", "kind", "upos", "freq", "source", "layer", "extra"],
}

FORM_KINDS = {"canonical", "variant", "inflected", "romanization", "alternative", "redirect", "form_of"}
RELATIONS = {"equivalent", "broader", "narrower", "related"}
QUALITY = {"gold", "silver", "bronze"}
