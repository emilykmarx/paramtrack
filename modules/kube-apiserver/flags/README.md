# kube-apiserver's flags as a config source

module.py's `flags` root: kube-apiserver's command-line flags as keys (see [modules/README.md](../../README.md),
"Flags"). The decisions behind it are in [FLAG_ROOT.md](../FLAG_ROOT.md).

- [flag_table.go](flag_table.go) writes the flag table from the real FlagSet, mapping each flag to the field of the
  options struct it sets (module.py's `flag_table` runs it; paramtrack's step 2 writes the table into its directory as
  `flags.json`). [flags.json](flags.json) is a copy, from the v1.31.1 checkout.
- [lists.py](lists.py) writes the lists module.py names from flags.json: [flag_keys.txt](flag_keys.txt), the
  documented keys (all the table's flags), and [transformed.txt](transformed.txt), the flags whose values are stored
  parsed.
  - To regenerate: `go run <this dir>/flag_table.go > <this dir>/flags.json` in the checkout, then `./lists.py`.
- [ignore.txt](ignore.txt): the flags out of scope, with the reasons (drafted 2026-11-28).
- [check_flags/](check_flags/main.go): checks a flags config as the API server does at start (parse, `Complete`,
  `Validate`), without serving. It needs kind's files, so the testbed's `cc_vm.py check` runs it in the node
  (testbeds/prombench/kube-apiserver/TESTBED.md, "Applying a config"). Locally it catches parse errors only.

## How flag_table.go maps flags to fields
The mapping is exact rather than guessed from the source, because it uses pflag's own bindings:
1. It builds the options and registers the flags as `NewAPIServerCommand` (`cmd/kube-apiserver/app/server.go`) does:
   - `options.NewServerRunOptions()`, then its `Flags()`;
   - plus the global flags (`verflag`, `globalflag`) and `options.AddCustomGlobalFlags`.
2. It walks the options struct breadth-first with reflect, through pointers, and records each field's address and its
   path from the root, e.g. `Options.Etcd.StorageConfig.LeaseManagerConfig.ReuseDurationSeconds`.
3. For each flag, it looks up the address its pflag value points at:
   - A typed value (e.g. pflag's `int64Value` from `fs.Int64Var(&s.StorageConfig.LeaseManagerConfig.ReuseDurationSeconds, ...)`)
     points at the field itself.
   - A wrapper struct (e.g. `cliflag.NamedCertKeyArray`) holds a pointer to the field, so it looks at the wrapper's
     pointer fields.
   - Several fields can share an address: a struct's first field has the struct's own address. It then picks the
     field whose type is the value's element type (a field that is itself a flag value, e.g. `utilnet.PortRange`),
     else the innermost one of the same kind (`int64Value` for an `int64` field).
4. A flag whose value points at no field of the options struct is bound to a package variable (the 8 below). It gets
   no field, and its kind is its pflag value's.

Each flag's entry, e.g.:
```json
{"name": "lease-reuse-duration-seconds", "flag_set": "etcd", "type": "int64", "default": "60",
 "field": "Options.Etcd.StorageConfig.LeaseManagerConfig.ReuseDurationSeconds", "go_type": "int64",
 "kind": "int64", "holder": "k8s.io/apiserver/pkg/storage/etcd3.LeaseManagerConfig"}
```

## Sections
There is one section per struct that holds flag fields, named by the struct's place in the options struct and its
type (`flagkeys.section`).
- **Example:** `lease-reuse-duration-seconds` is in `Options.Etcd.StorageConfig.LeaseManagerConfig @
  k8s.io/apiserver/pkg/storage/etcd3.LeaseManagerConfig`. That struct's other field, `MaxObjectCount`, has no flag,
  so the lease flag is alone in its section. So it can't get an inferred mapping from another flag.
- Its neighbors are in their own sections:
  - `etcd-prefix` is in `Options.Etcd.StorageConfig @ ...storagebackend.Config`, with `storage-backend` and the
    `etcd-*` intervals and timeouts.
  - `etcd-servers` is in `Options.Etcd.StorageConfig.Transport @ ...storagebackend.TransportConfig`.
- **Two instances of one type are separate sections.** The audit log's and audit webhook's batch settings are both
  `buffered.BatchConfig`, but at different places in the options struct, so each gets its own section.
- **The 2026-11-28 table:** 168 flags in 48 sections. The largest is `Options.GenericServerRunOptions @
  ...server/options.ServerRunOptions`, with 14 flags.

## The table vs the flag reference page (2026-11-28)
The table has 168 flags. The reference page for 1.31 (website `release-1.31`,
`content/en/docs/reference/command-line-tools-reference/kube-apiserver.md`) documents 157 flags, all of them in the
table. The table's other 11:
- 9 are hidden and deprecated, so the page leaves them out: apiserver-count, audit-webhook-batch-initial-backoff,
  cloud-config, cloud-provider, default-watch-cache-size, enable-logs-handler, kubelet-port, kubelet-read-only-port,
  and admission-control (deprecated only).
- `help` and `v` are on the page as `-h, --help` and `-v, --v`, which the comparison's pattern missed.

The current page (https://kubernetes.io/docs/reference/command-line-tools-reference/kube-apiserver/) has 168 flags.
Its extras over 1.31 are flags added in later versions, e.g. `--coordinated-leadership-lease-duration` and
`--tls-curve-preferences`.

8 flags are bound to package variables rather than to the options struct, so they have no field: the global flags
help, version, v and vmodule; emulated-version and feature-gates (the component globals registry); and
default-not-ready-toleration-seconds and default-unreachable-toleration-seconds (an admission plugin's). Each one's
section is its flag set's, e.g. ` @ logs flags`.
