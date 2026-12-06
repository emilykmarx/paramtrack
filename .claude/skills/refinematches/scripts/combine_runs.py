#!/usr/bin/env python3
"""Combine a module's repeated refinematches runs into one answer, and write its refined param-send matrix
(pmtool/refined_matrix.py): the final refined matrices, one per module.

Usage: combine_runs.py <run> [--modules m,...] [--reps 1,2,3,4,5]
e.g. combine_runs.py results/runs/2026-12-01-all6-nolibs

Reads, for each module, the runs <run>/refine_matches/<module>-r<n> (full) and <module>-baseline-r<n> (baseline), for
each --reps n that has a q2_answer.csv (modules with none are skipped). Writes:
- <run>/refine_matches/combined/<module>/: q2_answer.csv, reply_chains.csv (empty unless REPLY_CHAINS),
  false_positives.csv (the combined answer, in the runs' format; q2_answer.csv and reply_chains.csv with an agreement
  column, e.g. "score 0.42: full 3/5
  (0.7, 0.6, 0.5), baseline 2/5 (0.3, 0.2)"), and combined.md (counts);
- <run>/matrices/refined/<module>-refined-influence-{request,response}-sent.html and <module>-refined.md
  (refined_matrix.py on the combined answer);
- <run>/matrices/refined/summary.md: per module, the Q2 pairs kept (of those in any run), the false positives applied
  (of those any full run marked), and the matrix cells with evidence before (argmatch) and after (the refined
  matrix), e.g. "| caddy | 4,931 / 37,631 | 2,637 / 2,637 | 17,470 -> 2,687 |".

THE POLICY is the block marked POLICY below (keep, keep_false_positive, REPLY_CHAINS), and only it: swap it to
change the policy.
"""
import argparse
import collections
import csv
import math
import os
import re
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import compare_runs as cr  # noqa: E402  (reading the runs: keys without baseline prefixes, weights)

P = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "../../../.."))  # paramtrack

# ---------------------------------------------------------------------------------------------------------------
# POLICY (user's choice, 2026-12-05; eval in memory parked-eval-matches-impact / refine_matches/judging-*):
# a pooled weighted vote over ALL runs, both arms: a row (Q2 (key, label) pair, or reply chain) is kept if the sum of
# its weights over the runs, divided by the number of runs, is at least SCORE_MIN, a run without the row counting 0
# and an unweighted row UNWEIGHTED. E.g. with 10 runs: 5 runs at 0.7, 7 at 0.5, or all 10 at 0.35 pass. On the judged
# Q2 sample (mostly the arms' disagreements) this kept 84% correct pairs at ~51% recall.
SCORE_MIN = 0.35
UNWEIGHTED = 0.5
# Reply chains (the agents' reply => later message links) are left out of the combined answer (user, 2026-12-05:
# they add few edges context IDs don't, and are unstable between runs); True puts them in, voted like Q2 pairs
REPLY_CHAINS = False


def score(weights_per_run):
    """weights_per_run: one entry per run: the row's weight in that run, None if unweighted there, or absent (the
    run doesn't have the row) as the string "absent". Returns the pooled score."""
    ws = [0.0 if w == "absent" else (UNWEIGHTED if w is None else w) for w in weights_per_run]
    return math.fsum(ws) / len(ws) if ws else 0.0  # (fsum: exact, so a score at SCORE_MIN passes on every Python;
    # plain sum() is compensated only from 3.12 on, e.g. ten weights summing to 3.5 gave 0.34999... on 3.10)


def keep(weights_per_run):
    return score(weights_per_run) >= SCORE_MIN


def keep_false_positive(full_runs_marking, full_runs):
    """A false positive (evidence or anchor) is applied if a majority of the full runs mark it (baseline runs get no
    evidence to judge, so they have none)."""
    return full_runs_marking > full_runs / 2
# ---------------------------------------------------------------------------------------------------------------


def read(path):
    return list(csv.DictReader(open(path, newline=""))) if os.path.exists(path) else []


def agreement(per_arm):
    """e.g. "score 0.42: full 3/5 (0.7, 0.6, 0.5), baseline 2/5 (0.3, 0.2)\""""
    flat = [w for ws in per_arm.values() for w in ws]
    parts = [f"{arm} {sum(w != 'absent' for w in ws)}/{len(ws)} ("
             + ", ".join("-" if w is None else f"{w:g}" for w in ws if w != "absent") + ")" for arm, ws in per_arm.items()]
    return f"score {score(flat):.2f}: " + ", ".join(parts)


def combine(rm, m, reps, pages):
    inp = cr.Inputs(pages, m)
    runs = {arm: [f"{rm}/{m}{'' if arm == 'full' else '-baseline'}-r{r}" for r in reps] for arm in ("full", "baseline")}
    runs = {arm: [d for d in ds if os.path.exists(f"{d}/q2_answer.csv")] for arm, ds in runs.items()}
    if not any(runs.values()):
        return None
    out = f"{rm}/combined/{m}"
    os.makedirs(out, exist_ok=True)
    counts = {}

    # Q2: (key, label) => per run: weight (highest of its rows) or "absent"; receivers and via_store of all runs
    q2w, rcv, via = {}, collections.defaultdict(set), collections.defaultdict(set)
    for arm, ds in runs.items():
        for d in ds:
            w = cr.load(d, inp)[4]
            for r in read(f"{d}/q2_answer.csv"):
                p = (inp.unprefix(r["key"].strip()), r["message_label"].strip())
                rcv[p] |= {x.strip() for x in (r.get("receivers") or "").split(";") if x.strip()}
                if (r.get("via_store") or "").strip():
                    via[p].add(r["via_store"].strip())
            for p, x in w.items():
                q2w.setdefault(p, {})[d] = x
    rows = []
    for p, by in sorted(q2w.items()):
        per_arm = {arm: [by.get(d, "absent") for d in ds] for arm, ds in runs.items() if ds}
        if keep([w for ws in per_arm.values() for w in ws]):
            rows.append({"key": p[0], "message_label": p[1], "receivers": ";".join(sorted(rcv[p])),
                         "weight": f"{score([w for ws in per_arm.values() for w in ws]):.2f}",
                         "via_store": " | ".join(sorted(via[p])), "agreement": agreement(per_arm)})
    with open(f"{out}/q2_answer.csv", "w", newline="") as f:
        wr = csv.DictWriter(f, fieldnames=["key", "message_label", "receivers", "weight", "via_store", "agreement"])
        wr.writeheader()
        wr.writerows(rows)
    counts["Q2 pairs"] = (len(rows), len(q2w))

    # Reply chains: (key, request, reply, later message) rows, voted the same way
    rc, how = {}, {}
    for arm, ds in runs.items():
        for d in ds:
            for r in read(f"{d}/reply_chains.csv"):
                k = (inp.unprefix(r["key"].strip()), r["request_label"].strip(), r["reply_label"].strip(),
                     r["message_label"].strip())
                x = cr.weight(r.get("weight"))
                old = rc.setdefault(k, {}).get(d, "absent")
                rc[k][d] = x if old == "absent" else max([y for y in (old, x) if y is not None], default=None)
                how.setdefault(k, (r.get("how") or "").strip())
    rows = []
    for k, by in sorted(rc.items()) if REPLY_CHAINS else ():
        per_arm = {arm: [by.get(d, "absent") for d in ds] for arm, ds in runs.items() if ds}
        flat = [w for ws in per_arm.values() for w in ws]
        if keep(flat):
            rows.append({"key": k[0], "request_label": k[1], "reply_label": k[2], "message_label": k[3],
                         "how": how[k], "weight": f"{score(flat):.2f}", "agreement": agreement(per_arm)})
    with open(f"{out}/reply_chains.csv", "w", newline="") as f:
        wr = csv.DictWriter(f, fieldnames=["key", "request_label", "reply_label", "message_label", "how", "weight",
                                           "agreement"])
        wr.writeheader()
        wr.writerows(rows)
    counts["reply chains"] = (len(rows), len(rc))

    # False positives: full runs only
    fps, n_fp = collections.Counter(), {}
    for d in runs["full"]:
        seen = set()
        for r in read(f"{d}/false_positives.csv"):
            k = (inp.unprefix(r["key"].strip()), r["message_label"].strip(),
                 "anchor" if r["evidence_or_anchor"].lower().startswith("anchor") else "evidence")
            if k not in seen:
                seen.add(k)
                fps[k] += 1
                n_fp.setdefault(k, (r.get("reason") or "").strip())
    rows = [{"key": k[0], "message_label": k[1], "evidence_or_anchor": k[2],
             "reason": f"{c}/{len(runs['full'])} full runs: {n_fp[k]}"} for k, c in sorted(fps.items())
            if keep_false_positive(c, len(runs["full"]))]
    with open(f"{out}/false_positives.csv", "w", newline="") as f:
        wr = csv.DictWriter(f, fieldnames=["key", "message_label", "evidence_or_anchor", "reason"])
        wr.writeheader()
        wr.writerows(rows)
    counts["false positives"] = (len(rows), len(fps))

    with open(f"{out}/combined.md", "w") as f:
        f.write(f"# {m}: combined refinematches answer (combine_runs.py)\n\nRuns: "
                + "; ".join(f"{arm}: {', '.join(os.path.basename(d) for d in ds)}" for arm, ds in runs.items()) + "\n\n"
                + f"Policy: pooled weighted vote over all runs, score >= {SCORE_MIN} (combine_runs.py's POLICY); false "
                  "positives: a majority of the full runs.\n\n"
                + "\n".join(f"- {k}: kept {a:,} of {b:,}" for k, (a, b) in counts.items()) + "\n")
    return out, counts


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("run")
    ap.add_argument("--modules", default="prometheus,alertmanager,caddy,etcd,grafana,kube-apiserver")
    ap.add_argument("--reps", default="1,2,3,4,5")
    a = ap.parse_args()
    rm, pages = f"{a.run}/refine_matches", f"{a.run}/matrices/param_influence"
    os.makedirs(f"{a.run}/matrices/refined", exist_ok=True)
    fail, table = 0, []
    for m in a.modules.split(","):
        res = combine(rm, m, [int(x) for x in a.reps.split(",")], pages)
        if res is None:
            print(f"{m}: no runs, skipped")
            continue
        out, counts = res
        print(f"{m}: " + "; ".join(f"{k} {x:,}/{y:,}" for k, (x, y) in counts.items()), flush=True)
        p = subprocess.run([sys.executable, f"{P}/pmtool/refined_matrix.py", "--run", f"{a.run}/{m}", "--refined", out,
                            "--out", f"{a.run}/matrices/refined/{m}-refined"], capture_output=True, text=True)
        open(f"{a.run}/matrices/refined/{m}-refined.log", "w").write(p.stdout + p.stderr)
        if p.returncode:
            print(f"  refined_matrix.py FAILED ({p.returncode}): {a.run}/matrices/refined/{m}-refined.log")
            fail = 1
            continue
        cells = re.search(r"influence \(Q2\): cells with evidence (\d+) before, (\d+) after",
                          open(f"{a.run}/matrices/refined/{m}-refined.md").read())
        table.append(f"| {m} | " + " | ".join(f"{x:,} / {y:,}" for k, (x, y) in counts.items() if k != "reply chains")
                     + (f" | {int(cells.group(1)):,} -> {int(cells.group(2)):,} |" if cells else " | - |"))
    with open(f"{a.run}/matrices/refined/summary.md", "w") as f:
        f.write(f"# Refined param-send matrices: {a.run}\n\nOne per module, combining its refinematches runs "
                f"(combine_runs.py; policy: pooled weighted vote over all runs, score >= {SCORE_MIN}; false positives: "
                f"a majority of the full runs{'; reply chains included' if REPLY_CHAINS else ''}). Matrix cells: "
                "(message, section) cells with evidence in argmatch's matrix -> in the refined one.\n\n"
                "| module | Q2 pairs kept / in any run | false positives applied / marked | matrix cells with evidence |\n"
                "|---|---|---|---|\n" + "\n".join(table) + "\n")
    sys.exit(fail)


if __name__ == "__main__":
    main()
