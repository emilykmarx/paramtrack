#!/usr/bin/env python3
"""A sample of message_paths.py's paths to spot-check: for each path length, up to --per-length paths that differ
from each other and from those sampled at other lengths.

"Different" (sample, greedily, longest lengths first):
- a path's route is its sequence of (sender, receiver) hops, e.g. caddy => grafana, grafana => prometheus, ...: paths with
  the same route differ only in which messages went over the same hops. A sampled path's route is one no path
  sampled so far (at any length) has, while the length has such paths;
- among those, the path with the most messages (nodes) no sampled path has, so a sample doesn't repeat the same
  requests (e.g. kube-apiserver's etcd calls) with only one message changed; ties broken by the path's text.
Each sampled path is printed with its length, route (its endpoints in order: route_text) and how many of its messages are new, a message per line.

Usage: uv run --with pandas --with networkx --with tabulate --with matplotlib --with pyyaml --with numpy
python sample_paths.py --run <paramtrack --out dir> [--api-ids f] [--external f] [--per-length N] [--min-length N]
--out <file>
"""

import argparse
import collections
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "../../comptool"))
import message_paths as mp  # noqa: E402  (paramtrack's comptool/: the graph and its paths)
import path_influence  # noqa: E402  (comptool/: the keys that influence the paths' messages)
import path_format  # noqa: E402  (comptool/: a path's text a message per line)


def route(p):
    return tuple((n.snd, n.rcv) for n in p)


def route_text(hops):
    """A route as its endpoints in order, X => Y => Z; a hop whose sender isn't the previous hop's receiver (which
    message_paths' edges don't make) starts a new run, after a " | " """
    out = f"{hops[0][0]} => {hops[0][1]}"
    for (_, prev), (s, r) in zip(hops, hops[1:]):
        out += f" => {r}" if s == prev else f" | {s} => {r}"
    return out


def sample(paths, per_length):
    """{length: [(path, new messages)]}, sampled from paths as the docstring says"""
    by_length = collections.defaultdict(list)
    for p in paths:
        by_length[len(p)].append(p)
    routes, seen, out = set(), set(), {}
    for length in sorted(by_length, reverse=True):
        cands = sorted(by_length[length], key=lambda p: [mp.label(n) for n in p])
        out[length] = []
        for _ in range(per_length):
            best = max(cands, key=lambda p: (route(p) not in routes, len(set(p) - seen)), default=None)
            if best is None or best in [b for b, _ in out[length]]:
                break
            out[length].append((best, len(set(best) - seen)))
            routes.add(route(best))
            seen |= set(best)
            cands = [p for p in cands if p is not best]
    return out


def path_lines(g, p):
    """A path's messages, a line each (mp.label), an edge's annotations (mp.via_text, only the pairs of concrete
    messages the path can be on: mp.path_pairs) on an indented [...] line before the message it leads to: its
    message_paths.txt line (mp.path_text) as path_format.to_lines lays it out, indented four spaces"""
    return ["    " + x for x in path_format.to_lines(mp.path_text(g, p))]


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    mp.add_args(ap)
    ap.add_argument("--per-length", type=int, default=3, help="paths per length (default %(default)s)")
    ap.add_argument("--min-length", type=int, default=4, help="shortest length sampled (default %(default)s, as "
                                                               "message_paths.py's)")
    ap.add_argument("--out", required=True, help="the sample (text)")
    ap.add_argument("--influence", help="also write the keys that influence each sampled path's messages here "
                                        "(path_influence.py), with the same path IDs")
    ap.add_argument("--matrix", choices=path_influence.MATRICES, default="refined",
                    help="with --influence, the param-send matrices it reads (path_influence.py; default %(default)s)")
    a = ap.parse_args()
    g = mp.build_from_args(a, sent_labels=bool(a.influence))
    picked = sample((p for p in mp.maximal_paths(g) if len(p) >= a.min_length), a.per_length)
    lines = [f"# Sampled paths (stats/messages/sample_paths.py --run {a.run}): up to {a.per_length} per length, "
             "each with a route no earlier sample has where possible, and the most messages no earlier sample has", ""]
    for length, ps in picked.items():
        lines.append(f"## Length {length}")
        for i, (p, new) in enumerate(ps, 1):
            lines += ["", f"{length}.{i} route: " + route_text(route(p)),
                      f"    ({new} of {length} messages not in an earlier sample)"]
            lines += path_lines(g, p)
        lines.append("")
    open(a.out, "w").write("\n".join(lines))
    print(f"wrote {a.out}: {sum(len(ps) for ps in picked.values())} paths")
    if a.influence:
        inf = path_influence.Influence(g, a.run, a.matrix)
        lines = [f"# Keys influencing the sampled paths' messages (stats/messages/sample_paths.py --run {a.run} "
                 f"--influence --matrix {a.matrix}; path IDs as in {os.path.basename(a.out)}; see path_influence.py "
                 "for the rules)", ""]
        for length, ps in picked.items():
            for i, (p, _) in enumerate(ps, 1):
                lines += [f"{length}.{i}"] + inf.lines_for(f"{length}.{i}", p) + [""]
        open(a.influence, "w").write("\n".join(lines))
        print(f"wrote {a.influence}")


if __name__ == "__main__":
    main()
