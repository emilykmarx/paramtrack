#!/usr/bin/env python3
"""Combine the reply -> later-send links a refinematches run found (its reply_chains.csv; brief.md, "Reply chains")
with the ones paramtrack found (the receive_influence pages: a received message and a later sent message that share a
context ID), and join keys to sends through them.

Usage: reply_links.py <run out dir> --matrices <run>/matrices --module <module> [--out <dir>]

A link is (received message, sent message), each as "<kind>: <label>". The run's links come from its chains (the
reply_label, and the message_label as a request or response sent, by which sent page lists it); paramtrack's from the
receive_influence pages' cells with a shared context ID. Writes, in --out (default: the run's out dir):
- reply_links.csv: received, sent, source (run, paramtrack or both);
- reply_joined.csv: key, sent, via (the received message), source: the run's own chains (source "run", or "both" if
  paramtrack also has the link), plus, for each link only paramtrack found from a reply (a received response), the
  keys the run's Q2 Answer has for the request it answers (the reply's label less its status code; source
  "paramtrack"). Rows whose (key, sent label) is already a Q2 pair are kept, with in_q2 = yes.
Prints the counts. A baseline run's "<source>/" key prefixes (make_inputs.py) are dropped."""
import argparse, collections, csv, html, json, os, re

ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
ap.add_argument("run")
ap.add_argument("--matrices", required=True)
ap.add_argument("--module", required=True)
ap.add_argument("--out")
a = ap.parse_args()
out = a.out or a.run
P = f"{a.matrices}/param_influence/{a.module}-evidence-matrix"

# Keys' sources (to drop a baseline's prefixes) and the sent pages' labels (to tell a request from a response)
names = [r["section"].split(" @ ")[0] for r in csv.DictReader(open(f"{P}-extra_key_info.csv", newline=""))]
sources = {n.split("/")[0] for n in names} if all("/" in n for n in names) else set()


def unprefix(k):
    src, sep, rest = k.partition("/")
    return rest if sep and src in sources else k


def labels(page):
    s = open(f"{P}-{page}.html").read()
    out_ = set()
    for t in re.findall(r"<th class='col[^']*' title='([^']*)'", s):
        lines = html.unescape(t).split("\n")
        out_ |= {re.sub(r" \(chain group \d+\)$", "", lines[0].split(": ", 1)[1])} if len(lines) == 1 else \
            {x.strip() for x in lines[1:] if x.strip()}
    return out_


sent_kind = {lab: "Request sent" for lab in labels("request-sent")}
sent_kind.update({lab: "Response sent" for lab in labels("response-sent") if lab not in sent_kind})

# paramtrack's links
pt = set()
for page in ("request-received", "response-received"):
    s = open(f"{a.matrices}/receive_influence/{a.module}-evidence-matrix-{page}.html").read()
    for x in re.findall(r"data-t='([^']*)'", s[s.find("<tbody>"):]):
        c = json.loads(html.unescape(x))
        if c.get("n"):
            pt.add((c["r"], c["c"]))

# The run's chains and Q2 pairs
chains, q2 = [], set()
path = f"{a.run}/reply_chains.csv"
if os.path.exists(path):
    for r in csv.DictReader(open(path, newline="")):
        lab = r["message_label"].strip()
        chains.append((unprefix(r["key"].strip()), f"Response received: {r['reply_label'].strip()}",
                       f"{sent_kind.get(lab, 'Request sent')}: {lab}"))
for r in csv.DictReader(open(f"{a.run}/q2_answer.csv", newline="")):
    q2.add((unprefix(r["key"].strip()), r["message_label"].strip()))
run_links = {(rec, snt) for _, rec, snt in chains}

with open(f"{out}/reply_links.csv", "w", newline="") as f:
    w = csv.writer(f)
    w.writerow(["received", "sent", "source"])
    for link in sorted(run_links | pt):
        w.writerow([*link, "both" if link in run_links and link in pt else ("run" if link in run_links else "paramtrack")])

# Keys joined to sends through the links
keys_of = collections.defaultdict(set)  # request label -> keys with a Q2 pair for it
for k, lab in q2:
    keys_of[lab].add(k)
rows = {}
for k, rec, snt in chains:
    rows[(k, snt, rec)] = "both" if (rec, snt) in pt else "run"
for rec, snt in pt - run_links:
    kind, lab = rec.split(": ", 1)
    if kind == "Response received":
        for k in keys_of.get(re.sub(r" \d{3}$", "", lab), ()):
            rows.setdefault((k, snt, rec), "paramtrack")
with open(f"{out}/reply_joined.csv", "w", newline="") as f:
    w = csv.writer(f)
    w.writerow(["key", "sent", "via", "source", "in_q2"])
    for (k, snt, rec), src in sorted(rows.items()):
        w.writerow([k, snt, rec, src, "yes" if (k, snt.split(": ", 1)[1]) in q2 else "no"])

c = collections.Counter(src for src in rows.values())
print(f"{a.module}: links: run {len(run_links)}, paramtrack {len(pt)}, both {len(run_links & pt)}; "
      f"joined (key, sent, via) rows: {len(rows)} ({', '.join(f'{k} {v}' for k, v in sorted(c.items()))}); "
      f"(key, sent) pairs not in Q2: {len({(k, s) for k, s, _ in rows if (k, s.split(': ', 1)[1]) not in q2})}")
