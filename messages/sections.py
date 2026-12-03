"""The evidence matrices' row labels and cell evidence text (matrix.py), in a module of its own so that tools
without pandas (e.g. pmtool/query_evidence.py) can use them"""

import collections
import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import common  # noqa: E402  (paramtrack's: type rows)


def short_section(s):
    """A row label: the section without its top-level key (the first column names it) and with a shorter
    Unmarshaler, e.g. `alerting.alertmanagers.oauth2 @ .../common/config.OAuth2` => `alertmanagers.oauth2 @
    config.OAuth2`; `@ config.X` alone for a top-level key's own section, and for the root's (no key prefix)"""
    parent, _, unm = s.partition(" @ ")
    unm = unm.rsplit("/", 1)[-1]
    rest = parent.partition(".")[2]
    return f"{rest} @ {unm}" if rest else f"@ {unm}"


def evidence_lines(via):
    """A cell's evidence as its tooltip lists it, from via (evidence full key => its matched values): one
    'key = "value"' per key with matched values (several joined by ", "; quoted as JSON strings), then one line per
    type row (common.UNMARSHALER_PREFIX: a value of one of the config's types, found by a needle in it), which covers
    every key of the section (and more: stats.type_row_keys), one line per type, e.g. '(all keys) =
    config.AlertmanagerConfig, with prefix from "/alertmanager", "__meta_kubernetes_namespace" matches'"""
    lines, types = [], set()
    for fk, vs in sorted(via.items()):
        values = sorted(v for v in vs if not common.type_row(v))
        types |= {v for v in vs if common.type_row(v)}
        if values:
            lines.append(f"{fk} = {', '.join(json.dumps(v) for v in values)}")
    # (one line per type: within a cell, a type's rows all locate the same place, the one holding the section, e.g.
    # the entries of a list (whose keys are the same))
    by_type = collections.defaultdict(list)
    for t, needle in sorted(common.type_row(v) for v in types):
        by_type[t].append(json.dumps(needle))
    for t, needles in by_type.items():
        lines.append(f"(all keys) = {t.rsplit('/', 1)[-1]}, with prefix from {', '.join(needles)} "
                     f"match{'es' if len(needles) > 1 else ''}")
    return lines
