#!/usr/bin/env python3
"""All of a run's paths/ outputs from one build of message_paths' graph (each script would otherwise build it
itself, ~2.5 min each): runs comptool/message_paths.py, path_stats.py, sample_paths.py (--influence), stream_edges.py
and path_ends.py as scripts (runpy; message_paths' main), with message_paths.build_from_args returning the one graph (built with
sent_labels, which sample_paths' --influence needs; they don't change the graph). Each script's stdout goes to the
file derive.sh gave it before, e.g.:

    paths_outputs.py --run results/runs/2026-12-01-all6-nolibs --api-ids ... --external ... --dir <run>/paths
    -> <dir>/message_paths.txt (+ message_paths_influence.txt), path_stats.md (+ .rates.csv), sample_path_lengths.md (+ sample_path_lengths_influence.txt), stream_edges.md,
       sample_path_ends.md (+ sample_path_ends_influence.txt)

Takes message_paths' graph arguments (add_args: --run, --api-ids, --external, --agent-links ..., --decision ...),
passed on to every script; --only <name,...> runs only those scripts (message_paths, path_stats, sample_paths,
stream_edges, path_ends). Logs (stderr) go to this script's stderr, a "== <name>" line before each.

Usage: uv run --with pandas --with networkx --with tabulate --with matplotlib --with pyyaml --with numpy
python stats/messages/paths_outputs.py <graph arguments> --dir <out dir> [--only names]
"""

import argparse
import contextlib
import os
import runpy
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "../../comptool"))
import message_paths as mp  # noqa: E402  (the module object every script below imports)

SCRIPTS = {  # name => (script, its own arguments, given the out dir; the file its stdout goes to, or None)
    "message_paths": ("../../comptool/message_paths.py", lambda d: ["--influence", f"{d}/message_paths_influence.txt"],
                      "message_paths.txt"),
    "path_stats": ("path_stats.py", lambda d: ["--out", f"{d}/path_stats"], None),
    "sample_paths": ("sample_paths.py", lambda d: ["--out", f"{d}/sample_path_lengths.md",
                                                   "--influence", f"{d}/sample_path_lengths_influence.txt"], None),
    "stream_edges": ("stream_edges.py", lambda d: [], "stream_edges.md"),
    "path_ends": ("path_ends.py", lambda d: ["--out", f"{d}/sample_path_ends.md", "--influence", f"{d}/sample_path_ends_influence.txt"],
                  None),
}


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    mp.add_args(ap)
    ap.add_argument("--dir", required=True, help="the output directory (created if missing)")
    ap.add_argument("--only", help="comma-separated script names (default: all)")
    a, _ = ap.parse_known_args()
    graph_args = [x for x in sys.argv[1:]]
    for opt in ("--dir", "--only"):  # (the rest are the graph arguments, passed on)
        while opt in graph_args:
            i = graph_args.index(opt)
            del graph_args[i:i + 2]
    names = a.only.split(",") if a.only else list(SCRIPTS)
    os.makedirs(a.dir, exist_ok=True)

    g = mp.build_from_args(a, sent_labels=True)
    mp.build_from_args = lambda *_args, **_kw: g
    for name in names:
        script, own, stdout_file = SCRIPTS[name]
        print(f"== {name}", file=sys.stderr, flush=True)
        sys.argv = [script] + graph_args + own(a.dir)
        with open(f"{a.dir}/{stdout_file}", "w") if stdout_file else contextlib.nullcontext(sys.stderr) as out:
            with contextlib.redirect_stdout(out):
                if name == "message_paths":  # (its own module object, whose build_from_args is patched)
                    mp.main()
                else:
                    runpy.run_path(os.path.join(HERE, script), run_name="__main__")


if __name__ == "__main__":
    main()
