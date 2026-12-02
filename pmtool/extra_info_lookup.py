#!/usr/bin/env python3
"""Look up evidence matrix cells in evidence_matrix.py to return additional info on the matches
that produced the evidence.

Usage: python3 pmtool/extra_info_lookup.py <database> --message <message> --section <section> \\
    [--kind <kind>] [--verbose] [--paths N]

- --message: A substring of a message as the matrix shows it in the column label or on column hover, e.g.:
    "GET /api/v1/pods", or "GET /api/v1/pods 200" for the response;
    "GET /alertmanager/metrics" for label "GET /16075/prometheus-pr/metrics (+10)"

- --section: A substring of a section as the matrix shows it in the row label or on row hover, e.g.:
  "alertmanagers @ config.AlertmanagerConfig"; or
  "alerting.alertmanagers @ /config.AlertmanagerConfig" for the same label

  For a module with several config files, the hover starts with the file's name and a slash, e.g.
  "authentication/jwt.claimMappings.groups @ k8s.io/apiserver/pkg/apis/apiserver/v1beta1.PrefixedClaimOrExpression"

- --kind: the message's kind: one of "Request sent" (the default), "Response sent", "Request received" or "Response received".
- --verbose: Print all relevant info in the database - may be very long.
- --paths: The number of match expressions to show (shortest first) per match group - default 3.

Prints every evidence cell whose message contains --message and whose section contains --section.
Each cell's "Evidence:" line lists the keys that gave it its evidence, with their values, as the cell's hover does.
Only prints evidence info: Doesn't support cells without evidence, and doesn't print non-evidence keys.

e.g. python3 pmtool/extra_info_lookup.py \\
  results/runs/2026-12-01-all6-nolibs/matrices/param_influence/prometheus-evidence-matrix-extra_info.sqlite \\
  --message "GET /api/v1/pods" --section config.AlertmanagerConfig

Queries the database produced by `evidence_matrix.py --extra-info`.
"""

import argparse
import collections
import os
import re
import sqlite3
import sys
import time

# contexttrack's generic message plumbing (plumbing.json), as argmatch skips it (match_messages.py's helpers)
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "../../conftamer/contexttrack/analysis"))
import match_messages  # noqa: E402
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "../messages"))
from sections import short_section  # noqa: E402  (the matrix's row labels)


def is_plumbing(function):
    """Whether a frame's function is in the standard library or generic message plumbing: the functions argmatch
    doesn't instrument (-plumbing; main.go's matchesFunc). Standard library: a package whose first path element has
    no dot, but main"""
    pkg = match_messages._package(function)
    return (pkg != "main" and "." not in pkg.split("/")[0]) or match_messages._is_plumbing(pkg, [])


def frame_parts(line):
    """A chain line's (index, function, file:line), or None for a "[goroutine N]" line (show_chain's format)"""
    parts = line.split(" ")
    if not parts[0].isdigit():
        return None
    fn = parts[3] if parts[1:2] == ["created"] else parts[1]
    return int(parts[0]), fn, parts[-1]


def is_module_code(fn, where):
    """Whether a frame is the module's own code: not plumbing (is_plumbing), and its file isn't in the Go module
    cache (show_chain leaves a dependency's file as <module>@<version>/...; the module's own as its path in the
    module, e.g. discovery/kubernetes/kubernetes.go)"""
    return not fn.startswith("...") and "@" not in where and not is_plumbing(fn)


def condense(chain, joins):
    """A message stack's chain lines (evidence_matrix.py's show_chain) with only the module's own frames
    (is_module_code) and the frames calls join at (joins: their indexes); each run of the others becomes one
    "… N frames" line, and a goroutine with none left loses its "[goroutine N]" line. Frame indexes stay as they
    are"""
    sections = []  # [header line, [(line, kept)]] per goroutine
    for line in chain:
        f = frame_parts(line)
        if f is None:
            sections.append([line, []])
        else:
            sections[-1][1].append((line, f[0] in joins or is_module_code(*f[1:])))
    out, run = [], 0

    def flush():
        nonlocal run
        if run:
            out.append(f"  … {run} frame{'s' if run > 1 else ''}")
            run = 0
    for header, lines in sections:
        if not any(k for _, k in lines):  # (the whole goroutine elided: its frames join the run)
            run += len(lines)
            continue
        flush()
        out.append(header)
        for line, kept in lines:
            if kept:
                flush()
                out.append(line)
            else:
                run += 1
    flush()
    return out


def short_types(types):
    """A match's types path, outermost > ... > innermost, as its outermost and innermost types"""
    ts = types.split(" > ")
    return types if len(ts) <= 2 else f"{ts[0]} > … > {ts[-1]}"


def stack_shape(chain):
    """A condensed chain (condense) without what differs between runs of the same code path: frame indexes,
    goroutine IDs and the number of frames each "…" line stands for"""
    return tuple(re.sub(r"^\d+ ", "", re.sub(r"^\[goroutine \d+\]$", "[goroutine]",
                                              re.sub(r"^  … \d+ frames?$", "  …", line))) for line in chain)


def expression_shape(expr):
    """An expression with each map key and slice index as [*]: the same path through different entries"""
    return re.sub(r"\[(?:[^\[\]\"]|\"(?:[^\"\\]|\\.)*\")*\]", "[*]", expr)


def some(ids, n=5):
    """The first n of ids, and how many more"""
    return ", ".join(ids[:n]) + (f" and {len(ids) - n} more" if len(ids) > n else "")


def print_short(kind, m, s, ev, stacks, calls, paths=3):
    """The default output for one cell: the message's stacks condensed (condense), one per shape (stack_shape) with
    how many have it; the calls grouped by their matches, and those by function and line; each match once per
    (value, expression_shape, outermost and innermost type: short_types), with how many it stands for, and only each
    value's paths shortest expressions (0: all)"""
    print(f"## {kind} {m} x {s}\n\nEvidence: " + "; ".join(f'{fk} = "{n}"' for fk, n in ev))
    shapes = {}  # shape => (the first stack's condensed chain, [stack ID], {call: index})
    for sid, chain, cs in stacks:
        c = condense(chain, set(cs.values()))
        _, ids, joins = shapes.setdefault(stack_shape(c), (c, [], {}))
        ids.append(f"s{sid}")
        joins.update(cs)
    for chain, ids, cs in shapes.values():
        what = f"{len(ids)} message stacks like this, e.g. {ids[0]}" if len(ids) > 1 else f"Message stack {ids[0]}"
        print(f"\n### {what} (calls: {some([f'{c}@{i}' for c, i in sorted(cs.items())])}; ids: {some(ids)})\n")
        print("\n".join(chain))
    groups = collections.defaultdict(lambda: collections.defaultdict(list))  # matches => (function, line) => calls
    for c, (fn, at_s, at_i, line, ms) in sorted(calls.items()):
        shown = collections.Counter((n, expression_shape(e), short_types(t)) for n, e, t in ms)
        groups[tuple(sorted(shown.items()))][(fn, line)].append(f"{c} (s{at_s}@{at_i})")
    for ms, fns in groups.items():
        n = sum(len(cs) for cs in fns.values())
        print(f"\n### {n} call{'s' if n > 1 else ''} with these matches\n")
        for (fn, line), cs in fns.items():
            print(f"- {fn}, line {line}: {some(cs)}")
        print("\nMatches:")
        by_value = collections.defaultdict(list)
        for (n, e, ty), k in ms:
            by_value[n].append((e, ty, k))
        values = collections.defaultdict(list)  # (values with) the same expressions => the values
        for n, es in by_value.items():
            values[tuple(sorted(es, key=lambda x: (len(x[0]), x[0])))].append(n)
        for es, ns in values.items():
            print(f'- "{ns[0]}":' if len(ns) == 1 else f"- {len(ns)} values: {some([chr(34) + n + chr(34) for n in ns])}:")
            for e, ty, k in es[:paths or None]:
                print(f"  - `{e}` ({ty})" + (f" ×{k}" if k > 1 else ""))
            if paths and len(es) > paths:
                print(f"  - … {len(es) - paths} longer expressions ({sum(k for _, _, k in es[paths:])} matches)")
    print()


def lookup(db, kind, message, section):
    """[(message, section, [(full key, needle)], [(stack ID, chain lines, {call: index})], {call: (function,
    at_stack, at_idx, line, [(needle, expression, types)])})], for the cells whose message and section contain the
    given substrings"""
    db.create_function("short_section", 1, short_section, deterministic=True)
    q = db.execute
    cells = collections.defaultdict(list)
    for m, s, fk, nid, n in q("SELECT c.message, c.section, c.full_key, c.needle_id, n.needle FROM cells c "
                              "JOIN needles n ON n.id = c.needle_id WHERE c.kind = ? AND instr(c.message, ?) "
                              "AND (instr(c.section, ?) OR instr(short_section(c.section), ?)) ORDER BY 1, 2, 3, 5",
                              (kind, message, section, section)):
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
    ap.add_argument("--paths", type=int, default=3, metavar="N",
                    help="without --verbose, the N shortest expressions per matched value and call group (0: all)")
    ap.add_argument("--verbose", action="store_true",
                    help="print everything: every stack, every frame, every call, full types paths (by default: print_short)")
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
        if not a.verbose:
            print_short(a.kind, m, s, ev, stacks, calls, a.paths)
            continue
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
