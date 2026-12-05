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
- q2_answer.csv (key, message_label, receivers, weight[, via_store, agreement]): a cell's evidence keys are its rows'
  keys; the optional agreement column (combine_runs.py's: how many runs have the row, with their weights) is shown in
  the cell's tooltip.
- q1_summary.csv (receiver, section, keys, message_labels, basis), with --q1 (a full run's; a baseline run's has no
  section column, and gets no access pages): a cell's evidence keys are the union
  of its rows' keys ("all": every key of the section) over the rows naming the cell's message (a label, or "chain
  group <N>": every message of that group, numbered as the pages number them).
- false_positives.csv (key, message_label, evidence_or_anchor, reason), if any (a baseline run has none): an Evidence row says argmatch's evidence
  for the key on that message is wrong. The pages' cells are the answer's keys, not argmatch's evidence, so it changes
  no cell: a key the answer names stays, as a run can mark argmatch's match wrong and still find influence by another
  route (e.g. Prometheus' scrape_configs.job_name on the label-values API: a false match in stored series, but real
  influence through the stored job label); the .md counts them. An Anchor row takes the key's values out of the
  cell's anchor values.
- reply_chains.csv (key, request_label, reply_label, message_label, how, weight), if any: on the influence pages, a
  key that influences the message through a reply it got to an earlier request (brief.md, "Reply chains"; not Q2)
  marks the cell as write_html's joined cells: a purple inner border, purple fill if the cell has no Q2 evidence of
  its own, and the chains in its tooltip, by reply.

Differences from evidence_matrix.py's pages (the legend's "Refined" entry says the same):
- the color's share is of all the section's keys, not only the eligible ones: the run answers for ineligible keys
  too, so no row is gray unless its section has no keys;
- the tooltip has one list, "influence" (or "access"): each key the run kept, with its detail (Q2's weight and
  receivers or stored-data path, or Q1's basis and receivers), flagged "also found by argmatch" if the search's
  evidence has it; the legend's "Refined" and "Cell color" entries say so.
Anchors are the search's, less the run's anchor false positives.
"""

import argparse
import collections
import csv
import os
import re
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "../messages"))
import matrix  # noqa: E402  (paramtrack's messages/: the matrices' data and pages)
import matches  # noqa: E402

LEGEND = {
    "influence": "the run's answer to which of the section's keys influence the message (Q2)",
    "access": "the run's answer to which of the section's keys are accessible in the message's ancestries (Q1)"}


REPLY_LEGEND = ("Purple", "The section's keys influence the message through a reply chain (the run's reply_chains.csv): "
                "a key shapes a request the module sent, and the reply it got decides something about this later "
                "message. Purple inner border; purple fill if the cell has no Q2 evidence of its own. Hover: the "
                "replies (\"via received messages\"), each with its keys, how, and weight. Not part of the cell's "
                "share or evidence count.")


def refined_legend(mode):
    if mode == "influence":
        return ("Refined", "This page is refined by a refinematches skill run, which removes false-positive "
                "\"evidence\" and \"anchors\" from the argmatch matrices, and adds true-positive influence. Hover: "
                "each key the skill found influences the message (weight, and receivers or stored-data path), "
                "flagged if the argmatch search also found it.")
    return ("Refined", "This page is refined by a refinematches skill run, which removes false-positive \"evidence\" "
            "and \"anchors\" from the argmatch matrices, and adds true-positive access (Q1: keys accessible in the "
            "message's ancestries). Hover: each key the skill found accessible (how it found it: evidence, "
            "inferred or code; and the receivers), flagged if the argmatch search also found it.")


CELL_COLOR = {
    "influence": ("Cell color", "White = The section has keys, but the skill found none that influences this message. "
                  "Blue = Some of the section's keys influence this message, by the skill's answer; shade of blue = "
                  "share of all the section's keys (not only the eligible ones) that do. Gray = The section has no "
                  "keys."),
    "access": ("Cell color", "White = The section has keys, but the skill found none accessible in this message's "
               "ancestries. Blue = Some of the section's keys are accessible, by the skill's answer; shade of blue = "
               "share of all the section's keys (not only the eligible ones) that are. Gray = The section has no "
               "keys."),
}
SHARE = {"influence": "share of the section's keys that influence the message",
         "access": "share of the section's keys accessible in the message's ancestries"}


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
            g = re.match(r"chain group (\d+)\b", lab)  # (e.g. "chain group 1", "chain group 1 (all sent responses)")
            if g:
                out += by_group.get(int(g.group(1)), [])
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
    # (a module with several config sources: its sections are named <source>/<section>, and the run may write a key
    # with its source as a prefix, as the brief asks; the matrix's keys have none)
    sources = {s.split(" @ ")[0].split("/")[0] for s in d0["sections"]} \
        if all("/" in s.split(" @ ")[0] for s in d0["sections"]) else set()

    def unprefix(k):
        src, sep, rest = k.strip().partition("/")
        return rest if sep and src in sources else k.strip()
    for r in read_csv(f"{a.refined}/q2_answer.csv"):
        r["key"] = unprefix(r["key"])
        s = section_of.get(r["key"])
        if s is None:
            problems[f"Q2 key not in the matrix: {r['key']}"] += 1
            continue
        via = (r.get("via_store") or "").strip()
        detail = f"{r['weight'] or 'unweighted'}" + (f", receivers {r['receivers']}" if r["receivers"].strip() else "") \
            + (f", via stored data {via}" if via else "") + (f"; {r['agreement']}" if r.get("agreement") else "")
        for m in check(s, [r["key"]], r["message_label"], "Q2"):
            answers["influence"][(m, s)][r["key"]].append(detail)
    q1_rows = read_csv(f"{a.refined}/q1_summary.csv") if a.q1 else []
    if a.q1 and q1_rows and "section" not in q1_rows[0]:  # (a baseline run's Q1: key patterns, no sections)
        print("--q1: q1_summary.csv has no section column (a baseline run's); no access pages", file=sys.stderr)
        a.q1 = False
    if a.q1:
        for r in q1_rows:
            s = r["section"]
            keys = d0["section_keys"].get(s, []) if r["keys"].strip() == "all" else \
                [unprefix(k) for k in r["keys"].split(";") if k.strip()]
            for m in check(s, keys, r["message_labels"], "Q1"):
                for k in keys:
                    answers["access"][(m, s)][k].append(f"{r['basis']} via {r['receiver']}")

    # False positives
    fp_ev, fp_anchor = set(), collections.defaultdict(set)  # (message, section, key); (message, section) => keys
    fp_path = f"{a.refined}/false_positives.csv"  # (a baseline run has none: it gets no evidence to judge)
    for r in read_csv(fp_path) if os.path.exists(fp_path) else []:
        r["key"] = unprefix(r["key"])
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

    # Reply chains (influence pages): message => section => [{"r": reply, "text": lines}] (write_html's joined)
    chains = collections.defaultdict(lambda: collections.defaultdict(lambda: collections.defaultdict(list)))
    path = f"{a.refined}/reply_chains.csv"
    for r in (read_csv(path) if os.path.exists(path) else []):
        r["key"] = unprefix(r["key"])
        s = section_of.get(r["key"])
        if s is None:
            problems[f"reply chain key not in the matrix: {r['key']}"] += 1
            continue
        for m in check(s, [r["key"].strip()], r["message_label"], "reply chain"):
            reply = ("Response received", r["reply_label"].strip())
            chains[m][s][reply].append(f"  {r['key'].strip()}: request {r['request_label'].strip()}; "
                                       f"{(r.get('how') or '').strip()} ({r.get('weight') or 'unweighted'})")
    joined = {m: {s: [{"r": rep_, "text": [rep_[1]] + lines} for rep_, lines in by_reply.items()]
                  for s, by_reply in by_s.items()} for m, by_s in chains.items()}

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
        # The refined evidence: the answer's keys (evidence false positives are about argmatch's evidence, not the
        # answer: they don't remove an answer's key); every key counts
        old_via = d["via"]
        d["eligible"] = {s: set(d["section_keys"][s]) for s in d["sections"]}
        d["evidence"] = collections.defaultdict(lambda: collections.defaultdict(set))
        lines = {}
        for (m, s), ks in answer.items():
            kept = set(ks)
            d["evidence"][m][s] = kept
            found = {k for k in old_via.get((m, s), {}) if k in kept}  # (keys the argmatch search found too)
            lines[(m, s)] = [f"{k}: " + "; ".join(sorted(set(ks[k]))) + (" (also found by argmatch)" if k in found
                                                                          else "") for k in sorted(kept)]
        df = matrix.cells(d)
        df["evidence"] = [[] for _ in range(len(df))]
        df["extra"] = [lines.get(((r.kind_msg, r.message), r.section), []) for r in df.itertuples()]
        for kind in matrix.SENT:
            paths.append(matrix.out_path(a.out, "", f"-{mode}-{matrix.kind_name(kind)}.html"))
            matrix.write_html(df, d, a.run, paths[-1], kind, joined=joined if mode == "influence" else None,
                              legend_extra=[CELL_COLOR[mode], refined_legend(mode)]
                              + ([REPLY_LEGEND] if joined and mode == "influence" else []),
                              extra_header=mode, share_text=SHARE[mode])
        after = {(r.kind_msg, r.message, r.section): r.evidence_keys > 0 for r in df.itertuples()
                 if r.kind_msg in matrix.SENT}
        gained = sum(1 for c in after if after[c] and not before.get(c))
        lost = sum(1 for c in after if before.get(c) and not after[c])
        overridden = sum(1 for (m, s, k) in fp_ev if k in answer.get((m, s), {}))
        if mode == "influence":
            chain_cells = {(m, s) for m, by_s in joined.items() for s in by_s}
            report.append(f"- reply chains: {len(chain_cells)} cells, "
                          f"{sum(1 for m, s in chain_cells if not d['evidence'][m].get(s))} of them without Q2 evidence")
        report.append(f"- {mode} ({'Q2' if mode == 'influence' else 'Q1'}): cells with evidence "
                      f"{sum(before.values())} before, {sum(after.values())} after ({gained} gained, {lost} lost); "
                      f"{overridden} of the evidence false positives are keys the answer names (kept: influence by "
                      f"another route)")

    md = matrix.out_path(a.out, "", ".md")
    with open(md, "w") as f:
        f.write(f"# Refined evidence matrices: {a.run}\n\nFrom {a.refined} (pmtool/refined_matrix.py).\n\n"
                + "\n".join(report) + "\n"
                f"- Evidence false positives (argmatch's evidence marked wrong; no cell changes): {len(fp_ev)} (message, "
                f"key) pairs\n"
                f"- Anchor false positives: {sum(len(v) for v in fp_anchor.values())}\n")
        if problems:
            f.write("\n## Rows that didn't match the matrix\n\n" + "".join(f"- {p} (x{n})\n" for p, n in
                                                                        sorted(problems.items())))
    print("wrote " + ", ".join(paths + [md]))
    print(open(md).read())


if __name__ == "__main__":
    main()
