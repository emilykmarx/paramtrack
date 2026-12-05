#!/usr/bin/env python3
"""Sample the (key, label) pairs on which the full and baseline arms' consensus differ, in Q1 (accessible) or Q2
(influences), for judging by hand (or by an agent that reads the module's code), blind: the judge doesn't see which
arm has a pair.

Usage: sample_disagreements.py <refine_matches dir> --pages <param_influence dir> --module <m> --out <dir>
  [--question q1|q2] [--reps 1,2,3,4,5] [--n 10] [--controls 4] [--seed 0] [--append]

A pair is in an arm's consensus if a majority of the arm's runs (<module>-r<n>, <module>-baseline-r<n>; compare_runs.load)
have it. --question q1 compares the arms' Q1 accessible (key, label) pairs; q2 (the default) their Q2 pairs, but only
among pairs both arms' Q1 consensus has (both consider the key accessible in the message's ancestries; an inaccessible
key is a de facto Q2 "no"), so a Q2 difference isn't a Q1 difference in disguise. Samples --n pairs of each direction: full only (in the full consensus, in at most a minority of baseline
runs) and baseline only (the reverse), plus --controls pairs in both consensuses (to calibrate the judge), shuffled
together. Writes, in --out:
- <module>-pairs.csv: id, key, section, message_label: what the judge sees;
- <module>-pools.json: how many pairs each direction had (e.g. {"full only": 516, ...});
- <module>-key.csv: id, direction (full only, baseline only, both), full_runs, baseline_runs (how many have it),
  full_weights, baseline_weights (each run's): for unblinding (score_judgments.py).
Prints how many pairs each direction had to sample from.

--append: add to an existing sample instead, for replacing pairs the judge found arguable (score_judgments.py): per
direction, draws as many new pairs (not yet in <module>-key.csv) as that direction's arguable verdicts in
<module>-verdicts.csv (column clarity), so it again has --n (--controls for "both") clear pairs if the pool allows;
new ids continue after the existing ones, appended to both files (and listed in <module>-new.csv). --oversample 2
draws twice as many, since replacements can be arguable too (the extra clear ones are scored as well)."""
import argparse
import csv
import json
import os
import random
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import compare_runs as cr  # noqa: E402


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("dir")
    ap.add_argument("--pages", required=True)
    ap.add_argument("--module", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--reps", default="1,2,3,4,5")
    ap.add_argument("--question", choices=("q1", "q2"), default="q2")
    ap.add_argument("--n", type=int, default=10)
    ap.add_argument("--controls", type=int, default=4)
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--append", action="store_true")
    ap.add_argument("--oversample", type=float, default=1.0,
                    help="with --append, draw this many times the pairs still needed (arguable ones get replaced too)")
    a = ap.parse_args()
    m, inp = a.module, cr.Inputs(a.pages, a.module)
    arms = {}
    for arm, fmt in (("full", "{m}-r{r}"), ("baseline", "{m}-baseline-r{r}")):
        runs = [cr.load(f"{a.dir}/{fmt.format(m=m, r=r)}", inp) for r in a.reps.split(",")
                if os.path.exists(f"{a.dir}/{fmt.format(m=m, r=r)}/q2_answer.csv")]
        if a.question == "q1":
            arms[arm] = [({(k, l) for _, k, l in run[0]}, {}) for run in runs]  # (Q1 accessible pairs, no weights)
        else:
            arms[arm] = [(run[1], run[4], {(k, l) for _, k, l in run[0]}) for run in runs]  # (Q2 pairs, weights, Q1)

    q1_both = None
    if a.question == "q2":  # (pairs both arms' Q1 consensus has)
        q1c = {}
        for arm in arms:
            n = len(arms[arm])
            c1 = {}
            for _, _, q1 in arms[arm]:
                for p in q1:
                    c1[p] = c1.get(p, 0) + 1
            q1c[arm] = {p for p, c in c1.items() if c > n / 2}
        q1_both = q1c["full"] & q1c["baseline"]
        arms = {arm: [(q2, w) for q2, w, _ in rs] for arm, rs in arms.items()}

    def count(arm, p):
        return sum(p in q2 for q2, _ in arms[arm])

    def consensus(arm):
        n = len(arms[arm])
        return {p for q2, _ in arms[arm] for p in q2 if count(arm, p) > n / 2}

    full, base = consensus("full"), consensus("baseline")
    pools = {"full only": sorted(full - {p for p in full if count("baseline", p) > len(arms["baseline"]) / 2}),
             "baseline only": sorted(base - {p for p in base if count("full", p) > len(arms["full"]) / 2}),
             "both": sorted(full & base)}
    if q1_both is not None:
        pools = {d: [p for p in ps if p in q1_both] for d, ps in pools.items()}
    if not a.append:  # (each direction's pool size, for score_judgments.py's estimates)
        json.dump({d: len(ps) for d, ps in pools.items()}, open(f"{a.out}/{m}-pools.json", "w")) \
            if os.makedirs(a.out, exist_ok=True) is None else None
    rnd = random.Random(a.seed)
    want = {"full only": a.n, "baseline only": a.n, "both": a.controls}
    first, mode = 1, "w"
    if a.append:
        key = list(csv.DictReader(open(f"{a.out}/{m}-key.csv", newline="")))
        pairs = {r["id"]: (r["key"], r["message_label"]) for r in csv.DictReader(open(f"{a.out}/{m}-pairs.csv", newline=""))}
        verdicts = {r["id"].strip(): r for r in csv.DictReader(open(f"{a.out}/{m}-verdicts.csv", newline=""))}
        for d in want:
            ids = [r["id"] for r in key if r["direction"] == d]
            clear = sum(1 for i in ids if (verdicts.get(i) or {}).get("clarity", "").strip() == "clear")
            need = max(0, want[d] - clear - sum(1 for i in ids if i not in verdicts))  # (unjudged: still pending)
            want[d] = round(need * a.oversample)
            pools[d] = [p for p in pools[d] if p not in set(pairs.values())]
        first, mode = max(int(r["id"]) for r in key) + 1, "a"
    picked = [(d, p) for d, k in want.items() for p in rnd.sample(pools[d], min(k, len(pools[d])))]
    rnd.shuffle(picked)
    os.makedirs(a.out, exist_ok=True)
    with open(f"{a.out}/{m}-pairs.csv", mode, newline="") as f, open(f"{a.out}/{m}-key.csv", mode, newline="") as g, \
            open(f"{a.out}/{m}-new.csv", "w", newline="") as h:
        wp, wk, wn = csv.writer(f), csv.writer(g), csv.writer(h)
        wn.writerow(["id", "key", "section", "message_label"])
        if mode == "w":
            wp.writerow(["id", "key", "section", "message_label"])
            wk.writerow(["id", "direction", "full_runs", "baseline_runs", "full_weights", "baseline_weights"])
        for i, (d, (k, lab)) in enumerate(picked, first):
            wp.writerow([i, k, inp.section_of.get(k, ""), lab])
            wn.writerow([i, k, inp.section_of.get(k, ""), lab])
            ws = {arm: ";".join("-" if (k, lab) not in q2 else str(w.get((k, lab))) for q2, w in arms[arm])
                  for arm in arms}
            wk.writerow([i, d, count("full", (k, lab)), count("baseline", (k, lab)), ws["full"], ws["baseline"]])
    print(f"{m}: full only {len(pools['full only'])}, baseline only {len(pools['baseline only'])}, both "
          f"{len(pools['both'])} (left to draw from); sampled {len(picked)}"
          + (f" ({', '.join(f'{d} {k}' for d, k in want.items())})" if a.append else ""))


if __name__ == "__main__":
    main()
