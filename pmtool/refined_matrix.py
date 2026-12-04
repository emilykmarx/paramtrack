#!/usr/bin/env python3
"""A module's sent-message evidence matrices, refined by a refinematches run (.claude/skills/refinematches): the
same pages as evidence_matrix.py's, but each cell's evidence is the run's answer instead of the argmatch search's,
with the run's false positives taken out. By default the answer is Q2's (the keys that influence the message); with
--q1, pages for Q1's (the keys accessible in the message's ancestries) are written too.

Usage: python3 pmtool/refined_matrix.py --run <module run dir> --refined <refinematches output dir> --out <prefix> [--q1]

e.g. python3 pmtool/refined_matrix.py --run results/runs/2026-12-01-all6-nolibs/prometheus \\
  --refined results/runs/2026-12-01-all6-nolibs/refine_matches/prometheus \\
  --out results/runs/2026-12-01-all6-nolibs/refine_matches/prometheus/matrices/prometheus-refined
writes <prefix>-influence-request-sent.html and <prefix>-influence-response-sent.html (with --q1 also
<prefix>-access-*.html), and <prefix>.md: what changed against evidence_matrix.py's cells.

From the run's outputs:
- q2_answer.csv (key, message_label, receivers, weight[, via_store]): a cell's evidence keys are its rows' keys.
- q1_summary.csv (receiver, section, keys, message_labels, basis), with --q1: a cell's evidence keys are the union
  of its rows' keys ("all": every key of the section) over the rows naming the cell's message (a label, or "chain
  group <N>": every message of that group, numbered as the pages number them).
- false_positives.csv (key, message_label, evidence_or_anchor, reason): an Evidence row takes the key out of the
  message's evidence (even if a Q1/Q2 row names it: the run marked its evidence wrong); an Anchor row takes the
  key's values out of the cell's anchor values.

Differences from evidence_matrix.py's pages (the legend's "Refined" entry says the same):
- the color's share is of all the section's keys, not only the eligible ones: the run answers for ineligible keys
  too, so no row is gray unless its section has no keys;
- the tooltip lists the evidence the search found for keys the run kept (as evidence_matrix.py does), then the
  run's own detail per key: Q2's weight and receivers (or stored-data path), or Q1's basis and receivers.
Anchors are the search's, less the run's anchor false positives.
"""

import argparse
import collections
import csv
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "../messages"))
import matrix  # noqa: E402  (paramtrack's messages/: the matrices' data and pages)
import matches  # noqa: E402
from sections import evidence_lines  # noqa: E402

LEGEND = {
    "influence": "the run's answer to which of the section's keys influence the message (Q2)",
    "access": "the run's answer to which of the section's keys are accessible in the message's ancestries (Q1)"}


def refined_legend(mode):
    return ("Refined", (
        "This page is refined by a refinematches run (an agent working from the matrix, its query programs and a "
        f"little module code): a cell's evidence is {LEGEND[mode]}, with the run's false positives taken out. Its "
        "share is of all the section's keys, not only the eligible ones. Hover: the search's evidence for the keys "
        "the run kept, then the run's detail for each key"
        + (" (weight, and receivers or stored-data path)" if mode == "influence" else
           " (how it found the access: evidence, inferred or code; and the receivers)")
        + ". Anchors are the search's, less the run's anchor false positives."))


def read_csv(path):
    return list(csv.DictReader(open(path, newline="")))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--run", required=True, help="the module's run directory (as evidence_matrix.py's --run)")
    ap.add_argument("--refined", required=True, help="the refinematches run's output directory")
    ap.add_argument("--out", required=True, help="output prefix")
    ap.add_argument("--q1", action="store_true", help="also write pages of the run's Q1 answer (access)")
    a = ap.parse_args()
    roots = matrix.roots_of(a.run)
    d0 = matrix.load(roots)  # (the search's evidence, as evidence_matrix.py's pages show it)
    sent = [k for k in d0["msgs"] if k[0] in matrix.SENT]
    by_label = collections.defaultdict(list)  # shown label => messages
    for k in sent:
        by_label[matrix.chains.show_label(k[1])].append(k)
    by_group = collections.defaultdict(list)
    for k in sent:
        by_group[d0["group_of"][k]].append(k)
    sections = set(d0["sections"])

    def messages(labels):
        out, unknown = [], []
        for lab in filter(None, (x.strip() for x in labels.split(";"))):
            if lab.startswith("chain group "):
                out += by_group.get(int(lab.split()[-1]), [])
            elif lab in by_label:
                out += by_label[lab]
            else:
                unknown.append(lab)
        return out, unknown

    problems = collections.Counter()

    def check(s, keys, labels, what):
        """(the messages named) and problems for a row's section, keys and labels"""
        if s not in sections:
            problems[f"{what} section not in the matrix: {s}"] += 1
            return []
        for k in keys:
            if k not in d0["section_keys"][s]:
                problems[f"{what} key not in its section: {k} ({s})"] += 1
        msgs, unknown = messages(labels)
        for lab in unknown:
            problems[f"{what} label not on the pages: {lab}"] += 1
        return msgs

    # The run's answers: mode => (message, section) => key => [detail]
    answers = {m: collections.defaultdict(lambda: collections.defaultdict(list)) for m in ("influence", "access")}
    section_of = {k: s for s, ks in d0["section_keys"].items() for k in ks}
    for r in read_csv(f"{a.refined}/q2_answer.csv"):
        s = section_of.get(r["key"])
        if s is None:
            problems[f"Q2 key not in the matrix: {r['key']}"] += 1
            continue
        via = (r.get("via_store") or "").strip()
        detail = f"{r['weight'] or 'unweighted'}" + (f", receivers {r['receivers']}" if r["receivers"].strip() else "") \
            + (f", via stored data {via}" if via else "")
        for m in check(s, [r["key"]], r["message_label"], "Q2"):
            answers["influence"][(m, s)][r["key"]].append(detail)
    if a.q1:
        for r in read_csv(f"{a.refined}/q1_summary.csv"):
            s = r["section"]
            keys = d0["section_keys"].get(s, []) if r["keys"].strip() == "all" else \
                [k.strip() for k in r["keys"].split(";") if k.strip()]
            for m in check(s, keys, r["message_labels"], "Q1"):
                for k in keys:
                    answers["access"][(m, s)][k].append(f"{r['basis']} via {r['receiver']}")

    # False positives
    fp_ev, fp_anchor = set(), collections.defaultdict(set)  # (message, section, key); (message, section) => keys
    for r in read_csv(f"{a.refined}/false_positives.csv"):
        s = section_of.get(r["key"])
        msgs, unknown = messages(r["message_label"])
        if s is None or unknown:
            problems[f"false positive not in the matrix: {r['key']} x {r['message_label']}"] += 1
            continue
        for m in msgs:
            if r["evidence_or_anchor"].lower().startswith("anchor"):
                fp_anchor[(m, s)].add(r["key"])
            else:
                fp_ev.add((m, s, r["key"]))
    _, covered_by, config, _ = matches.unambiguous_keys(roots[0])

    df0 = matrix.cells(d0)
    before = {(r.kind_msg, r.message, r.section): r.evidence_keys > 0 for r in df0.itertuples()
              if r.kind_msg in matrix.SENT}
    paths, report = [], []
    for mode in ("influence", "access") if a.q1 else ("influence",):
        answer = answers[mode]
        d = matrix.load(roots)
        # Anchor false positives: drop the key's values from the cell's anchor values
        for (m, s), keys in fp_anchor.items():
            values = {v for k in keys for v in matrix.stats.key_values(k, covered_by, config)}
            left = d["anchors"][m].get(s, set()) - values
            if left:
                d["anchors"][m][s] = left
            else:
                d["anchors"][m].pop(s, None)
        # The refined evidence: the answer's keys less the evidence false positives; every key counts
        old_via = d["via"]
        d["eligible"] = {s: set(d["section_keys"][s]) for s in d["sections"]}
        d["evidence"] = collections.defaultdict(lambda: collections.defaultdict(set))
        lines = {}
        for (m, s), ks in answer.items():
            kept = {k for k in ks if (m, s, k) not in fp_ev}
            d["evidence"][m][s] = kept
            found = {k: v for k, v in old_via.get((m, s), {}).items() if k in kept}
            if mode == "access":
                # (a type row's "(all keys)" line already covers every key the run found by evidence)
                has_type = any(matrix.stats.common.type_row(v) for vs in found.values() for v in vs)
                listed = sorted(k for k in kept - set(found)
                                if not (has_type and any(x.startswith("evidence") for x in ks[k])))
            else:
                listed = sorted(kept)
            lines[(m, s)] = evidence_lines(found) + [f"{k} (run: " + "; ".join(sorted(set(ks[k]))) + ")"
                                                     for k in listed]
        df = matrix.cells(d)
        df["evidence"] = [lines.get(((r.kind_msg, r.message), r.section), []) for r in df.itertuples()]
        for kind in matrix.SENT:
            paths.append(matrix.out_path(a.out, "", f"-{mode}-{matrix.kind_name(kind)}.html"))
            matrix.write_html(df, d, a.run, paths[-1], kind, legend_extra=[refined_legend(mode)])
        after = {(r.kind_msg, r.message, r.section): r.evidence_keys > 0 for r in df.itertuples()
                 if r.kind_msg in matrix.SENT}
        gained = sum(1 for c in after if after[c] and not before.get(c))
        lost = sum(1 for c in after if before.get(c) and not after[c])
        overridden = sum(1 for (m, s, k) in fp_ev if k in answer.get((m, s), {}))
        report.append(f"- {mode} ({'Q2' if mode == 'influence' else 'Q1'}): cells with evidence "
                      f"{sum(before.values())} before, {sum(after.values())} after ({gained} gained, {lost} lost); "
                      f"{overridden} evidence false positives were also in the answer (the false positive wins)")

    md = matrix.out_path(a.out, "", ".md")
    with open(md, "w") as f:
        f.write(f"# Refined evidence matrices: {a.run}\n\nFrom {a.refined} (pmtool/refined_matrix.py).\n\n"
                + "\n".join(report) + "\n"
                f"- Evidence false positives taken out: {len(fp_ev)} (message, key) pairs\n"
                f"- Anchor false positives: {sum(len(v) for v in fp_anchor.values())}\n")
        if problems:
            f.write("\n## Rows that didn't match the matrix\n\n" + "".join(f"- {p} (x{n})\n" for p, n in
                                                                        sorted(problems.items())))
    print("wrote " + ", ".join(paths + [md]))
    print(open(md).read())


if __name__ == "__main__":
    main()
