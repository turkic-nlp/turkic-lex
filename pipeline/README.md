# Building TurkicLex

This folder builds the TurkicLex graph. There are two ways to run it:

| | starts from | use it to |
|---|---|---|
| `./run.sh extend <release>` | the published release (N-Quads) and your new sources | add dictionaries, corpora or languages for the next version |
| `./run.sh scratch` | the sources only | rebuild everything, or change how sources are merged |

Extending needs no data from earlier builds: the published release is enough.

## Set-up

```bash
cd pipeline
python3 -m pip install -r requirements.txt      # Python 3.10+
python3 -m pytest tests -q                      # a small graph is built, exported, read back and extended (1-2 minutes)
```

Reading back and exporting a full release needs about 30 GB of free disk space and 6 GB of memory (`MEMORY=4GB ./run.sh …` uses less).

## The next version: extend the published release

1. Download the release from [Zenodo](https://zenodo.org/doi/10.5281/zenodo.25495881) and unpack it, e.g. into `../data/turkiclex-2026-12-23/`.
2. Add your sources (next section).
3. Run

   ```bash
   VERSION=2027-06-01 ./run.sh extend ../data/turkiclex-2026-12-23
   ```

The new release is in `data/release/turkiclex-2027-06-01/`; `data/merged/MERGE.md` reports what changed.

What happens to the old data:

- **Entries** keep their identifiers. New words are matched against them with the same rules as in a build from scratch (spelling variants, other scripts, unknown part of speech). `data/merged/changes.parquet` lists the few that changed.
- **Translations, senses, forms, cognates and names** are kept. Where a new source gives the same fact, the support count goes up, and the freer licence wins.
- **Inferred links** are kept. One that a new source attests becomes an attested link. The new and old translations together can give new inferred links.

Old entries do not change among themselves, with two exceptions: an entry known only in a secondary script joins its main-script word when a new source is the first to give that word, and an entry without a part of speech gets one from a new source.

In a test with release 2026-12-23 and two small new dictionaries, all 3,731,153 old entries kept their identifiers, forms, senses and translations. Inference ran again on the whole graph and added about 2,350 links. The test took about 80 minutes on two processor cores.

What the release cannot tell the pipeline: which source a row came from, and which candidates were rejected. So a source that is already in the release should not be added a second time, or its support is counted twice. To replace a source with a newer version, build from scratch.

## Adding a source

**A table** (TSV or CSV) needs no code. Columns named by language code hold words:

```
kaz     ru              pos    gloss
су      вода            NOUN   мөлдір сұйықтық
кітап   книга; книжка   NOUN
```

```bash
python3 -m converters.dictionaries.table --source my-kaz-rus --file words.tsv --layer core
```

`--help` lists the other columns (examples, inflected forms) and how to rename the columns of a file.

**Any other format** needs a converter. It reads `data/raw/<source>/` and writes the tables of `converters/common/schema.py` to `data/interim/<source>/`:

```python
from converters.common.io import Output

with Output("my-source", layer="core") as out:
    out.add("entries", {"src_entry_id": "1", "lang": "kaz", "lemma": "су", "upos": "NOUN"})
    out.add("translations", {"src_lang": "kaz", "src_lemma": "су", "src_upos": "NOUN",
                             "tgt_lang": "ru", "tgt_lemma": "вода", "tgt_upos": "NOUN", "evidence": "my-source"})
```

The existing converters are examples for JSON, XML, CLDF, PDF and corpora. Every conversion writes a `REPORT.md` with counts, dropped records and random examples: read it before merging.

For every source:

- `--layer` / `layer=` decides the part of the release: `cc0` or `core` (open), `gpl`, `nc` (non-commercial, or no clear licence), `eval` (never released).
- Add it to `config/attribution.json`. The export names sources that are missing there.

**A corpus:** `scripts/count_corpora.sh` counts word forms (FineWeb-2, HPLT, Leipzig, Wikipedia); `converters/corpora/corpus_lexemes.py` turns frequent unknown forms into entries with the analysers of [TurkicNLP](https://github.com/turkic-nlp/turkicnlp).

**Parallel text:** `converters/parallel/bitext.py` and `align.py` turn sentence pairs into aligned word pairs.

## From scratch

```bash
python3 scripts/download.py --list                         # what is fetched, and the sources that need a manual step
python3 scripts/download.py --extract --include-large      # all sources of config/sources.json
python3 scripts/filter_wikidata_dump.py                    # Turkic part of the Wikidata dump (streamed, several hours)
./scripts/count_corpora.sh                                 # word counts from web corpora (several hours)
./converters/run_all.sh                                    # raw files -> data/interim/
./run.sh scratch                                           # merge, infer, export
```

- **Not every source can be fetched again by script.** Some dictionaries were read from websites or PDF files. Their converters are in `converters/dictionaries/web_dicts.py`, their content is in the published release.
- **Online sources change,** so a rebuild gives a newer graph, not a byte-identical copy of an old release.
- **Entries from corpora** need the merged graph: run `./run.sh scratch`, then `converters.corpora.corpus_lexemes --lang all`, then `./run.sh scratch` again. In the same way, `evaluation.lemma_check` finds inflected forms that a source lists as words; the next merge joins them to their base word.

## The steps

| step of `run.sh` | module | what it does |
|---|---|---|
| base | `converters.merge.base` | reads a release back into tables (`extend` only) |
| normalize | `converters.normalize.run` | repairs spellings and marks, adds the Common Turkic form and the matching key, flags what is not a word |
| merge | `converters.merge.build` | joins the words of all sources and the release into entries; links forms, senses, translations, names, cognates |
| lemmatize | `converters.merge.lemmatize` | maps corpus words and listed forms to entries |
| infer | `converters.merge.concepts`, `.translate`, `.cognates` | attaches words to concepts, infers translations, scores cognates |
| test | `tests/` | checks references, identifiers, licence layers and coverage |
| export | `scripts/export_kg.py` | writes N-Quads, metadata, attribution and a syntax check |

`FROM=<step>` starts at a later step, e.g. `FROM=infer ./run.sh extend ../data/turkiclex-2026-12-23`. The method is described in [docs/METHOD.md](../docs/METHOD.md).

More rounds of inference (`ROUNDS=2`) build on the concepts found before. In release 2026-12-23 the second round was rejected, because too few of its links agreed with BabelNet; hence one round is the default. The check needs your own BabelNet extraction (`evaluation/babelnet.py`); without it, no round is rejected.

## After a build

```bash
python3 -m evaluation.audit                                # ~40 kinds of possible errors, with counts and examples
python3 -m evaluation.lang_stats --langs kaz,tat           # coverage per language
python3 scripts/build_turkicnlp_lexicon.py --version 2027-06-01 --tag v0.2.0 --toolkit <turkicnlp> \
        --previous <folder with the look-up files of the last version>                              # files for TurkicNLP
```

`--previous` keeps the corpus words of the last look-up files, because the N-Quads do not hold them.

## Folders

```
run.sh            the whole build
config/           languages, sources, licence layers, attribution, rules for entries from corpora
converters/       common/ (table format, normalisation), one folder per kind of source, merge/ (merging and inference)
scripts/          downloads, corpus counts, export, TurkicNLP look-up files
evaluation/       audit, coverage, comparison with BabelNet
ontology/         the TurkicLex vocabulary
tests/
data/             everything the build reads and writes (not in git)
```
