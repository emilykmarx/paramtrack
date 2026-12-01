#!/usr/bin/env python3
"""argmatch's caps, per module, from standalone runs (README.md): builds each module's instrumented image as a
paramtrack run's step 5 would (from an earlier run's steps 1-4), runs it standalone in docker on the VM once per
setting of argmatch's run-time caps, and compares the settings with stats/argmatch/argmatch_stats.py.

E.g.
  uv run --with pandas --with pyyaml --with matplotlib --with tabulate --with numpy python argmatch-experiment/caps.py \\
    --from results/runs/2026-11-29-all6-flags --out argmatch-experiment/runs/2026-11-30-am-grafana \\
    --module grafana --module alertmanager \\
    --setting t0.3s:MAXTIME=0.3s --setting t1s:MAXTIME=1s --setting t3s:MAXTIME=3s --setting none:MAXTIME=0

Each --setting LABEL:KEY=VALUE[,KEY=VALUE...] is a set of argmatch's ARGMATCH_* environment variables over the
build's settings (paramtrack's: module.py's ARGMATCH_ARGS, Workflow.argmatch_args); LABEL names its runs. A first
setting, nosearch (MAXTIME=1ns: every check stops at its first read), is added unless --no-baseline: the module
without argmatch's search, as run 1 is to run 2 (its events are the other settings' "run 1" for lost labels).

Output, in --out:
- inputs/<module>/matchfile.txt: the match file (paramtrack's Workflow.matchfile);
- vm/: the VM run's own files (testbed.log, the builds' logs);
- <setting>/: one paramtrack-shaped run per setting (argmatch_stats.py's input): <module>/5-matches (the standalone
  run's outputs), <module>/<root>/4-configkeys (hard links to --from's), <module>/3-chains/events.jsonl (nosearch's),
  testbed/5-matches/ (testbed.json; <module>/pod.log, health.json, the workload's logs);
- argmatch_stats.md (the settings compared), argmatch_stats.<setting>.md, argmatch_stats.functions.csv;
- health.md: each standalone run's health (vm_caps.py's Standalone.health), per module and setting.
--skip-vm redoes only the layout and the stats from vm/ (e.g. after changing argmatch_stats.py)."""

import argparse
import glob
import json
import os
import re
import shutil
import subprocess
import sys

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO)
import modules  # noqa: E402
import paramtrack  # noqa: E402
import testbeds  # noqa: E402
from common import say  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
BASELINE = ("nosearch", {"MAXTIME": "1ns"})
READY_WITHIN = 1200  # (vm_caps.py's)


def build_spec(src, name, inputs):
    """The module's step-5 testbed spec, as paramtrack's Workflow.matches makes it, from the run src's steps 1-4:
    configs and files (step 2's copies), argmatch_args, stacklog (step 3's), matchfile (written in inputs)"""
    m = paramtrack.Module(modules.load(name), src)
    for d in sorted(glob.glob(f"{src}/{name}/*/4-configkeys")):
        root = os.path.basename(os.path.dirname(d))
        m.targets.append(paramtrack.Target(m, root, None, None, None, None, None, None))
    if not m.targets:
        sys.exit(f"{src}: no step 4 for {name}")
    wf = paramtrack.Workflow(argparse.Namespace(out=src), [m])
    os.makedirs(inputs, exist_ok=True)
    return {**wf.testbed_config(m), "stacklog": m.file("3-chains", "stacklog.txt"),
            "matchfile": paramtrack.Workflow.matchfile(m, inputs)}


class CapsVM(testbeds.PrombenchVM):
    """PrombenchVM, running vm_caps.py with the experiment's settings in place of testbeds.py, in its own directory"""

    REMOTE = "/tmp/argmatch-experiment"

    def __init__(self, exp, wait, vm):
        super().__init__(wait=wait, vm=vm)
        self.exp = exp

    def run(self, out_dir, modules):
        # The inputs' digest (which a rerun of the same inputs reattaches by) covers this experiment's files too
        digest = testbeds._inputs_digest
        extra = {"argmatch-experiment/vm_caps.py": f"{HERE}/vm_caps.py", "experiment.json": self.exp}
        testbeds._inputs_digest = lambda inputs, dirs, args: digest({**inputs, **extra}, dirs, args)
        try:
            super().run(out_dir, modules)
        finally:
            testbeds._inputs_digest = digest

    def copy_inputs(self, inputs, dirs, digest):
        super().copy_inputs({**inputs, "argmatch-experiment/vm_caps.py": f"{HERE}/vm_caps.py",
                             "experiment.json": self.exp}, dirs, digest)

    def start_and_fetch(self, out_dir, modules, args):
        assert args[:2] == ["python3", "testbeds.py"], args
        super().start_and_fetch(out_dir, modules, ["python3", "argmatch-experiment/vm_caps.py", "--experiment",
                                                   "experiment.json", *args[2:]])


def link_tree(src, dst):
    """dst as a copy of the directory src, its files hard links"""
    if not os.path.exists(dst):
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        subprocess.run(["cp", "-al", src, dst], check=True)


def lay_out(a, labels):
    """Each setting's run, from vm/<setting>, as --out/<setting> (README.md's layout)"""
    for label in labels:
        if not os.path.isdir(f"{a.out}/vm/{label}"):
            say(f"{label}: no VM output (vm/{label})")
            continue
        run_dir = f"{a.out}/{label}"
        if not os.path.exists(run_dir):
            shutil.copytree(f"{a.out}/vm/{label}", run_dir, copy_function=os.link)
        for name in a.module:
            for d in glob.glob(f"{a.src}/{name}/*/4-configkeys"):
                link_tree(d, f"{run_dir}/{name}/{os.path.basename(os.path.dirname(d))}/4-configkeys")
            if os.path.isdir(f"{run_dir}/{name}/5-matches"):
                shutil.copy(f"{a.out}/inputs/{name}/matchfile.txt", f"{run_dir}/{name}/5-matches/matchfile.txt")
            base = f"{a.out}/{BASELINE[0]}/{name}/5-matches/events.jsonl"
            if label != BASELINE[0] and os.path.exists(base) and not os.path.exists(f"{run_dir}/{name}/3-chains"):
                os.makedirs(f"{run_dir}/{name}/3-chains")
                os.link(base, f"{run_dir}/{name}/3-chains/events.jsonl")


def health_md(a, labels):
    """health.md: each run's health.json, one table per module"""
    L = ["# Standalone runs' health", "",
         f"From {os.path.relpath(a.out, REPO)}/<setting>/testbed/5-matches/<module>/health.json (vm_caps.py: "
         "Standalone.health and the module's measure). ready_s: seconds from docker run to ready.", ""]
    for name in a.module:
        rows = []
        for label in labels:
            p = f"{a.out}/{label}/testbed/5-matches/{name}/health.json"
            if os.path.exists(p):
                rows.append((label, json.load(open(p))))
        if not rows:
            continue
        keys = list(dict.fromkeys(k for _, h in rows for k in h if k not in ("setting",)))
        L += [f"## {name}", "", "| setting | " + " | ".join(keys) + " |", "|---|" + "---|" * len(keys)]
        for label, h in rows:
            L.append(f"| {label} | " + " | ".join(json.dumps(h.get(k), sort_keys=True).replace("|", "\\|")
                                                  if not isinstance(h.get(k), (str, int, float)) else str(h.get(k))
                                                  for k in keys) + " |")
        L.append("")
    open(f"{a.out}/health.md", "w").write("\n".join(L) + "\n")
    say(f"wrote {a.out}/health.md")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--from", dest="src", required=True, help="a paramtrack run through step 4 (its steps 1-4 are used)")
    ap.add_argument("--out", required=True)
    ap.add_argument("--module", action="append", required=True)
    ap.add_argument("--setting", action="append", default=[], metavar="LABEL:KEY=VALUE[,KEY=VALUE...]")
    ap.add_argument("--no-baseline", action="store_true", help=f"don't add the {BASELINE[0]} setting")
    ap.add_argument("--wait", type=int, default=240, help="seconds of workload per run, after the module is ready")
    ap.add_argument("--vm", default="paramtrack-e2e")
    ap.add_argument("--skip-vm", action="store_true", help="only lay out vm/'s outputs and redo the stats")
    a = ap.parse_args()
    a.src, a.out = os.path.abspath(a.src), os.path.abspath(a.out)
    settings = {} if a.no_baseline else {BASELINE[0]: BASELINE[1]}
    for s in a.setting:
        label, _, kvs = s.partition(":")
        settings[label] = dict(kv.split("=", 1) for kv in re.split(r",(?=[A-Z]+=)", kvs) if kv)
    os.makedirs(a.out, exist_ok=True)
    if not a.skip_vm:
        specs = {name: build_spec(a.src, name, f"{a.out}/inputs/{name}") for name in a.module}
        exp = f"{a.out}/inputs/experiment.json"
        json.dump({"settings": settings, "wait": a.wait}, open(exp, "w"), indent=2)
        # (PrombenchVM's time limit grows with its wait: make it cover every standalone run)
        limit_wait = len(settings) * len(a.module) * (READY_WITHIN + a.wait + 180)
        os.makedirs(f"{a.out}/vm", exist_ok=True)
        try:
            CapsVM(exp, limit_wait, a.vm).run(f"{a.out}/vm", specs)
        except RuntimeError as e:  # (e.g. a module not ready at some setting: a result too; its health.json says)
            say(f"the VM run failed: {e}; laying out what it wrote")
    lay_out(a, list(settings))
    runs = [f"{a.out}/{label}" for label in settings if os.path.isdir(f"{a.out}/{label}")]
    cmd = [sys.executable, f"{REPO}/stats/argmatch/argmatch_stats.py", "--out", f"{a.out}/argmatch_stats"]
    for r in runs:
        cmd += ["--run", r]
    for name in a.module:
        cmd += ["--module", name]
    subprocess.run(cmd, check=True, timeout=7200)
    health_md(a, list(settings))


if __name__ == "__main__":
    main()
