#!/usr/bin/env python3
"""Look up keys or sections to return additional info not shown in the evidence matrix.

Usage: python3 pmtool/query_key.py <key file> [--key <key>] [--section <section>]

- --key: A substring of a full key, as the matrix's row hover lists them, e.g.:
    "alerting.alertmanagers.proxy_url", or "proxy_" for every key containing it
  For a module with several config files, does not include the file's name (unlike the sections), e.g.
  "anonymous.enabled" in section "authentication/anonymous @ ..."

- --section: Same as in query_evidence.py.

Pass one or both of `--key` and `--section` (with both, a key must be in the section).

With --section only, prints each matching section: Its key prefix, Unmarshaler path,
 and keys (eligible, ineligible and ambiguous, as stats/TERMINOLOGY.md defines them).

With --key, prints each matching key: Its section, whether it's eligible and ambiguous, and its Unmarshaler path
(the section's, followed by the rest of the key's own, if it goes further).

e.g. python3 pmtool/query_key.py \\
  results/runs/2026-12-01-all6-nolibs/matrices/param_influence/prometheus-evidence-matrix-extra_key_info.csv \\
  --key proxy_connect_header

Works by querying the key file produced by `evidence_matrix.py --extra-info`.
"""

import argparse
import csv
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "../messages"))
from sections import short_section  # noqa: E402  (the matrix's row labels)

REST = " (... => "  # (how the key file follows a key with the rest of its Unmarshaler path)


def keys(cell):
    """A key file cell's keys: [(full key, the rest of its Unmarshaler path or "")]"""
    out = []
    for k in filter(None, cell.split("; ")):
        key, _, rest = k.partition(REST)
        out.append((key, rest.removesuffix(")")))
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("file")
    ap.add_argument("--key", help="a substring of a full key (see above)")
    ap.add_argument("--section", help="a substring of a section, as the matrix shows it (see above)")
    a = ap.parse_args()
    if not a.key and not a.section:
        ap.error("give --key, --section or both")
    if not os.path.isfile(a.file):
        sys.exit(f"no key file {a.file}: evidence_matrix.py --extra-info writes it (scripts/derive.sh's matrices step)")
    rows = [r for r in csv.DictReader(open(a.file, newline=""))
            if not a.section or a.section in r["section"] or a.section in short_section(r["section"])]
    found = 0
    for r in rows:
        el, inel, amb = keys(r["eligible_keys"]), keys(r["ineligible_keys"]), {k for k, _ in keys(r["ambiguous_keys"])}
        if not a.key:
            found += 1
            print(f"## {r['section']}\n\nKey prefix: {r['key_prefix']}\nUnmarshaler path: {r['unmarshaler_path']}")
            for name, ks in (("Eligible", el), ("Ineligible", inel)):
                print(f"{name} keys:" + "".join(f"\n- {k}" + (f" (... => {rest})" if rest else "")
                                               + (" (ambiguous)" if k in amb else "") for k, rest in ks))
            print()
            continue
        for k, rest in el + inel:
            if a.key in k:
                found += 1
                what = ("eligible" if (k, rest) in el else "ineligible") + (", ambiguous" if k in amb else "")
                print(f"## {k}\n\n{what}\nSection: {r['section']}\n"
                      f"Unmarshaler path: {r['unmarshaler_path']}" + (f" => {rest}" if rest else "") + "\n")
    if not found:
        sys.exit("no " + ("key" if a.key else "section") + " matches")


if __name__ == "__main__":
    main()
