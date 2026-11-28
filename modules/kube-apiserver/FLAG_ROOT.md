# A flag root for kube-apiserver: feasibility (2026-11-27)

Question: with minor extensions to paramtrack and the programs it calls, could a "flags" root find the influence of
`--lease-reuse-duration-seconds` on kube-apiserver's `/etcdserverpb.Lease/LeaseGrant` request?

**Answer: yes.** The run-time half already lines up: the flag's value sits in the receiver of functions that are on
the LeaseGrant send's chain, and those functions' matches already join with LeaseGrant. What's missing:
1. a bug fix in argmatch;
2. integer needles in argmatch and configkeys;
3. a way to name flags as keys;
4. passing the flags in the testbed.

None of these is large. Details below, with what I checked against the all6 run
(`results/runs/2026-11-22-all6`) and the v1.31.1 checkout.

## Status (2026-11-28, your decisions)
- **1 (argmatch fix): applied** in dump_ancestors (uncommitted), with a test (`TestMultiFile`). Also applied: argmatch
  walks a struct's scalar fields before its others, so a capped check sees `leaseManager.leaseReuseDurationSeconds`
  before the large `client`. No testbed rerun yet: it comes with the flags' concrete config.
- **2 (integer needles): held off**, parked (memory: parked-argmatch-improvements). So this flag gets no evidence,
  and no inferred mapping either, since its section has no other flag (see 2). It will still appear in the matrix.
- **3 (keys): the graph is bypassed** (the alternative below, now chosen): the keys are a flat list, so the graph
  would only have saved code. Implemented: [flags/](flags/README.md) (the flag table, the lists), paramtrack's
  `flagkeys.py` and its use in steps 2, 4 and 8, `stats.py`'s graph lookup; module.py's `flags` root. Sections are
  the struct each flag sets a field of, by its place in the options struct (`flagkeys.section`).
- **Flag list:** taken from the table (168 flags); every flag on the 1.31 reference page is in it
  ([flags/README.md](flags/README.md)), so nothing to re-evaluate.
- **4 (testbed): implemented** (`KubeAPIServer.FLAG_ROOT`, `flag_args`).
- **Shared code (2026-11-28):** the flag programs' shared parts moved to paramtrack's [flags/](../../flags/README.md),
  with `flagkeys.py`; this module's part is [flags/](flags/README.md) (`FLAG_DIR`). Finding the flags statically was
  considered and rejected (flags/README.md, "Why at run time, not from the AST").
- **Next:** the concreteconfig skill for the `flags` root, with an ignore file, then a testbed run, which also checks
  the argmatch fix (`GetLease` in the instrumented list).

## How the value reaches the request (checked)
- The flag is registered in `staging/src/k8s.io/apiserver/pkg/server/options/etcd.go:216`:
  `fs.Int64Var(&s.StorageConfig.LeaseManagerConfig.ReuseDurationSeconds, "lease-reuse-duration-seconds", ...)`.
- `etcd3.newDefaultLeaseManager` copies it into `leaseManager.leaseReuseDurationSeconds` (an int64).
  `store.leaseManager` points to that leaseManager.
- `(*leaseManager).GetLease(ctx, ttl)` sends `ttl + min(0.05*ttl, leaseReuseDurationSeconds)` with
  `lessor.Grant`. That becomes the LeaseGrant request.
- An all6 LeaseGrant send shows this:
  - its call chain (`5-matches/events.jsonl`) is `... (*store).GuaranteedUpdate -> (*store).ttlOpts ->
    (*leaseManager).GetLease(ttl=0xe10=3600) -> (*lessor).Grant(ttl=0xe4c=3660) -> ... -> NewStream`;
  - 3660 = 3600 + 60, the flag's default.
  - Events use a 3600 s TTL. A second lease manager is called with TTL 15 (`GetLease(..., 0xf)`); 5% of 15 rounds
    down to 0, so its reuse is 0.
- **Joins already work:**
  - argmatch checks receivers (`RECVONLY=1`).
  - `ttlOpts` is instrumented, and its receiver `*store` reaches `leaseManager.leaseReuseDurationSeconds` at depth 2.
  - `joined.csv` already has 11 needles for LeaseGrant sends, from string config values found on that chain.
  - The only reason the flag can't show up is that it's an int, and it isn't a key of any root.

## What it would take
### 1. argmatch: fix a file-skipping bug (found here; affects every module)
- **Symptom:** `(*leaseManager).GetLease` is in run 1's stack log but wasn't instrumented in all6. It's missing from
  the pod log's `argmatch-instrumented` list, and `ttlOpts`, in the same package, is there.
- **Reproduced locally** by compiling `k8s.io/apiserver/pkg/storage/etcd3` under argmatch with all6's stack log:
  - argmatch selects 14 functions and `GetLease`'s code has no check call;
  - the debug output shows `lease_manager.go`'s declarations are never looked at.
- **Cause:** `compileArgs` (argmatch/main.go) loops `for i, path := range args`, and inside the loop it runs
  `args = slices.DeleteFunc(args, "-complete")`.
  - DeleteFunc moves the remaining args down in the same backing array, under the range.
  - So in every package, the file right after the first edited file is never processed. In etcd3,
    `latency_tracker.go` is edited, so `lease_manager.go` is skipped.
  - The `-trimpath` prepend branch has a similar index shift, but the go command always passes `-trimpath`.
- **Fix:** collect the `-trimpath` rewrites in the loop and change `args` after it (about 10 lines; applied
  2026-11-28, see "Status").
  - With it, etcd3 gets 15 instrumented functions, including `GetLease`.
  - `go test .` passes.
- **Rough size in all6** (methods in each module's stack log that aren't in its instrumented list; a name-based
  estimate, and not every miss is this bug):

  | Module | Missed methods | Stack-log methods |
  |---|---|---|
  | kube-apiserver | 18 | 317 |
  | grafana | 21 | 463 |
  | caddy | 10 | 114 |
  | prometheus | 7 | 90 |
  | alertmanager | 3 | 66 |
  | etcd | 1 | 15 |

  So every module's matches are missing some functions now.
- The flag doesn't strictly need this fix, since `ttlOpts`' receiver also reaches the value. But `ttlOpts`' check
  sometimes hits the 2 s `MAXTIME` cap (the pod log has "stopped at -maxtime"), and `leaseManager` is the last field
  of `store`, after the large `client`, `codec` and `transformer`. So `GetLease`, whose receiver is the
  leaseManager itself, is the reliable place to find it.

### 2. Integer needles: argmatch and configkeys (the parked "typed values" item)
- **argmatch** today matches only strings and byte arrays. The change:
  - In `walkValue` (rt/rt.go), decode integer kinds and compare them with integer needles. The value is a plain
    int64 here, so no conversion is needed.
  - Integer needles need a matchfile syntax. My choice is a prefix line, e.g. `#int 7919`.
  - Roughly 30–50 lines plus a test.
- **configkeys** `--strings-only` drops numbers, though it already knows each key's Go kinds (`keepString`). Add a
  mode that also writes integer values, in argmatch's syntax.
  - paramtrack's step 4 passes it.
  - stats' `eligible` would then count those keys; see the parked note.
- **Choosing the value: an open question for you** (see below).
- **Without integer needles, an inferred mapping depends on what a section is** (decision 3).
  - **Holder-struct sections (proposed): no.** The lease flag's section, `@ etcd3.LeaseManagerConfig`, has no other
    flag. `LeaseManagerConfig`'s other field, `MaxObjectCount`, isn't bound to any flag.
  - **Sections by pflag flag set (`EtcdOptions.AddFlags`, "etcd"), or `storagebackend.Config` with its nested structs
    folded in: probably yes.** Two string flags in it reach the receivers on LeaseGrant's chain, so they'd likely be
    evidence for it, and the lease flag would be inferred:
    - `--etcd-prefix` becomes `store.pathPrefix` (`path.Join("/", prefix)`, so a value like `/ccfg-registry` is kept
      as is);
    - `--etcd-servers` becomes the etcd client's `cfg.Endpoints`, reachable from both `store.client` and
      `leaseManager.client`.
  - **The catch:** every other flag in that section gets the same inferred mapping (e.g. `--etcd-compaction-interval`,
    `--watch-cache`), so the mapping says less about which flag matters.
  - **Also:**
    - `--etcd-servers` has to stay the real address kind uses, so its value isn't distinctive.
    - A new `--etcd-prefix` moves all of the API server's objects in etcd. That's only safe on a freshly deployed
      cluster, not a reused one.

### 3. Naming flags as keys (the root)
- The flags are bound by pflag to fields of `cmd/kube-apiserver/app/options.ServerRunOptions` (`documentedkeys/README.md`,
  "Out of scope").
- Those structs have no tags, so the existing graph (tagged fields; untagged fields aren't keys) has no key named
  `lease-reuse-duration-seconds`.
- **Proposed** (decision 3 below):
  - **(a) A flag table, generated at run time from the real FlagSet.** A small Go program in the k8s checkout:
    - calls `options.NewServerRunOptions()` and `.Flags()`;
    - walks the options struct with reflect, recording each field's address;
    - maps each flag's `Value` pointer to the field it points at.
    - For example:
      `lease-reuse-duration-seconds -> Options.Etcd.StorageConfig.LeaseManagerConfig.ReuseDurationSeconds (int64), flag set "etcd"`.
    - This is exact, with no guessing from the AST.
  - **(b) module.py's `extra_graph`** turns the table into conftamer `-extra` edges, which exist for this (Grafana,
    Caddy).
    - For example, `{parent: etcd3.LeaseManagerConfig, field: ReuseDurationSeconds, child: int64, key:
      "lease-reuse-duration-seconds"}`, plus keyless edges from the root down to each holder struct.
    - The section of each key is then its holder struct, e.g. `@ etcd3.LeaseManagerConfig`, not one section of all
      157 flags.
    - This matters because step 7 infers a section's other keys, and the matrices are per section.
  - **(c) Three small conftamer changes** that (b) needs. In `ASTPathKeySegment` / `addExtraEdges`:
    - an extra edge's `key` stands in for an untagged field's key (today `add_field` rejects untagged fields);
    - an edge may have no field (a keyless hop to a holder struct);
    - a child may be a predeclared type (`int64`); today `NamedTypes` looks the child up by name.
  - **(d) CONFIG_SOURCES gets `flags`:**
    - root: `ServerRunOptions`, added as an extra root;
    - docs: the flag reference page (`kube-apiserver.md`, 157 flags; a documentedkeys run, or the table itself);
    - an ignore list for flags the testbed can't exercise.
    - FORMAT stays json. The concrete config is a JSON map, e.g. `{"lease-reuse-duration-seconds": 7919}`.
- **Alternative, not chosen:** bypass the graph for flag roots by writing steps 2 and 4's outputs (`full_keys.yaml`,
  `configkeys.csv`, `param_values.txt`, `param_keys.txt`) straight from the flag table. This needs no conftamer
  changes, but it adds a second code path to several paramtrack steps and to stats.py.

### 4. Testbed
- `KubeAPIServer.manifest()` (testbeds.py) already edits the static pod's command: `FLAGS`, `REPLACED`,
  `EXTRA_FLAGS`.
- For the `flags` root it would write `--<key>=<value>` for each entry of the concrete config, replacing a flag kind
  already sets. kind doesn't set this one.
- About 10 lines.

### 5. Expected result
- The LeaseGrant `Request sent` column gets evidence for `lease-reuse-duration-seconds` from two places:
  - `(*leaseManager).GetLease`, with expression `l.leaseReuseDurationSeconds`;
  - `(*store).ttlOpts`, with `s.leaseManager.leaseReuseDurationSeconds`, when its check finishes within 2 s.
- It shows in a new `kube-apiserver-flags-*` matrix, under the section `@ etcd3.LeaseManagerConfig`, or wherever the
  value is first held.
- It would also show for any other message whose chain has a receiver reaching a copy of the value, e.g. through
  `storagebackend.Config`. That's paramtrack's usual "accessible" meaning, not a separate problem.

## Major decisions I made (not asked, per the instructions)
1. **Feasibility only.** Nothing is implemented. The argmatch fix exists only as the scratchpad patch above, tested
   (`go test .` and the etcd3 compile) but not applied, since you asked for investigation before implementation.
2. **Treat the argmatch bug as in scope.** It decides whether `GetLease` is checked at all, and it affects every
   module's existing results, so I'd fix it first, whether or not the flag root goes ahead. Re-running
   `5-matches` for all modules would then add matches from the functions that were missed.
3. **Root: a run-time-generated flag table feeding conftamer extra edges**, not hand-written keys and not a separate
   path that bypasses the graph.
   - The table is exact, because it comes from pflag's own bindings.
   - Extra edges are the existing mechanism for keys the source doesn't tag.
   - Holder-struct sections keep step 7's inference and the matrices meaningful.
4. **Integer needles as exact equality on any integer kind.** No arithmetic: the sent TTL is 3600 + the flag, which
   value matching can't see, so the evidence comes from the receiver holding the value, as with every other key.
5. **Scope of the flag root:** I counted all 157 flags as candidates, with an ignore list for what the testbed can't
   exercise, as for the other roots. I didn't decide which flags the concrete config sets.

## Open questions for you
- **Which value.**
  - The flag only changes the request when it's below 5% of the TTL: below 180 for events' 3600 s TTL.
  - Small integers like 173 are poor needles: other ints in walked memory will equal them, giving false evidence.
  - A distinctive value like 7919 avoids that, but the cap then makes reuse 180, so the flag doesn't change the
    TTL sent. In paramtrack's terms the value is still accessible when LeaseGrant is sent, so it still counts as
    influence.
  - Option: also set `--event-ttl` higher, e.g. 100000s, which raises 5% of the TTL to 5000, so that a distinctive
    value like 4721 actually takes effect. `--event-ttl` is a duration flag, stored as nanoseconds and passed to
    `GetLease` in seconds, so its own value is transformed.
- **The 2 s cap and argmatch's walk order.** `GetLease`'s receiver also starts with the large `client` field.
  - Options: `IGNORETYPES` for `clientv3.Client` on this module, or have argmatch check a struct's scalar fields
    before descending into its pointers.
  - It may not be needed; to be confirmed by the stats line in the first run.
- **Docs for flags:** a documentedkeys run on `kube-apiserver.md`, or take the flag table as the list?
- Whether to apply the argmatch fix now, and re-run `5-matches` for all6.
