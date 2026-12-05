#!/usr/bin/env python3
"""Compare two refinematches runs' Q1 and Q2 answers (e.g. the skill run and the baseline), on one module's inputs.

Usage: compare_runs.py <run A dir> <run B dir> --pages <param_influence dir> --module <module> [--samples N]

Both runs' q1_summary.csv are expanded to (receiver, key, label) triples:
- keys: "all" (the skill brief's: every key of the row's section), "<prefix>.*" (the baseline brief's: every key
  under the prefix), "*" or "<source>/*" (every key, of the source), or listed keys; a baseline key's "<source>/" prefix
  (baseline_inputs.py) is dropped;
- message_labels: labels, or "chain group <N>" (every label of that group, as the pages' column titles give it).
Q2 is compared as (key, label) pairs, split into through a receiver and only via_store. Anchors (the request-sent
page's outlined cells, less run A's anchor false positives) are a partial check: an anchored (section, label) counts
as matched by a run if the run has a Q2 pair for some key of that section and that label. With --samples, prints N
random pairs of each disagreement kind, to check by hand. If both runs wrote reply_chains.csv (brief.md, "Reply chains"),
also compares their reply links and (key, later message) pairs, and how many of each run's links paramtrack also found
(from reply_links.py's reply_links.csv in the run's directory, if written)."""
import argparse, collections, csv, html, json, random, re


class Inputs:
    """A module's inputs from the matrix pages: sections and their keys, labels and their chain groups, anchors"""

    def __init__(self, pages, module):
        self.section_keys = {}
        for r in csv.DictReader(open(f"{pages}/{module}-evidence-matrix-extra_key_info.csv", newline="")):
            self.section_keys[r["section"].strip()] = [k.split(" (... => ")[0] for c in ("eligible_keys", "ineligible_keys")
                                                       for k in r[c].split("; ") if k]
        self.keys = sorted({k for ks in self.section_keys.values() for k in ks})
        self.sources = {s.split(" @ ")[0].split("/")[0] for s in self.section_keys} \
            if all("/" in s.split(" @ ")[0] for s in self.section_keys) else set()
        self.section_of = {k: s for s, ks in self.section_keys.items() for k in ks}
        self.group_labels, self.labels, self.anchors = collections.defaultdict(set), set(), set()
        for page in ("request-sent", "response-sent"):
            s = open(f"{pages}/{module}-evidence-matrix-{page}.html").read()
            cols = []
            for t in re.findall(r"<th class='col[^']*' title='([^']*)'", s):
                lines = html.unescape(t).split("\n")
                g = int(re.search(r"chain group (\d+)", lines[0]).group(1))
                ls = [re.sub(r" \(chain group \d+\)$", "", lines[0].split(": ", 1)[1])] if len(lines) == 1 else \
                    [x.strip() for x in lines[1:] if x.strip()]
                self.group_labels[g] |= set(ls)
                self.labels |= set(ls)
                cols.append(ls)
            if page == "request-sent":
                for tr in re.findall(r"<tr[^>]*>(.*?)</tr>", s[s.find("<tbody>"):], re.S):
                    for j, x in enumerate(re.findall(r"data-t='([^']*)'", tr)):
                        c = json.loads(html.unescape(x))
                        if c["a"]:
                            # (a collapsed column's anchor values name their message: '"value" (label)')
                            named = re.findall(r'" \(([^()]*(?:\([^()]*\))?[^()]*)\)', c["a"])
                            for lab in (named if len(cols[j]) > 1 and named else cols[j]):
                                self.anchors.add((c["s"].strip(), lab))

    def unprefix(self, k):
        """A baseline key of a multi-source module is "<source>/<key>" (baseline_inputs.py); the key file's has no
        source."""
        src, sep, rest = k.partition("/")
        return rest if sep and src in self.sources else k

    def expand_keys(self, spec, section):
        out = set()
        for x in filter(None, (y.strip() for y in spec.split(";"))):
            k = self.unprefix(x)
            if k == "*":  # every key (of the source, for "<source>/*")
                src = x.partition("/")[0] if x != "*" else None
                out |= {y for s, ks in self.section_keys.items() if src is None or s.split("/")[0] == src for y in ks}
            elif k == "all":
                out |= set(self.section_keys.get(section.strip(), []))
            elif k.endswith(".*"):
                out |= {x for x in self.keys if x.startswith(k[:-1])}
            else:
                out.add(k)
        return out

    def expand_labels(self, spec):
        out = set()
        for x in filter(None, (y.strip() for y in spec.split(";"))):
            m = re.match(r"chain group (\d+)\b", x)
            out |= self.group_labels[int(m.group(1))] if m else {x}
        return out


def weight(w):
    try:
        return float(w)
    except (TypeError, ValueError):
        return None


def load(d, inp):
    """A run's (Q1 (receiver, key, label) triples, Q2 (key, label) pairs, Q2 pairs only via_store, anchor false
    positives' (section, label)s, Q2 pair => its highest weight (None if unweighted))"""
    q1 = set()
    for r in csv.DictReader(open(f"{d}/q1_summary.csv", newline="")):
        for k in inp.expand_keys(r["keys"], r.get("section", "")):
            for lab in inp.expand_labels(r["message_labels"]):
                q1.add((r["receiver"].strip(), k, lab))
    q2, via, w = set(), set(), {}
    for r in csv.DictReader(open(f"{d}/q2_answer.csv", newline="")):
        p = (inp.unprefix(r["key"].strip()), r["message_label"].strip())
        q2.add(p)
        x = weight(r.get("weight"))
        w[p] = max([y for y in (w.get(p), x) if y is not None], default=None)
        if (r.get("via_store") or "").strip() and not r["receivers"].strip():
            via.add(p)
    fp_anchor = set()
    try:
        for r in csv.DictReader(open(f"{d}/false_positives.csv", newline="")):
            if r["evidence_or_anchor"].lower().startswith("anchor"):
                fp_anchor.add((inp.section_of.get(inp.unprefix(r["key"].strip())), r["message_label"].strip()))
    except FileNotFoundError:
        pass
    return q1, q2, via, fp_anchor, w


def chains(d, inp):
    """A run's reply chains (brief.md, "Reply chains"): its (reply, later message) links and (key, later message)
    pairs; and the links paramtrack also has, if reply_links.py has written reply_links.csv; None if it has none"""
    try:
        rows = list(csv.DictReader(open(f"{d}/reply_chains.csv", newline="")))
    except FileNotFoundError:
        return None
    links = {(r["reply_label"].strip(), r["message_label"].strip()) for r in rows}
    pairs = {(inp.unprefix(r["key"].strip()), r["message_label"].strip()) for r in rows}
    pt = None
    try:
        pt = {(r["received"].split(": ", 1)[1], r["sent"].split(": ", 1)[1])
              for r in csv.DictReader(open(f"{d}/reply_links.csv", newline="")) if r["source"] in ("paramtrack", "both")}
    except FileNotFoundError:
        pass
    return links, pairs, pt


def anchors_matched(inp, q2, fp_anchors):
    """The anchored (section, label) cells (less fp_anchors) some key of whose section has a Q2 pair for the label"""
    true = inp.anchors - fp_anchors
    return {(s, l) for s, l in true if any((k, l) in q2 for k in inp.section_keys.get(s, []))}, true


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("a")
    ap.add_argument("b")
    ap.add_argument("--pages", required=True)
    ap.add_argument("--module", required=True)
    ap.add_argument("--samples", type=int, default=0)
    a = ap.parse_args()
    inp = Inputs(a.pages, a.module)
    keys, labels, anchors, section_keys = inp.keys, inp.labels, inp.anchors, inp.section_keys
    A, B = load(a.a, inp), load(a.b, inp)
    name = {0: a.a.rstrip("/").split("/")[-1], 1: a.b.rstrip("/").split("/")[-1]}


    def compare(what, x, y):
        print(f"{what}: {name[0]} {len(x)}, {name[1]} {len(y)}; both {len(x & y)}; only {name[0]} {len(x - y)}; "
              f"only {name[1]} {len(y - x)}" + (f"; Jaccard {len(x & y) / len(x | y):.2f}" if x | y else ""))
        return x - y, y - x


    print(f"inputs: {len(keys)} keys, {len(labels)} labels, {len(anchors)} anchored (section, label) cells")
    compare("Q1 receivers", {r for r, _, _ in A[0]}, {r for r, _, _ in B[0]})
    q1a, q1b = compare("Q1 accessible (key, label)", {(k, l) for _, k, l in A[0]}, {(k, l) for _, k, l in B[0]})
    compare("Q1 (receiver, key)", {(r, k) for r, k, _ in A[0]}, {(r, k) for r, k, _ in B[0]})
    q2a, q2b = compare("Q2 (key, label)", A[1], B[1])
    compare("Q2 only via_store", A[2], B[2])
    compare("Q2 keys with any influence", {k for k, _ in A[1]}, {k for k, _ in B[1]})
    compare("Q2 labels with any influence", {l for _, l in A[1]}, {l for _, l in B[1]})
    # Q2 disagreements explained by Q1: is the pair accessible in the other run?
    for i, (only, other_q1) in enumerate(((q2a, {(k, l) for _, k, l in B[0]}), (q2b, {(k, l) for _, k, l in A[0]}))):
        acc = sum(1 for p in only if p in other_q1)
        print(f"  Q2 only in {name[i]}: {acc} of {len(only)} are accessible in {name[1 - i]}'s Q1 "
              f"(a different influence judgment); {len(only) - acc} aren't (different access)")
    true_anchors = anchors - A[3] - B[3]
    for i, run in enumerate((A, B)):
        hit = sum(1 for s, l in true_anchors if any((k, l) in run[1] for k in section_keys.get(s, [])))
        print(f"anchors matched by {name[i]}'s Q2: {hit} of {len(true_anchors)}")
    CA, CB = chains(a.a, inp), chains(a.b, inp)
    if CA is None or CB is None:
        print("reply chains: " + ", ".join(f"{name[i]} has no reply_chains.csv" for i, c in enumerate((CA, CB)) if c is None))
    else:
        rla, rlb = compare("Reply links (reply, later message)", CA[0], CB[0])
        compare("Reply-chain (key, later message)", CA[1], CB[1])
        for i, c in enumerate((CA, CB)):
            if c[2] is not None:
                print(f"  {name[i]}'s reply links paramtrack also found: {len(c[0] & c[2])} of {len(c[0])} "
                      f"(paramtrack has {len(c[2])})")

    if a.samples:
        rnd = random.Random(0)
        kinds = [(f"Q2 only in {name[0]}", q2a), (f"Q2 only in {name[1]}", q2b),
                 (f"Q1 only in {name[0]}", q1a), (f"Q1 only in {name[1]}", q1b)]
        if CA is not None and CB is not None:
            kinds += [(f"Reply links only in {name[0]}", rla), (f"Reply links only in {name[1]}", rlb)]
        for what, s in kinds:
            print(f"\n{what} (sample):")
            for p in rnd.sample(sorted(s), min(a.samples, len(s))):
                print("  ", *p)


if __name__ == "__main__":
    main()
