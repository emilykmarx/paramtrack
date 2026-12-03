#!/usr/bin/env python3
"""Look up evidence matrix cells to return additional info on their messages (the Ancestries) and on the
matches that produced the evidence (if any).

Usage: python3 pmtool/query_evidence.py <database> --message <message> --section <section> \\
    [--kind <kind>] [--verbose] [--paths N] [--ambiguous]

- --message: A substring of a message as the matrix shows it in the column label or on column hover, e.g.:
    "GET /api/v1/pods", or "GET /api/v1/pods 200" for the response;
    "GET /alertmanager/metrics" for label "GET /16075/prometheus-pr/metrics (+10)"
  If a query takes over a second, use a more specific string: a short one can match many messages, and every cell
  found is printed (e.g. "GET /api/v1/namespaces/caddy-system/secrets" also matches each secret's own path, so with
  a short --section too, Caddy's lookup found 5,038 cells and took 18 s).

- --section: A substring of a section as the matrix shows it in the row label or on row hover, e.g.:
  "alertmanagers @ config.AlertmanagerConfig"; or
  "alerting.alertmanagers @ /config.AlertmanagerConfig" for the same label

  For a module with several config files, the hover starts with the file's name and a slash, e.g.
  "authentication/jwt.claimMappings.groups @ k8s.io/apiserver/pkg/apis/apiserver/v1beta1.PrefixedClaimOrExpression"

- --kind: the message's kind: one of "Request sent" (the default), "Response sent", "Request received" or "Response received".
- --verbose: Print all relevant info in the database - may be very long.
- --paths: The number of match expressions to show (shortest first) per match group - default 3.
- --ambiguous: Also print the evidence the matrix leaves out: through ambiguous keys (stats/TERMINOLOGY.md), e.g.
  a key whose value another key shares.

Prints every cell whose message contains --message and whose section contains --section.
See QUERY_EVIDENCE.md for output format.

e.g. python3 pmtool/query_evidence.py \\
  results/runs/2026-12-01-all6-nolibs/matrices/param_influence/prometheus-evidence-matrix-extra_info.sqlite \\
  --message "GET /api/v1/pods" --section config.AlertmanagerConfig

Works by querying the database produced by `evidence_matrix.py --extra-info`.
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
from sections import evidence_lines, short_section  # noqa: E402  (the matrix's cell hovers and row labels)
import common  # noqa: E402  (paramtrack's, on the path sections puts it on: type rows)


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
    module, e.g. discovery/kubernetes/kubernetes.go) nor vendored (vendor/..., e.g. kube-apiserver's dependencies)"""
    return not fn.startswith("...") and "@" not in where and not where.startswith("vendor/") and not is_plumbing(fn)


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


def evidence(ev):
    """A cell's evidence ([(full key, needle)]) as its hover shows it (evidence_lines): type rows as one "(all keys) =
    <type>, with prefix from ..." line per type"""
    via = collections.defaultdict(set)
    for fk, n in ev:
        via[fk].add(n)
    return "; ".join(evidence_lines(via))


def show_value(n):
    """A matched value, quoted; a type row (common.type_row) as its type and the needle that located it, e.g.
    'dns.SDConfig, with prefix from "loki-headless.default.svc.cluster.local"'"""
    tr = common.type_row(n)
    return f'{tr[0].rsplit("/", 1)[-1]}, with prefix from "{tr[1]}"' if tr else f'"{n}"'


def print_once(text, cell, seen):
    """Print a cell's message ancestries (text) unless an earlier cell's were the same (seen: text => that cell); then
    only point to it"""
    if text in seen:
        print(f"\n### Message Ancestries: as for {seen[text]}")
    else:
        seen[text] = cell
        print("\n### Message Ancestries\n" + text)


def print_stacks(stacks, cell, seen):
    """Message stacks ([(stack ID, chain lines, {call: index})]) condensed (condense), one per shape (stack_shape),
    with how many have it; with calls joining them, those calls and the stacks' IDs (which the calls' "s<ID>@<index>"
    refer to), and without, neither. Once per query (print_once)"""
    shapes = {}  # shape => (the first stack's condensed chain, [stack ID], {call: index})
    for sid, chain, cs in stacks:
        c = condense(chain, set(cs.values()))
        _, ids, joins = shapes.setdefault(stack_shape(c), (c, [], {}))
        ids.append(f"s{sid}")
        joins.update(cs)
    out = []
    for chain, ids, cs in shapes.values():
        if not cs:
            out.append(f"\n#### {len(ids)} message Ancestries like this\n" if len(ids) > 1 else "\n#### Message Ancestry\n")
        else:
            what = f"{len(ids)} message Ancestries like this, e.g. {ids[0]}" if len(ids) > 1 else \
                f"Message Ancestry {ids[0]}"
            out.append(f"\n#### {what} (calls: {some([f'{c}@{i}' for c, i in sorted(cs.items())])}; ids: {some(ids)})\n")
        out.append("\n".join(chain))
    print_once("\n".join(out), cell, seen)


def print_short(kind, m, s, ev, stacks, calls, seen, paths=3, label="Evidence"):
    """The default output for one cell: the message's stacks condensed (condense), one per shape (stack_shape) with
    how many have it; the calls grouped by their matches, and those by function and line; each match once per
    (value, expression_shape, outermost and innermost type: short_types), with how many it stands for, and only each
    value's paths shortest expressions (0: all), then how many more matches it has"""
    print(f"## {s} x {kind} {m}\n\n{label}: " + evidence(ev))
    print_stacks(stacks, f"{s} x {m}", seen)
    groups = collections.defaultdict(lambda: collections.defaultdict(list))  # matches => (function, line) => calls
    for c, (fn, at_s, at_i, line, ms, totals) in sorted(calls.items()):
        shown = collections.Counter((n, expression_shape(e), short_types(t)) for n, e, t in ms)
        # (and how many of each value's matches weren't fetched: lookup's limit)
        unfetched = tuple(sorted((n, total - sum(1 for m in ms if m[0] == n)) for n, total in totals.items()))
        groups[(tuple(sorted(shown.items())), unfetched)][(fn, line)].append(f"{c} (s{at_s}@{at_i})")
    if groups:
        print("\n### Calls and their matches")
    for (ms, unfetched), fns in groups.items():
        n = sum(len(cs) for cs in fns.values())
        print(f"\n#### {n} call{'s' if n > 1 else ''} with these matches\n")
        for (fn, line), cs in fns.items():
            print(f"- {fn}, line {line}: {some(cs)}")
        print("\nMatches (in each of these calls):")
        by_value = collections.defaultdict(list)
        for (n, e, ty), k in ms:
            by_value[n].append((e, ty, k))
        unfetched = dict(unfetched)
        values = collections.defaultdict(list)  # (values with) the same expressions => the values
        for n, es in by_value.items():
            values[(tuple(sorted(es, key=lambda x: (len(x[0]), x[0]))), unfetched.get(n, 0))].append(n)
        for (es, more), ns in values.items():
            print(f"- {show_value(ns[0])}:" if len(ns) == 1 else f"- {len(ns)} values: {some([show_value(n) for n in ns])}:")
            for e, ty, k in es[:paths or None]:
                print(f"  - `{e}` ({ty})" + (f" ({k} similar expressions)" if k > 1 else ""))
            more += sum(k for _, _, k in es[paths:]) if paths else 0
            if more:
                print(f"  - … {more} more match{'es' if more > 1 else ''}, with longer expressions")
    print()


def lookup(db, kind, message, section, ambiguous=False, limit=None):
    """[(message, section, [(full key, needle)], [(stack ID, chain lines, {call: index})], {call: (function,
    at_stack, at_idx, line, [(needle, expression, types)], {needle: its matches in the call})})], for the cells whose
    message and section contain the given substrings; with ambiguous, the evidence the matrix leaves out instead (the
    ambiguous_ tables). With limit, only each call's limit shortest expressions per value are fetched (the counts are
    of all): a cell can have hundreds of thousands of matches"""
    cells_t, matches_t = ("ambiguous_cells", "ambiguous_matches") if ambiguous else ("cells", "matches")
    q = db.execute
    cells = collections.defaultdict(list)
    for m, s, fk, nid, n in q(f"SELECT c.message, c.section, c.full_key, c.needle_id, n.needle FROM {cells_t} c "
                              f"JOIN needles n ON n.id = c.needle_id WHERE c.kind = ? AND instr(c.message, ?) "
                              f"AND (instr(c.section, ?) OR instr(short_section(c.section), ?)) ORDER BY 1, 2, 3, 5",
                              (kind, message, section, section)):
        cells[(m, s)].append((fk, nid, n))
    out = []
    for (m, s), ev in cells.items():
        nids = sorted({nid for _, nid, _ in ev})
        needle_of = {nid: n for _, nid, n in ev}
        stacks = q("SELECT s.id, s.chain FROM stack_messages sm JOIN stacks s ON s.id = sm.stack_id "
                   "WHERE sm.kind = ? AND sm.message = ? ORDER BY s.id", (kind, m)).fetchall()
        stack_calls = {sid: q("SELECT call, idx FROM stack_calls WHERE stack_id = ?", (sid,)).fetchall()
                       for sid, _ in stacks}
        rows = collections.defaultdict(list)
        totals = collections.defaultdict(dict)
        for c in dict.fromkeys(c for cs in stack_calls.values() for c, _ in cs):
            for nid in nids:
                # (paths are numbered shortest expression first (evidence_matrix.py), so the index gives a call's
                # shortest matches of a value without reading the others)
                ids = [p for p, in q(f"SELECT path_id FROM {matches_t} WHERE call = ? AND needle_id = ? ORDER BY "
                                     f"path_id LIMIT ?", (c, nid, -1 if limit is None else limit))]
                if not ids:
                    continue
                n = needle_of[nid]
                totals[c][n] = len(ids) if limit is None or len(ids) < limit else \
                    q(f"SELECT COUNT(*) FROM {matches_t} WHERE call = ? AND needle_id = ?", (c, nid)).fetchone()[0]
                for i in range(0, len(ids), 500):
                    part = ids[i:i + 500]
                    rows[c] += [(n, e, t) for e, t in q(
                        f"SELECT p.expression, t.types FROM paths p JOIN types t ON t.id = p.types_id WHERE p.id IN "
                        f"({','.join('?' * len(part))}) ORDER BY p.id", part)]
        info = {c: (*q("SELECT function, at_stack, at_idx, line FROM calls WHERE call = ?", (c,)).fetchone(), ms,
                    totals[c]) for c, ms in rows.items()}
        st = []
        for sid, chain in stacks:
            cs = {c: i for c, i in stack_calls[sid] if c in info}
            if cs:
                st.append((sid, chain.split("\n"), cs))
        out.append((m, s, [(fk, n) for fk, _, n in ev], st, info))
    return out


def lookup_no_evidence(db, kind, message, section, ambiguous=False):
    """[(message, [(section, whether it has ambiguous evidence)], [(stack ID, chain lines, {})])] for the cells
    without evidence whose message and section contain the given substrings, by message: its stacks are the same for
    every section. With ambiguous, cells with ambiguous evidence don't count as without (lookup prints them)"""
    q = db.execute
    secs = [s for s, in q("SELECT name FROM sections WHERE instr(name, ?) OR instr(short_section(name), ?)",
                          (section, section))]
    out = []
    for m, in q("SELECT DISTINCT message FROM stack_messages WHERE kind = ? AND instr(message, ?) ORDER BY 1",
                (kind, message)).fetchall():
        with_ev = {s for s, in q("SELECT DISTINCT section FROM cells WHERE kind = ? AND message = ?", (kind, m))}
        amb = {s for s, in q("SELECT DISTINCT section FROM ambiguous_cells WHERE kind = ? AND message = ?", (kind, m))}
        none = [(s, s in amb) for s in secs if s not in with_ev and not (ambiguous and s in amb)]
        if none:
            stacks = q("SELECT s.id, s.chain FROM stack_messages sm JOIN stacks s ON s.id = sm.stack_id "
                       "WHERE sm.kind = ? AND sm.message = ? ORDER BY s.id", (kind, m)).fetchall()
            out.append((m, none, [(sid, chain.split("\n"), {}) for sid, chain in stacks]))
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("db")
    ap.add_argument("--message", required=True, help="a substring of the message, as the matrix shows it (see above)")
    ap.add_argument("--section", required=True, help="a substring of the section, as the matrix names it")
    ap.add_argument("--kind", default="Request sent", help="the message's kind (see above)")
    ap.add_argument("--paths", type=int, default=3, metavar="N",
                    help="without --verbose, the N shortest expressions per matched value and call group (0: all)")
    ap.add_argument("--ambiguous", action="store_true",
                    help="also the evidence the matrix leaves out, through ambiguous keys (see above)")
    ap.add_argument("--verbose", action="store_true",
                    help="print everything: every stack, every frame, every call, full types paths (by default: print_short)")
    a = ap.parse_args()
    if not os.path.isfile(a.db):
        sys.exit(f"no database {a.db}: evidence_matrix.py --extra-info writes it (scripts/derive.sh's matrices step)")
    db = sqlite3.connect(f"file:{a.db}?mode=ro", uri=True)
    db.create_function("short_section", 1, short_section, deterministic=True)  # (--section's row labels)
    tables = ["cells"] + (["ambiguous_cells"] if a.ambiguous else [])
    if a.ambiguous and not db.execute("SELECT 1 FROM sqlite_master WHERE name = 'ambiguous_cells'").fetchone():
        sys.exit("--ambiguous: this database predates its ambiguous_cells table; rerun evidence_matrix.py --extra-info")
    no_ev = db.execute("SELECT 1 FROM sqlite_master WHERE name = 'sections'").fetchone() is not None
    tables += ["stack_messages"] if no_ev else []
    kinds = sorted({k for t in tables for k, in db.execute(f"SELECT DISTINCT kind FROM {t}")})
    if a.kind not in kinds:
        sys.exit(f"--kind must be one of the database's: {', '.join(kinds)}")
    t = time.perf_counter()
    # (without --verbose, fetch only some of each call's expressions per value: enough for --paths after
    # expression_shape merges some)
    limit = None if a.verbose or not a.paths else max(10 * a.paths, 20)
    cells = [(c, "Evidence") for c in lookup(db, a.kind, a.message, a.section, limit=limit)]
    if a.ambiguous:
        cells += [(c, "Ambiguous evidence (not in the matrix)")
                  for c in lookup(db, a.kind, a.message, a.section, ambiguous=True, limit=limit)]
    empty = lookup_no_evidence(db, a.kind, a.message, a.section, a.ambiguous) if no_ev else []
    t = time.perf_counter() - t
    if not cells and not empty:
        sys.exit("no cell matches: no message or no section contains the given string" if no_ev else
                 "no evidence cell matches (this database predates cells without evidence: rerun evidence_matrix.py "
                 "--extra-info" + ("" if a.ambiguous else "; --ambiguous also looks for evidence the matrix leaves out")
                 + ")")
    seen = {}  # (print_once: each cell's message ancestries printed once)
    for (m, s, ev, stacks, calls), label in cells:
        if not a.verbose:
            print_short(a.kind, m, s, ev, stacks, calls, seen, a.paths, label)
            continue
        print(f"## {s} x {a.kind} {m}\n\n{label}: " + evidence(ev))
        print_once("\n".join(f"\n#### Message Ancestry s{sid} (calls: "
                             f"{', '.join(f'{c}@{i}' for c, i in sorted(cs.items()))})\n\n" + "\n".join(chain)
                             for sid, chain, cs in stacks), f"{s} x {m}", seen)
        print("\n### Calls and their matches")
        for c, (fn, at_s, at_i, line, ms, _) in sorted(calls.items()):
            print(f"\n#### Call {c}: {fn}, line {line}; its chain: s{at_s} from {at_i} on\n")
            for n, e, ty in ms:
                print(f"- {show_value(n)}: `{e}` ({ty})")
        print()
    for m, secs, stacks in empty:
        # (as an evidence cell's header; several sections in one block, as the message's ancestries are the same)
        amb_note = " (has ambiguous evidence: --ambiguous)"
        cell = f"{secs[0][0]} x {m}" if len(secs) == 1 else f"{len(secs)} sections x {m}"
        if len(secs) == 1:
            print(f"## {secs[0][0]} x {a.kind} {m}\n\nEvidence: none" + (amb_note if secs[0][1] else ""))
        else:
            print(f"## {len(secs)} sections x {a.kind} {m}\n\nEvidence: none, in each of these sections:")
            print("\n".join(f"- {s}" + (amb_note if amb else "") for s, amb in secs))
        if a.verbose:
            # (no calls refer to their IDs)
            print_once("\n".join("\n#### Message Ancestry\n\n" + "\n".join(chain) for _, chain, _ in stacks), cell, seen)
        else:
            print_stacks(stacks, cell, seen)
        print()
    n_empty = sum(len(secs) for _, secs, _ in empty)
    print(f"lookup: {t:.3f} s ({len(cells)} evidence cells, {n_empty} without; database {os.path.getsize(a.db) / 1e6:.1f} MB)", file=sys.stderr)


if __name__ == "__main__":
    main()
