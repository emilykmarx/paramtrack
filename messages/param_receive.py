#!/usr/bin/env python3
"""A module's param-send matrices, extended through its receives: for each of the module's roots, the evidence
matrices' sent-message pages (sections x sent messages: stats/messages/evidence_matrix.py), plus a cell (P, S)
wherever
- the root's param-receive matrix (the same pages' received messages) has a cell (P, R): section P has evidence for
  received message R (an eligible key of P is evidence for R: matrix.cells' "evidence"), and
- the module's receive-send matrix (evidence_matrix.py --received) has a cell (R, S): R and sent message S share a
  context ID, R's event first, and not only as one exchange's request and response (matrix.shared_ids),
- in a context ID where P's evidence for R was found: one of R's events with that context ID joins with a call that
  matched one of P's eligible keys (param_cells.module_cells, keyed by context ID). So the receive P may have
  influenced (P was accessible while the module handled it) is one that went on to influence S.

E.g. in all6, kube-apiserver's authorization section authorizers.webhook.connectionInfo has no evidence for its sent
request POST /etcdserverpb.Lease/LeaseGrant, but has evidence for its received response POST /etcdserverpb.KV/Range
200 (the webhook's kubeConfigFile was accessible while the API server handled it), and that response shares context
IDs with LeaseGrant requests sent later: if one of those contexts is one the evidence was found in, the LeaseGrant
cell is filled (purple).

Output, per root, in --out:
- <module>-<root>-param-send-request-sent.html and -response-sent.html: the input's pages (matrix.write_html), plus the
  joined cells: purple where the input has no evidence, a purple inner border where it has. A joined cell's tooltip
  is the input's, plus each received message it's reached through: its evidence for the section, and how many context
  IDs it shares with the sent message;
- <module>-<root>-param-send-joined.csv: one row per join (S, P, R), with whether the input already had the cell.
Also prints how many label-level joins (a shared context ID, but not one P's evidence was found in) it left out.

Usage: uv run --with pandas --with tabulate --with matplotlib --with pyyaml --with numpy python param_receive.py \\
  --module-dir <paramtrack --out>/<module> --out <dir>
"""

import argparse
import collections
import csv
import glob
import json
import os

import chains  # (next to this file)
import matrix  # (next to this file: the matrices' data and pages)
import param_cells  # (next to this file: the evidence join per event)

LEGEND = [("Purple cell",
           "The section influences the send via a receive whose handling the section influences. (Specifically, the "
           "receive events of the param-receive cell share some context ID with the context IDs shared in the "
           "corresponding receive-send cell.) Hover for the receive. Blue and purple if the section also influences "
           "the send directly.")]


def receive_send(rec):
    """Received message R => [(sent message S, the context IDs they share)], for each receive-send matrix cell"""
    out = {}
    for kind in matrix.RECEIVED:
        for r in rec["rows"][kind][0]:
            out[r] = [(c, shared) for c in rec["cols"] if (shared := matrix.shared_ids(rec, r, c)[0])]
    return out


def evidence_ids(roots):
    """(root, section, received message) => the context IDs of the message's events the section has evidence for
    (param_cells.module_cells, per context ID)"""
    def key(e, label):
        return e["kind"], chains.message_label(label), (e.get("context") or {}).get("context_id")
    out = collections.defaultdict(set)
    for (kind, label, cid), secs in param_cells.module_cells(roots, key, kinds=tuple(matrix.RECEIVED)).items():
        if cid:
            for root, s in secs:
                out[(root, s, (kind, label))].add(cid)
    return out


def joins(d, rs, ev_ids, root):
    """The joined cells of a root's matrices (d: matrix.load) through the receive-send cells rs (receive_send), in a
    context ID the evidence was found in (ev_ids: evidence_ids): sent message => section => [{"r": R, "text": tooltip
    lines}], the CSV rows, and how many label-level joins were left out"""
    show = chains.show_label
    joined = collections.defaultdict(lambda: collections.defaultdict(list))
    rows, left_out = [], 0
    for r, sends in rs.items():
        if not sends:
            continue
        for s, fks in d["evidence"].get(r, {}).items():
            el = d["eligible"].get(s, set())
            ev = fks & el
            if not ev:
                continue
            keys = [f"  {fk} = {', '.join(json.dumps(v) for v in sorted(vs))}"
                    for fk, vs in sorted(d["via"].get((r, s), {}).items()) if fk in ev]
            ids = ev_ids.get((root, s, r), set())
            for c, shared in sends:
                both = shared & ids
                if not both:
                    left_out += 1
                    continue
                text = [f"{r[0]}: {show(r[1])}",
                        f"  its evidence: {len(ev)} of the section's {len(el)} eligible keys", *keys,
                        f"  found in {len(ids)} context IDs; {len(both)} of them shared with this sent message "
                        f"(of {len(shared)} shared), e.g. {', '.join(sorted(both)[:3])}"]
                joined[c][s].append({"r": r, "text": text})
                rows.append({"sent_kind": c[0], "sent": show(c[1]), "section": s,
                             "direct": bool(d["evidence"].get(c, {}).get(s, set()) & el),
                             "received_kind": r[0], "received": show(r[1]),
                             "received_evidence": "; ".join(k.strip() for k in keys), "evidence_context_ids": len(ids),
                             "shared_context_ids": len(shared), "shared_with_evidence": len(both),
                             "example_context_ids": " ".join(sorted(both)[:3])})
    return joined, rows, left_out


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--module-dir", required=True, help="a module's directory in a paramtrack run, <out>/<module> "
                                                         "(its roots with steps 1-8)")
    ap.add_argument("--out", required=True, help="output directory")
    a = ap.parse_args()
    module = os.path.basename(os.path.normpath(a.module_dir))
    roots = sorted(os.path.dirname(p) for p in glob.glob(f"{a.module_dir}/*/8-stats"))
    if not roots:
        raise SystemExit(f"no roots with 8-stats in {a.module_dir}")
    os.makedirs(a.out, exist_ok=True)
    rs = receive_send(matrix.load_received(roots[0]))  # (the module's: any root's step 5)
    print(f"{module}: {sum(len(v) for v in rs.values())} receive-send cells")
    ev_ids = evidence_ids(roots)
    for run in roots:
        root = os.path.basename(run)
        d = matrix.load(run)
        df = matrix.cells(d)
        joined, rows, left_out = joins(d, rs, ev_ids, root)
        # (sanity: the per-context evidence covers the matrix's, which is per label from step 6)
        missing = sum(1 for r in rs for s, fks in d["evidence"].get(r, {}).items()
                      if fks & d["eligible"].get(s, set()) and not ev_ids.get((root, s, r)))
        if missing:
            print(f"{root}: {missing} param-receive cells with no context ID found for their evidence")
        prefix = f"{a.out}/{module}-{root}-param-send"
        for kind in matrix.SENT:
            path = f"{prefix}-{matrix.kind_name(kind)}.html"
            matrix.write_html(df, d, run, path, kind, joined={k: v for k, v in joined.items() if k[0] == kind},
                              legend_extra=LEGEND)
            cells = {(c, s) for c, secs in joined.items() if c[0] == kind for s in secs}
            new = {(c, s) for c, s in cells if not d["evidence"].get(c, {}).get(s, set()) & d["eligible"].get(s, set())}
            had = int(((df.kind_msg == kind) & (df.evidence_keys > 0)).sum())
            print(f"wrote {path}: {had} cells with evidence; {len(cells)} joined, {len(new)} of them new")
        with open(f"{prefix}-joined.csv", "w", newline="") as f:
            w = csv.DictWriter(f, fieldnames=list(rows[0]) if rows else ["sent"])
            w.writeheader()
            w.writerows(rows)
        print(f"wrote {prefix}-joined.csv: {len(rows)} joins; {left_out} label-level joins left out (no shared "
              f"context ID the evidence was found in)")


if __name__ == "__main__":
    main()
