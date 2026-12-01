#!/bin/bash
# A full run: all six modules on their concrete configs (the configs of results/runs/RUNS.md's full runs), on the
# prombench testbed on the paramtrack-e2e VM. Before a run whose labels are compared, delete the VM's kind cluster
# (kind delete cluster --name prombench) so the testbed deploys a fresh one.
#
# Usage: scripts/full_run.sh <out> [more paramtrack.py arguments]
# e.g. scripts/full_run.sh results/runs/2026-11-30-all6-caps > results/runs/2026-11-30-all6-caps/launch.out 2>&1
# To reuse an earlier run's steps 1-4, hard-link them into <out> first (cp -al; paramtrack skips a step whose
# directories exist: README "Running parts of the workflow"). Then scripts/derive.sh <out> for the derived outputs.
set -eu
[ $# -ge 1 ] || { echo "usage: $0 <out> [paramtrack.py arguments]" >&2; exit 2; }
P=/home/emily/projects/config_tracing/paramtrack
OUT=$(realpath -m "$1"); shift
R=$P/results
cd $P
exec timeout 18000 uv run --with pandas --with matplotlib --with tabulate python paramtrack.py --out "$OUT" \
 --config etcd:config=$R/etcd/concreteconfig-2026-11-22/config/config.json \
 --config prometheus:config=$R/prom/concreteconfig-2026-11-08/config.yaml \
 --config caddy:caddy=$R/caddy/concreteconfig-2026-11-21/config.json \
 --config kube-apiserver:authentication=$R/k8s_apiserver/handwritten-fixtures-2026-11-15/authentication.json \
 --config kube-apiserver:authorization=$R/k8s_apiserver/handwritten-fixtures-2026-11-15/authorization.json \
 --config kube-apiserver:encryption=$R/k8s_apiserver/handwritten-fixtures-2026-11-15/encryption.json \
 --config kube-apiserver:audit_policy=$R/k8s_apiserver/handwritten-fixtures-2026-11-15/audit_policy.json \
 --config kube-apiserver:tracing=$R/k8s_apiserver/handwritten-fixtures-2026-11-15/tracing.json \
 --config alertmanager:config=$R/alertmanager/concreteconfig-2026-11-17/config/config.yaml \
 --config alertmanager:web=$R/alertmanager/concreteconfig-2026-11-17/web/config.yaml \
 --config grafana:datasources=$R/grafana/concreteconfig-2026-11-17/datasources/config.yaml \
 --config grafana:dashboards=$R/grafana/concreteconfig-2026-11-17/dashboards/config.yaml \
 --config grafana:plugins=$R/grafana/concreteconfig-2026-11-17/plugins/config.yaml \
 --config grafana:alerting=$R/grafana/concreteconfig-2026-11-17/alerting/config.yaml \
 --config kube-apiserver:flags=$R/k8s_apiserver/concreteconfig-flags-2026-11-28/flags/config.json \
 --config-files kube-apiserver:flags=$R/k8s_apiserver/concreteconfig-flags-2026-11-28/flags/files \
 --config-files kube-apiserver:authorization=$R/k8s_apiserver/handwritten-fixtures-2026-11-15/files-authorization \
 --module alertmanager --module caddy --module etcd --module grafana --module kube-apiserver --module prometheus \
 --wait 240 --vm paramtrack-e2e "$@"
