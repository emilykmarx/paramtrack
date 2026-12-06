"""The keys that influence the messages on a path (from message_paths.py, passed via sample_paths.py).

A key influences a node N1 (<sender> => <receiver> <label>) of a path if:
- direct: The sender's param-send matrix has "influence" for that (key, label) pair.
- indirect: The key has direct influence on a node N2 that is not on the path, but
  has its own path to N1 (as message_paths allows paths), unless
  the key already has on-path influence (i.e. direct influence on N1, or a node before it on the path)

The indirect path-finding logic uses the edge annotations to limit overapproximation (path_pairs).

"""

import collections
import csv
import os
import sqlite3
import sys

import message_paths as mp  # (next to this file: the graph, its paths, the nodes' matrix labels and ancestors)

# Where a module's param-send "influence" comes from (--matrix):
# - refined: the final refined matrix's answer, <run>/refine_matches/combined/<module>/q2_answer.csv (key,
#   message_label, ...: combine_runs.py);
# - argmatch: the evidence matrix's eligible evidence, the "cells" table of
#   <run>/matrices/param_influence/<module>-evidence-matrix-extra_info.sqlite (kind, message, section, full_key), its
#   sent kinds.
MATRICES = ("refined", "argmatch")


def read_influence(run, modules, matrix="refined"):
    """module => label (the matrices' message label) => {key}, for the modules that have the matrix's file; a module
    without one is reported on stderr and gets no direct influence"""
    out = {}
    for m in sorted(modules):
        if matrix == "refined":
            path = f"{run}/refine_matches/combined/{m}/q2_answer.csv"
            if os.path.exists(path):
                out[m] = collections.defaultdict(set)
                for r in csv.DictReader(open(path, newline="")):
                    out[m][r["message_label"].strip()].add(r["key"].strip())
        else:
            path = f"{run}/matrices/param_influence/{m}-evidence-matrix-extra_info.sqlite"
            if os.path.exists(path):
                out[m] = collections.defaultdict(set)
                db = sqlite3.connect(path)
                for lab, key in db.execute("SELECT DISTINCT message, full_key FROM cells WHERE kind LIKE '% sent'"):
                    out[m][lab].add(key)
        if m not in out:
            print(f"path_influence: {m}: no {matrix} matrix ({path}): no direct influence", file=sys.stderr)
    return out


class Influence:
    """The keys influencing the nodes of g (built with sent_labels: message_paths.build), by the param-send matrices
    read_influence reads"""

    def __init__(self, g, run, matrix="refined"):
        self.g, self.matrix = g, matrix
        self.sent = g.graph["sent_labels"]
        self.by_module = read_influence(run, {n.snd for n in g if not n.snd.startswith("<")}, matrix)  # (not <external>s)
        self._direct, self._atoms, self._states = {}, {}, {}

    def direct(self, n):
        """{(module, key)}: the keys the sender's param-send matrix has for one of the node's labels"""
        if n not in self._direct:
            self._direct[n] = {(m, k) for m, _, lab in self.sent.get(n, ()) for k in self.by_module.get(m, {}).get(lab, ())}
        return self._direct[n]

    def indirect(self, n, path):
        """{(module, key): the nodes N2 it comes through}: the keys direct on an ancestor N2 of n off the path
        (message_paths.ancestors: as message_paths allows paths), less the direct keys of n and of the nodes before it
        on the path (already shown there). The ancestors are searched for from the path's own state at n (path_states):
        N2's path must reach n in the request the path is on there, e.g. not another client's request that also made
        kube-apiserver call etcd's Range"""
        on, i = set(path), path.index(n)
        own = set().union(*(self.direct(m) for m in path[:i + 1]))
        out = collections.defaultdict(set)
        for a in mp.ancestors(self.g, n, states=self.path_states(path)[i]) - on:
            for k in self.direct(a) - own:
                out[k].add(a)
        return out

    def path_states(self, path):
        """Per node of path, the states (decision 7, per atom) a backward search from it starts with
        (message_paths.ancestors' states): the path's forward states there (message_paths.transition), at the atoms
        the whole path can be on (path_atoms), each as back's state: (atom, the side the stretch is left through, its
        shared context IDs, the calls out still pending, None); an unchecked state, fresh. None (any) without
        CONTEXT_PATHS and ATOM_CONTEXT"""
        key = tuple(path)
        if key not in self._states:
            if not (mp.CONTEXT_PATHS and mp.ATOM_CONTEXT):
                self._states[key] = [None] * len(path)
                return self._states[key]
            states, fwd = mp.fresh(self.g, path[0]), []
            fwd.append(states)
            for u, v in zip(path, path[1:]):
                states = frozenset(x for st in states for x in (mp.transition(self.g, u, v, frozenset([st])) or ()))
                fwd.append(states)
            out = []
            for st_n, atoms in zip(fwd, self.path_atoms(path)):
                out.append(frozenset(
                    (st[0], st[1], st[2], tuple((m, ids, None) for m, ids, _ in st[3]), None) if st[2] is not None
                    else (st[0], None, None, (), None) for st in st_n if atoms is None or st[0] in atoms))
            self._states[key] = out
        return self._states[key]

    def path_atoms(self, path):
        """Per node of path, the atoms (concrete messages) the path can be on there (message_paths.path_pairs), or None
        for any; the ancestors of a node are found from those only (message_paths.ancestors)"""
        key = tuple(path)
        if key not in self._atoms:
            pairs = mp.path_pairs(self.g, path)
            ends = [None if p is None else {pr[1] for pr in p} for p in pairs]
            self._atoms[key] = [None if not pairs or pairs[0] is None else {pr[0] for pr in pairs[0]}] + ends
        return self._atoms[key]

    def lines_for(self, pid, path):
        """The influence file's lines for one path: per node, its matrix labels, direct keys and indirect keys
        (<module>: <key>), an indirect one with how many nodes it comes through and one of them"""
        out = []
        for i, n in enumerate(path, 1):
            out.append(f"  {pid}.{i} {mp.label(n)}")
            labs = sorted({f"{kind.split()[0].lower()} {lab}" for _, kind, lab in self.sent.get(n, ())})
            out.append(f"    {n.snd}'s matrix labels: " + ("; ".join(labs) if labs else "(none)"))
            d = sorted(self.direct(n))
            out.append(f"    direct ({len(d)}):")
            out += [f"      {m}: {k}" for m, k in d]
            ind = self.indirect(n, path)
            out.append(f"    indirect ({len(ind)}):")
            for (m, k), via in sorted(ind.items()):
                eg = min(via, key=mp.label)
                out.append(f"      {m}: {k} (via {len(via)} node{'s' if len(via) > 1 else ''}, e.g. {mp.label(eg)})")
        return out
