#!/usr/bin/env python3
"""Write the paths a findusecases run's examples name, laid out as the sample files (sample_path_lengths.md,
sample_path_ends.md: a message per line, edge annotations on their own lines), next to its examples.md. From the
run's message_paths.txt (comptool/path_format.py converts the layout; no graph needed).

Usage: paths_md.py <run>/paths/message_paths.txt stats/usecases/examples.md

Reads the examples' headings, e.g. "## Ex. 2 — Path 18 (length 5; also 19-21): ..." (path 18, and 19 to 21; a path
is its line in message_paths.txt), and writes <examples' dir>/paths.md: per example, each of its paths (its main path
first), e.g.

    ## Ex. 2
    ### Path 18 (5 messages)
    ```
    <kubectl cp> + <kubectl exec> => kube-apiserver req GET: {} => /api/v1/namespaces/{namespace}/pods/{name}/exec
      [kube-apiserver received the previous message as ...]
    ...
    ```

and <examples' dir>/paths_influence.md: the same paths with the parameters that influence each message, their blocks
of message_paths_influence.txt (next to message_paths.txt; path_influence.py), e.g.

    ### Path 18 (5 messages)
    ```
      18.1 <kubectl cp> + <kubectl exec> => kube-apiserver req GET: {} => /api/v1/namespaces/{namespace}/pods/{name}/exec
        <kubectl cp> + <kubectl exec>'s matrix labels: (none)
        direct (0):
        indirect (0):
      ...
    ```
"""

import os
import re
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "../../../../comptool"))
import path_format  # noqa: E402


def numbers(text):
    """'18 (length 5; also 19-21)' => [18, 19, 20, 21]; 'also 181/183', 'also 26, 165, 166' likewise"""
    out = []
    for a, b in re.findall(r"(\d+)(?:-(\d+))?", re.sub(r"length \d+", "", text)):
        out += list(range(int(a), int(b or a) + 1))
    return list(dict.fromkeys(out))


def influence_blocks(path):
    """message_paths_influence.txt => {path number: its lines, without the number's own line}"""
    out = {}
    for block in open(path).read().split("\n\n"):
        head, _, rest = block.strip("\n").partition("\n")
        if head.isdigit():
            out[int(head)] = rest.split("\n")
    return out


def main():
    mp_txt, examples = sys.argv[1], sys.argv[2]
    paths = path_format.read_paths(mp_txt)
    wanted = [(m.group(1), numbers(m.group(2)))
              for m in re.finditer(r"^## Ex\. (\d+) — Path ([^:]*):", open(examples).read(), re.M)]
    lines = [f"# The examples' paths ({os.path.basename(examples)}; {mp_txt})", "",
             "Each example's paths, its main one first, numbered by their lines in message_paths.txt and laid out as "
             "the sample files (sample_path_lengths.md). Written by .claude/skills/findusecases/scripts/paths_md.py.", ""]
    for ex, ns in wanted:
        lines += [f"## Ex. {ex}", ""]
        for n in ns:
            p = path_format.to_lines(paths[n - 1])
            lines += [f"### Path {n} ({sum(not x.startswith('  [') for x in p)} messages)", "```"] + p + ["```", ""]
    out = os.path.join(os.path.dirname(examples), "paths.md")
    with open(out, "w") as f:
        f.write("\n".join(lines))
    print(f"wrote {out}: {sum(len(ns) for _, ns in wanted)} paths for {len(wanted)} examples")

    inf_txt = os.path.join(os.path.dirname(mp_txt), "message_paths_influence.txt")
    blocks = influence_blocks(inf_txt)
    lines = [f"# The examples' paths, with the parameters that influence their messages ({os.path.basename(examples)}; "
             f"{inf_txt})", "",
             "As paths.md, each path's block of message_paths_influence.txt: per message, `<path>.<message>`, its "
             "sender's matrix labels, and its direct and indirect parameters (path_influence.py says what they mean). "
             "Written by .claude/skills/findusecases/scripts/paths_md.py.", ""]
    for ex, ns in wanted:
        lines += [f"## Ex. {ex}", ""]
        for n in ns:
            msgs = sum(1 for x in blocks[n] if x.startswith(f"  {n}."))
            lines += [f"### Path {n} ({msgs} messages)", "```"] + blocks[n] + ["```", ""]
    out = os.path.join(os.path.dirname(examples), "paths_influence.md")
    with open(out, "w") as f:
        f.write("\n".join(lines))
    print(f"wrote {out}")


if __name__ == "__main__":
    main()
