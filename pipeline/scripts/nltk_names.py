"""Map NLTK's synset names to Princeton WordNet 3.0 offsets, for converters.wordnets.uyghur_wordnet.

    pip install nltk && python3 -c "import nltk; nltk.download('wordnet')"
    python3 scripts/nltk_names.py            # -> data/raw/cili/pwn30-nltk-names.tsv
"""
import os

from nltk.corpus import wordnet

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
out = os.path.join(ROOT, "data", "raw", "cili", "pwn30-nltk-names.tsv")
os.makedirs(os.path.dirname(out), exist_ok=True)
with open(out, "w", encoding="utf-8") as fh:
    fh.write("# NLTK synset name -> Princeton WordNet 3.0 offset-pos (generated from NLTK's wordnet corpus, WordNet licence)\n")
    for s in wordnet.all_synsets():
        fh.write("{}\t{:08d}-{}\n".format(s.name(), s.offset(), s.pos()))
print(out)
