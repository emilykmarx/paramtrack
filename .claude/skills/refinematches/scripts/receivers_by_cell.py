#!/usr/bin/env python3
"""Aggregate an evidence matrix's extra-info database (evidence_matrix.py --extra-info) by (section, call function,
receiver type: the outermost type of the match's types path): which messages and keys each receiver gives evidence
for, with the shortest expression. Covers sent requests and responses. Written by the first refinematches run
(Prometheus, 2026-12-03); shipped with the skill.

Usage: receivers_by_cell.py <sqlite> [--ambiguous] > out.tsv
Output columns (tab-separated, no header): section, function, receiver type, shortest expression, keys (;),
number of messages, messages ("Requ:<label>" / "Resp:<label>", ;). --ambiguous: the evidence through ambiguous keys
instead (the ambiguous_ tables)."""
import sqlite3, sys, collections
db = sys.argv[1]
kinds = ['Request sent', 'Response sent']
amb = '--ambiguous' in sys.argv
c = sqlite3.connect(f'file:{db}?mode=ro', uri=True)
cells_t, matches_t = ('ambiguous_cells', 'ambiguous_matches') if amb else ('cells', 'matches')
msg_calls = {}
def calls_of(kind, msg):
    k = (kind, msg)
    if k not in msg_calls:
        msg_calls[k] = {r[0] for r in c.execute(
            'select distinct sc.call from stack_messages sm join stack_calls sc on sc.stack_id=sm.stack_id '
            'where sm.kind=? and sm.message=?', k)}
    return msg_calls[k]
fn = dict(c.execute('select call, function from calls'))
recv_of = {}  # call => receiver type (the outermost type of its matches' types paths: argmatch searches receivers only)
def receiver(call):
    if call not in recv_of:
        r = c.execute(f'select t.types from {matches_t} m join paths p on p.id=m.path_id join types t on t.id=p.types_id '
                      'where m.call=? limit 1', (call,)).fetchone()
        recv_of[call] = r[0].split(' > ')[0] if r else None
    return recv_of[call]
shortest = {}  # (call, needle id) => its shortest expression, or None if the call has no match of it
def expr_of(call, nid):
    if (call, nid) not in shortest:
        # (paths are numbered shortest expression first, so the index gives the shortest match first)
        r = c.execute(f'select p.expression from {matches_t} m join paths p on p.id=m.path_id '
                      'where m.call=? and m.needle_id=? order by m.path_id limit 1', (call, nid)).fetchone()
        shortest[(call, nid)] = r[0] if r else None
    return shortest[(call, nid)]
agg = collections.defaultdict(lambda: [set(), set(), None])
for kind, msg, sec, key, nid in c.execute(f'select kind,message,section,full_key,needle_id from {cells_t} '
                                          'where kind in (?,?)', kinds).fetchall():
    for call in calls_of(kind, msg):
        expr = expr_of(call, nid)
        if expr is None:
            continue
        a = agg[(sec, fn[call], receiver(call))]
        a[0].add(f'{kind[:4]}:{msg}'); a[1].add(key)
        if a[2] is None or len(expr) < len(a[2]): a[2] = expr
for (sec, f, recv), (msgs, keys, expr) in sorted(agg.items()):
    print('\t'.join([sec, f, recv, expr, ';'.join(sorted(keys)), str(len(msgs)), ';'.join(sorted(msgs))]))
