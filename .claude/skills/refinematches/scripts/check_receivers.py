#!/usr/bin/env python3
"""Check a refinematches run's receiver names (brief.md, "Details": every receiver must come from the inputs or from
code read or searched in this run; otherwise its basis is `unconfirmed`).

Usage: check_receivers.py <run out dir> --checkout <module checkout> [--transcript <agent .jsonl>] [--db <sqlite>]

For every receiver named in q1_summary.csv, and in q2_answer.csv's `receivers` and `via_store` (writer and reader), it
reports:
- **seen in this run**: one of its names appears, with its package's last path element, in what the run saw: with
  --transcript, the outputs of the agent's tool calls on module code (a Read, Grep or shell command naming the
  checkout or the module cache) or on the inputs (the query programs and helper scripts, the matrices, the baseline's
  lists), not of its own files or scripts; without it, code_search.csv and code_reading.md (weaker: those are the
  agent's own record); plus the evidence database's types and functions (--db, for a full run);
- **declared**: a type or function of that name is declared in the checkout or in a dependency (the module cache
  directories its go.mod requires, or its `replace` targets), which catches invented names.
Names: `pkg.(*Type)` -> Type, `pkg.Type`/`pkg.func` -> the last part; a generic or bracketed name also tries what's
inside the brackets (e.g. `http.HandlerFunc[filters.WithHSTS]` -> HandlerFunc, WithHSTS). Prints the counts by Q1
basis, then each receiver that is unseen or undeclared. A miss can be a false alarm (e.g. a declaration in a form the
pattern doesn't match), so check those by hand."""
import argparse, collections, csv, json, os, re, sqlite3, subprocess

ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
ap.add_argument("out")
ap.add_argument("--checkout", required=True)
ap.add_argument("--transcript")
ap.add_argument("--db")
a = ap.parse_args()
IDENT = re.compile(r"[A-Za-z_]\w*")


def names(receiver):
    """The identifiers to look for, e.g. 'k8s.io/x/pkg.(*Type)' -> {'Type'}."""
    r = receiver.strip()
    inner = re.findall(r"\[([^\]]*)\]", r)
    outer = re.sub(r"\[[^\]]*\]", "", r)
    out = set()
    for part in [outer] + inner:
        ids = IDENT.findall(part.rsplit("/", 1)[-1])
        if ids:
            out.add(ids[-1])
    return out


# Receivers named by the run, with their Q1 basis
basis = collections.defaultdict(set)
for r in csv.DictReader(open(f"{a.out}/q1_summary.csv", newline="")):
    basis[r["receiver"].strip()].add(r.get("basis", "").strip())
for r in csv.DictReader(open(f"{a.out}/q2_answer.csv", newline="")):
    for x in (r.get("receivers") or "").split(";"):
        if x.strip():
            basis[x.strip()]
    v = (r.get("via_store") or "").split(" > ")
    if len(v) == 3:
        basis[v[0].strip()]
        basis[v[2].strip()]

# What the run saw: the outputs of its reads and searches of module code and inputs (not of its own files or scripts)
seen_text = []
out_dir = os.path.abspath(a.out)
inputs = ("query_evidence", "query_key", "parse_matrix", "receivers_by_cell", "/matrices/", "/inputs/")
if a.transcript:
    uses = {}
    for line in open(a.transcript):
        d = json.loads(line)
        m = d.get("message")
        for b in (m.get("content") or [] if isinstance(m, dict) else []):
            if not isinstance(b, dict):
                continue
            if b.get("type") == "tool_use":
                i = b.get("input") or {}
                s_in = " ".join(str(v) for v in i.values())
                own = b["name"] == "Read" and str(i.get("file_path", "")).startswith(out_dir)
                code = a.checkout in s_in or "/go/pkg/mod" in s_in or any(x in s_in for x in inputs)
                uses[b["id"]] = code and not own
            elif b.get("type") == "tool_result" and uses.get(b.get("tool_use_id")):
                c = b.get("content")
                seen_text.append(c if isinstance(c, str) else json.dumps(c))
else:
    for f in ("code_search.csv", "code_reading.md", "module_code_search.csv", "module_code_reading.md"):
        if os.path.exists(f"{a.out}/{f}"):
            seen_text.append(open(f"{a.out}/{f}").read())
if a.db:
    c = sqlite3.connect(f"file:{a.db}?mode=ro", uri=True)
    seen_text += [t for (t,) in c.execute("select types from types")] + [f for (f,) in c.execute("select function from calls")]


def seen(receiver):
    """One of its names appears in a seen output together with its package's last path element (e.g. 'Cacher' with
    'cacher'), so a common name like 'Server' needs its package too."""
    pkg = re.sub(r"\[[^\]]*\]", "", receiver).strip().rsplit("/", 1)[-1].split(".")[0].lstrip("(*")
    return any(any(n in t for n in names(receiver)) and (not pkg or pkg in t) for t in seen_text)


# What's declared in the checkout and its dependencies
dirs = [a.checkout]
gomod = f"{a.checkout}/go.mod"
if os.path.exists(gomod):
    cache = subprocess.run(["go", "env", "GOMODCACHE"], capture_output=True, text=True).stdout.strip() or \
        os.path.expanduser("~/go/pkg/mod")
    esc = lambda p: re.sub(r"[A-Z]", lambda m: "!" + m.group(0).lower(), p)
    text = open(gomod).read()
    for path, ver in re.findall(r"^\s*(?:require\s+)?([\w.\-/]+\.[\w.\-/]+)\s+(v[\w.\-+]+)", text, re.M):
        d = f"{cache}/{esc(path)}@{ver}"
        if os.path.isdir(d):
            dirs.append(d)
    for target in re.findall(r"=>\s*(\.{1,2}/\S+)", text):
        d = os.path.normpath(os.path.join(a.checkout, target))
        if os.path.isdir(d) and not d.startswith(a.checkout + "/"):
            dirs.append(d)
decl_re = r"^(type|func)( \([^)]*\))? [A-Za-z_][A-Za-z0-9_]*|^\s+[A-Za-z_][A-Za-z0-9_]* (struct|interface|func|map|chan|\[|\*|[a-z])"
declared = set()
for d in dirs:
    p = subprocess.run(["grep", "-rhoE", "--include=*.go", decl_re, d], capture_output=True, text=True)
    for line in p.stdout.splitlines():
        m = re.match(r"^(?:type|func)(?: \([^)]*\))? (\w+)|^\s+(\w+) ", line)
        if m:
            declared.add(m.group(1) or m.group(2))

rows = []
for rc, bs in sorted(basis.items()):
    ns = names(rc)
    rows.append((rc, ";".join(sorted({x for b in bs for x in b.split(";") if x})) or "(Q2 only)", seen(rc), bool(ns & declared)))
count = collections.Counter((b, s, d) for _, b, s, d in rows)
print(f"{len(rows)} receivers; searched {len(dirs)} directories for declarations")
print("basis | seen in this run | declared: count")
for (b, s, d), n in sorted(count.items()):
    print(f"  {b} | {'yes' if s else 'NO'} | {'yes' if d else 'NO'}: {n}")
for rc, b, s, d in rows:
    if not (s and d):
        print(f"  {'unseen' if not s else ''}{' ' if not s and not d else ''}{'undeclared' if not d else ''}: {rc} ({b})")
