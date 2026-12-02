#!/usr/bin/env python3
"""Look up evidence matrix cells in evidence_matrix.py to return additional info on the matches
that produced the evidence.

Usage: python3 pmtool/extra_info_lookup.py <database> --message <message> --section <section> [--kind <kind>]
- --message: a substring of a message as the matrix shows it in the column label or on column hover, e.g.
"GET /api/v1/pods", or "GET /api/v1/pods 200" for the response;
"";
- --section: a substring of a section as the matrix names it (its row's tooltip), e.g. config.AlertmanagerConfig;
  with a module of several roots, <root>/<section>;
- --kind: the message's kind, exactly: one of the matrix's pages (messages/matrix.py's PAGES), "Request sent" (the
  default), "Response sent", "Request received" or "Response received".
Every evidence cell whose message and section contain them is printed, each with only its evidence: its section's
eligible keys that are evidence for the message (the cell's tooltip), not all of the section's keys.
e.g. python3 pmtool/extra_info_lookup.py \\
  results/runs/2026-12-01-all6-nolibs/matrices/param_influence/prometheus-evidence-matrix-extra_info.sqlite \\
  --message "GET /api/v1/pods" --section config.AlertmanagerConfig

Queries the database produced by `evidence_matrix.py --extra-info`.
"""

import argparse
import collections
import os
import sqlite3
import sys
import time


def lookup(db, kind, message, section):
    """[(message, section, [(full key, needle)], [(stack ID, chain lines, {call: index})], {call: (function,
    at_stack, at_idx, line, [(needle, expression, types)])})], for the cells whose message and section contain the
    given substrings"""
    q = db.execute
    cells = collections.defaultdict(list)
    for m, s, fk, nid, n in q("SELECT c.message, c.section, c.full_key, c.needle_id, n.needle FROM cells c "
                              "JOIN needles n ON n.id = c.needle_id WHERE c.kind = ? AND instr(c.message, ?) "
                              "AND instr(c.section, ?) ORDER BY 1, 2, 3, 5", (kind, message, section)):
        cells[(m, s)].append((fk, nid, n))
    out = []
    for (m, s), ev in cells.items():
        nids = sorted({nid for _, nid, _ in ev})
        marks = ",".join("?" * len(nids))
        stacks = q("SELECT s.id, s.chain FROM stack_messages sm JOIN stacks s ON s.id = sm.stack_id "
                   "WHERE sm.kind = ? AND sm.message = ? ORDER BY s.id", (kind, m)).fetchall()
        calls = {}
        for sid, _ in stacks:
            for c, i in q("SELECT call, idx FROM stack_calls WHERE stack_id = ?", (sid,)):
                calls.setdefault(c, None)
        rows = collections.defaultdict(list)
        for c in calls:
            for n, e, t in q(f"SELECT n.needle, p.expression, t.types FROM matches x JOIN needles n ON n.id = "
                             f"x.needle_id JOIN paths p ON p.id = x.path_id JOIN types t ON t.id = p.types_id "
                             f"WHERE x.call = ? AND x.needle_id IN ({marks}) ORDER BY 1, 2", (c, *nids)):
                rows[c].append((n, e, t))
        info = {c: (*q("SELECT function, at_stack, at_idx, line FROM calls WHERE call = ?", (c,)).fetchone(), ms)
                for c, ms in rows.items()}
        st = []
        for sid, chain in stacks:
            cs = {c: i for c, i in q("SELECT call, idx FROM stack_calls WHERE stack_id = ?", (sid,)) if c in info}
            if cs:
                st.append((sid, chain.split("\n"), cs))
        out.append((m, s, [(fk, n) for fk, _, n in ev], st, info))
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("db")
    ap.add_argument("--message", required=True, help="a substring of the message, as the matrix shows it (see above)")
    ap.add_argument("--section", required=True, help="a substring of the section, as the matrix names it")
    ap.add_argument("--kind", default="Request sent", help="the message's kind (see above)")
    a = ap.parse_args()
    if not os.path.isfile(a.db):
        sys.exit(f"no database {a.db}: evidence_matrix.py --extra-info writes it (scripts/derive.sh's matrices step)")
    db = sqlite3.connect(f"file:{a.db}?mode=ro", uri=True)
    kinds = [k for k, in db.execute("SELECT DISTINCT kind FROM cells ORDER BY 1")]
    if a.kind not in kinds:
        sys.exit(f"--kind must be one of the database's: {', '.join(kinds)}")
    t = time.perf_counter()
    cells = lookup(db, a.kind, a.message, a.section)
    t = time.perf_counter() - t
    if not cells:
        sys.exit("no evidence cell matches (the database has only evidence cells, so this is also the error when the "
                 "message and section exist but the cell has no evidence)")
    for m, s, ev, stacks, calls in cells:
        print(f"## {a.kind} {m} x {s}\n\nEvidence: " + "; ".join(f'{fk} = "{n}"' for fk, n in ev))
        for sid, chain, cs in stacks:
            print(f"\n### Message stack s{sid} (calls: {', '.join(f'{c}@{i}' for c, i in sorted(cs.items()))})\n")
            print("\n".join(chain))
        for c, (fn, at_s, at_i, line, ms) in sorted(calls.items()):
            print(f"\n### Call {c}: {fn}, line {line}; its chain: s{at_s} from {at_i} on\n")
            for n, e, ty in ms:
                print(f'- "{n}": `{e}` ({ty})')
        print()
    print(f"lookup: {t:.3f} s ({len(cells)} cells; database {os.path.getsize(a.db) / 1e6:.1f} MB)", file=sys.stderr)


if __name__ == "__main__":
    main()
