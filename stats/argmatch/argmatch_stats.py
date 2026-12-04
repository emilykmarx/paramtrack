#!/usr/bin/env python3
"""How argmatch's checks went in a paramtrack run's step 5 (the run with argmatch instrumenting each module): how often
and where they hit a cap, how often and where they found matches, and what that means for the run's evidence (the
(message, key) pairs steps 6-7 turn into label_keys.csv's evidence rows). It needs only steps 3 and 5's outputs.

Definitions (one module at a time; argmatch's settings are per module, in testbed/5-matches/testbed.json):
- A check is one call of an instrumented function that argmatch walked: one `argmatch-stats:` line in argmatch's stats output
  (5-matches/matches.stats.log; the step-5 pod log before 2026-11-29: stats_log) (the testbed sets STATS). Calls after the first MAXCALLS of a function aren't checked, and aren't
  logged.
- A capped check stopped at -maxtime or -maxmem: an `argmatch: <function>: stopped at ...` line. What it didn't walk
  is lost, so its matches are a subset of a full check's.
- At MAXCALLS: a function with MAXCALLS checks; its later calls weren't checked (the call cap).
- "How often" counts checks (the unit a cap applies to) and functions (the unit argmatch instruments and a cap is
  tuned for): a function capped in all its checks loses the same part of its values every time; one capped
  sometimes loses it only in those calls.
- "Where" a cap is hit: the function, and (argmatch since 2026-11-29) the expression and nearest named type the walk
  was at when it stopped, the parameters it didn't reach, and, from `argmatch-stats-types:`, the types the most bytes
  were read under in the function's capped checks: candidates for IGNORETYPES. Where a walk stopped isn't necessarily
  what took the budget; the bytes per type are the better guide.
- A match is a row of 5-matches/matches.csv: a needle (config value) found in a check, with its expression and the
  named types on the path to it. "Where": the function, the parameter (the expression's first name), and the type
  holding the value (the path's last type).
- A key is a concrete key of the config (step 4's), named "<root>/<key>": what results are about. A needle stands for
  its concrete keys (param_keys.txt); a list key has a needle per element (e.g. Prometheus' scrape_configs.job_name,
  12), so counts are of keys, with needles in parentheses (KeyMap).
- A type row is a matches.csv row for a value of one of the config's types (argmatch's unmarshaler types; its needle
  column is common.UNMARSHALER_PREFIX, the type and the needle found in it): counted as a match, its distinct needles
  apart; it stands for the keys the value holds, as step 7 expands it (stats.type_row_keys: the keys under the type
  where the needle's key is).
- Types holding much of the config: for each named type on a match's path and each call, the keys the call matched
  needles for through the type; a type's share is the most any one call matched, over the module's matched keys
  (holders). A share near 100% means one value of the type holds nearly the whole config.
- Keys via values / via type rows: the keys the matched needles stand for, through values and through type rows;
  "only via type rows": those no value was matched for, e.g. a number or bool key, or one argmatch reached only
  through a type it would otherwise not walk (IGNORELIBS). Counted over all matches, joined with a message or not;
  for the evidence pairs, "only via type rows" are those no value gave.
- Evidence pairs: the (message, key) pairs steps 6-7 give, a message being (kind, label): a call that joined with the
  message (as step 6 joins calls to messages, by chain: messages/matches.py's joined_calls, on the events cut at the
  run's cutoff, as step 6's) matched a needle standing for the key. Each pair becomes step 7's evidence rows (one per
  full key and section of the key), so losing a pair is what changes the results; the same key on another message
  is another pair, and several needles of one key on one message are one pair. A function produced a pair if one of
  its calls did. E.g. the pair (Request sent POST /etcdserverpb.Lease/LeaseGrant, encryption/resources.providers.kms.name):
  the functions whose calls joined with LeaseGrant requests and matched its value, ccfg-kms-provider. A function's
  sole pairs are those no other function produced: if it found nothing, the run would lose them.
- Ambiguous pairs: the evidence pairs that only ambiguous values gave, a value being ambiguous as in
  stats/TERMINOLOGY.md (another concrete key in the module's configs has it, or it's a string literal in the module's
  code: step 8's values.csv, keys and go_literal). Type rows count as unambiguous (AMBIGUOUS says why that's
  generous). E.g. a pair given only by /var/run/secrets/kubernetes.io/serviceaccount/ca.crt, the CA file of 4 of
  Prometheus' keys, is ambiguous; one also given by an unambiguous value isn't.
- Evidence spread: per key, the messages it has evidence pairs with, and per message, the keys (SPREAD_INTRO says
  what the shares are of). A key matched to most messages, or a message to most keys, says little about which keys a
  message depends on.
- At risk: the evidence pairs all of whose producing functions had capped checks (capped per function: argmatch's
  stop lines don't name the call). More capping, or a cap that hits earlier, could lose them; also, values those
  checks didn't reach may be missing pairs (possible false negatives).
- Extra info: what pmtool/evidence_matrix.py --extra-info wrote for the run's matrices (scripts/derive.sh's matrices
  step; EXTRA_INTRO says what each column counts), when it has.
- Lost labels: run 1's labels (3-chains) that run 2 (5-matches) doesn't have, apart from the module's known
  timing-dependent and state-dependent ones (the concreteconfig skill's check_labels.lost_labels, as paramtrack's
  lost_labels.txt): run 2
  differs from run 1 by argmatch, so these are what argmatch may have cost, e.g. by slowing a module down (and they're
  missing from the run's evidence: step 6 joins run 2's messages).

Output: <prefix>.md (the tables), and <prefix>.functions.csv (one row per module and function, every column). With
several --run (e.g. one module run with different caps, as argmatch-experiment/ does): each run's own tables in
<prefix>.<run>.md (and .functions.csv), named by the run's directory, and <prefix>.md comparing them per module
(compare). A run without step 3 (no <module>/3-chains/events.jsonl) has no lost labels.

Usage (from anywhere; reading a large matches.csv takes minutes, kube-apiserver's ~18 GB the longest):
  uv run --with pandas --with pyyaml --with matplotlib --with tabulate --with numpy python argmatch_stats.py --run <paramtrack --out dir> [--run ...] --out <prefix> [--module M ...] [--no-matches]
--no-matches skips matches.csv and the join (questions 3-4 then come from the stats lines' rows= counts only).
"""

import argparse
import collections
import csv
import glob
import json
import os
import re
import sqlite3
import statistics
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "../.."))
import common  # noqa: E402  (paramtrack's: open_text reads the .zst of kept runs)

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "../../messages"))
import chains  # noqa: E402  (paramtrack's messages/: message labels as the matrices key them)
import matches  # noqa: E402  (paramtrack's messages/: the join of calls to messages)

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "../../.claude/skills/concreteconfig/scripts"))
import check_labels  # noqa: E402  (the concreteconfig skill's: lost_labels)

KINDS = ("Request sent", "Response sent", "Request received", "Response received")

STATS = re.compile(r"argmatch-stats: (\S+) (\S+) reads=(\d+) bytes=(\d+) .* rows=(\d+)")
TYPES = re.compile(r"argmatch-stats-types: (\S+) (.*)")
STOP = re.compile(r"argmatch: (\S+): stopped at -(maxtime|maxmem) [^;]*?(?: at (\S*), in ([^;]+))?; reporting the matches "
                  r"found(?:, which don't include (.*))?$")
TYPE_ENTRY = re.compile(r"(.+?) reads=(\d+) bytes=(\d+)$")
UNITS = {"ns": 1e-9, "µs": 1e-6, "us": 1e-6, "ms": 1e-3, "s": 1.0, "m": 60.0, "h": 3600.0}


def seconds(d):
    """A Go duration (147µs, 5.706ms, 2s, 1m30s) in seconds"""
    return sum(float(n) * UNITS[u] for n, u in re.findall(r"([\d.]+)(ns|µs|us|ms|s|m|h)", d))


def new_fn():
    return dict(checks=0, durations=[], uncapped=[], capped_durations=[], rows=0, with_rows=0, capped=collections.Counter(),
                stop_types=collections.Counter(), not_walked=collections.Counter(),
                capped_type_bytes=collections.Counter(), type_bytes=collections.Counter(),
                needles=set(), match_rows=0, params=collections.Counter(), holders=collections.Counter(),
                depths=collections.Counter())


def stats_log(run, module):
    """Where argmatch's per-check lines are: its stats output, 5-matches/matches.stats.log (since 2026-11-29), or for
    earlier runs, the module's step-5 pod log"""
    path = f"{run}/{module}/5-matches/matches.stats.log"
    if not os.path.exists(path):
        path = f"{run}/testbed/5-matches/{module}/pod.log"
    print(f"{module}: {os.path.relpath(path, run)}", file=sys.stderr)
    return path


def parse_log(path, fns):
    """Fills fns (function => new_fn()) from argmatch's per-check lines (stats_log). A stop line comes before its check's stats line (the
    same goroutine prints both, but other checks' lines can come between), so a stats line counts as capped while
    its function has a stop line not yet paired with one; its types line follows its stats line."""
    pending = collections.Counter()  # function => stop lines not yet paired with a stats line
    last_capped = {}  # function => whether its last stats line was a capped check
    for line in common.open_text(path, newline=""):
        line = line.rstrip("\n")
        line = line.split(" ", 1)[1] if line[:4].isdigit() and "Z " in line[:40] else line  # (kubectl's timestamps)
        if m := STATS.match(line):
            fn, d = m.group(1), fns[m.group(1)]
            d["checks"] += 1
            secs = seconds(m.group(2))
            d["durations"].append(secs)
            rows = int(m.group(5))
            d["rows"] += rows
            d["with_rows"] += rows > 0
            capped = pending[fn] > 0
            if capped:
                pending[fn] -= 1
                d["capped_durations"].append(secs)
            else:
                d["uncapped"].append(secs)
            last_capped[fn] = capped
        elif m := TYPES.match(line):
            fn, d = m.group(1), fns[m.group(1)]
            for entry in m.group(2).split("; "):
                if e := TYPE_ENTRY.match(entry):
                    d["type_bytes"][e.group(1)] += int(e.group(3))
                    if last_capped.get(fn):
                        d["capped_type_bytes"][e.group(1)] += int(e.group(3))
        elif m := STOP.search(line):
            fn, d = m.group(1), fns[m.group(1)]
            pending[fn] += 1
            d["capped"][m.group(2)] += 1
            if m.group(4):
                d["stop_types"][m.group(4).strip()] += 1
            for p in (m.group(5) or "").split(", "):
                if p:
                    d["not_walked"][p] += 1


def parse_matches(path, fns, wanted=None, needles=None, reach=None, ids=None):
    """Fills fns' match columns from 5-matches/matches.csv (needle,function,expression,call,types...), streamed;
    returns call => its needles in needles, for the calls in wanted. With reach (a dict), also fills it with type =>
    call => the needles (as ids, in ids: needle => id) the call matched through the type (an interface step counts as
    its concrete type; type rows left out): holders' input."""
    call_needles = collections.defaultdict(set)
    csv.field_size_limit(1 << 30)
    with common.open_text(path, newline="") as f:
        r = csv.reader(f)
        h = next(r)
        ni, fi, ei, ci, ti = (h.index("needle"), h.index("function"), h.index("expression"), h.index("call"),
                              h.index("types"))
        for row in r:
            if len(row) <= ci:
                continue
            if wanted and row[ci] in wanted and (needles is None or row[ni] in needles):
                call_needles[row[ci]].add(row[ni])
            d = fns[row[fi]]
            d["match_rows"] += 1
            d["needles"].add(row[ni])
            d["params"][re.split(r"[.\[]", row[ei], maxsplit=1)[0]] += 1
            types = row[ti:]
            if types:
                d["holders"][types[-1]] += 1
            d["depths"][len(types)] += 1
            if reach is not None and not common.type_row(row[ni]):
                n = ids.setdefault(row[ni], len(ids))
                for t in {t.split(" (implements ", 1)[0] for t in types}:
                    reach.setdefault(t, {}).setdefault(row[ci], set()).add(n)
    return call_needles


def holders(reach, id_keys, total, min_share):
    """The types through which one call matched (needles standing for) at least min_share of the module's total
    matched keys (reach: parse_matches', by needle id; id_keys: each id's keys), largest first: [(share, keys in the
    best call, [types], calls at min_share)]. Types that the same calls reach the same keys through are one entry (a
    chain of containers, e.g. etcd's EtcdServer, applierV3backend, ... all reaching config.ServerConfig)."""
    groups = collections.defaultdict(list)
    for t, calls in reach.items():
        big = {}
        for c, ids in calls.items():
            ks = frozenset().union(*(id_keys[i] for i in ids))
            if len(ks) >= min_share * total:
                big[c] = ks
        if big:
            groups[frozenset(big.items())].append(t)
    out = [(max(len(s) for _, s in key) / total, max(len(s) for _, s in key), sorted(ts), [c for c, _ in key])
           for key, ts in groups.items()]
    return sorted(out, key=lambda r: (-r[0], -len(r[3]), r[2]))


def ignored_and_unmarshalers(run, module, args):
    """The types argmatch didn't walk (its IGNORETYPES, in args: the module's argmatch args in testbed.json; paramtrack's
    Workflow.argmatch_args adds the config roots) and the unmarshaler types (5-matches/matchfile.txt; none for runs
    before it)"""
    ign = {t.strip() for t in args.get("IGNORETYPES", "").split(",") if t.strip()}
    unm = set()
    path = f"{run}/{module}/5-matches/matchfile.txt"
    if os.path.exists(path):
        unm = {l.rstrip("\n")[len(common.UNMARSHALER_PREFIX):] for l in open(path) if l.startswith(common.UNMARSHALER_PREFIX)}
    return ign, unm


def producers(joined, call_needles, fn_of, keys):
    """(message, key) => the functions whose calls joined with the message (joined: matches.joined_calls) and matched
    a needle standing for the key (keys: KeyMap): the evidence pairs, with their producing functions; the pairs a
    value (not a type row) gave; and the pairs an unambiguous needle gave (KeyMap.unambiguous; None if unknown)"""
    out, via_values, via_unambiguous = collections.defaultdict(set), set(), set()
    known = keys.ambiguity_known()
    for msg, calls in joined.items():
        for c in calls:
            for n in call_needles.get(c, ()):
                unamb = known and keys.unambiguous(n)
                for k in keys(n):
                    out[(msg, k)].add(fn_of[c])
                    if not common.type_row(n):
                        via_values.add((msg, k))
                    if unamb:
                        via_unambiguous.add((msg, k))
    return out, via_values, (via_unambiguous if known else None)


def pct(n, d):
    return f"{100 * n / d:.1f}%" if d else "-"


def top(counter, n=3, show=lambda k, v: f"{k} ({v})"):
    return "; ".join(show(k, v) for k, v in counter.most_common(n))


def table(header, rows):
    out = ["| " + " | ".join(header) + " |", "|" + "---|" * len(header)]
    out += ["| " + " | ".join(str(c).replace("|", "\\|") for c in r) + " |" for r in rows]
    return out


class KeyMap:
    """A module's needles => the config keys they stand for, as "<root>/<concrete key>" (over the module's roots): a
    value's concrete keys (step 4's param_keys.txt; a list key has a needle per element, e.g. Prometheus'
    scrape_configs.job_name 12), or a type row's keys (stats.type_row_keys, as step 7 expands it).
    E.g. "ccfg-scrape-configs-job-name-3" => {"config/scrape_configs.job_name"}. A needle with no key maps to none."""

    def __init__(self, run, module):
        stats = matches.stats
        self.go = stats.modules.load(module).GO_MODULE
        self.roots = []
        for root in sorted(glob.glob(f"{run}/{module}/*/4-configkeys")):
            full, config = stats.load_configkeys(f"{root}/configkeys.csv")
            value_keys = {}
            for line in open(f"{root}/param_keys.txt").read().splitlines():
                value, _, keys = line.rpartition(":")
                value_keys[value] = keys.split(",")
            self.roots.append((os.path.basename(os.path.dirname(root)), full, config, value_keys))
        self.cache = {}
        # Value ambiguity (TERMINOLOGY.md), from each root's step 8 values.csv: value => unambiguous (its keys
        # column counts every root's concrete keys with the value); None if a root has no step 8
        self.ambiguity = {}
        for root in sorted(glob.glob(f"{run}/{module}/*/4-configkeys")):
            path = f"{os.path.dirname(root)}/8-stats/values.csv"
            if not os.path.exists(path):
                self.ambiguity = None
                break
            with open(path, newline="") as f:
                for r in csv.DictReader(f):
                    ok = r["keys"] == "1" and r["go_literal"] != "True"
                    self.ambiguity[r["value"]] = self.ambiguity.get(r["value"], True) and ok

    def __call__(self, needle):
        if needle not in self.cache:
            out = set()
            row = common.type_row(needle)
            for name, full, config, value_keys in self.roots:
                if row:
                    out |= {f"{name}/{k}" for k, _, _ in matches.stats.type_row_keys(
                        full, config, row[0], value_keys.get(row[1], ()), self.go)}
                else:
                    out |= {f"{name}/{k}" for k in value_keys.get(needle, ())}
            self.cache[needle] = frozenset(out)
        return self.cache[needle]

    def keys(self, needles):
        return set().union(*map(self, needles)) if needles else set()

    def ambiguity_known(self):
        """Whether every root has step 8's values.csv (unambiguous needs it)"""
        return self.ambiguity is not None

    def unambiguous(self, needle):
        """Whether needle is unambiguous (TERMINOLOGY.md); a type row counts as unambiguous (AMBIGUOUS), and so does a
        needle values.csv doesn't list (e.g. one with no key)"""
        return bool(common.type_row(needle)) or self.ambiguity.get(needle.replace("\n", "\\n"), True)

    def searched(self):
        """Every key the run searched for a value of (param_keys.txt's, over the roots)"""
        return {f"{name}/{k}" for name, _, _, value_keys in self.roots for ks in value_keys.values() for k in ks if k}


SHARE_BINS = (0.01, 0.05, 0.1, 0.25, 0.5, 1.0)  # (spread's histograms: upper edges, as shares)


def spread(pairs, msgs, keys):
    """How the evidence pairs (message, key) spread: for each key, the messages it's matched to, and for each message,
    the keys it's matched to (0 for a key or message in none: msgs, every message of the module's (KINDS); keys, every
    key searched for, or matched)"""
    per_key, per_msg = collections.Counter({k: 0 for k in keys}), collections.Counter({m: 0 for m in msgs})
    for msg, k in pairs:
        per_key[k] += 1
        per_msg[msg] += 1
    return {"keys": (list(per_key.values()), len(per_msg)), "messages": (list(per_msg.values()), len(per_key))}


SPREAD_INTRO = ("How the evidence pairs (message, key) spread over the keys and the messages: for each key, the number "
                "of messages it's matched to, as a count and as a share of the module's messages (every labeled "
                "message of the kinds the join uses, in run 2); and for each message, the number of keys it's matched "
                "to, as a count and as a share of the module's keys (every key the run searched for a value of, "
                "plus any only type rows gave). Median and mean are over the keys (messages) with at least one; the "
                "histograms count them by share, with the counts each bin spans.")
SPREAD_HEADER = ["module", "per", "with ≥1 / all", "median (share)", "mean (share)", "max (share)"]


def spread_rows(m, s, label=None):
    """The spread section's summary rows for a module (s: analyze's per_module[m]), keys then messages"""
    rows = []
    for what, of in (("keys", "messages"), ("messages", "keys")):
        counts, total = s["spread"][what]
        nz = [c for c in counts if c]
        med, mean, top = (statistics.median(nz), statistics.mean(nz), max(nz)) if nz else (0, 0, 0)
        sh = (lambda v: f"{100 * v / total:.1f}%") if total else (lambda v: "-")
        rows.append(([label] if label else []) + [m, f"{what}: {of} matched (of {total})", f"{len(nz)} / {len(counts)}",
                     f"{med:g} ({sh(med)})", f"{mean:.1f} ({sh(mean)})", f"{top} ({sh(top)})"])
    return rows


def spread_histograms(m, s):
    """A module's spread histograms (text tables): per bin of SHARE_BINS, the keys (messages) whose share falls in it"""
    out = []
    for what, of in (("keys", "messages"), ("messages", "keys")):
        counts, total = s["spread"][what]
        nz = [c for c in counts if c]
        if not total or not nz:
            continue
        rows, lo = [], 0.0
        for hi in SHARE_BINS:
            n = sum(1 for c in nz if lo < c / total <= hi)
            a_, b_ = int(lo * total) + 1, int(hi * total)
            rows.append([f"{lo:.0%}-{hi:.0%}", f"{a_}-{b_}" if b_ >= a_ else "-", n, f"{100 * n / len(nz):.1f}%",
                         "█" * round(40 * n / len(nz))])
            lo = hi
        out += [f"**{m}**: {what} by the share of the {total} {of} each is matched to ({len(nz)} {what} with ≥1, "
                f"{len(counts) - len(nz)} with none)", ""]
        out += table([f"share of {of}", f"{of} (count)", what, f"share of these {what}", ""], rows) + [""]
    return out


CAPPED = ("\"Capped\", in every table: a check argmatch stopped at either cap, MAXTIME or MAXMEM (its stop line says "
          "which); the capped-checks column counts both, then each.")

AMBIGUOUS = ("Ambiguous evidence pairs: the share of the evidence pairs that only ambiguous values gave (as in "
             "stats/TERMINOLOGY.md: shared with another key, or a string literal in the code; \"-\" without step 8's "
             "values.csv). **Type rows are treated as unambiguous**, although a type row's keys can be over-attributed: "
             "its first needle may stand for keys in several places the type is used, and the entries of a list share "
             "their keys, so a value of one entry gets the keys every entry sets.")

CAPS_HEADER = ["module", "MAXTIME / MAXMEM / MAXCALLS", "run 1 labels lost in run 2 (+ known timing or state)", "checks",
               "capped checks: by MAXTIME + by MAXMEM", "functions checked", "functions ever capped (either cap)",
               "functions always capped", "at MAXCALLS",
               "checks with matches", "keys matched (needles)", "type rows (distinct)",
               "keys via values / via type rows (only via type rows)",
               "evidence pairs (message, key) (only via type rows)", "ambiguous evidence pairs",
               "pairs at risk (every producer capped)"]


def caps_row(m, s):
    """A module's row of CAPS_HEADER (s: analyze's per_module[m])"""
    lost = f"{len(s['lost'])} (+{s['lost_known']})" if s["lost"] is not None else "- (no run 1)"
    return [m, f"{s['settings'].get('MAXTIME') or '-'} / {s['settings'].get('MAXMEM') or '-'} / "
               f"{s['settings'].get('MAXCALLS') or '-'}", lost, s["checks"], f"{s['capped']} ({pct(s['capped'], s['checks'])}): {s['capped_time']} + {s['capped_mem']}",
            s["fns"], s["capped_fns"], s["always"], s["at_maxcalls"],
            f"{s['with_rows']} ({pct(s['with_rows'], s['checks'])})",
            f"{s['keys']} ({s['needles']})" if s["matches"] else "-",
            s["type_rows"] if s["matches"] else "-",
            f"{s['keys_via_values']} / {s['keys_via_types']} ({s['keys_only_via_types']})" if s["matches"] else "-",
            f"{s['evidence']} ({s['evidence_only_types']})" if s["matches"] else "-",
            pct(s["evidence_ambiguous"], s["evidence"]) if s["matches"] and s["evidence_ambiguous"] is not None else "-",
            f"{s['at_risk']} ({pct(s['at_risk'], s['evidence'])})" if s["matches"] else "-"]


TIME_INTRO = ("How long the checks took: the uncapped ones' p50, p95 and max (how close they come to the cap), "
              "all checks' total (the time the module spent searching, summed over its goroutines), and the share of "
              "checks that finished within each of {within} (--within): what a MAXTIME of that much would have "
              "let finish. A capped check's full time is unknown (more than it ran; capped by MAXTIME or MAXMEM: a check MAXMEM stops can stop before MAXTIME), so where a capped check ran no "
              "longer than the time, the share is a lower bound (\u2265); a run without a time cap (MAXTIME 0) gives "
              "exact shares for every time.")


def time_header(a):
    return ["module", "MAXTIME", "p50", "p95", "max", "searching (s, all checks)", "longest check (s)"] + [
        f"within {t:g} s" for t in a.within]


def time_row(m, s, a):
    """A module's row of time_header: the checks' times (s: analyze's per_module[m])"""
    n, row = len(s["uncapped_all"]) + len(s["capped_all"]), []
    for t in a.within:
        done = sum(1 for x in s["uncapped_all"] if x <= t)
        unsure = any(x <= t for x in s["capped_all"])
        row.append(("\u2265 " if unsure else "") + pct(done, n))
    return [m, s["settings"].get("MAXTIME") or "-", f"{s['p50'] * 1e3:.1f} ms", f"{s['p95'] * 1e3:.1f} ms",
            f"{s['max'] * 1e3:.1f} ms", f"{s['search_s']:.0f}", f"{s['longest']:.1f}"] + row


EXTRA_INTRO = (
    "What pmtool/evidence_matrix.py --extra-info wrote for each module (in <run>/matrices/param_influence/; "
    "pmtool/query_evidence.py and query_key.py look things up in it), when scripts/derive.sh's matrices step has run. "
    "Evidence cells: the matrix's cells with evidence (unambiguous keys only), and with evidence only the matrix "
    "leaves out (through ambiguous keys: query_evidence.py --ambiguous). Message ancestries: the distinct (stack, ancestry) "
    "of the matrix's messages' events (step 5's events.jsonl; every message's, for cells without evidence too): the "
    "messages' stacks, not argmatch's. Calls: those argmatch calls (5-matches/matches.calls.csv; a call's own stack is "
    "part of a message's). Matches: those calls' matches (matches.csv rows) of the cells' evidence values, and of the "
    "ambiguous ones. Sections: the key file's rows, the matrix's rows (the in-scope sections, as stats/TERMINOLOGY.md "
    "defines a section).")
EXTRA_HEADER = ["module", "database (MB)", "evidence cells (ambiguous)", "message ancestries", "calls",
                "matches (ambiguous)", "sections"]


def extra_rows(run, modules):
    """EXTRA_HEADER's rows for the modules whose --extra-info files are in the run, or []"""
    rows = []
    for m in modules:
        db_path = f"{run}/matrices/param_influence/{m}-evidence-matrix-extra_info.sqlite"
        key_path = f"{run}/matrices/param_influence/{m}-evidence-matrix-extra_key_info.csv"
        if not os.path.exists(db_path):
            continue
        db = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)

        def n(sql):
            return db.execute(sql).fetchone()[0]
        cells = "SELECT COUNT(*) FROM (SELECT DISTINCT kind, message, section FROM {})"
        rows.append([m, round(os.path.getsize(db_path) / 1e6), f"{n(cells.format('cells'))} "
                     f"({n(cells.format('ambiguous_cells'))})", n("SELECT COUNT(*) FROM stacks"),
                     n("SELECT COUNT(*) FROM calls"), f"{n('SELECT COUNT(*) FROM matches')} "
                     f"({n('SELECT COUNT(*) FROM ambiguous_matches')})",
                     sum(1 for _ in open(key_path)) - 1 if os.path.exists(key_path) else "-"])
        db.close()
    return rows


def compare(out, runs, a):
    """Writes <out>.md, the runs (label, (run, analyze's data)) side by side per module (e.g. one module run with
    several caps), and <out>.functions.csv, every run's functions with a run column"""
    rows = []
    for label, (_, (_, fn_rows, _)) in runs:
        rows += [{"run": label, **r} for r in fn_rows]
    with open(f"{out}.functions.csv", "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(sorted(rows, key=lambda r: (r["module"], r["run"], -r["capped"], r["function"])))
    modules = list(dict.fromkeys(m for _, (_, (pm, _, _)) in runs for m in pm))
    L = [f"# argmatch's checks compared: {', '.join(label for label, _ in runs)}", "",
         "Generated by stats/argmatch/argmatch_stats.py with several --run; its docstring defines the terms. Each "
         f"run's own tables: {os.path.basename(out)}.<run>.md; per function: {os.path.basename(out)}.functions.csv.", "",
         "Runs:", ""] + [f"- {label}: {run}" for label, (run, _) in runs]
    L += ["", "## Caps and matches per module", "", CAPPED, "", AMBIGUOUS, ""]
    L += table(["run"] + CAPS_HEADER, [[label] + caps_row(m, pm[m]) for m in modules
                                        for label, (_, (pm, _, _)) in runs if m in pm])
    L += ["", "## Checks' time vs MAXTIME", "", TIME_INTRO.format(within=", ".join(f"{t:g} s" for t in a.within)), ""]
    L += table(["run"] + time_header(a), [[label] + time_row(m, pm[m], a) for m in modules
                                          for label, (_, (pm, _, _)) in runs if m in pm])
    L += ["", "## Evidence spread: messages per key, keys per message", "", SPREAD_INTRO + " (Histograms: each run's "
          "own tables.)", ""]
    L += table(["run"] + SPREAD_HEADER, [r for m in modules for label, (_, (pm, _, _)) in runs
                                         if m in pm and pm[m]["matches"] for r in spread_rows(m, pm[m], label)])
    extra = [[label] + r for label, (run, _) in runs for r in extra_rows(run, modules)]
    if extra:
        L += ["", "## Extra info (evidence_matrix.py --extra-info)", "", EXTRA_INTRO, ""]
        L += table(["run"] + EXTRA_HEADER, sorted(extra, key=lambda r: (r[1], r[0])))
    open(f"{out}.md", "w").write("\n".join(L) + "\n")
    print(f"wrote {out}.md, {out}.functions.csv")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--run", required=True, action="append",
                    help="a paramtrack --out directory, through step 5; repeatable, to compare runs (compare)")
    ap.add_argument("--out", required=True, help="output prefix: <prefix>.md, <prefix>.functions.csv")
    ap.add_argument("--module", action="append", help="only these modules (default: every module step 5 ran)")
    ap.add_argument("--no-matches", action="store_true", help="skip matches.csv and the join of calls to messages")
    ap.add_argument("--holders-min-share", type=float, default=0.25,
                    help="list the types through which one call matched at least this share of the module's keys "
                         "(default %(default)s)")
    ap.add_argument("--holders-top", type=int, default=10, help="at most this many of them per module")
    ap.add_argument("--within", type=lambda v: [float(x) for x in v.split(",")], default=[0.3, 1, 2, 5, 10, 30],
                    help="times (s, comma-separated) for the share of checks that finished within each (default "
                         "0.3,1,2,5,10,30)")
    a = ap.parse_args()
    runs = [(run, analyze(run, a)) for run in a.run]
    if len(runs) == 1:
        report(a.out, *runs[0], a)
        return
    labels = [os.path.basename(os.path.normpath(run)) for run, _ in runs]
    if len(set(labels)) < len(labels):
        sys.exit(f"--run: the runs' directory names must differ: {', '.join(labels)}")
    for label, (run, data) in zip(labels, runs):
        report(f"{a.out}.{label}", run, data, a)
    compare(a.out, list(zip(labels, runs)), a)


def analyze(run, a):
    """One run's argmatch checks, per module and per function (the definitions above): (per_module, fn_rows,
    holder_rows)"""
    tb = f"{run}/testbed/5-matches"
    settings = json.load(open(f"{tb}/testbed.json")).get("argmatch_args", {})
    modules = a.module or sorted(m for m in settings if os.path.exists(f"{tb}/{m}/pod.log"))

    per_module, fn_rows, holder_rows = {}, [], {}
    for m in modules:
        fns = collections.defaultdict(new_fn)
        parse_log(stats_log(run, m), fns)
        made_by, pairs_via_values, pairs_unambiguous, all_msgs = {}, set(), None, set()
        keys = KeyMap(run, m)
        if not a.no_matches:
            roots = sorted(os.path.dirname(p) for p in glob.glob(f"{run}/{m}/*/4-configkeys"))  # (any root's step dir)
            print(f"{m}: joining calls to messages", file=sys.stderr)
            joined = matches.joined_calls(roots[0], kinds=KINDS) if roots else {}
            wanted = set().union(*joined.values()) if joined else set()
            print(f"{m}: matches.csv", file=sys.stderr)
            reach, ids = {}, {}
            call_needles = parse_matches(f"{run}/{m}/5-matches/matches.csv", fns, wanted, reach=reach, ids=ids)
            with open(f"{run}/{m}/5-matches/matches.calls.csv", newline="") as f:
                fn_of = {r["call"]: r["function"] for r in csv.DictReader(f)}
            made_by, pairs_via_values, pairs_unambiguous = producers(joined, call_needles, fn_of, keys)
            all_msgs = set(joined)
            id_keys = [keys(n) for n in ids]  # (ids are in insertion order)
            total = len(set().union(*id_keys)) if id_keys else 0
            holder_rows[m] = (total, holders(reach, id_keys, total, a.holders_min_share) if total else [], fn_of,
                              ignored_and_unmarshalers(run, m, settings.get(m, {})))
            del reach
        run1 = f"{run}/{m}/3-chains/events.jsonl"
        lost = (check_labels.lost_labels(m, run1, f"{run}/{m}/5-matches/events.jsonl")[0]
                if os.path.exists(run1) else None)  # (None: no run 1 to compare with)
        maxcalls = int(settings.get(m, {}).get("MAXCALLS") or 0)
        pairs_of = collections.defaultdict(set)  # function => the evidence pairs it produced
        for pair, fs in made_by.items():
            for fn in fs:
                pairs_of[fn].add(pair)
        capped_fns = {fn for fn, d in fns.items() if sum(d["capped"].values())}
        for fn, d in fns.items():
            ncap = sum(d["capped"].values())
            sole = {pair for pair in pairs_of[fn] if made_by[pair] == {fn}}
            fn_rows.append({
                "module": m, "function": fn, "checks": d["checks"], "capped": ncap,
                "capped_share": round(ncap / d["checks"], 3) if d["checks"] else "",
                "maxtime": d["capped"]["maxtime"], "maxmem": d["capped"]["maxmem"],
                "at_maxcalls": bool(maxcalls and d["checks"] >= maxcalls),
                "p50_s": round(statistics.median(d["durations"]), 4) if d["durations"] else "",
                "max_uncapped_s": round(max(d["uncapped"]), 4) if d["uncapped"] else "",
                "checks_with_matches": d["with_rows"], "match_rows": d["match_rows"] or d["rows"],
                "keys": len(keys.keys(d["needles"])), "needles": len(d["needles"]), "evidence_pairs": len(pairs_of[fn]), "sole_evidence_pairs": len(sole),
                "stopped_in": top(d["stop_types"]), "not_walked": top(d["not_walked"]),
                "capped_top_types_bytes": top(d["capped_type_bytes"]), "top_types_bytes": top(d["type_bytes"]),
                "match_params": top(d["params"]), "match_holders": top(d["holders"]),
                "match_max_depth": max(d["depths"]) if d["depths"] else ""})
        checks = sum(d["checks"] for d in fns.values())
        uncapped = [s for d in fns.values() for s in d["uncapped"]]
        at_risk = {p for p, f in made_by.items() if f <= capped_fns}
        all_needles = {n for d in fns.values() for n in d["needles"]}
        via_values = keys.keys({n for n in all_needles if not common.type_row(n)})
        via_types = keys.keys({n for n in all_needles if common.type_row(n)})
        per_module[m] = dict(
            keys=len(via_values | via_types),
            keys_via_values=len(via_values), keys_via_types=len(via_types), keys_only_via_types=len(via_types - via_values),
            settings=settings.get(m, {}), checks=checks, capped=sum(sum(d["capped"].values()) for d in fns.values()),
            capped_time=sum(d["capped"]["maxtime"] for d in fns.values()),
            capped_mem=sum(d["capped"]["maxmem"] for d in fns.values()),
            fns=sum(1 for d in fns.values() if d["checks"]), capped_fns=len(capped_fns),
            always=sum(1 for d in fns.values() if d["checks"] and sum(d["capped"].values()) >= d["checks"]),
            at_maxcalls=sum(1 for d in fns.values() if maxcalls and d["checks"] >= maxcalls),
            with_rows=sum(d["with_rows"] for d in fns.values()),
            fns_matching=sum(1 for d in fns.values() if d["with_rows"] or d["match_rows"]),
            needles=len({n for d in fns.values() for n in d["needles"] if not common.type_row(n)}),
            type_rows=len({n for d in fns.values() for n in d["needles"] if common.type_row(n)}),
            evidence=len(made_by), evidence_only_types=len(made_by.keys() - pairs_via_values), at_risk=len(at_risk),
            evidence_ambiguous=len(made_by.keys() - pairs_unambiguous) if pairs_unambiguous is not None else None,
            spread=spread(made_by, all_msgs, keys.searched() | {k for _, k in made_by}),
            p50=statistics.median(uncapped) if uncapped else 0,
            p95=statistics.quantiles(uncapped, n=20)[-1] if len(uncapped) > 1 else 0,
            max=max(uncapped) if uncapped else 0, matches=not a.no_matches,
            lost=[(k, lab) for k, lab, known in lost if not known] if lost is not None else None,
            lost_known=sum(1 for *_, known in lost if known) if lost is not None else 0,
            search_s=sum(s for d in fns.values() for s in d["durations"]),
            longest=max((s for d in fns.values() for s in d["durations"]), default=0),
            uncapped_all=uncapped, capped_all=[s for d in fns.values() for s in d["capped_durations"]])
    return per_module, fn_rows, holder_rows


def report(out, run, data, a):
    """Writes one run's tables: <out>.md and <out>.functions.csv"""
    per_module, fn_rows, holder_rows = data
    with open(f"{out}.functions.csv", "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(fn_rows[0]))
        w.writeheader()
        w.writerows(sorted(fn_rows, key=lambda r: (r["module"], -r["capped"], r["function"])))

    L = [f"# argmatch's checks in {run} (step 5)", "",
         f"Generated by stats/argmatch/argmatch_stats.py --run {run}; its docstring defines the terms. Per function: "
         f"{os.path.basename(out)}.functions.csv.", ""]
    L += ["## Caps and matches per module", "", CAPPED, "", AMBIGUOUS, ""]
    L += table(CAPS_HEADER, [caps_row(m, s) for m, s in per_module.items()])
    L += ["", "## Lost labels (not known timing or state)", "",
          "Run 1's labels missing in run 2, by kind and by the first path segments, then every one (at most 40 per "
          "module). A loss in a module's own sends or receives that its capped functions handle suggests the caps "
          "(or argmatch's slowdown); losses elsewhere can come from another module (e.g. a client that didn't run).", ""]
    for m, s in per_module.items():
        if not s["lost"]:  # (none, or no run 1)
            continue
        def area(label):
            p = re.search(r"(?:path|pattern|req\.URL\.Path): ([^,}]*)", label)
            return "/".join(p.group(1).split("/")[:3]) if p else "-"
        by = collections.Counter((k, area(lab)) for k, lab in s["lost"])
        L += [f"**{m}** ({len(s['lost'])}): " + "; ".join(f"{k} {a_} ({n})" for (k, a_), n in by.most_common(8)), ""]
        L += [f"- {k} {lab}" for k, lab in s["lost"][:40]] + ([f"- ... {len(s['lost']) - 40} more"] if len(s["lost"]) > 40
                                                               else []) + [""]
    L += ["", "## Checks' time vs MAXTIME", "", TIME_INTRO.format(within=", ".join(f"{t:g} s" for t in a.within)), ""]
    L += table(time_header(a), [time_row(m, s, a) for m, s in per_module.items()])
    capped = sorted((r for r in fn_rows if r["capped"]), key=lambda r: (-r["sole_evidence_pairs"], -r["capped"]))
    L += ["", "## Where caps are hit: the capped functions", "",
          "Ranked by the evidence pairs only they produced (what the run would lose if their checks found nothing), "
          "then by capped checks. Stopped in: the type the walk was at when it stopped (argmatch since 2026-11-29); "
          "bytes: the types the most bytes were read under in its capped checks (IGNORETYPES candidates); cap: the cap "
          "that stopped most of its capped checks.", ""]
    L += table(["module", "function", "capped / checks", "cap", "stopped in", "args not walked",
                "bytes by type (capped checks)", "evidence pairs (sole)"],
               [[r["module"], r["function"], f"{r['capped']} / {r['checks']}",
                 "maxtime" if r["maxtime"] >= r["maxmem"] else "maxmem", r["stopped_in"] or "-", r["not_walked"] or "-",
                 r["capped_top_types_bytes"] or "-", f"{r['evidence_pairs']} ({r['sole_evidence_pairs']})"]
                for r in capped[:60]])
    found = sorted((r for r in fn_rows if r["needles"] or r["checks_with_matches"]),
                   key=lambda r: (-r["sole_evidence_pairs"], -r["evidence_pairs"], -r["keys"]))
    L += ["", "## Where matches are found: the functions with matches", "",
          "Ranked by the evidence pairs only they produced, then by evidence pairs. Params: the expressions' first "
          "names; holders: the types holding the matched values; depth: the most named types on a match's path "
          "(DEPTH limits it).", ""]
    L += table(["module", "function", "checks with matches / checks", "keys (needles)", "evidence pairs (sole)",
                "params", "holders", "max depth", "capped"],
               [[r["module"], r["function"], f"{r['checks_with_matches']} / {r['checks']}", f"{r['keys']} ({r['needles']})",
                 f"{r['evidence_pairs']} ({r['sole_evidence_pairs']})",
                 r["match_params"] or "-", r["match_holders"] or "-", r["match_max_depth"],
                 r["capped"]] for r in found[:60]])
    L += ["", "## Evidence spread: messages per key, keys per message", "", SPREAD_INTRO, ""]
    L += table(SPREAD_HEADER, [r for m, s in per_module.items() if s["matches"] for r in spread_rows(m, s)]) + [""]
    for m, s in per_module.items():
        if s["matches"]:
            L += spread_histograms(m, s)
    extra = extra_rows(run, per_module)
    if extra:
        L += ["", "## Extra info (evidence_matrix.py --extra-info)", "", EXTRA_INTRO, ""]
        L += table(EXTRA_HEADER, extra) + [""]
    L += ["", "## Types holding much of the config", "",
          f"The types through which one call matched (needles standing for) at least {a.holders_min_share:.0%} of "
          "the module's matched keys (matched in all calls; type rows left out), largest share first: a value holding (nearly) the whole config "
          "matches every value in it, which says nothing about which values its function uses, and is slow to walk "
          "(candidates for module.py's ARGMATCH_ARGS IGNORETYPES; stats/argmatch/CONFIG_HOLDERS.md). Types the same calls "
          "reach the same keys through are one row (a chain of containers). Marked: types in argmatch's IGNORETYPES "
          "(module.py's, and the config roots paramtrack adds; argmatch didn't walk them, so they're here only through "
          "another way in, e.g. a pointer), and unmarshaler types.", ""]
    for m, (total, rows, fn_of, (ign, unm)) in holder_rows.items():
        L += [f"**{m}** ({total} keys; {len(rows)} rows" + (f", the top {a.holders_top}" if len(rows) > a.holders_top
                                                                  else "") + ")", ""]
        if not rows:
            continue
        def name(t):
            return t + (" **(ignored)**" if t.lstrip("*") in ign else " (unmarshaler)" if t.lstrip("*") in unm else "")
        L += table(["types", "most keys in one call", "calls at the min share", "in the functions (calls)"],
                   [["<br>".join(map(name, ts[:8])) + (f"<br>... {len(ts) - 8} more" if len(ts) > 8 else ""),
                     f"{best} ({share:.0%})", len(calls),
                     "; ".join(f"{fn.rsplit('/', 1)[-1]} ({n})"
                               for fn, n in collections.Counter(fn_of.get(c, "?") for c in calls).most_common(3))]
                    for share, best, ts, calls in rows[:a.holders_top]])
        L.append("")
    open(f"{out}.md", "w").write("\n".join(L) + "\n")
    print(f"wrote {out}.md, {out}.functions.csv")


if __name__ == "__main__":
    main()
