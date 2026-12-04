#!/usr/bin/env python3
"""Write the label and key lists a run gets as inputs, from a module's matrix inputs: received_labels.txt (both briefs'
{received_labels_file}), and keys.txt and labels.txt (the baseline brief's {keys_file} and {labels_file}).

Usage: make_inputs.py <param_influence dir> <module> <out dir>

- <out dir>/keys.txt: every key of the key file (eligible and ineligible), sorted, one per line. For a module with
  several config sources (every section named "<source>/<section>"), each key is prefixed with its source, e.g.
  "flags/audit-log-path", since the keys alone don't say which file (or the flags) they belong to.
- <out dir>/labels.txt: every message label of the request-sent page, then of the response-sent page (the column
  titles, collapsed columns included), each page's sorted.
- <out dir>/received_labels.txt: the same for the request-received page, then the response-received page.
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


def page_labels(names):
    """Every message label of the pages (their column titles, collapsed columns included), each page's sorted"""
    out = []
    for page in names:
        s = open(f"{pages}/{module}-evidence-matrix-{page}.html").read()
        ls = set()
        for t in re.findall(r"<th class='col[^']*' title='([^']*)'", s):
            lines = html.unescape(t).split("\n")
            ls |= {re.sub(r" \(chain group \d+\)$", "", lines[0].split(": ", 1)[1])} if len(lines) == 1 else \
                {x.strip() for x in lines[1:] if x.strip()}
        out += sorted(ls - set(out))
    return out


labels = page_labels(("request-sent", "response-sent"))
received = page_labels(("request-received", "response-received"))
for name, ls in (("labels.txt", labels), ("received_labels.txt", received)):
    with open(f"{out}/{name}", "w") as f:
        f.write("".join(x + "\n" for x in ls))
print(f"{module}: {len(keys)} keys ({'prefixed with their source' if multi else 'one source'}), {len(labels)} labels, "
      f"{len(received)} received labels")
