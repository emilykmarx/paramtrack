#!/usr/bin/env python3
"""Unblind the judged samples of sample_disagreements.py: per module and direction (full only, baseline only, both),
how many of the sampled pairs the judge found to influence the message (verdict yes), not (no), or couldn't tell.

Usage: score_judgments.py <judging dir> [--modules m,...] [--out <file.md>]

Reads <module>-key.csv (sample_disagreements.py) and <module>-verdicts.csv (id, verdict, confidence, how, code,
non_receiver_only[, clarity, why_arguable]) for each module that has both. With a clarity column, only the pairs the
judge marked clear are scored; the arguable ones are counted separately (an arm whose extras are mostly arguable
differs from the other mainly in how rules are read). <module>-rulings.csv (id, verdict, ruling[, ...]), if present,
settles pairs by the user's rulings: such a pair counts as clear with the ruling's verdict (also overriding a
judge's clear verdict that a ruling contradicts); a ruling's verdict "arguable" makes the pair arguable. E.g. "full only: 7/10 yes, 2 no, 1 unsure" means 7 of the pairs only
the full runs' consensus has are right, so the full arm's extras are mostly real influence the baseline missed. Also
lists every "no" with the judge's reason, for checking.

With <module>-pools.json (sample_disagreements.py), also estimates, per arm, how many of its extras are right and wrong:
an arm's extras (pairs only its consensus has) times the share of its clear sampled extras judged yes, e.g. Caddy full
only: 516 pairs x 5/9 = ~287 right, ~229 wrong. Right extras of one arm are pairs the other arm misses (its recall
loss); wrong extras count against the arm's own precision. Arguable pairs are left out of the shares, so the estimates
cover only the part of each pool like the clear pairs."""
import argparse
import collections
import csv
import json
import os

ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
ap.add_argument("dir")
ap.add_argument("--modules", default="prometheus,alertmanager,caddy,etcd,grafana,kube-apiserver")
ap.add_argument("--out")
a = ap.parse_args()

DIRS = ("full only", "baseline only", "both")
lines = ["| module | " + " | ".join(DIRS) + " |", "|---|" + "---|" * len(DIRS)]
details, est = [], []
for m in a.modules.split(","):
    kp, vp = f"{a.dir}/{m}-key.csv", f"{a.dir}/{m}-verdicts.csv"
    if not (os.path.exists(kp) and os.path.exists(vp)):
        continue
    key = {r["id"]: r for r in csv.DictReader(open(kp, newline=""))}
    pairs = {r["id"]: r for r in csv.DictReader(open(f"{a.dir}/{m}-pairs.csv", newline=""))}
    rp = f"{a.dir}/{m}-rulings.csv"
    rulings = {r["id"].strip(): r for r in csv.DictReader(open(rp, newline=""))} if os.path.exists(rp) else {}
    c = collections.Counter()
    for v in csv.DictReader(open(vp, newline="")):
        if v["id"].strip() in rulings:  # (a ruling overrides the judge, arguable or not)
            r = rulings[v["id"].strip()]
            arguable = r["verdict"].strip() == "arguable"  # (e.g. a re-judgment that found the pair arguable)
            v = dict(v, verdict=v["verdict"] if arguable else r["verdict"], clarity="arguable" if arguable else "clear",
                     how=f"(ruled: {r['ruling']}) {v.get('how', '')}")
        d = key[v["id"].strip()]["direction"]
        if (v.get("clarity") or "").strip() == "arguable":
            c[(d, "arguable")] += 1
            continue
        verdict = v["verdict"].strip().lower()
        c[(d, verdict)] += 1
        if verdict != "yes":
            p = pairs[v["id"].strip()]
            details.append(f"- {m} #{v['id']} ({d}; {verdict}, {v.get('confidence', '').strip()}): `{p['key']}` -> "
                           f"`{p['message_label']}`: {v.get('how', '').strip()}")
    cells = []
    for d in DIRS:
        n = sum(c[(d, x)] for x in ("yes", "no", "unsure"))
        cells.append((f"{c[(d, 'yes')]}/{n} yes, {c[(d, 'no')]} no, {c[(d, 'unsure')]} unsure" if n else "-")
                     + (f" (+{c[(d, 'arguable')]} arguable)" if c[(d, "arguable")] else ""))
    lines.append(f"| {m} | " + " | ".join(cells) + " |")
    pp = f"{a.dir}/{m}-pools.json"
    if os.path.exists(pp):
        pools = json.load(open(pp))
        for d in ("full only", "baseline only"):
            yes, no = c[(d, "yes")], c[(d, "no")]
            if yes + no:
                r = yes / (yes + no)
                est.append(f"| {m} | {d} | {pools[d]:,} | {yes}/{yes + no} | ~{pools[d] * r:,.0f} | ~{pools[d] * (1 - r):,.0f} |")
            else:
                est.append(f"| {m} | {d} | {pools[d]:,} | - | - | - |")
est_text = ["## Estimated right and wrong extras", "",
            "Pool: the pairs only that arm's consensus has. Right extras are pairs the other arm misses (its recall loss); "
            "wrong extras count against this arm's precision. Shares from the clear sampled pairs only.", "",
            "| module | extras of | pool | clear sampled yes | right (missed by the other arm) | wrong |",
            "|---|---|---:|---|---:|---:|", *est, ""] if est else []
text = "\n".join(["# Judged disagreements (sample_disagreements.py, score_judgments.py)", "", *lines, "", *est_text,
                  "## Clear pairs judged no or unsure", "", *details, ""])
if a.out:
    open(a.out, "w").write(text)
print(text)
