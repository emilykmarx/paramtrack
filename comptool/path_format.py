#!/usr/bin/env python3
"""Convert a path between message_paths.py's two text layouts, without the graph:
- one line (message_paths.txt; message_paths.path_text), the messages' labels joined by " ==> ", an annotated edge as
  " ==[<annotation>]==> ", e.g.
    <kubelet> => kube-apiserver req PATCH: {} => /api/... ==[kube-apiserver received the previous message as ...]==> kube-apiserver => etcd req POST: /etcdserverpb.KV/Range ==> ...
- a message per line (the sample files: sample_paths.py, path_ends.py), an edge's annotation on its own line,
  indented two spaces in brackets, before the message it leads to:
    <kubelet> => kube-apiserver req PATCH: {} => /api/...
      [kube-apiserver received the previous message as ...]
    kube-apiserver => etcd req POST: /etcdserverpb.KV/Range
    ...

Usage: path_format.py <message_paths.txt> [N ...]: prints the paths on lines N (1-based; default all) a message per
line, each after a "Path N (<length> messages)" line, e.g. path_format.py results/runs/<run>/paths/message_paths.txt 18 42
"""

import re
import sys

EDGE = re.compile(r" ==> | ==\[(.*?)\]==> ")


def to_lines(text):
    """A path's one-line text (path_text, without message_paths.txt's "<length>: " prefix) => its lines, a message per
    line (as above)"""
    parts = EDGE.split(text)  # (label, annotation or None, label, ...)
    out = [parts[0]]
    for via, label in zip(parts[1::2], parts[2::2]):
        out += ([f"  [{via}]"] if via else []) + [label]
    return out


def to_text(lines):
    """to_lines, backwards"""
    out, via = lines[0], None
    for line in lines[1:]:
        if line.startswith("  [") and line.endswith("]"):
            via = line[3:-1]
        else:
            out += (f" ==[{via}]==> " if via else " ==> ") + line
            via = None
    return out


def read_paths(path):
    """message_paths.txt => [path text], line N's at index N - 1 (its "<length>: " prefix dropped)"""
    return [line.split(": ", 1)[1] for line in open(path).read().splitlines() if line.strip()]


def main():
    paths = read_paths(sys.argv[1])
    for n in [int(x) for x in sys.argv[2:]] or range(1, len(paths) + 1):
        lines = to_lines(paths[n - 1])
        print(f"Path {n} ({sum(not x.startswith('  [') for x in lines)} messages)")
        print("\n".join(lines) + "\n")


if __name__ == "__main__":
    main()
