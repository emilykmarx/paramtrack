# prombench

The prombench environment: prombench's kind cluster on the GCE VM, deployed from upstream prometheus/test-infra with
paramtrack's patches, with Caddy's ingress controller in place of ingress-nginx. It's paramtrack's one testbed,
`prombench-caddyICingress` (`NAME` in `../../testbeds.py`); paramtrack's README says which modules it instruments and
how the others run. One subdirectory per module that runs in it, holding the concreteconfig skill's `TESTBED.md` for
that module and the skill's helpers:

| Directory | Module | Deployment | `testbeds.py` class |
|---|---|---|---|
| [prometheus/](prometheus/) | Prometheus | `prometheus-meta` | `PrometheusMeta` |
| [caddy/](caddy/) | Caddy's ingress controller | `caddy-caddy-ingress-controller` (namespace `caddy-system`) | `CaddyController` |
| [etcd/](etcd/) | etcd | kind's static pod `etcd-<node>` (namespace `kube-system`) | `Etcd` |
| [kube-apiserver/](kube-apiserver/) | The Kubernetes API server | kind's static pod `kube-apiserver-<node>` (namespace `kube-system`) | `KubeAPIServer` |
| [alertmanager/](alertmanager/) | Alertmanager | `alertmanager` | `Alertmanager` |
| [grafana/](grafana/) | Grafana | `grafana-core` | `Grafana` |

Shared by all:
- [upstream.py](upstream.py): prepares the patched tree and deploys the cluster. Its docstring says how.
- [patches/](patches/) and [patches-caddy/](patches-caddy/), applied in that order. Each patch's message gives its
  reason. The deployments run upstream's images; `testbeds.py` sets an instrumented module's image for each run.
- [vm_setup.sh](vm_setup.sh): sets up a fresh VM.

**A VM of your own:** in a GCE project with billing and the Compute Engine API on, an Ubuntu VM. Its size is a
guess, not measured: argmatch's memory cap is 16 GB per module, and the images' builds and the packet captures take
tens of GB of disk.

```sh
gcloud services enable compute.googleapis.com --project <project>
gcloud compute instances create paramtrack-e2e --project <project> --zone us-central1-b --machine-type n2-standard-32 \
  --image-family ubuntu-2404-lts-amd64 --image-project ubuntu-os-cloud --boot-disk-size 300GB --boot-disk-type pd-balanced
gcloud compute ssh paramtrack-e2e --project <project> --zone us-central1-b
```

On the VM, run vm_setup.sh's bootstrap (its header), then log out and back in. gcloud logs you in as your local user,
so the VM's checkouts are at the same paths as here (`$HOME/projects/config_tracing`), as `PrombenchVM` needs. Then
point paramtrack at it: `--vm-project <project>` (and `--vm-zone`), or `export PARAMTRACK_VM_PROJECT=<project>`.
Stop the VM between runs (`gcloud compute instances stop`); a stopped VM keeps its kind cluster's container, but
reboots have left clusters broken, so delete it (`kind delete cluster --name prombench`) after a restart.

**Reused or fresh cluster:** a run reuses the cluster it finds, unless there's none or it's another variant's, in
which case it deploys one (`upstream.deploy`). Reusing is quicker; a fresh cluster gives runs the same starting state,
without earlier runs' leftovers (ConfigMaps, mounts, flags), so their labels compare exactly. To start fresh, delete
the cluster on the VM first (`kind delete cluster --name prombench`, about 20 s). On 2026-11-17 the deploy took 4 min
46 s, and a run with all five modules took 13 min with a deploy and 8 min without. Labels only a fresh cluster
produces: `kube-apiserver/TESTBED.md`.

**Labels that depend on timing** (each module's TESTBED.md gives its result): measured with `count_labels.py
--varying` on the runs of all five modules on their shipped configs, through step 3, in `/tmp`:
- 2026-11-16: `paramtrack-baseline-2026-11-16`, `-baseline2-`, `-b3-`, `-b4-`, `-b5-` (with the legacy Go patch, so
  their differences aren't only timing), then `-b6-` and `-b7-` (without it; B6 before the alert was made to always
  fire, 6f2acb87e);
- 2026-11-17: `paramtrack-b8-2026-11-17`, `-chk-am-` (Alertmanager's shipped config given as `--config`; cluster
  reused) and `-b9-` (fresh cluster), the first runs with `testbeds.py`'s reloads (paramtrack's own POSTs to
  Alertmanager's `/-/reload` and Grafana's provisioning reloads).

Across B6-B9, every difference in Alertmanager's, Caddy's, Grafana's and Prometheus' labels follows a testbed change
(B6's missing alert path, B8's added reloads), and B8, chk-am and B9 have identical labels for all four, so none of
their labels is known to depend on timing. kube-apiserver's do, also across runs with modules on concrete configs; and,
since the six-module runs of 2026-11-22, Caddy's storage-clean lease (caddy/TESTBED.md).

**Packet captures** (none by default): `paramtrack.py --pcap` captures packets during run 2 (5-matches), and
`testbeds.py --pcap` during a testbed run (`testbeds.PacketCapture`), in the run's `pcap/`: tcpdump in each kind node's
network namespace (pod-to-pod traffic on a node never reaches the host's `kind` bridge), plus conntrack, `ss` and
cluster snapshots, as conftamer's `contexttrack/debug/pcap_messages.py` reads them. The captures start before the
modules restart, so they see the handshakes of the connections the restarted modules make and accept, and stop just
before the modules' events are copied; the run fails if a tcpdump dropped more than 0.1% of its packets (fewer: a warning). An instrumented module writes the
TLS secrets of each connection it makes or accepts to `tls.keys` (`testbeds.OUTPUTS`; conftamer's
`contexttrack/debug/go-keylog.patch`, applied in its Dockerfile). One end's secrets decrypt a connection, so
instrumenting etcd and kube-apiserver decrypts everything that talks to them; connections between two stock processes
(e.g. the controller manager to a kubelet) stay encrypted. A pod's own loopback isn't captured (it's in the pod's
network namespace).

**After the VM restarts,** Docker may give the kind nodes different IPs, and the API server's manifest keeps the
control plane's old one (`--advertise-address`), so it restarts in a loop and in-cluster clients get "connection
refused" (e.g. Caddy's controller, "not ready 600s after the restart"). Docker assigns IPs in start order, so restart
the nodes with the control plane first: `docker stop prombench-worker prombench-worker2 prombench-worker3
prombench-control-plane`, then `docker start` the control plane, then the workers. It should get `172.18.0.2` back
(`docker inspect`; compare `--advertise-address` in `/etc/kubernetes/manifests/kube-apiserver.yaml` on the node).

The name says `<environment>-<ingress controller>ingress` ("IC": ingress controller). Until 2026-11-15 there was one
testbed per instrumented module: `prombench-caddyICingress-caddyIC` (earlier `prombench-caddy`), the same as this one
with `--module caddy`, and `prombench-nginxingress-prom` (earlier `prombench`), Prometheus behind ingress-nginx, now
removed with the `docker` testbed. paramtrack still reads runs of the first (`testbeds.recorded`).
