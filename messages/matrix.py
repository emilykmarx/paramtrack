"""The evidence matrices' data and pages (pmtool/evidence_matrix.py's docstring says what they show, and
writes them): the messages, sections and cells of a root's param x message matrices (load, cells), the
received x sent matrices' rows, columns and cell rule (load_received, shared_ids), and their HTML pages (write_html,
write_received_html). Shared by evidence_matrix.py and the programs that combine matrices (param_receive.py)."""
import collections
import csv
import functools
import glob
import html
import json
import os
import sys

import pandas as pd

import chains  # (next to this file)
from events import read as read_events  # (paramtrack's, on the path chains puts it on: events cut at the run's cutoff)
import layout  # (paramtrack's: where a run's step outputs are; chains puts paramtrack on the path)
import matches  # (next to this file)
from sections import evidence_lines, short_section  # (next to this file: the cells' tooltips, the row labels)

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "../stats"))
import stats  # noqa: E402  (stats/stats.py: the concrete keys' values and full keys)

SENT = ["Request sent", "Response sent"]
RECEIVED = ["Request received", "Response received"]
ANCHORED = ["Request sent"]  # the kinds whose messages can be anchored (LEGEND's Cell outline)
# The evidence matrices' pages: message kind => what the page's columns are
PAGES = {"Request sent": "requests", "Response sent": "responses", "Request received": "received requests",
         "Response received": "received responses"}


def out_path(prefix, subdir, name):
    """An output's path: <prefix>'s directory/subdir/<prefix's base name><name>, creating subdir"""
    d = os.path.join(os.path.dirname(prefix), subdir)
    os.makedirs(d, exist_ok=True)
    return os.path.join(d, os.path.basename(prefix) + name)


def kind_name(kind):
    """A message kind as a file name part, e.g. Request sent => request-sent"""
    return kind.lower().replace(" ", "-")


# How the pages show a message label (chains.show_label)
SHOWN = ("shown as its method, path or route pattern (a received request's; a received response's request's path) "
         "and status code, without its api_id, number of paths or field names (see show_label in "
         "messages/chains.py)")

# The end of both pages' "Columns" entries (the sent-message and received-message matrices); legend() appends it and
# the run's examples (normalization_examples; the rules are NORMALIZE in argmatch-labels' join.py)
LABELS_NOTE = (" Message labels are normalized: Parts that differ between runs of the same testbed and config are "
               "replaced by placeholders. Examples, one per regex: ")


def roots_of(run):
    """The config sources' directories a matrix of run covers: run itself if it's one root's (<out>/<module>/<root>,
    with 8-stats; or a run from before 2026-11-15), else each root of run, a module's directory (<out>/<module>), with
    8-stats"""
    if layout.old(run) or os.path.isdir(f"{run}/8-stats"):
        return [run]
    roots = sorted(os.path.dirname(p) for p in glob.glob(f"{os.path.normpath(run)}/*/8-stats"))
    if not roots:
        raise SystemExit(f"{run}: no config source with 8-stats (a root's or a module's directory)")
    return roots


def section_name(root, section, multi):
    """A section's name in a matrix of several config sources (multi): <root>/<section>, e.g.
    authorization/authorizers.webhook @ ...; with one, the section itself"""
    return f"{os.path.basename(os.path.normpath(root))}/{section}" if multi else section


@functools.lru_cache
def normalization_examples(run):
    """One example per NORMALIZE rule that changes a label in the run's messages (chains.STEP's events): the first
    label (sorted) the rule itself changes (after the rules before it), as the matrix shows it (chains.show_label),
    "<before> => <after normalizing>"; rules with no such label are left out"""
    events = read_events(f"{layout.step_dir(roots_of(run)[0], chains.STEP)}/events.jsonl")
    raw = sorted(set(chains.join.message_labels(events, normalized=False).values()))
    rules = chains.join.NORMALIZE
    out = []

    def before(label, i):  # label after the rules before rule i
        for rx, sub in rules[:i]:
            label = rx.sub(sub, label)
        return label
    for i, (rx, sub) in enumerate(rules):
        label = next((label for label in raw if rx.sub(sub, before(label, i)) != before(label, i)), None)
        if label:
            out.append(f"{chains.show_label(label)} => {chains.show_label(chains.join.normalize(label))}")
    return out


def legend(entries, run):
    """A legend's entries, its "Columns" entry followed by LABELS_NOTE and the run's normalization examples
    (normalization_examples)"""
    def ex():
        return "; ".join(normalization_examples(run)) or "none in this run"
    return [(e[0], e[1] + LABELS_NOTE + ex()) if e[0] == "Columns" else e for e in entries]


# The parts of LEGEND's entries about anchors, left out of the pages without anchors (ANCHORED)
ANCHOR_TEXT = (" (and the keys of anchor values)",)

LEGEND = [
    ("Rows",
        "Every in-scope section, grouped by top-level key. Horizontal line between top-level keys. Hover for keys. "
        "For a module with several config sources, each section is named <config source>/<section>."),
    ("Columns",
        "Observed message labels: Method, path or route pattern (path for client side, pattern for server), and "
        "response code. (Other parts of formal label such as api_id elided.) One column per message label, except "
        'messages in the same "chain group" with the same evidence (across all sections) are collapsed into a single '
        'column. A "chain group" is the messages whose stacks and ancestries share exactly the same set of module '
        "functions. Column header shows the first message label and the number collapsed; hover the header for all "
        "of them. Messages with no evidence keep their own columns. Ordered by chain group, largest number of labels "
        "first. Vertical line between chain groups."),
    ("Cell color",
        "White = The section has eligible keys, but none is evidence for this message. "
        "Blue = The section has evidence for this message; "
        "shade of blue = share of the section's eligible keys that are evidence for this message. "  # noqa: ISC004
        "Gray = The section has no eligible key (so cannot provide evidence for any message). "
        "Unambiguous matches only: eligible keys and evidence keys" + ANCHOR_TEXT[0] + " count only if they're "
        "Unambiguous. Hover for details: evidence format is ' <key> = \"<value>\" ', or ' (all keys) = "
        "<Unmarshaler type>, with prefix from <value matches that determined its prefix> matches '"),
    ("Cell outline", "Anchors: The message label's path or route pattern contains a config value, or vice versa, "
        "or its method is a config value. "  # noqa: ISC004
        "E.g. a token_url value http://host/ccfg-...-token-url contains the label "
        "/ccfg-...-token-url; a health check's method CCFG6631 is its health_checks.active.method. Hover for details. "
        "Sent requests only: a received message comes from another module, which isn't "
        "expected to contain this module's config values (its sender's own matrix checks it for the sender's "
        "values); and a sent response's label fields (method, path or route pattern) are its request's, so a match "
        "there means the received request matched a config value, not that the config influenced the response. "
        "For collapsed columns, a cell is outlined if any of the column's messages anchors it."),
]


# The cells' blue ramp, for a share from 0 to 1 (palette.md's sequential steps 100..700)
RAMP = ["#cde2fb", "#b7d3f6", "#9ec5f4", "#86b6ef", "#6da7ec", "#5598e7", "#3987e5", "#2a78d6", "#256abf", "#1c5cab",
        "#184f95", "#104281", "#0d366b"]


def ramp_fill(share):
    """A cell's background for a share in (0, 1]"""
    return RAMP[min(len(RAMP) - 1, int(share * (len(RAMP) - 1) + 0.5))]


# The pages' styles (both matrices): light and dark modes, sticky row headers, angled column labels, lines between
# groups (td.c.g: a column group's first column; tr.sep: a row group's first row), outlined anchors (td.c.a)
CSS = """.viz-root{color-scheme:light;--surface-1:#fcfcfb;--page:#f9f9f7;--text-primary:#0b0b0b;
--text-secondary:#52514e;--muted:#898781;--grid:#e1e0d9;--zero:#fcfcfb;--no-eligible:#c3c2b7;--outline:#eb6834}
@media (prefers-color-scheme: dark){:root:where(:not([data-theme="light"])) .viz-root{color-scheme:dark;
--surface-1:#1a1a19;--page:#0d0d0d;--text-primary:#f0efec;--text-secondary:#c3c2b7;--grid:#2c2c2a;--zero:#1a1a19;
--no-eligible:#52514e;--outline:#d95926}}
:root[data-theme="dark"] .viz-root{color-scheme:dark;--surface-1:#1a1a19;--page:#0d0d0d;--text-primary:#f0efec;
--text-secondary:#c3c2b7;--grid:#2c2c2a;--zero:#1a1a19;--no-eligible:#52514e;--outline:#d95926}
body{margin:0}.viz-root{background:var(--page);color:var(--text-primary);font:13px system-ui,-apple-system,"Segoe UI",
sans-serif;padding:16px}
h1{font-size:18px;margin:0 0 8px}.legend{max-width:1100px;color:var(--text-secondary);line-height:1.45}
.legend b{color:var(--text-primary)}.swatch{display:inline-block;width:12px;height:12px;vertical-align:-2px;
border:1px solid var(--grid);margin:0 2px}
.wrap{overflow:auto;background:var(--surface-1);border:1px solid var(--grid);margin-top:12px}
table{border-collapse:collapse}  /* (a 1px surface border stands in for the gaps; the 2px lines win over it) */
th{font-weight:400;color:var(--text-secondary);font-size:11px}
th.top{text-align:left;vertical-align:top;color:var(--text-primary);padding:2px 6px 0 2px;white-space:nowrap;
width:110px;min-width:110px;position:sticky;left:0;z-index:2;background:var(--surface-1)}
th.col{height:270px;vertical-align:bottom;padding:0;position:relative;min-width:16px}
th.col div{position:absolute;bottom:4px;left:9px;transform-origin:0 100%;transform:rotate(-60deg);white-space:nowrap;
max-width:300px;overflow:hidden;text-overflow:ellipsis;text-align:left}  /* diagonal, up and to the right (60°: 16px columns put labels ~14px apart) */
.wrap table{margin-right:160px}  /* (room for the last labels, which extend past the last column) */
th.row{text-align:left;white-space:nowrap;max-width:360px;overflow:hidden;text-overflow:ellipsis;padding-right:6px;
position:sticky;left:118px;z-index:2;background:var(--surface-1)}
td.c{width:16px;height:14px;padding:0;border:1px solid var(--surface-1)}
td.c.g{border-left:2px solid var(--text-primary)}  /* a chain group's first column: a line on its left (in the body
   only: in the header it would cross the angled labels) */
td.c.a{outline:2px solid var(--outline);outline-offset:0;position:relative;z-index:1}
td.c:hover{outline:2px solid var(--muted);outline-offset:-2px}
tr.sep td,tr.sep th{border-top:2px solid var(--text-primary)}  /* a top-level key's first row: a line above */
#tip{position:fixed;z-index:10;pointer-events:none;background:var(--surface-1);color:var(--text-primary);border:1px solid
var(--grid);padding:6px 8px;max-width:520px;font-size:12px;line-height:1.4;display:none;box-shadow:0 2px 8px
rgba(0,0,0,.15)}#tip .v{font-weight:600}#tip .kv{padding-left:12px}#tip .s{color:var(--text-secondary)}"""


def load_evidence(run):
    """The matrix's rows and cells, from the run directory (no events): its sections, each section's in-scope keys,
    eligible keys (section => unambiguous full keys set with a value searched for), evidence ((kind, message) =>
    section => its unambiguous evidence full keys), via (((kind, message), section) => evidence full key => its
    matched values), and value_sections (value of an unambiguous key => its sections). A cell has evidence when its
    evidence keys and the section's eligible keys meet (cells())"""
    fkdf = pd.read_csv(f"{layout.step_dir(run, '8-stats')}/full_keys.csv", keep_default_na=False, dtype=str)
    section_of = dict(zip(fkdf.key, fkdf.section))  # in-scope full key => section
    section_keys = fkdf.groupby("section").key.apply(lambda ks: sorted(set(ks))).to_dict()  # section => its keys
    sections = sorted(set(fkdf.section), key=lambda s: (s.split(".")[0].split(" ")[0], s))

    # Unambiguous keys (matches.unambiguous_keys: stats.py's rule), with the concrete keys' values
    unamb_keys, covered_by, config, _ = matches.unambiguous_keys(run)
    searched = set(open(f"{layout.step_dir(run, '4-configkeys')}/param_values.txt").read().splitlines())

    # Eligible keys that are unambiguous, per section: set, with a value searched for; and the values of unambiguous
    # keys, with their sections (for anchors)
    eligible = collections.defaultdict(set)  # section => full keys
    value_sections = collections.defaultdict(set)  # value of an unambiguous key => its section
    for fk in unamb_keys:
        vs = stats.key_values(fk, covered_by, config)
        if any(v in searched for v in vs):
            eligible[section_of[fk]].add(fk)
        for v in vs:
            value_sections[v].add(section_of[fk])

    # Evidence: (kind, message) => section => its evidence full keys that are unambiguous
    needle_fks = matches.needle_full_keys(run)
    evidence = collections.defaultdict(lambda: collections.defaultdict(set))
    # ((kind, message), section) => evidence full key => its matched values
    via = collections.defaultdict(lambda: collections.defaultdict(set))
    for r in csv.DictReader(open(f"{layout.step_dir(run, '6-label-values')}/joined.csv", newline="")):
        if r["message_kind"] not in PAGES:
            continue
        msg = (r["message_kind"], chains.message_label(r["message_label"]))
        for fk in needle_fks.get(r["needle"], ()):
            if fk in unamb_keys:
                evidence[msg][section_of[fk]].add(fk)
                via[(msg, section_of[fk])][fk].add(r["needle"])
    return dict(sections=sections, section_keys=section_keys, eligible=eligible, evidence=evidence, via=via,
                value_sections=value_sections)


def load(runs):
    """Everything the matrix needs, from roots' directories (roots_of; one, or a module's several): load_evidence's,
    combined over the roots (with several, each section named <root>/<section>: section_name), and the messages
    (msgs, ordered by chain group, and group_of: the module's, from the first root's step 5) and their anchors"""
    runs = [runs] if isinstance(runs, str) else runs
    multi = len(runs) > 1
    e = dict(sections=[], section_keys={}, eligible=collections.defaultdict(set),
             evidence=collections.defaultdict(lambda: collections.defaultdict(set)),
             via=collections.defaultdict(lambda: collections.defaultdict(set)))
    value_sections = collections.defaultdict(set)
    for root in runs:
        def name(sec):
            return section_name(root, sec, multi)
        x = load_evidence(root)
        e["sections"] += [name(sec) for sec in x["sections"]]
        e["section_keys"].update({name(sec): ks for sec, ks in x["section_keys"].items()})
        for sec, fks in x["eligible"].items():
            e["eligible"][name(sec)] |= fks
        for m, secs in x["evidence"].items():
            for sec, fks in secs.items():
                e["evidence"][m][name(sec)] |= fks
        for (m, sec), v in x["via"].items():
            e["via"][(m, name(sec))] = v
        for v, secs in x["value_sections"].items():
            value_sections[v] |= {name(sec) for sec in secs}
    run = runs[0]

    # Messages, ordered by chain group
    ch = chains.message_chains(run, kinds=tuple(PAGES))  # (kind, label) => chains, for every message
    # (groups numbered over the sent messages, as the received-message matrices' columns are, and separately over
    # the received ones)
    order, group_of = [], {}
    for kinds in (SENT, RECEIVED):
        o, g = by_chain_group(ch, sorted(k for k in ch if k[0] in kinds))
        order += o
        group_of.update(g)

    # Anchors: (kind, message) => section => the values that anchor it; sent requests only (ANCHORED; LEGEND's
    # Cell outline)
    anchors = collections.defaultdict(lambda: collections.defaultdict(set))
    for k in (k for k in order if k[0] in ANCHORED):
        p = chains.reduce_label(k[1])  # (its path or route pattern)
        fields = chains.label_fields(k[1])
        method = fields.get("method") or fields.get("req.Method")
        for v, secs in value_sections.items():
            if v in p or p in v or v == method:
                for s in secs:
                    anchors[k][s].add(v)
    return dict(e, msgs=order, group_of=group_of, anchors=anchors)


def by_chain_group(ch, msgs):
    """msgs ordered by chain group (messages whose chains have exactly the same set of module functions; the largest
    groups first), and each one's group number (from 1; 0 for a message with no module function on its chains)"""
    funcs = {k: chains.module_functions(ch.get(k, []))[0] for k in msgs}
    order, group_of = [], {}
    for i, g in enumerate(sorted(chains.groups_of(funcs), key=lambda g: (-len(g), sorted(g)))):
        for k in sorted(g):
            order.append(k)
            group_of[k] = i + 1
    for k in msgs:
        if k not in group_of:
            order.append(k)
            group_of[k] = 0
    return order, group_of


def cells(d):
    """One row per (message, section): its kind and recomputed confidence_eligible. Recomputed because paramtrack's version doesn't account for ambiguity."""
    rows = []
    for k in d["msgs"]:
        for s in d["sections"]:
            el, ev = d["eligible"].get(s, set()), d["evidence"][k].get(s, set())
            anchored = bool(d["anchors"][k].get(s))
            if not el:
                kind = "anchored, no eligible keys" if anchored else "no eligible keys"
                conf = None
            else:
                conf = len(ev & el) / len(el)
                kind = ("anchored, evidence" if conf else "anchored, no evidence (possible false negative)") \
                    if anchored else ("evidence" if conf else "no evidence")
            rows.append({"kind_msg": k[0], "message": k[1], "shown": chains.show_label(k[1]), "group": d["group_of"][k], "section": s,
                         "top": s.split(".")[0].split(" ")[0], "cell": kind, "confidence": conf,
                         "evidence_keys": len(ev & el), "eligible_keys": len(el),
                         "anchor_values": "; ".join(sorted(d["anchors"][k].get(s, ()))),
                         "evidence": evidence_lines(d["via"].get((k, s), {}))})
    return pd.DataFrame(rows)


def collapse_columns(d, msgs, joined=None):
    """msgs (in order) grouped into columns: lists of messages of the same chain group whose evidence mappings are
    identical (the same evidence full keys in every section) and not empty, in the order of each column's first
    message; a message with no evidence has its own column. With joined (write_html's), their joined cells must be
    identical too (the same received messages in every section)"""
    cols = {}
    for k in msgs:
        ev = frozenset((s, frozenset(fks)) for s, fks in d["evidence"][k].items() if fks)
        if joined:
            ev |= {("joined", s, frozenset(j["r"] for j in js)) for s, js in joined.get(k, {}).items() if js}
        cols.setdefault((d["group_of"][k], ev) if ev else k, []).append(k)
    return list(cols.values())


# The joined cells' fill (write_html's joined): evidence reached through a received message only
JOINED_FILL = "#9a7bd8"


def write_html(df, d, run, path, kind, joined=None, legend_extra=(), report=None, extra_header=None, share_text=None):
    """The matrix as a table: each cell's color is its confidence (blue ramp, palette.md's sequential steps), gray if
    the section has no eligible keys, with an outline if anchored; a tooltip per cell. Light and dark modes. Only the
    messages of the given kind (PAGES).
    joined: sent message => section => the received messages it's reached through ([{"r": (kind, label), "text":
    [tooltip lines]}], param_receive.py): such a cell has a purple inner border, and is purple if it has no evidence
    of its own; its tooltip lists them. legend_extra: (name, text) entries added to the legend; one named like a
    LEGEND entry (e.g. "Cell color") replaces it. extra_header: with a df column "extra" (per cell, lines), the
    tooltip lists them after the evidence under this header (e.g. refined_matrix.py's "influence"). share_text: the
    tooltip's first line instead of the eligible-keys confidence, e.g. "share of the section's keys that influence
    the message" (it's followed by the share and the evidence/keys count). report: the
    file name of the matrix's report next to the page (evidence_matrix.py's <prefix>.md), named in the legend."""
    joined = joined or {}
    df = df[df.kind_msg == kind]
    msgs = [k for k in d["msgs"] if k[0] == kind]
    what = PAGES[kind]
    ramp = RAMP

    def fill(c):
        if c is None or pd.isna(c):
            return "var(--no-eligible)"
        if c == 0:
            return "var(--zero)"
        return ramp_fill(c)

    def top(s):
        return s.split(".")[0].split(" ")[0]

    span = collections.Counter(top(s) for s in d["sections"])
    by = {(r.message, r.kind_msg, r.section): r for r in df.itertuples()}
    esc = html.escape
    via = " (with evidence via received messages)" if joined else ""
    out = ["<!DOCTYPE html><html><head><meta charset='utf-8'><title>Evidence mappings: " + what + via + "</title><style>",
           CSS, f"td.c.j{{box-shadow:inset 0 0 0 2px {JOINED_FILL}}}",
           "</style></head><body><div class='viz-root'>",
           f"<h1>Evidence mappings{via}: sections × {what} ({kind})</h1><div class='legend'>Run: {esc(run)}<br>"]
    cols = collapse_columns(d, msgs, joined)
    def n(x, word):
        return f"{x} {word}{'s' if x != 1 else ''}"
    # (chain groups: the page's distinct group numbers, 0 included; keys: the rows' in-scope full keys)
    n_groups = len({d["group_of"][k] for k in msgs})
    n_keys = len({fk for s in d["sections"] for fk in d["section_keys"][s]})
    out.append(f"{n(len(msgs), 'message label')} ({n(n_groups, 'chain group')}), {n(n_keys, 'key')} "
               f"({n(len(d['sections']), 'section')}).<br>")
    if report:
        out.append(f"See <a href='{esc(report)}'>{esc(report)}</a> (next to this page) for counts, the "
                   "anchored cells (with each one's evidence; the anchored cells without evidence are possible false "
                   "negatives), and the sections with eligible keys but no evidence for any message.<br>")
    entries = legend(LEGEND, run)
    for name, text in legend_extra:
        names = [e[0] for e in entries]
        if name in names:
            entries[names.index(name)] = (name, text)
        else:
            entries.append((name, text))
    for name, text in entries:
        if kind not in ANCHORED:  # (no anchors on this page)
            if name == "Cell outline":
                continue
            for t in ANCHOR_TEXT:
                text = text.replace(t, "")
        sw = {"Cell outline": "<span class='swatch' style='outline:2px solid var(--outline)'></span>",
              "Cell color": "<span class='swatch' style='background:var(--zero)'></span>0 " + "".join(
                  f"<span class='swatch' style='background:{c}'></span>" for c in ramp[::3]) + " 1, "
                  "<span class='swatch' style='background:var(--no-eligible)'></span>gray ",
              "Purple cell": f"<span class='swatch' style='background:{JOINED_FILL}'></span>"
                             f"<span class='swatch' style='background:{RAMP[6]};box-shadow:inset 0 0 0 2px "
                             f"{JOINED_FILL}'></span>"}.get(name, "")
        out.append(f"<b>{esc(name)}:</b> {sw}{esc(text)}<br>")
    out.append("</div><div class='wrap'><table><thead><tr><th class='top'></th><th class='row'></th>")
    # Columns: the messages (collapsed: collapse_columns), by chain group, with a line before each group's first column
    group_start = {i for i, c in enumerate(cols) if i and d["group_of"][c[0]] != d["group_of"][cols[i - 1][0]]}

    show = chains.show_label

    def head(c):
        if len(c) == 1:
            return show(c[0][1]), f"{c[0][0]}: {show(c[0][1])} (chain group {d['group_of'][c[0]]})"
        return (f"{show(c[0][1])} (+{len(c) - 1})", f"{c[0][0]}, {len(c)} messages with identical evidence mappings "
                f"(chain group {d['group_of'][c[0]]}):\n" + "\n".join(show(k[1]) for k in c))
    out += [f"<th class='col{' g' if i in group_start else ''}' title='{esc(head(c)[1])}'><div>{esc(head(c)[0])}</div>"
            f"</th>" for i, c in enumerate(cols)]
    out.append("</tr></thead><tbody>")
    # Rows: the sections, by top-level key (named in the first column), with a line above each key's first section
    prev = None
    for s in d["sections"]:
        t = top(s)
        first = t != prev
        sep = " class='sep'" if first and prev is not None else ""
        prev = t
        out.append(f"<tr{sep}>")
        if first:
            out.append(f"<th class='top' rowspan='{span[t]}'>{esc(t)}</th>")
        # (hover: the section's name, then all its in-scope full keys, one per line)
        title = "\n".join([s, ""] + d["section_keys"][s])
        out.append(f"<th class='row' title='{esc(title)}'>{esc(short_section(s))}</th>")
        for i, c in enumerate(cols):
            rs = [by[(k[1], k[0], s)] for k in c]
            # (the same evidence, so the same confidence; anchored if any is)
            r = next((x for x in rs if x.cell.startswith("anchored")), rs[0])
            # (the same received messages for each of a column's messages, collapse_columns: the first one's shown)
            js = joined.get(c[0], {}).get(s, [])
            cls = ("c a" if r.cell.startswith("anchored") else "c") + (" g" if i in group_start else "") + \
                (" j" if js else "")
            conf = "-" if r.confidence is None or pd.isna(r.confidence) else f"{r.confidence:.2f}"
            m = f"{c[0][0]}: {show(c[0][1])}" + (f" (+{len(c) - 1} collapsed label{'s' if len(c) > 2 else ''} - hover column header)"
                                           if len(c) > 1 else "")
            anchors = [json.dumps(v) + (f" ({show(k[1])})" if len(c) > 1 else "") for k in c
                       for v in sorted(d["anchors"][k].get(s, ()))]
            data = {"m": m, "s": s, "k": r.cell, "c": conf, "e": f"{r.evidence_keys}/{r.eligible_keys}",
                    "a": ", ".join(anchors), "v": sorted(set().union(*(x.evidence for x in rs))),
                    "j": [line for j in js for line in j["text"]]}
            if extra_header and "extra" in df.columns:
                data["x"], data["xh"] = sorted(set().union(*(x.extra for x in rs))), extra_header
            if share_text:
                data["sh"] = share_text
            bg = JOINED_FILL if js and not r.confidence else fill(r.confidence)
            out.append(f"<td class='{cls}' style='background:{bg}' tabindex='0' "
                       f"data-t='{esc(json.dumps(data))}'></td>")
        out.append("</tr>")
    out.append("</tbody></table></div>")
    out.append("<div id='tip'></div></div><script>")
    out.append("""const tip=document.getElementById('tip');
function show(e,td){const d=JSON.parse(td.dataset.t);tip.replaceChildren();
const add=(cls,text)=>{const p=document.createElement('div');if(cls)p.className=cls;p.textContent=text;tip.append(p)};
add('v',d.sh?(d.c==='-'?'no keys':d.sh+': '+d.c+' ('+d.e+')'):d.c==='-'?'no eligible keys':'confidence_eligible '+d.c+' ('+d.e+' eligible keys are evidence)');
add('',d.m);add('s',d.s);
if(d.a)add('s','anchored by: '+d.a);if(d.v.length){add('s','evidence:');d.v.forEach(l=>add('kv',l))}
if(d.x&&d.x.length){add('s',d.xh+':');d.x.forEach(l=>add('kv',l))}
if(d.j&&d.j.length){add('v','via received messages:');d.j.forEach(l=>add(l.startsWith('  ')?'kv':'s',l.trim()))}
tip.style.display='block';const r=td.getBoundingClientRect();
let x=(e&&e.clientX||r.right)+12,y=(e&&e.clientY||r.bottom)+12;
if(x+tip.offsetWidth>innerWidth)x=innerWidth-tip.offsetWidth-8;if(y+tip.offsetHeight>innerHeight)y-=tip.offsetHeight+24;
tip.style.left=x+'px';tip.style.top=y+'px'}
document.querySelectorAll('td.c').forEach(td=>{td.addEventListener('pointermove',e=>show(e,td));
td.addEventListener('focus',()=>show(null,td));td.addEventListener('pointerleave',()=>tip.style.display='none');
td.addEventListener('blur',()=>tip.style.display='none')});""")
    out.append("</script></body></html>")
    open(path, "w").write("\n".join(out))


# The received-message matrices (--received): received messages x sent messages, linked by context ID
RECEIVED_LEGEND = [
    ("Rows", "Observed receives of this page's kind, one per message label, " + SHOWN + ". Ordered by chain group, largest number of "
             "labels first: messages whose chains have exactly the same set of module functions. Horizontal line between chain groups."),
    ("Columns", "Observed sends, requests then responses (a heavier line between the two), one per message label, "
                "shown as the rows are, ordered by chain group, largest number of labels first, numbered as in the evidence matrix. Vertical line between "
                "chain groups."),
    ("Cell color", "Blue = some event of the received message and some event of the sent message have the same "
                   "context ID (contexttrack's context_id: the request's context); shade of blue = share of the "
                   "received message's context IDs that the sent message also has. White = none shared. A request "
                   "and its own response (same context ID, req.Method and req.URL.Path) don't count as sharing it: "
                   "a received request's response, and a received response's request, aren't shown. Nor does a "
                   "context ID in which the sent message's events all come before the received message's (their "
                   "timestamps, on the module's own clock): a receive can lead only to a later send."),
    ("Orange outline", "Some function on the received message's chains and some function on the sent message's "
                       "chains both take a channel parameter whose element type has the same named type (argmatch's "
                       "chans output, matches.chans.csv; named types through pointers, slices, arrays, maps and "
                       "channels), the received message's function's channel able to send (send-only or "
                       "bidirectional) and the sent message's able to receive (receive-only or bidirectional). "
                       "Hatched orange = associated only this way (no shared context ID). See shared_chan_types "
                       "in messages/matrix.py, and chan_types and message_chan_types in messages/chains.py."),
]


def load_received(run, chans=None):
    """The received-message matrices' rows and columns: received messages per kind, and sent messages (requests,
    then responses), each ordered by chain group (by_chain_group; the columns' groups numbered over all sent messages,
    as in load). chans: argmatch's chans output to associate messages by channel types with (default: the run's
    step 5 matches.chans.csv, if any)"""
    ch = chains.message_chains(run, kinds=tuple(SENT + RECEIVED))
    sent, group_of = by_chain_group(ch, sorted(k for k in ch if k[0] in SENT))
    cols = [k for kind in SENT for k in sent if k[0] == kind]
    rows = {}
    for kind in RECEIVED:
        rows[kind] = by_chain_group(ch, sorted(k for k in ch if k[0] == kind))
    ex = chains.message_exchanges(run, kinds=tuple(SENT + RECEIVED))
    chans = chans or f"{chains.layout.step_dir(run, chains.STEP)}/matches.chans.csv"
    table = chains.chan_types(chans) if os.path.exists(chans) else {}
    return dict(cols=cols, col_group=group_of, rows=rows, events={k: len(cs) for k, cs in ch.items()},
                ids={k: {cid for cid, *_ in ex.get(k, ())} for k in ch}, exchanges={k: ex.get(k, set()) for k in ch},
                chans=chans if table else None, chan_types=chains.message_chan_types(ch, table))


def shared_chan_types(d, r, c, directed=True):
    """The named types that some function on received message r's chains and some function on sent message c's
    chains both take a channel of (chains.message_chan_types). directed: only where data could flow from r's chains
    to c's: r's function's channel can send (send-only or bidirectional) and c's can receive (receive-only or
    bidirectional)"""
    rt, ct = d["chan_types"][r], d["chan_types"][c]
    if not directed:
        return sorted(rt.keys() & ct.keys())
    return sorted(t for t in rt.keys() & ct.keys()
                  if any(dr in ("send", "both") for _, dr in rt[t]) and any(dc in ("recv", "both") for _, dc in ct[t]))


# A received message's counterpart kind: the sent message of the same exchange (a received request's response, a
# received response's request)
COUNTERPART = {"Request received": "Response sent", "Response received": "Request sent"}


def shared_ids(d, r, c):
    """The context IDs received message r and sent message c share with some event of r before some event of c (their
    ts: both events are the module's own, on its clock; a received message can lead to a send only after it), except
    when that pair is one exchange's request and response (same context ID, req.Method and req.URL.Path); and how many
    shared IDs that leaves out: (only as one exchange, only with the send first)"""
    shared = d["ids"][r] & d["ids"][c]
    exchange = COUNTERPART[r[0]] == c[0]
    rs, cs = collections.defaultdict(list), collections.defaultdict(list)
    for cid, x, ts in d["exchanges"][r]:
        if cid in shared:
            rs[cid].append((x, ts))
    for cid, x, ts in d["exchanges"][c]:
        if cid in shared:
            cs[cid].append((x, ts))
    kept, own, late = set(), 0, 0
    for cid in shared:
        pairs = [(a, ta, b, tb) for a, ta in rs[cid] for b, tb in cs[cid] if not (exchange and a == b)]
        if any(ta is None or tb is None or ta <= tb for _, ta, _, tb in pairs):  # (a tie: can't tell)
            kept.add(cid)
        elif pairs:
            late += 1
        else:
            own += 1
    return kept, (own, late)


def write_received_html(d, run, path, kind):
    """A received-message matrix as a table: rows the received messages of the given kind, columns the sent messages;
    a cell's color is the share of the row's context IDs the column shares (white: none), with a tooltip. Returns
    the number of cells filled."""
    rows, row_group = d["rows"][kind]
    cols, col_group = d["cols"], d["col_group"]
    what = "requests" if kind == "Request received" else "responses"
    esc = html.escape
    out = ["<!DOCTYPE html><html><head><meta charset='utf-8'><title>Received " + what + " x sent messages</title>"
           "<style>", CSS,
           # (the column for the row labels: no top-level key column here)
           "th.row{left:0}td.c{border:1px solid var(--grid)}td.c.g{border-left:2px solid var(--text-primary)}"
           "td.c.ch{box-shadow:inset 0 0 0 2px var(--outline)}"
           "td.c.cho{background:repeating-linear-gradient(45deg,var(--outline) 0 2px,var(--zero) 2px 5px)!important}"
           "td.c.k{border-left:3px solid var(--text-primary)}tr.sep td,tr.sep th{border-top:2px solid var(--text-primary)}"
           "th.kind{text-align:left;font-size:12px;color:var(--text-primary);padding:2px 4px;border-left:3px solid "
           "var(--text-primary)}",
           # (long labels lose their start, not their end: many paths share a long prefix, e.g. .../secrets/caddy.ingress--)
           "th.row,th.col div{direction:rtl}th.row span,th.col div span{direction:ltr;unicode-bidi:embed}",
           # (a light grid, so the matrix's shape shows)
           "</style></head><body><div class='viz-root'>",
           f"<h1>Received {what} ({kind}) × sent messages</h1><div class='legend'>Run: {esc(run)}<br>"]
    out += [f"<b>{esc(name)}:</b> {esc(text)}<br>" for name, text in legend(RECEIVED_LEGEND, run)]
    out.append(f"<b>Channel types from:</b> {esc(d['chans'] or 'none (no chans output): no orange outlines')}<br>")
    n = {k: sum(1 for c in cols if c[0] == k) for k in SENT}
    sw = ("<span class='swatch' style='background:var(--zero)'></span>none " +
          "".join(f"<span class='swatch' style='background:{c}'></span>" for c in RAMP[::3]) + " all")
    out.append(f"<b>Key:</b> {sw}<br>{len(rows)} rows; {n['Request sent']} sent requests and {n['Response sent']} sent "
               f"responses.</div>")
    filled = {"context": 0, "chan": 0, "chan only": 0, "chan undirected": 0}
    # Header: a row naming each kind's columns, then the messages, by chain group, with a line before each group's
    # first message (and a heavier one before the responses)
    kind_start = {next(c for c in cols if c[0] == k) for k in SENT if n[k]}
    group_start = {c for i, c in enumerate(cols) if i == 0 or col_group[c] != col_group[cols[i - 1]]}
    out.append("<div class='wrap'><table><thead><tr><th class='row'></th>")
    out += [f"<th class='kind' colspan='{n[k]}'>{esc(k)}</th>" for k in SENT if n[k]]
    out.append("</tr><tr><th class='row'></th>")
    show = chains.show_label
    out += [f"<th class='col' title='{esc(c[0])}: {esc(show(c[1]))} (chain group {col_group[c]}; {d['events'][c]} "
            f"events)'><div><span>{esc(show(c[1]))}</span></div></th>" for c in cols]
    out.append("</tr></thead><tbody>")
    for i, r in enumerate(rows):
        sep = " class='sep'" if i and row_group[r] != row_group[rows[i - 1]] else ""
        out.append(f"<tr{sep}><th class='row' title='{esc(r[0])}: {esc(show(r[1]))} (chain group {row_group[r]}; "
                   f"{d['events'][r]} events)'><span>{esc(show(r[1]))}</span></th>")
        for j, c in enumerate(cols):
            cls = "c" + (" k" if c in kind_start and j else " g" if c in group_start and j else "")
            shared, (own, _) = shared_ids(d, r, c)
            share = len(shared) / len(d["ids"][r]) if d["ids"][r] else 0
            types = shared_chan_types(d, r, c)
            filled["context"] += bool(shared)
            filled["chan"] += bool(types)
            filled["chan only"] += bool(types) and not shared
            filled["chan undirected"] += bool(shared_chan_types(d, r, c, directed=False))
            if types:
                cls += " ch" + ("" if shared else " cho")
            data = {"r": f"{r[0]}: {show(r[1])}", "c": f"{c[0]}: {show(c[1])}", "n": len(shared), "nr": len(d["ids"][r]),
                    "nc": len(d["ids"][c]), "o": own, "x": sorted(shared, key=lambda i: int(i.split(":")[-1])
                                                        if i.split(":")[-1].isdigit() else 0)[:5],
                    "t": [f"{t}: " + " / ".join(", ".join(sorted(f"{chains.short(f)} ({dr})" for f, dr in d["chan_types"][m][t]))
                                               for m in (r, c)) for t in types]}
            out.append(f"<td class='{cls}' style='background:{ramp_fill(share) if shared else 'var(--zero)'}' "
                       f"tabindex='0' data-t='{esc(json.dumps(data))}'></td>")
        out.append("</tr>")
    out.append("</tbody></table></div><div id='tip'></div></div><script>")
    out.append("""const tip=document.getElementById('tip');
function show(e,td){const d=JSON.parse(td.dataset.t);tip.replaceChildren();
const add=(cls,text)=>{const p=document.createElement('div');if(cls)p.className=cls;p.textContent=text;tip.append(p)};
add('v',d.n?d.n+' of the received message\'s '+d.nr+' context IDs shared (the sent message has '+d.nc+')'
:'no context ID shared');if(d.o)add('s',d.o+' more shared only as one exchange\'s request and response (not shown)');
add('','received: '+d.r);add('','sent: '+d.c);
if(d.n)add('s','e.g. '+d.x.join(', '));
if(d.t.length){add('v','channel types shared (received / sent message\'s functions):');d.t.forEach(l=>add('s',l))}
tip.style.display='block';const r=td.getBoundingClientRect();
let x=(e&&e.clientX||r.right)+12,y=(e&&e.clientY||r.bottom)+12;
if(x+tip.offsetWidth>innerWidth)x=innerWidth-tip.offsetWidth-8;if(y+tip.offsetHeight>innerHeight)y-=tip.offsetHeight+24;
tip.style.left=x+'px';tip.style.top=y+'px'}
document.querySelectorAll('td.c').forEach(td=>{td.addEventListener('pointermove',e=>show(e,td));
td.addEventListener('focus',()=>show(null,td));td.addEventListener('pointerleave',()=>tip.style.display='none');
td.addEventListener('blur',()=>tip.style.display='none')});""")
    out.append("</script></body></html>")
    open(path, "w").write("\n".join(out))
    return filled
