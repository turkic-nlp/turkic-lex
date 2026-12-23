"""Threshold of the step-1b evidence score per language, from judged review samples.

    python3 -m evaluation.calibrate_corpus_lexemes                    # report every judged language
    python3 -m evaluation.calibrate_corpus_lexemes --target 0.85 --write

Input: data/eval/corpus_lexemes_<lang>_review.tsv (written by converters.corpora.corpus_lexemes: accepted lemmas and
some just below the threshold, with their score) with the last column filled in: ok, or wrong-lemma / foreign /
name / junk. For each language: precision of the judged lemmas at each score cut, and the lowest cut whose
precision is >= --target with at least --min-judged judged lemmas above it. --write stores it as 'accept_score' in
config/corpus_rules.json (the next step-1b run then accepts new lemmas by score instead of the fixed rule).
"""
import argparse
import csv
import glob
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EVAL = os.environ.get("TURKICLEX_EVAL") or os.path.join(ROOT, "data", "eval")
RULES = os.path.join(ROOT, "config", "corpus_rules.json")


def judged(path):
    rows = []
    with open(path, encoding="utf-8") as f:
        r = csv.reader(f, delimiter="\t")
        head = next(r, [])
        if "score" not in head:
            return rows                                 # an older sample without scores
        i_s, i_j = head.index("score"), len(head) - 1
        for row in r:
            if len(row) <= i_j or not row[i_j].strip() or not row[i_s].strip():
                continue
            rows.append((float(row[i_s]), row[i_j].strip().lower() == "ok"))
    return rows


def calibrate(rows, target, min_judged):
    rows = sorted(rows, reverse=True)
    best, table = None, []
    ok = 0
    for n, (s, good) in enumerate(rows, 1):
        ok += good
        if n == len(rows) or rows[n][0] < s:            # a cut between distinct scores
            p = ok / n
            table.append((s, n, p))
            if n >= min_judged and p >= target:
                best = s
    return best, table


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--target", type=float, default=0.85, help="precision wanted for new lemmas")
    ap.add_argument("--min-judged", type=int, default=40)
    ap.add_argument("--write", action="store_true", help="store the thresholds in config/corpus_rules.json")
    a = ap.parse_args(argv)
    found = {}
    for path in sorted(glob.glob(os.path.join(EVAL, "corpus_lexemes_*_review.tsv"))):
        lang = os.path.basename(path)[len("corpus_lexemes_"):-len("_review.tsv")]
        rows = judged(path)
        if not rows:
            continue
        best, table = calibrate(rows, a.target, a.min_judged)
        allp = sum(g for _, g in rows) / len(rows)
        print("{}: {} judged, {:.0%} ok overall; threshold for {:.0%}: {}".format(
            lang, len(rows), allp, a.target, "none reached" if best is None else "{:.2f}".format(best)))
        for s, n, p in table[::max(1, len(table) // 8)]:
            print("   score >= {:.2f}: {:>4} judged, {:.0%} ok".format(s, n, p))
        if best is not None:
            found[lang] = round(best, 2)
    if not found:
        print("no judged review files with scores in " + EVAL)
    if a.write and found:
        with open(RULES, encoding="utf-8") as f:
            cfg = json.load(f)
        for lang, t in found.items():
            cfg.setdefault(lang, {})["accept_score"] = t
        tmp = RULES + ".new"
        with open(tmp, "w", encoding="utf-8") as f:
            f.write(json.dumps(cfg, ensure_ascii=False, indent=1) + "\n")
        os.replace(tmp, RULES)
        print("written: " + ", ".join("{}={}".format(k, v) for k, v in sorted(found.items())))
    return 0


if __name__ == "__main__":
    sys.exit(main())
