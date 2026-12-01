#!/usr/bin/env python3
"""argmatch's caps, all modules at once, in the testbed (README.md): one testbed run per setting, in parallel, each on
its own VM (copies of paramtrack-e2e, made from a machine image), as a paramtrack run's step 5 (run 2) would run them
from an earlier run's steps 1-4, with the setting's argmatch run-time settings (testbeds.py's argmatch_env: ARGMATCH_*
environment variables at the restart, no rebuild) for the capped modules. Then compares the settings with
stats/argmatch/argmatch_stats.py.

E.g.
  uv run --with pandas --with pyyaml --with matplotlib --with tabulate --with numpy python argmatch-experiment/caps_vms.py \\
    --from results/runs/2026-11-29-all6-flags --out argmatch-experiment/runs/2026-11-30-vms \\
    --setting now@paramtrack-e2e --setting t1s@paramtrack-e2e-cap1:MAXTIME=1s ...

Each --setting LABEL@VM[:KEY=VALUE,...] (a VALUE may contain commas, e.g. IGNORETYPES's) runs on VM, with ARGMATCH_KEY=VALUE for each capped module: those whose build
args (paramtrack's Workflow.argmatch_args) have a MAXTIME, unless --env-module names them (Prometheus has none: it
keeps its build's). A setting with no KEY=VALUE runs the build's settings (module.py's caps).

Output, in --out, one paramtrack-shaped run per setting (argmatch_stats.py's input), <setting>/:
- testbed/5-matches/: the testbed run's files (testbed.log, pod logs, build logs), and testbed.json (argmatch_args:
  each module's build args with the setting's over them);
- <module>/5-matches/: the module's outputs (testbeds.OUTPUTS), lost_labels.txt (paramtrack's lost_labels), its
  matchfile.txt;
- <module>/3-chains/events.jsonl and <module>/<root>/4-configkeys: hard links to --from's (its run 1 and step 4);
and argmatch_stats.md (the settings compared), argmatch_stats.<setting>.md, argmatch_stats.functions.csv.
--skip-vm redoes only the layout and the stats from what the VMs wrote."""

import argparse
import concurrent.futures
import glob
import json
import os
import re
import shutil
import subprocess
import sys
import traceback

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from caps import REPO, build_spec, link_tree  # noqa: E402
import paramtrack  # noqa: E402
import testbeds  # noqa: E402
import modules as module_settings  # noqa: E402
from common import say  # noqa: E402


def capped(spec):
    return (spec["argmatch_args"].get("MAXTIME") or "0") != "0"


def run_setting(a, label, vm, env, specs):
    tb = f"{a.out}/{label}/testbed/5-matches"
    os.makedirs(tb, exist_ok=True)
    mods = {n: {**s, "argmatch_env": env if n in a.env_module else {}} for n, s in specs.items()}
    settings = {"testbed": testbeds.NAME, "modules": sorted(specs), "shipped": [], "wait": a.wait, "vm": vm,
                "argmatch_args": {n: {**s["argmatch_args"], **m["argmatch_env"]} for n, (s, m) in
                                  ((n, (specs[n], mods[n])) for n in specs)},
                "argmatch_env": {n: m["argmatch_env"] for n, m in mods.items()}}
    json.dump(settings, open(f"{tb}/testbed.json", "w"), indent=2)
    say(f"{label}: testbed run on {vm} ({', '.join(f'{k}={v}' for k, v in env.items()) or 'the build settings'})")
    vmrun = testbeds.PrombenchVM(wait=a.wait, vm=vm)
    if not a.keep_cluster:
        # A fresh cluster, which the testbed deploys (~5 min): a reused one, above all on a VM copy or after a reboot,
        # costs more than that (2026-11-30: broken node IPs, Unknown pods, cluster DNS failing for the loadgen)
        vmrun.ssh(f"kind delete cluster --name {testbeds.upstream.CLUSTER}", timeout=600)
    vmrun.run(tb, mods)
    say(f"{label}: done")


def lay_out(a, label, specs):
    """As paramtrack's Workflow.matches after the testbed run: each module's outputs to <setting>/<module>/5-matches,
    and its lost labels; plus --from's run 1 and step 4 (hard links), for argmatch_stats.py"""
    run_dir, tb = f"{a.out}/{label}", f"{a.out}/{label}/testbed/5-matches"
    for name in specs:
        d = f"{run_dir}/{name}/5-matches"
        os.makedirs(d, exist_ok=True)
        m = paramtrack.Module(module_settings.load(name), run_dir)
        paramtrack.Workflow.module_outputs(paramtrack.Workflow, tb, m, d)
        shutil.copy(f"{a.out}/inputs/{name}/matchfile.txt", f"{d}/matchfile.txt")
        for root in glob.glob(f"{a.src}/{name}/*/4-configkeys"):
            link_tree(root, f"{run_dir}/{name}/{os.path.basename(os.path.dirname(root))}/4-configkeys")
        if not os.path.exists(f"{run_dir}/{name}/3-chains/events.jsonl"):
            os.makedirs(f"{run_dir}/{name}/3-chains", exist_ok=True)
            os.link(f"{a.src}/{name}/3-chains/events.jsonl", f"{run_dir}/{name}/3-chains/events.jsonl")
        if os.path.exists(f"{d}/events.jsonl") and os.path.getsize(f"{d}/events.jsonl"):
            paramtrack.Workflow.lost_labels(m, d)
        # (Compressed, as kept runs' are (results/runs/RUNS.md; argmatch_stats.py reads the .zst): a setting's
        # matches.csv files are ~25 GB, kube-apiserver's ~18 GB; five settings filled the disk on 2026-11-30)
        if os.path.exists(f"{d}/matches.csv") and os.path.getsize(f"{d}/matches.csv") > 100_000_000:
            subprocess.run(["zstd", "-q", "-T0", "-3", "--rm", f"{d}/matches.csv"], check=True, timeout=3600)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--from", dest="src", required=True, help="a paramtrack run through step 4 (its steps 1-4 are used)")
    ap.add_argument("--out", required=True)
    ap.add_argument("--module", action="append", help="default: every module --from has step 4 for")
    ap.add_argument("--env-module", action="append", help="the modules the settings apply to (default: the capped)")
    ap.add_argument("--setting", action="append", required=True, metavar="LABEL@VM[:KEY=VALUE,...]")
    ap.add_argument("--wait", type=int, default=240, help="seconds of workload (testbeds.py's --wait)")
    ap.add_argument("--skip-vm", action="store_true", help="only lay out what the VMs wrote and redo the stats")
    ap.add_argument("--keep-cluster", action="store_true",
                    help="reuse each VM's running cluster (only for quick checks: by default each run deletes it, "
                         "and the testbed deploys a fresh one)")
    a = ap.parse_args()
    a.src, a.out = os.path.abspath(a.src), os.path.abspath(a.out)
    names = a.module or sorted({p.split("/")[-3] for p in glob.glob(f"{a.src}/*/*/4-configkeys")})
    specs = {n: build_spec(a.src, n, f"{a.out}/inputs/{n}") for n in names}
    a.env_module = a.env_module or [n for n, s in specs.items() if capped(s)]
    settings = []
    for s in a.setting:
        head, _, kvs = s.partition(":")
        label, _, vm = head.partition("@")
        settings.append((label, vm, dict(kv.split("=", 1) for kv in re.split(r",(?=[A-Z]+=)", kvs) if kv)))
    say(f"modules: {', '.join(names)}; settings apply to: {', '.join(a.env_module)}")
    failed = []
    if not a.skip_vm:
        with concurrent.futures.ThreadPoolExecutor(len(settings)) as ex:
            futures = {ex.submit(run_setting, a, label, vm, env, specs): label for label, vm, env in settings}
            for f in concurrent.futures.as_completed(futures):
                if f.exception():
                    say(f"{futures[f]}: FAILED: {f.exception()}")
                    traceback.print_exception(f.exception())
                    failed.append(futures[f])
    # (A run that failed after the capture, e.g. a failed reload, still has every module's outputs: compared too)
    done = [label for label, _, _ in settings if all(
        os.path.getsize(p) if os.path.exists(p := f"{a.out}/{label}/testbed/5-matches/{n}/events.jsonl") else
        os.path.exists(f"{a.out}/{label}/{n}/5-matches/events.jsonl") for n in specs)]
    say(f"compared: {', '.join(done)}; failed: {', '.join(failed) or 'none'}")
    for label in done:
        lay_out(a, label, specs)
    if not done:
        sys.exit(f"no setting has outputs to compare; failed: {', '.join(failed)}")
    cmd = [sys.executable, f"{REPO}/stats/argmatch/argmatch_stats.py", "--out", f"{a.out}/argmatch_stats"]
    for label in done:
        cmd += ["--run", f"{a.out}/{label}"]
    subprocess.run(cmd, check=True, timeout=14400)
    if failed:
        sys.exit(f"failed: {', '.join(failed)}")


if __name__ == "__main__":
    main()
