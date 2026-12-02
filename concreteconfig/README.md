# Concrete configs

The concrete configs paramtrack's full runs use (`--config`; [scripts/full_run.sh](../scripts/full_run.sh)), one
directory per module and config source (module.py's `CONFIG_SOURCES`): `<module>/<root>/config.<yaml|json>`, and the
files it refers to in `files/` next to it (paramtrack takes a `files/` next to `--config` as its `--config-files`).
E.g. `prometheus/config/config.yaml`, with `prometheus/config/files/` (credentials, CA and key files, ...).

The keys, certificates and passwords in them are generated test values for the prombench testbed, not real secrets.

Where each came from (moved here 2026-12-01; the skill runs' other outputs, e.g. `diff.md` with each key's reason and
`work/gen.py`, stay in those directories):

| config | from |
|---|---|
| alertmanager/config, web | `results/alertmanager/concreteconfig-2026-11-17/` (concreteconfig skill) |
| caddy/caddy | `results/caddy/concreteconfig-2026-11-21/` (the 2026-11-12 skill run's config plus one route: its `NOTE.md`) |
| etcd/config | `results/etcd/concreteconfig-2026-11-22/` (concreteconfig skill) |
| grafana/alerting, dashboards, datasources, plugins | `results/grafana/concreteconfig-2026-11-17/` (concreteconfig skill) |
| kube-apiserver/authentication, authorization, encryption, audit_policy, tracing | `results/k8s_apiserver/handwritten-fixtures-2026-11-15/` (hand-written; authorization's files were `files-authorization/`) |
| kube-apiserver/flags | `results/k8s_apiserver/concreteconfig-flags-2026-11-28/` (concreteconfig skill) |
| prometheus/config | `results/prom/concreteconfig-2026-11-08/` (concreteconfig skill) |
