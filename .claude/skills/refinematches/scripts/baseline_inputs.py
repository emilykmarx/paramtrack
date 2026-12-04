#!/usr/bin/env python3
"""Write the baseline run's two inputs (baseline_brief.md's {keys_file} and {labels_file}) from a module's matrix inputs.

Usage: baseline_inputs.py <param_influence dir> <module> <out dir>

- <out dir>/keys.txt: every key of the key file (eligible and ineligible), sorted, one per line. For a module with
  several config sources (every section named "<source>/<section>"), each key is prefixed with its source, e.g.
  "flags/audit-log-path", since the keys alone don't say which file (or the flags) they belong to.
- <out dir>/labels.txt: every message label of the request-sent page, then of the response-sent page (the column
  titles, collapsed columns included), each page's sorted.
Prints whether the keys were prefixed, and the counts."""
import csv, html, os, re, sys

pages, module, out = sys.argv[1:4]
os.makedirs(out, exist_ok=True)
rows = list(csv.DictReader(open(f"{pages}/{module}-evidence-matrix-extra_key_info.csv", newline="")))
names = [r["section"].split(" @ ")[0] for r in rows]
multi = all("/" in n for n in names)
keys = set()
for r, n in zip(rows, names):
    for c in ("eligible_keys", "ineligible_keys"):
        for k in filter(None, r[c].split("; ")):
            k = k.split(" (... => ")[0]
            keys.add(f"{n.split('/')[0]}/{k}" if multi else k)
with open(f"{out}/keys.txt", "w") as f:
    f.write("".join(k + "\n" for k in sorted(keys)))
labels = []
for page in ("request-sent", "response-sent"):
    s = open(f"{pages}/{module}-evidence-matrix-{page}.html").read()
    ls = set()
    for t in re.findall(r"<th class='col[^']*' title='([^']*)'", s):
        lines = html.unescape(t).split("\n")
        ls |= {re.sub(r" \(chain group \d+\)$", "", lines[0].split(": ", 1)[1])} if len(lines) == 1 else \
            {x.strip() for x in lines[1:] if x.strip()}
    labels += sorted(ls - set(labels))
with open(f"{out}/labels.txt", "w") as f:
    f.write("".join(x + "\n" for x in labels))
print(f"{module}: {len(keys)} keys ({'prefixed with their source' if multi else 'one source'}), {len(labels)} labels")
