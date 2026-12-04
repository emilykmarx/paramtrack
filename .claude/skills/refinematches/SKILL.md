---
name: refinematches
description: Refine a module's evidence matrices in a fresh background agent - starting from the matrices and the query programs (pmtool/query_evidence.py, query_key.py), work out which config keys are accessible in, and influence, each sent message (including keys the matrix has no evidence for), and flag false positives, while reading as little module code as possible. Use when asked to refine the matrices / matches of a module, or to run the refine-matches prompt on a module (e.g. Prometheus).
---

# refinematches

Runs [brief.md](brief.md) (the user's prompt; edit it there, not here) in a **fresh background agent** (the Agent
tool, `general-purpose`, `run_in_background: true`): it must work only from the inputs the brief names, so it gets
none of this session's context.

## 1. Gather the inputs
- **Module:** a name under `modules/` (e.g. `prometheus`).
- **Run:** default the current full run (memory's next-full-run note; 2026-12-01-all6-nolibs as of 2026-12-03). Its
  matrices step must have run with `--extra-info` (scripts/derive.sh does), so that in
  `<run>/matrices/param_influence/` these exist:
  - `{request_sent_html}`: `<module>-evidence-matrix-request-sent.html`
  - `{response_sent_html}`: `<module>-evidence-matrix-response-sent.html`
  - `{db}`: `<module>-evidence-matrix-extra_info.sqlite` (with a `sections` table: older databases can't answer cells
    without evidence; rerun the matrices step)
  - `{key_file}`: `<module>-evidence-matrix-extra_key_info.csv`
- **Checkout and commit:** `{checkout}` is `modules/<module>/module.py`'s `MODULE_DIR`; `{commit}` is the module's
  commit in the run's `testbed/5-matches/VM_build_versions.json` (`"module <module>"`). Check the checkout is at that
  commit and has no modified or untracked `.go` files (`git status --short`); if not, ask the user before going on.
  For a module whose `MODULE_DIR` is a subdirectory of its repository (etcd's `server/`), use the repository's root,
  since its go.mod's `replace` directives point at sibling directories. (The brief also lets the agent read the
  dependencies' code in the Go module cache, e.g. Caddy's `github.com/caddyserver/caddy/v2`, which holds its config.)
- **Config sources** `{source_notes}`: empty, except for a module with a command-line flags source (kube-apiserver),
  where it's a newline followed by the bullet below. (Sections of other sources need no note: the legend says each
  is named `<config source>/<section>`.)
  > - One of the module's config sources is its command-line flags (sections `flags/...`). A flag's key is its name,
  >   without the dashes (e.g. `audit-log-path`), with no prefix. Its section is named by where the struct holding
  >   the flag's field sits in the options struct, and that struct's type (e.g. `flags/Options.Audit.LogOptions @
  >   k8s.io/apiserver/pkg/server/options.AuditLogOptions`). A flag bound to a package variable instead of a field
  >   has its flag set's section, with no Unmarshaler type (e.g. `flags/ @ logs flags`).
- **False-positive patterns** `{fp_patterns}`: for any module but Prometheus, a space followed by the sentence
  below; for Prometheus, empty, since the patterns came from its own first run and would hand a rerun its answers.
  > Patterns an earlier run of this task found in Prometheus: a Kubernetes informer cache (`cacheStorage`,
  > `knownObjects`), an HTTP transport's connection pool (`idleConn`, `connsPerHost`), a response body buffer, and a
  > metrics registry (`collectorsByID`, `registerer`; see Q1).
- **Output directory** `{out}`: default `<run>/refine_matches/<module>/`; if it exists and isn't empty, ask the user.

Use absolute paths for all of them.

## 2. Launch
Fill in brief.md's `{placeholders}` (`{module}` is the module's name) and pass it as the prompt. Tell the user it's
running and where its outputs and progress log go; then wait for the completion notification (don't poll).

## 3. Monitor
- Early check: once the progress log appears in `{out}`, read its start to confirm the agent read the docstrings and
  legends and ran both query programs on the right files. If it went wrong, stop it (TaskStop) and tell the user.
- If it's clearly taking longer than the user expects, or the log stops changing, look at the log and tell the user.

## 4. When it reports
- **A question** (its final message starts with `QUESTION:`): relay the questions to the user verbatim; send their
  answers back with SendMessage to the same agent (it keeps its context). Answer questions about the inputs
  yourself only if the user says so; never answer questions about the module's code.
- **Done:** spot-check before relaying:
  - the output files exist, are valid CSV with the brief's columns, and are non-empty where expected;
  - every `key` is a key in `{key_file}` and every `message_label` is a label on the pages (column `title`s);
  - every Q2 row's receivers have a Q1 Summary row for the key's section (a `via_store` writer needs none);
  - the checkout is unmodified (`git status`);
  - a sample of its false positives: check one or two against `query_evidence.py` yourself.
  Then relay: the counts (Q1 rows by basis, Q2 pairs, false positives), how much code it read, what it flagged, its
  questions or caveats, and anything the spot-checks found.

## Baseline (the baseline-vs-full experiment)
[baseline_brief.md](baseline_brief.md) is the control: the same questions from the keys, the message labels and the
module code only. Run it after the full run, in another fresh background agent, the same way:
- `{keys_file}`, `{labels_file}`: `scripts/baseline_inputs.py <run>/matrices/param_influence <module> <out>/inputs`
  (its docstring says what they hold).
- `{keys_note}`: empty for a single-source module. For a multi-source one (baseline_inputs.py says it prefixed the
  keys), a newline then: `- The module has several config sources, so each key starts with its source's name and a
  slash: <source>/<key>, e.g. <a key from keys.txt>.` For kube-apiserver, add: `The flags/ keys are its command-line
  flags, each named without its dashes (e.g. flags/audit-log-path).`
- `{budget}`: `<N> tool calls (the number of tool calls another agent needed for this task with more inputs)`, N
  being the full run's tool-call count (`scripts/token_usage.py` on its transcript).
- `{out}`: `<run>/refine_matches/<module>-baseline/`; `{module}`, `{checkout}`, `{commit}` as above.

Then compare: `scripts/compare_runs.py <full out> <baseline out> --pages <run>/matrices/param_influence --module
<module> --samples N`, and check a sample of each disagreement by hand.
