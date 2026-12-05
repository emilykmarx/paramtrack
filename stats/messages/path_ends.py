#!/usr/bin/env python3
"""Where message_paths.py's paths end: for each label (mp.label) that is the last message of a path at least
--min-length messages long (default 4, as message_paths.txt), how many paths end at it and the longest of them, laid
out as sample_paths.py does; sorted by that length, then by the number of paths. Written as markdown, e.g.:

    ### `caddy => <testbed: dashboard-viewer> resp POST 200: ["/grafana","/grafana/*"] => {}`
    4 paths; the longest, 6 messages:
    ```
    <testbed: dashboard-viewer> => caddy req POST: {} => ["/grafana","/grafana/*"]
      [caddy received the previous message as /grafana/api/ds/query]
    caddy => grafana req POST: ["/grafana","/grafana/*"] => /grafana/api/ds/query
    ...
    ```

Usage (from paramtrack's root, with the arguments derive.sh gives message_paths.py):
uv run --with pandas --with networkx --with tabulate --with matplotlib --with pyyaml --with numpy
python stats/messages/path_ends.py --run results/runs/2026-12-01-all6-nolibs --out stats/tmp_all6_path_ends.md
"""

import argparse
import collections
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sample_paths as sp  # noqa: E402  (path_lines; also puts comptool/ on sys.path)
import message_paths as mp  # noqa: E402  (paramtrack's comptool/: the graph and its paths)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    mp.add_args(ap)
    ap.add_argument("--min-length", type=int, default=4, help="shortest path counted, in nodes (default %(default)s)")
    ap.add_argument("--out", required=True, help="the markdown file to write")
    a = ap.parse_args()
    g = mp.build_from_args(a)
    paths = [p for p in mp.maximal_paths(g) if len(p) >= a.min_length]
    by = collections.defaultdict(list)
    for p in paths:
        by[mp.label(p[-1])].append(p)
    best = {lab: max(ps, key=lambda p: (len(p), mp.path_text(g, p))) for lab, ps in by.items()}
    lines = [f"# Labels where message_paths.txt's paths end ({a.run})", "",
             f"{len(paths)} paths (at least {a.min_length} messages, as message_paths.txt). A label is a node's "
             "(message_paths.label). For each: how many paths end at it (their last message), and the longest of "
             "them (as sample_paths.py lays a path out); sorted by that length, then by the number of paths. "
             "Written by stats/messages/path_ends.py.", "",
             f"## Last messages: {len(by)} labels", ""]
    for lab in sorted(by, key=lambda lab: (-len(best[lab]), -len(by[lab]), lab)):
        p = best[lab]
        lines += [f"### `{lab}`", f"{len(by[lab])} paths; the longest, {len(p)} messages:", "```"]
        lines += [x[4:] for x in sp.path_lines(g, p)] + ["```", ""]
    with open(a.out, "w") as f:
        f.write("\n".join(lines))
    print(f"{len(paths)} paths; {len(by)} end labels", file=sys.stderr)


if __name__ == "__main__":
    main()
