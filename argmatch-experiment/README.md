# argmatch experiments

Experiments on argmatch's settings, run outside paramtrack's full workflow. (To merge eventually with
dump_ancestors' `argmatch/experiment/`, which compares build args on prometheus-meta in the cluster.)

## Caps, per module, standalone ([caps.py](caps.py), [vm_caps.py](vm_caps.py))

**Question:** can a module's MAXTIME/MAXMEM (module.py's `ARGMATCH_ARGS`) be raised, and how much evidence does it
buy? A full run takes ~1.5 h. Here each module runs alone in docker on the VM, so one setting takes ~5-10 min.

**How:** for each module, `caps.py` does the following:

1. It builds the image as step 5 would, through `testbeds.py`'s `Component.build`. The inputs come from an earlier
   run's steps 1-4 (`--from`):
   - the concrete configs and stack log;
   - the match file, from `Workflow.matchfile`;
   - the argmatch args, from `Workflow.argmatch_args`.
2. It runs the image once per `--setting`. The caps are argmatch run-time settings, so each setting only sets
   `ARGMATCH_*` environment variables; nothing is rebuilt.
3. It compares the settings with `stats/argmatch/argmatch_stats.py` (several `--run`), and with each run's health:
   readiness, reloads, the module's own measures, and its log's errors.

caps.py's docstring has the usage and output layout. Per module, vm_caps.py's classes say what stands in for the
testbed:
- the container's env, args and volumes come from the cluster's deployment, read only;
- its workload stands in for the testbed's.

**Limits:** none of the testbed's cross-module traffic. A module's servers in the cluster aren't there, e.g.
Grafana's datasources, so those requests fail fast. So these runs measure what a check costs inside the module, and
whether the module still works on time. They don't measure lost labels in the testbed; the full run stays the final
check.

**Harnesses so far:** alertmanager, grafana. Still to write: etcd, kube-apiserver and Caddy, which need a Kubernetes
API server or etcd next to them. Prometheus isn't capped.

Rerun, e.g. (`--skip-vm` redoes only the layout and stats):

```sh
uv run --with pandas --with pyyaml --with matplotlib --with tabulate --with numpy python argmatch-experiment/caps.py \
  --from results/runs/2026-11-29-all6-flags --out argmatch-experiment/runs/<name> --module grafana \
  --setting t0.3s:MAXTIME=0.3s --setting t1s:MAXTIME=1s --setting none:MAXTIME=0
```

## Caps, all modules in the testbed, one VM per setting ([caps_vms.py](caps_vms.py))

The standalone runs above measure one module at a time and need a harness per module; etcd, kube-apiserver and Caddy
depend on the cluster. This runs the real testbed instead: one paramtrack step-5 testbed run per setting, all in
parallel, each on its own copy of paramtrack-e2e (VMs made from a machine image of it). The caps are set at the
restart through `testbeds.py`'s `argmatch_env` (`ARGMATCH_*` environment variables), so there's one build per VM
and no rebuild per setting. Each setting's run has paramtrack's layout, with run 1 and step 4 linked from `--from`,
so `argmatch_stats.py` compares the settings, including lost labels. caps_vms.py's docstring has the usage.

Making the VMs (project conftamer, zone us-central1-b), and deleting them afterwards:

```sh
gcloud compute machine-images create paramtrack-e2e-capexp-<date> --source-instance paramtrack-e2e --source-instance-zone us-central1-b
gcloud compute instances create paramtrack-e2e-cap1 ... --zone us-central1-b --source-machine-image paramtrack-e2e-capexp-<date>
gcloud compute instances delete paramtrack-e2e-cap1 ... --zone us-central1-b
```

Each run deletes its VM's kind cluster first, and the testbed deploys a fresh one (~5 min; `--keep-cluster` to
reuse it). A copy's cluster comes up broken (node IPs reshuffled, pods Unknown, cluster DNS failing): rounds 1-4 of
2026-11-30 ran on patched copies and lost the loadgen's traffic.

Results, as they come in: [RESULTS.md](RESULTS.md). Run outputs go under `runs/`, which isn't tracked.
