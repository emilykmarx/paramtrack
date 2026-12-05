#!/bin/bash
# A full run: all six modules on their concrete configs (concreteconfig/), on the
# prombench testbed on the paramtrack-e2e VM. Before a run whose labels are compared, delete the VM's kind cluster
# (kind delete cluster --name prombench) so the testbed deploys a fresh one. Another VM: --vm <name>
# [--vm-project <project>].
#
# Usage: scripts/full_run.sh <out> [more paramtrack.py arguments]
# e.g. scripts/full_run.sh results/runs/2026-11-30-all6-caps > results/runs/2026-11-30-all6-caps/launch.out 2>&1
# To reuse an earlier run's steps 1-4, hard-link them into <out> first (cp -al; paramtrack skips a step whose
# directories exist: README "Running parts of the workflow"). Then scripts/derive.sh <out> for the derived outputs.
set -eu
[ $# -ge 1 ] || { echo "usage: $0 <out> [paramtrack.py arguments]" >&2; exit 2; }
P=$(cd "$(dirname "$0")/.." && pwd)  # (this checkout)
OUT=$(realpath -m "$1"); shift
C=$P/concreteconfig  # (each config's files/ next to it: its --config-files)
cd $P
exec timeout 18000 uv run --with pandas --with matplotlib --with tabulate python paramtrack.py --out "$OUT" \
 --config etcd:config=$C/etcd/config/config.json \
 --config prometheus:config=$C/prometheus/config/config.yaml \
 --config caddy:caddy=$C/caddy/caddy/config.json \
 --config kube-apiserver:authentication=$C/kube-apiserver/authentication/config.json \
 --config kube-apiserver:authorization=$C/kube-apiserver/authorization/config.json \
 --config kube-apiserver:encryption=$C/kube-apiserver/encryption/config.json \
 --config kube-apiserver:audit_policy=$C/kube-apiserver/audit_policy/config.json \
 --config kube-apiserver:tracing=$C/kube-apiserver/tracing/config.json \
 --config kube-apiserver:flags=$C/kube-apiserver/flags/config.json \
 --config alertmanager:config=$C/alertmanager/config/config.yaml \
 --config alertmanager:web=$C/alertmanager/web/config.yaml \
 --config grafana:datasources=$C/grafana/datasources/config.yaml \
 --config grafana:dashboards=$C/grafana/dashboards/config.yaml \
 --config grafana:plugins=$C/grafana/plugins/config.yaml \
 --config grafana:alerting=$C/grafana/alerting/config.yaml \
 --module alertmanager --module caddy --module etcd --module grafana --module kube-apiserver --module prometheus \
 --wait 240 --vm paramtrack-e2e "$@"
