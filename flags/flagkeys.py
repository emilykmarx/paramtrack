"""Keys for a config source that is a module's command-line flags (module.py's CONFIG_SOURCES entry with "flags": True;
modules/README.md, "Flags"): steps 2 and 4 write their usual outputs from the module's flag table instead of from the
Unmarshaler graph and configkeys.

The flag table (write_table: table.go here, with the module's Go files) is a JSON list, one object per flag, e.g.
    {"name": "lease-reuse-duration-seconds", "flag_set": "etcd", "type": "int64", "default": "60",
     "field": "Options.Etcd.StorageConfig.LeaseManagerConfig.ReuseDurationSeconds", "go_type": "int64",
     "kind": "int64", "holder": "k8s.io/apiserver/pkg/storage/etcd3.LeaseManagerConfig"}
where holder is the struct type whose field the flag sets ("" for a flag bound to a package variable) and kind the
field's Go kind ("[]" before a slice's element kind).

The concrete config is a JSON object, flag name => its value as on the command line (a string, number or bool) or a
list of them (the flag given once per element), e.g. {"etcd-prefix": "/ccfg-registry", "etcd-servers": ["https://a",
"https://b"]}.

Each flag is a full key, in the section of the struct whose field it sets (section()), so a section is the flags that
set fields of one struct. Its value kind, as configkeys names kinds: string (a string
or a slice of them), number, bool, map, or struct (anything else: the value is parsed into a struct, IP, ...: stored
transformed, see transformed_keys)."""

import csv
import glob
import json
import os
import shutil
import subprocess
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
# The flag programs: their shared files here, with the module's Go files in its module.py's FLAG_DIR (README.md)
PROGRAMS = {"table": ["flagsets.go", "table.go"], "check": ["flagsets.go", "check.go"]}

COLUMNS = ["full key", "concrete key", "values", "value kind", "Unmarshaler", "Num Unmarshalers", "Unmarshaler Path",
           "section", "section keys"]
NUMBERS = {"int", "int8", "int16", "int32", "int64", "uint", "uint8", "uint16", "uint32", "uint64", "float32",
           "float64"}


def program_files(flag_dir, program):
    """A flag program's files: the shared ones (PROGRAMS), and the module's in flag_dir, but the other program's main
    (<other>_main.go)"""
    others = {f"{p}_main.go" for p in PROGRAMS if p != program}
    return [f"{HERE}/{f}" for f in PROGRAMS[program]] + sorted(f for f in glob.glob(f"{flag_dir}/*.go")
                                                    if os.path.basename(f) not in others)


def go(module_dir, flag_dir, program, args, timeout=900, build=None):
    """Run a flag program (go run; or, with build, go build it to that path) in the module's checkout. Its files are
    copied into one temporary directory, as go run needs them in one directory; outside the checkout is fine, as long
    as they're named (go run <files>)."""
    with tempfile.TemporaryDirectory() as d:
        files = [shutil.copy(f, d) for f in program_files(flag_dir, program)]
        cmd = ["go", "build", "-o", build] + files if build else ["go", "run"] + files + list(args)
        return subprocess.run(cmd, cwd=module_dir, capture_output=True, text=True, timeout=timeout,
                              env={**os.environ, "CGO_ENABLED": "0"})


def write_table(mod, module_dir, out_path):
    """Write the module's flag table to out_path (the table program, with module.py's FLAG_DIR)"""
    r = go(module_dir, mod.FLAG_DIR, "table", [])
    if r.returncode != 0:
        raise RuntimeError(f"the flag table program failed ({r.returncode}): {r.stderr[-3000:]}")
    with open(out_path, "w") as f:
        f.write(r.stdout)


def load(path):
    return json.load(open(path))


def value_kind(f):
    if f["kind"] == "[]uint8":  # (e.g. a net.IP: parsed into bytes)
        return "struct"
    k = f["kind"].removeprefix("[]")
    if k == "string":
        return "string"
    if k in NUMBERS:
        return "number"
    if k == "bool" and not f["kind"].startswith("[]"):
        return "bool"
    if k == "map":
        return "map"
    return "struct"


def holder(f):
    return f["holder"] or f"{f['flag_set']} flags"


def section(f):
    """The section: the field's parent in the options struct and its type, as a section names its key prefix and its
    Unmarshaler (e.g. "Options.Etcd.StorageConfig.LeaseManagerConfig @ k8s.io/apiserver/pkg/storage/etcd3.LeaseManagerConfig"),
    so two instances of one type (e.g. the audit log's and webhook's buffered.BatchConfig) are separate sections"""
    return f"{f['field'].rpartition('.')[0]} @ {holder(f)}"


def path(f, root):
    return f"{root} => {holder(f)}"


def transformed_keys(table):
    """The flags whose values are stored parsed, not as written (value kind struct: e.g. an IP, a port range)"""
    return sorted(f["name"] for f in table if value_kind(f) == "struct")


def _rows(table, root, values):
    """configkeys csv rows: a full key's row (no concrete key) for each flag not set, a row for both for each one
    set (values: flag => its values)"""
    by_section = {}
    for f in table:
        by_section.setdefault(section(f), []).append(f["name"])
    rows = []
    for f in sorted(table, key=lambda f: f["name"]):
        name = f["name"]
        set_ = name in values
        rows.append([name, name if set_ else "", json.dumps(values[name]) if set_ else "", value_kind(f), holder(f), 1,
                     path(f, root), section(f), "; ".join(sorted(by_section[section(f)]))])
    return rows


def _write(rows, out):
    with open(out, "w", newline="") as fh:
        w = csv.writer(fh, lineterminator="\n")
        w.writerow(COLUMNS)
        w.writerows(rows)


def write_full_keys(table, root, out):
    """Step 2's configkeys_graph.csv: every flag as a full key"""
    _write(_rows(table, root, {}), out)


def config_values(config):
    """Flag => its values as strings, from a concrete config (a list value is the flag given once per element)"""
    def s(v):
        return json.dumps(v) if isinstance(v, bool) else str(v)
    return {k: [s(x) for x in v] if isinstance(v, list) else [s(v)] for k, v in config.items()}


def write_configkeys(table, root, config_path, d):
    """Step 4's outputs in d from the concrete config: configkeys.csv, and, as configkeys --txt-dir --strings-only
    writes them, param_values.txt (the values of string and struct kinds, each once) and param_keys.txt (each such
    value: its flags, comma-separated). Raises ValueError for a flag the table doesn't have."""
    config = json.load(open(config_path))
    names = {f["name"]: f for f in table}
    unknown = sorted(set(config) - set(names))
    if unknown:
        raise ValueError(f"{config_path}: not flags of the module: {', '.join(unknown)}")
    values = config_values(config)
    _write(_rows(table, root, values), f"{d}/configkeys.csv")
    keys = {}  # value => its flags
    for name, vs in sorted(values.items()):
        if value_kind(names[name]) in ("string", "struct"):
            for v in vs:
                keys.setdefault(v, []).append(name)
    with open(f"{d}/param_values.txt", "w") as fh:
        fh.writelines(v.replace("\n", "\\n") + "\n" for v in keys)
    with open(f"{d}/param_keys.txt", "w") as fh:
        fh.writelines(f"{v.replace(chr(10), chr(92) + 'n')}:{','.join(ks)}\n" for v, ks in keys.items())


def write_graph(table, root, out):
    """A stand-in for the Unmarshaler graph, for stats.py (the parts it reads: vertices' names, edges' ends): the
    root, and an edge from it to each holder"""
    holders = sorted({holder(f) for f in table})
    json.dump({"Vertices": [{"Names": [n]} for n in [root] + holders],
               "Edges": [{"Source": root, "Target": h} for h in holders]}, open(out, "w"), indent=1)


if __name__ == "__main__":
    # flagkeys.py table <module> <out>: write the module's flag table (e.g. to refresh a module's copy)
    import sys
    sys.path.insert(0, os.path.dirname(HERE))
    import modules
    if len(sys.argv) != 4 or sys.argv[1] != "table":
        sys.exit("usage: flagkeys.py table <module> <out>")
    m = modules.load(sys.argv[2])
    write_table(m, m.MODULE_DIR, sys.argv[3])
    print(f"wrote {sys.argv[3]}")
