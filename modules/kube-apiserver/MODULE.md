# Kubernetes API server

The concreteconfig skill's module file for the Kubernetes API server (`k8s.io/kubernetes`, `--module kube-apiserver`).
module.py has the paramtrack settings. Its config is described in two places:
- the config files: [documentedkeys/README.md](documentedkeys/README.md);
- the command-line flags: [flags/README.md](flags/README.md).

- **Checkout:** `/home/emily/go/src/k8s.io/kubernetes`. This is v1.31.1, the version the testbed's kind node runs,
  at the same path locally and on the prombench VM. The staging modules (`k8s.io/apiserver`, ...) are under
  `staging/src/k8s.io/`.
- **Config sources:** module.py has seven. The six config-file roots already have hand-written configs in
  `concreteconfig/kube-apiserver/<root>/` (from `results/k8s_apiserver/handwritten-fixtures-2026-11-15/`), which the full runs use.
  - **A skill run sets `flags`,** the command-line flags, unless its prompt says otherwise. Score and check it
    together with the six files' configs (`--config <root>=<file>` for each, and `--config-files
    authorization=<dir>/files-authorization`), as the full run will use them: some flags interact with the files (the
    ignore file lists those that conflict).
  - **The files' configs may change only where a flag value needs it** (e.g. to make the files compatible with a
    flag the run sets). Then write the changed file to the output as `<root>/config.json`, and say why in `diff.md`.
    Don't lower the files' own coverage.
  - **The baseline runs the API server on kind's flags with no config files.** So a check with the files' configs can
    differ from it for reasons that have nothing to do with the flags. Run a reference check with the shipped flags
    config (`{}`) and the files' configs first. Labels it lacks too aren't the flags config's loss.
  - **Encryption:** once the API server has run with the encryption config, a run without it redeploys the cluster
    (testbeds.py, `KubeAPIServer.ENCRYPTED`). Keeping the files' configs in every check avoids that.
- **Format of the flags config:** a JSON object mapping a flag's name (without `--`) to its value, as on the command
  line. The value is a string, number or bool, or a list (the flag is given once per element). For example:
  `{"external-hostname": "ccfg-external-hostname.invalid", "cors-allowed-origins": ["ccfg-a", "ccfg-b"]}`.
  - It's added to kind's flags, replacing any of kind's flags with the same name. So `{}` (the shipped config,
    `testbeds/prombench/kube-apiserver/shipped-flags.json`) runs kind's flags unchanged.
  - Booleans may be written as JSON `true`/`false`.
- **Ignore file:** [flags/ignore.txt](flags/ignore.txt). Its comments give the reasons:
  - flags the testbed sets for the config-file roots (the testbed refuses a flags config that sets them);
  - flags those config files rule out (`--oidc-*`, `--authorization-mode`, `--authorization-webhook-*`);
  - flags the testbed can't exercise (one API server, no debug-socket client, `--help`/`--version`).
- **Transformed:** [flags/transformed.txt](flags/transformed.txt), the flags whose values are stored parsed (IPs, port
  ranges, cert-key pairs, ...). If you find more, say which in `result.md`.

## Developer knowledge
- **The flag reference page:** the website's `release-1.31` branch,
  `content/en/docs/reference/command-line-tools-reference/kube-apiserver.md`
  (https://raw.githubusercontent.com/kubernetes/website/release-1.31/content/en/docs/reference/command-line-tools-reference/kube-apiserver.md).
  It gives each flag's meaning and default.
- **[flags/flags.json](flags/flags.json):** each flag's type, default, flag set, and the options field it sets.
  - Flags in one section set fields of one struct (flags/README.md, "Sections"). Setting more of a touched section
    counts.
- **In the checkout:** each options struct's `AddFlags` and `Validate`:
  - `staging/src/k8s.io/apiserver/pkg/server/options/` (etcd, audit, secure serving, ...);
  - `pkg/kubeapiserver/options/` (authentication, authorization, admission);
  - `pkg/controlplane/apiserver/options/` and `cmd/kube-apiserver/app/options/` (the rest, and how they're put
    together).

## Checking a config
In this order:
1. **`cc_vm.py check`** (TESTBED.md, "Applying a config"): parses, completes and validates the flags with kind's, as
   the API server does at start, without serving. It catches unknown flags, bad values and invalid combinations.
2. **`cc_vm.py restart`.**
3. The label check.

The API server is the cluster's API: while it's down, every module's labels suffer, so check before every restart.

## Keys to skip, or not to count
- **Numbers, bools and durations:** not searched (`--strings-only`), so they don't count. Leave them as kind sets
  them, or unset, unless a string flag needs them.
- **What the cluster relies on:** keep kind's values (TESTBED.md, "What the rest of the testbed relies on").
- **`--etcd-prefix`:** it moves every object the API server stores. On a reused cluster the API server then finds
  none of the cluster's objects, which loses labels. Leave it unset.
- **Flags that only matter with a config file another root sets** (`--audit-log-*`, `--audit-webhook-*` beyond those
  the testbed sets): they take effect only with the audit policy file, so check them with the files' configs, as
  above.

## Values known to be safe
None verified yet. Record the ones you verify in `result.md`.
