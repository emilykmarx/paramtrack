#!/usr/bin/env python3
"""Summarize repeated refinematches runs: how much runs of the same arm (full or baseline) agree, and how much the
arms differ, per module, as markdown tables. Uses compare_runs.py's reading of the runs (Inputs, load, chains).

Usage: summarize_runs.py <refine_matches dir> --pages <param_influence dir> [--modules m,...] [--reps 1,2,3,4,5]
  [--runs-csv runs.csv] --out <summary.md>

A module's runs are <dir>/<module>-r<n> (full) and <dir>/<module>-baseline-r<n> (baseline), for each --reps n that
exists. For each compared set, e.g. Q2's (key, label) pairs:
- within an arm: the Jaccard index of every pair of its runs (n runs: n(n-1)/2 pairs), as "mean (min-max)", e.g.
  "0.77 (0.62-0.85)";
- between the arms: the same over every (full run, baseline run) pair;
- per run: its count, as "mean (min-max)".
Sets: Q1's accessible (key, label) pairs, Q2's (key, label) pairs, Q2's keys with any influence, reply links (reply,
later message), and anchored cells matched (compare_runs.anchors_matched, less the run's own anchor false positives).
Also:
- agreement (Q1 and Q2): of the pairs some run of the arm has, how many runs have each (1, 2, ..., n; with each count's
  share of those pairs, e.g. "5,302 (39%)"), and the pairs at least
  a majority have;
- reply-link agreement: the same for the reply links, with the majority's links weighted at least 0.4 / 0.5 (as
  message_paths.py's --agent-links-min-weight keeps them);
- weight vs agreement: each run's Q2 pairs by the run's weight (<=0.3, 0.4-0.6, >=0.7, unweighted), and the share of
  the arm's other runs that also have the pair, e.g. 0.97 for >=0.7: the other runs nearly always agree;
- with --runs-csv (analyze.py's per-run metrics: name, min, calls, cost, ...): per arm, minutes, tool calls and cost
  as "mean (min-max)".
"""
import argparse
import collections
import csv
import itertools
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import compare_runs as cr  # noqa: E402

ARMS = ("full", "baseline")
BINS = (("<=0.3", lambda w: w is not None and w <= 0.3), ("0.4-0.6", lambda w: w is not None and 0.3 < w < 0.7),
        (">=0.7", lambda w: w is not None and w >= 0.7), ("unweighted", lambda w: w is None))


def jaccard(x, y):
    return len(x & y) / len(x | y) if x | y else 1.0


def stat(xs, fmt="{:.2f}"):
    """"mean (min-max)" of xs, or "-" if none"""
    xs = list(xs)
    if not xs:
        return "-"
    lo, hi, mean = min(xs), max(xs), sum(xs) / len(xs)
    return fmt.format(mean) + (f" ({fmt.format(lo)}-{fmt.format(hi)})" if lo != hi else "")


def run_dir(d, module, arm, rep):
    return f"{d}/{module}-r{rep}" if arm == "full" else f"{d}/{module}-baseline-r{rep}"


def link_weights(d):
    """A run's reply links (reply, later message) => the highest weight its reply_chains.csv gives it (None if none)"""
    out = {}
    if os.path.exists(f"{d}/reply_chains.csv"):
        for r in csv.DictReader(open(f"{d}/reply_chains.csv", newline="")):
            link = (r["reply_label"].strip(), r["message_label"].strip())
            x = cr.weight(r.get("weight"))
            out[link] = max([y for y in (out.get(link), x) if y is not None], default=None)
    return out


def sets(d, inp):
    """A run's compared sets: name => set, and its Q2 pairs' weights; the reply links' weights are under "_links"
    """
    q1, q2, _, fp_anchor, w = cr.load(d, inp)
    ch = cr.chains(d, inp)
    w = dict(w, _links=link_weights(d))
    return {"Q1 accessible (key, label)": {(k, l) for _, k, l in q1},
            "Q2 (key, label)": q2,
            "Q2 keys": {k for k, _ in q2},
            "reply links": ch[0] if ch else set(),
            "anchors matched": cr.anchors_matched(inp, q2, fp_anchor)[0]}, w


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("dir")
    ap.add_argument("--pages", required=True)
    ap.add_argument("--modules", default="prometheus,alertmanager,caddy,etcd,grafana,kube-apiserver")
    ap.add_argument("--reps", default="1,2,3,4,5")
    ap.add_argument("--runs-csv")
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    reps = [int(x) for x in a.reps.split(",")]

    runs = {}  # (module, arm) => [(rep, sets, weights)]
    anchors_total = {}
    for m in a.modules.split(","):
        inp = cr.Inputs(a.pages, m)
        anchors_total[m] = len(inp.anchors)
        for arm in ARMS:
            runs[(m, arm)] = [(r, *sets(run_dir(a.dir, m, arm, r), inp)) for r in reps
                              if os.path.exists(f"{run_dir(a.dir, m, arm, r)}/q2_answer.csv")]
        print(m, "loaded", {arm: len(runs[(m, arm)]) for arm in ARMS}, file=sys.stderr, flush=True)
    modules = a.modules.split(",")
    names = list(next(iter(runs.values()))[0][1]) if any(runs.values()) else []

    counts = ", ".join(f"{m} {len(runs[(m, 'full')])} full / {len(runs[(m, 'baseline')])} baseline" for m in modules)
    out = [f"# Run-to-run variation: {a.dir}", "",
           f"Runs: {counts} (reps {a.reps}). Generated by .claude/skills/refinematches/scripts/summarize_runs.py (its docstring "
           "says what each table is).", ""]

    whole = ("Note: some Q1 variation (and the Q2 variation it causes) can come from a run's decision to count access to "
             "the entire config, e.g. through a context or a config holder every component reaches (brief.md, \"Q1: "
             "Accessibility\", excludes it since 2026-12-05): runs that count it grant nearly every key to the receivers "
             "involved, runs that don't grant only those receivers' own keys. These tables count each run's answer as given.")
    for name in names:
        out += [f"## {name}", ""] + ([whole, ""] if name.startswith("Q1") else [])
        out += [
                "| module | Jaccard within full | within baseline | full vs baseline | count per run, full | baseline |",
                "|---|---|---|---|---|---|"]
        for m in modules:
            f, b = [[s[name] for _, s, _ in runs[(m, arm)]] for arm in ARMS]
            within = [stat(jaccard(x, y) for x, y in itertools.combinations(r, 2)) for r in (f, b)]
            cross = stat(jaccard(x, y) for x in f for y in b)
            counts = [stat((len(x) for x in r), "{:,.0f}") for r in (f, b)]
            extra = f" (of {anchors_total[m]})" if name == "anchors matched" else ""
            out.append(f"| {m}{extra} | {within[0]} | {within[1]} | {cross} | {counts[0]} | {counts[1]} |")
        out.append("")

    for q, name in (("Q1", "Q1 accessible (key, label)"), ("Q2", "Q2 (key, label)")):
        out += [f"## {q} agreement: how many of an arm's runs have each (key, label) pair", ""] + \
            (["See the note under \"Q1 accessible (key, label)\" on access to the entire config.", ""] if q == "Q1" else [])
        out += [
                "| module | arm | runs | pairs in any run | in 1 | 2 | 3 | 4 | 5 | in a majority |",
                "|---|---|---:|---:|---:|---:|---:|---:|---:|---:|"]
        for m in modules:
            for arm in ARMS:
                rs = runs[(m, arm)]
                n = collections.Counter(p for _, s, _ in rs for p in s[name])
                by = collections.Counter(n.values())
                maj = sum(1 for c in n.values() if c > len(rs) / 2)
                pct = lambda x: f"{x:,} ({x / len(n):.0%})" if n else "0"  # (share of the pairs in any run)
                out.append(f"| {m} | {arm} | {len(rs)} | {len(n):,} | " + " | ".join(pct(by[i]) for i in range(1, 6))
                           + f" | {pct(maj)} |")
        out.append("")

    out += ["## Reply-link agreement: how many of an arm's runs have each reply link", "",
            "Reply links (reply, later message: reply_chains.csv), as message_paths.py's --agent-links reads them: "
            "a link's weight is the lowest, over the runs that have it, of each run's highest weight for it. The last "
            "columns: the links a majority of runs have, all of them and those weighted at least 0.4 / 0.5.", "",
            "| module | arm | runs | links in any run | in 1 | 2 | 3 | 4 | 5 | in a majority | majority, w>=0.4 | "
            "majority, w>=0.5 |", "|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|"]
    for m in modules:
        for arm in ARMS:
            rs = runs[(m, arm)]
            lw = [w["_links"] for _, _, w in rs]
            n = collections.Counter(k for x in lw for k in x)
            by = collections.Counter(n.values())
            maj = [k for k, c in n.items() if c > len(rs) / 2]
            low = {k: min([x[k] for x in lw if x.get(k) is not None], default=None) for k in maj}
            ge = lambda t: sum(1 for k in maj if low[k] is not None and low[k] >= t)
            out.append(f"| {m} | {arm} | {len(rs)} | {len(n):,} | " + " | ".join(f"{by[i]:,}" for i in range(1, 6))
                       + f" | {len(maj):,} | {ge(0.4):,} | {ge(0.5):,} |")
    out.append("")

    out += ["## Q2 weight vs agreement", "",
            "Each run's Q2 pairs by the run's weight for them; the share of the arm's other runs that also have the "
            "pair, and how many (run, pair)s are in the bin.", "",
            "| module | arm | " + " | ".join(b for b, _ in BINS) + " |", "|---|---|" + "---|" * len(BINS)]
    for m in modules:
        for arm in ARMS:
            rs = runs[(m, arm)]
            cells = []
            for _, test in BINS:
                agree, total = 0, 0
                for i, (_, s, w) in enumerate(rs):
                    others = [o["Q2 (key, label)"] for j, (_, o, _) in enumerate(rs) if j != i]
                    for p in s["Q2 (key, label)"]:
                        if test(w.get(p)) and others:
                            total += 1
                            agree += sum(p in o for o in others) / len(others)
                cells.append(f"{agree / total:.2f} (n={total:,})" if total else "-")
            out.append(f"| {m} | {arm} | " + " | ".join(cells) + " |")
    out.append("")

    if a.runs_csv:
        rows = {r["name"]: r for r in csv.DictReader(open(a.runs_csv, newline=""))}
        out += ["## Cost and time per run (runs.csv)", "",
                "| module | arm | minutes | tool calls | cost ($) |", "|---|---|---|---|---|"]
        for m in modules:
            for arm in ARMS:
                rr = [rows[os.path.basename(run_dir(a.dir, m, arm, r))] for r, _, _ in runs[(m, arm)]
                      if os.path.basename(run_dir(a.dir, m, arm, r)) in rows]
                col = lambda k, fmt: stat((float(r[k]) for r in rr if r.get(k) not in (None, "")), fmt)
                out.append(f"| {m} | {arm} | {col('min', '{:.1f}')} | {col('calls', '{:.0f}')} | "
                           f"{col('cost', '{:.2f}')} |")
        out.append("")

    open(a.out, "w").write("\n".join(out))
    print(f"wrote {a.out}", file=sys.stderr)


if __name__ == "__main__":
    main()
