# prombench-caddyICingress (prombench, module: the Kubernetes API server)

This file covers the `flags` config source, which is what a skill run sets (MODULE.md).

## The module in the testbed
The module is the cluster's own API server: kind's static pod `kube-apiserver-prombench-control-plane` (namespace
`kube-system`) on the control-plane node of prombench's kind cluster.
- **Where:** the GCE VM `paramtrack-e2e` (zone `us-central1-b`, project `conftamer`):
  `gcloud compute ssh --zone us-central1-b paramtrack-e2e --project conftamer`.
  - The kubectl context is `kind-prombench`.
  - The node is the docker container `prombench-control-plane`: `docker exec` into it for its files and `crictl`.
  - On the VM, the checkouts are under `/home/emily/projects/config_tracing`, except the Kubernetes checkout, which
    is at `/home/emily/go/src/k8s.io/kubernetes`.
- **What paramtrack's testbed does with `--module kube-apiserver`** (`KubeAPIServer` in `testbeds.py`; its docstring
  says how):
  - It builds the API server under argmatch and contexttrack.
  - It runs the static pod with that image, with the fixtures (an OIDC issuer, an authorization webhook, an audit
    webhook backend, an OTLP collector, a KMS plugin; `fixtures.py` here).
  - It runs kind's command, with the flags config's flags in place of kind's flags of the same names
    (`KubeAPIServer.flag_args`).
- **Shipped concrete config:** [shipped-flags.json](shipped-flags.json), `{}`: kind's flags unchanged.
- **Kind's flags** are in kind's manifest, `/etc/kubernetes/manifests/kube-apiserver.yaml` in the node. paramtrack
  saves it as `/etc/kubernetes/paramtrack-original/kube-apiserver.yaml` before its first change.

## What the rest of the testbed relies on
A config that changes these breaks the cluster, and so every module's labels:
- **The files kind's flags name, under `/etc/kubernetes/pki/` in the node:**
  - the serving certificate: `--tls-cert-file`, `--tls-private-key-file`;
  - the CAs: `--client-ca-file`, `--requestheader-client-ca-file`;
  - etcd's client certificate: `--etcd-cafile`, `--etcd-certfile`, `--etcd-keyfile`;
  - the kubelet and front-proxy client certificates;
  - the service account keys: `--service-account-key-file`, `--service-account-signing-key-file`.

  Each new cluster has new certificates, so a config can't carry copies.
- **`--etcd-servers`** (`https://127.0.0.1:2379`, the cluster's etcd) and **`--etcd-prefix`**: the cluster's data.
- **`--service-account-issuer`, `--service-cluster-ip-range`, `--secure-port`, `--advertise-address`:** the pods'
  tokens, the cluster's service IPs, and where the other components reach the API.
- **`--requestheader-*`, `--enable-admission-plugins` and `--allow-privileged` as kind sets them:** the aggregated
  APIs and the testbed's pods depend on them.

## Applying a config
`cc_vm.py` (next to this file) does this section's procedures and the health checks. Copy this whole directory to the
VM and run `python3 cc_vm.py check <config> | restart <config> | health | shipped` there (its docstring has the
details). Its `check` also needs a paramtrack checkout on the VM at the skill's commit, for the shared flag code:
`~/projects/config_tracing/paramtrack` (cloned 2026-11-28; `git pull` it), or `$PARAMTRACK`. `check` was tested on
the VM on 2026-11-28 (kind's 28 flags pass); `restart`, `health` and `shipped` haven't run yet: if one fails, say
how in `result.md`.
- **Checking a candidate:** the API server has no check command. `cc_vm.py check` does the same checks the API server
  does at start, without serving:
  - it builds the flag check program (paramtrack's `flags/`, with `modules/kube-apiserver/flags/`) in the checkout
    and runs it in the node, where kind's files are;
  - the checks are parsing the flags (kind's, with the config's in place of the same names), then the options'
    `Complete` and `Validate`.

  It doesn't open listeners or reach etcd, so a restart is the full check.
- **No reload:** the API server reads its flags only at start, so applying a config is a restart.
  - `cc_vm.py restart` sets the static pod's command to kind's with the config's flags, keeping the image it runs.
  - It removes and rewrites the manifest, and waits until the API serves.
  - If the API doesn't serve within 15 minutes, it puts back the manifest that ran before.
  - SKILL.md's "on reload" doesn't apply.
- **Back to kind's manifest:** `cc_vm.py shipped`.

## Adding files
Prefer flags that need no files. If one does:
- paramtrack installs a config's files (`--config-files flags=<dir>`) at
  `/argmatch-out/kube-apiserver/files/flags/<name>` in the pod, mounted only when instrumented. So refer to them by
  that path, and check the config with `check_labels.py`, not `cc_vm.py` (which doesn't install them).
- For a file standing for one of kind's (a certificate or key), use a symlink to kind's file, as etcd's TESTBED.md
  describes, not a copy.

## Health
After each restart, run `cc_vm.py health`. It checks that the API's `/readyz` is ok, and that no pods have new
restarts or are failing. kube-controller-manager and kube-scheduler may restart once while the API is down (seen on
etcd's restarts, which take the API down too; etcd's TESTBED.md, "Health").

## Message labels (constraint 2)
- **The baseline run** is the testbed's shared one (paramtrack's README, "Use with /concreteconfig", step 1).
- **Timings:** instrumented by `check_labels.py` (run 1: contexttrack only), the API server served about 5 s after
  its start (2026-11-15). A whole check hasn't been timed for this module; etcd's took about 9 minutes, mostly the
  240 s workload.
- **Labels that depend on timing:** the API server's labels vary between runs of the same configs; the other four
  modules' don't. Of seven runs on 2026-11-17 with every module instrumented (none changing the API server's config),
  the API server had 589-618 labels each, 651 in all, and 81 of them in only some runs; Alertmanager, Caddy, Grafana and
  Prometheus lost no label between them but what a config change explains (Alertmanager's first candidate lost its two
  `/hook` labels; its result.md). The runs, all on their shipped configs unless said: B8
  (`/tmp/paramtrack-b8-2026-11-17`, cluster reused), a check with Alertmanager's shipped config
  (`/tmp/paramtrack-chk-am-2026-11-17`, reused), B9 (`/tmp/paramtrack-b9-2026-11-17`, freshly deployed), Alertmanager's
  two skill-run checks (`results/alertmanager/concreteconfig-2026-11-17/work/labels-1` and `labels-2`,
  Alertmanager on its candidate configs, reused), Grafana's skill-run check
  (`results/grafana/concreteconfig-2026-11-17/work/labels-1`, Grafana on its concrete configs, reused) and the
  joint check (`/tmp/paramtrack-full-am-gf-2026-11-17`, Alertmanager and Grafana on theirs, freshly deployed). The 81,
  with the runs that have each: [varying-labels-2026-11-17.txt](varying-labels-2026-11-17.txt) (`scripts/count_labels.py
  --varying` on the seven runs' kube-apiserver events). `scripts/check_labels.py` reads every `varying-labels*.txt`
  here: a missing label listed in one is reported as known timing and doesn't count. A run lacks 2-38 of another's
  labels. They fall into these groups:
  - **403s** on reads, mostly cluster-wide lists (`/api/v1/namespaces`, `nodes`, `pods`, `services`,
    `persistentvolumes`, `/apis/storage.k8s.io/v1/csidrivers`, ...), the controller-manager's lease and a few named
    reads (`extension-apiserver-authentication`, `/apis/events.k8s.io/v1`): which ones a client without permission
    happens to try within the run.
  - **Requests the API server sends itself** to `kube-system`: `limitranges`, `resourcequotas`, and the `kindnet` and
    `kube-proxy` pods.
  - **Controllers' reads and writes by name:** `GET` of named nodes, csinodes, replicasets, statefulsets and daemonsets;
    deployments `GET` and `PUT`; a replicaset status `PUT` answering 409.
  - **Restart artifacts:** pod `DELETE` (the API server's mirror pod) and `pods/exec` answering 400; one run had an
    exec into Caddy's controller answering 500, and one a proxied `/prometheus-meta/-/ready` answering 503 (Prometheus
    still starting).
  - **Fresh cluster only** (B9 and the joint check): a ConfigMap `GET` answering 404 and `POST` answering 201 (the
    testbed creating a ConfigMap the cluster doesn't have yet, e.g. Grafana's plugins and alerting ones) and a pod
    `DELETE` answering 404; B9 also a pod `DELETE` answering 409. A check on a reused cluster never has these, so
    compare it with a baseline from a reused cluster.

  Since 2026-11-22 (six modules, etcd instrumented): [varying-labels-2026-11-22.txt](varying-labels-2026-11-22.txt),
  `count_labels.py --varying` on baseline B10 (`results/runs/2026-11-22-b10`, fresh cluster) and etcd's three
  skill-run checks (`results/etcd/concreteconfig-2026-11-22/work/labels-c1`, `-c2`, `-c4`, the cluster reused), all
  with kube-apiserver on its shipped configs. Beyond the groups above: a `kube-system` ConfigMaps list answering 403,
  a replicaset `PUT`, a lease `GET` answering 504, an exec into Caddy's controller answering 404, and two that only
  B10 had, a pod status `PATCH` answering 404 and a lease `GET` answering 404. Those two aren't fresh-cluster-only:
  the full run `results/runs/2026-11-22-all6` (fresh cluster) lacked the first and had the second, as did
  `2026-11-18-check-all5`. That full run also lacked the API server's `GET`s of the `kindnet` and `kube-proxy`
  service accounts, which every earlier run had; they come with its lookups of those pods (above), which it lacked
  too: [varying-labels-2026-11-22-all6.txt](varying-labels-2026-11-22-all6.txt), picked by hand from `--varying` on
  seven runs, whose other differences are config and testbed changes.

  Since 2026-11-29: the kubelet's list of ConfigMaps in namespace `default`, answered 403 at startup before 200s
  (likely before the node authorizer knows the node's pods), in B10's and `2026-11-28-all6-flags`' 3-chains but not
  `2026-11-29-all6-flags`': [varying-labels-2026-11-29.txt](varying-labels-2026-11-29.txt).
