"""Paths and helpers shared by paramtrack's modules."""

import os
import shlex
import subprocess
import time

# Where the other checkouts are: the one place paramtrack, stats/ and the skills name them (paramtrack moved out of
# golang.org-x-tools on 2026-11-18; gopls conftamer and configkeys stayed there)
CT = os.path.expanduser("~/projects/config_tracing")
REPO = os.path.dirname(os.path.abspath(__file__))  # this repo (paramtrack)
GOPLS = f"{CT}/golang.org-x-tools/gopls"
QUERYGRAPH = f"{GOPLS}/internal/cmd/conftamer/querygraph"
CONFIGKEYS = f"{QUERYGRAPH}/configkeys"
STATS = f"{REPO}/stats"
ARGMATCH_LABELS = f"{CT}/dump_ancestors/argmatch-labels"

# The User-Agent prefix the testbed's workload tags its requests with, "paramtrack-testbed/<job>" (testbed_agent), so
# that the messages' peers name what the workload was doing (stats/messages/unmatched_messages.py's Peers; the patched
# net/http logs a server-side request's user_agent)
TESTBED_AGENT = "paramtrack-testbed/"


def testbed_agent(job):
    """The User-Agent of the testbed workload's job: dashboard-viewer, config-reload or jwt-workload"""
    return TESTBED_AGENT + job


def source_version(path):
    """The git version of a source checkout: {"describe": its nearest tag and how far past it (git describe --tags
    --always --dirty, e.g. v3.2.1-18-g52c2a0417-dirty), "commit": its full commit}; None if it isn't a git checkout"""
    def git(*args):
        p = subprocess.run(["git", "-C", path, *args], capture_output=True, text=True, timeout=60)
        return p.stdout.strip() if p.returncode == 0 else None
    commit = git("rev-parse", "HEAD")
    return {"describe": git("describe", "--tags", "--always", "--dirty"), "commit": commit} if commit else None


# The checkouts the workflow's tools come from (paramtrack's README, "Programs" and "Skills"): this repo (paramtrack,
# stats.py and the skills); golang.org-x-tools (gopls conftamer, configkeys); dump_ancestors (argmatch and
# argmatch-labels: join.py, events_to_stacklog.py); conftamer (contexttrack's patches). The last three are at the same
# paths on the VM, where each instrumented image copies parts of them (the Dockerfiles); the VM gets this repo's files
# copied in (testbeds.PrombenchVM), so there REPO is not a checkout
CHECKOUTS = {"paramtrack": REPO, "golang.org-x-tools": f"{CT}/golang.org-x-tools",
             "dump_ancestors": f"{CT}/dump_ancestors", "conftamer": f"{CT}/conftamer"}


# What a step or skill run ran from, as each records it (write_versions): on this machine, and on the VM, where a
# testbed step builds the instrumented images
# A type row of argmatch's matches.csv (argmatch's README, "Unmarshaler types"; settings.UnmarshalerPrefix): its
# needle column is this prefix, the type of a config value argmatch found a match in, " @ " and that match's needle,
# e.g. "argmatch-unmarshaler:github.com/prometheus/common/config.TLSConfig @ ccfg-remote-write-tls-config-server-name".
# Step 7 expands it into the config keys under the type where the needle's key is (stats/stats.py type_row_keys); the
# match file paramtrack gives argmatch names the types with the same prefix (Workflow.matchfile).
UNMARSHALER_PREFIX = "argmatch-unmarshaler:"
# A match file line naming a needle that can't locate a value of a type (argmatch's README, "Unmarshaler types"):
# this prefix, the type, " @ " and the needle, e.g. "argmatch-ambiguous:github.com/prometheus/common/config.TLSConfig @
# /var/run/secrets/kubernetes.io/serviceaccount/ca.crt" (the CA file of 4 tls_config sections). argmatch goes on
# walking a value of the type past a match of it (Workflow.matchfile writes them: stats.TypeRows.places).
AMBIGUOUS_PREFIX = "argmatch-ambiguous:"


def type_row(needle):
    """A type row's (type, needle) (UNMARSHALER_PREFIX); None for a needle that's a value"""
    if not needle.startswith(UNMARSHALER_PREFIX):
        return None
    t, _, n = needle[len(UNMARSHALER_PREFIX):].partition(" @ ")
    return t, n


def go_type_name(node, go_module):
    """A type as Go names it (package path, ".", name), from its name in the unmarshaler graph, which shortens the
    module's own types to the part after its module path go_module: "/config.Config" for Prometheus'
    github.com/prometheus/prometheus/config.Config, and "-aws-sdk/pkg/awsds.AWSDatasourceSettings" for Grafana's
    github.com/grafana/grafana-aws-sdk/pkg/awsds.AWSDatasourceSettings. None for a node that isn't a type (e.g. a
    flags root's "generic flags")."""
    if " " in node or "." not in node:
        return None
    return go_module + node if node[0] in "/-" else node


LOCAL_VERSIONS = "local_build_versions.json"
VM_VERSIONS = "VM_build_versions.json"


def versions(modules=None):
    """{name: {"path", "describe", "commit"}} for CHECKOUTS and each module's checkout ({module name: path}, as
    "module <name>"); describe ends in -dirty if the checkout had uncommitted changes"""
    paths = {**CHECKOUTS, **{f"module {m}": p for m, p in (modules or {}).items()}}
    return {name: {"path": path, **(source_version(path) or {"commit": None})} for name, path in paths.items()}


def write_versions(path, modules=None):
    """Writes versions(modules) to path (LOCAL_VERSIONS or VM_VERSIONS), as JSON, with the time and machine"""
    import json
    import socket
    with open(path, "w") as f:
        json.dump({"time": time.strftime("%Y-%m-%d %H:%M:%S %z"), "host": socket.gethostname(),
                   "checkouts": versions(modules)}, f, indent=2)


def open_text(path, newline=None):
    """Opens path for reading as text, or path.zst if only that exists, through the zstd binary. Runs kept in
    results/ have their largest files zstd-compressed (results/runs/RUNS.md)"""
    if not os.path.exists(path) and os.path.exists(path + ".zst"):
        import io
        p = subprocess.Popen(["zstd", "-dcq", path + ".zst"], stdout=subprocess.PIPE)
        return io.TextIOWrapper(p.stdout, newline=newline)
    return open(path, newline=newline)


def say(msg):
    print(f"{time.strftime('%H:%M:%S')} {msg}", flush=True)


# File each command run is appended to (log_command), if set: paramtrack sets it to each step's commands.log
COMMANDS_LOG = None


def log_command(cmd, cwd=None):
    """Appends cmd, shell-quoted, with the time and its working directory, to COMMANDS_LOG"""
    if COMMANDS_LOG:
        with open(COMMANDS_LOG, "a") as f:
            f.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} (in {cwd or os.getcwd()}) {shlex.join(cmd)}\n")


def popen(cmd, **kwargs):
    """subprocess.Popen, logging the command"""
    log_command(cmd, kwargs.get("cwd"))
    return subprocess.Popen(cmd, **kwargs)


def run(cmd, cwd=None, log=None, timeout=600, env=None):
    """Runs cmd, writing its output to log (if given), and raises with the log's tail if it fails or times out."""
    log_command(cmd, cwd)
    out = open(log, "w") if log else subprocess.PIPE
    try:
        p = subprocess.run(cmd, cwd=cwd, stdout=out, stderr=subprocess.STDOUT, timeout=timeout, text=True,
                           env={**os.environ, **(env or {})})
    except subprocess.TimeoutExpired:
        raise RuntimeError(f"timed out after {timeout}s: {' '.join(cmd)}" + (f"; see {log}" if log else ""))
    finally:
        if log:
            out.close()
    if p.returncode != 0:
        tail = "".join(open(log).readlines()[-20:]) if log else p.stdout[-3000:]
        raise RuntimeError(f"exit {p.returncode}: {' '.join(cmd)}\n{tail}" + (f"(see {log})" if log else ""))
    return p.stdout if not log else None
