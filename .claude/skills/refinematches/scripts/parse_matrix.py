#!/usr/bin/env python3
"""Dump an evidence matrix HTML page (pmtool/evidence_matrix.py's): columns (every label, collapsed ones included),
rows (section + keys), non-empty cells (evidence and/or anchors, with their tooltip evidence lines), or a compact grid.
Written by the first refinematches run (Prometheus, 2026-12-03); shipped with the skill.

Usage: parse_matrix.py <matrix.html> [--cols] [--rows] [--cells] [--grid]
--grid: one line per row, one character per column: '.' no evidence, '-' no eligible keys, '1'-'9' the share of
eligible keys with evidence (in ninths), '#' all of them; '*' after it if the cell is anchored."""
import re, html, json, sys
s = open(sys.argv[1]).read()
cols = [html.unescape(t) for t in re.findall(r"<th class='col[^']*' title='([^']*)'", s)]
body = s[s.find('<tbody>'):]
rows = []
for tr in re.findall(r"<tr[^>]*>(.*?)</tr>", body, re.S):
    m = re.search(r"<th class='row' title='([^']*)'", tr)
    if not m: continue
    title = html.unescape(m.group(1))
    cells = [json.loads(html.unescape(x)) for x in re.findall(r"data-t='([^']*)'", tr)]
    cls = re.findall(r"<td class='([^']*)'", tr)
    rows.append((title, cells, cls))
if '--cols' in sys.argv:
    for i, c in enumerate(cols): print(f"C{i}: {c}\n")
if '--rows' in sys.argv:
    for i, (t, _, _) in enumerate(rows): print(f"R{i}: " + t.replace("\n", " | ") + "\n")
if '--cells' in sys.argv:
    for i, (t, cells, cls) in enumerate(rows):
        for j, (c, k) in enumerate(zip(cells, cls)):
            if c['k'] not in ('no evidence', 'no eligible keys') or c['a']:
                print(f"R{i} C{j} [{t.splitlines()[0].strip()}] k={c['k']} e={c['e']} a={c['a']!r}")
                for v in c['v']: print("    ", v)
if '--grid' in sys.argv:
    # one line per row: per column, '.' no evidence, '-' no eligible, '#' evidence (share as digit 1-9, '#'=all), '*' suffix anchor
    for i, (t, cells, cls) in enumerate(rows):
        out = []
        for c in cells:
            k = c['k']
            if 'no eligible' in k: ch = '-'
            elif k.endswith('no evidence') or 'no evidence' in k: ch = '.'
            else:
                n, d = map(int, c['e'].split('/'))
                ch = '#' if n == d else str(min(9, int(9 * n / d)) or 1)
            if c['a']: ch = ch.upper() if ch.isalpha() else ch + '*'
            else: ch += ' '
            out.append(ch)
        print(f"R{i:<3}" + ''.join(out) + "  " + t.splitlines()[0].strip())
