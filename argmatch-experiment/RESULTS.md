# argmatch experiment results

Newest first. Each entry: the command (README.md), what was compared, and what it says.

## Caps, standalone (2026-11-30)

Starting point, from the full run `results/runs/2026-11-29-all6-flags` (its `argmatch_stats/`):

| module | MAXTIME / MAXMEM | capped checks | evidence pairs at risk | uncapped checks p95 / max | why the cap was set (module.py) |
|---|---|---|---|---|---|
| grafana | 0.3s / 1GB | 26% | 95% | 132 / 398 ms | startup past READY_WITHIN (600 s), Alertmanager warm-up deadline |
| alertmanager | 0.3s / 1GB | 15% | 0% | 208 / 509 ms | stalled notifiers (lost labels) |
| caddy | 2s / 1GB | 8% | 6.5% | 0.9 / 1.6 s | `/load` over 15 min, 22 GB of matches |
| etcd | 2s / 1GB | 28% | 97% (of 130) | 1 / 6 ms | a guess |
| kube-apiserver | 2s / 1GB | 2% | 1% | 1.6 / 4.7 s | a guess |

### Round 6: the chosen settings, on fresh clusters (2026-11-30)

Applied (user's choices; uncommitted): testbeds.py's ARGMATCH_ARGS now has safety caps MAXTIME 10s and MAXMEM 16GB for
every module (MAXMEM at 1GB had become the cap that stopped kube-apiserver's and etcd's checks once MAXTIME was
raised); etcd skips bbolt.DB's memory-mapped file (fields `dataref`, `data`: argmatch's new `<type>.<field>`
IGNORETYPES entries, dump_ancestors uncommitted) and `zap.Logger`; Grafana skips grafana.ini's types (gopkg.in/ini.v1's
File/Section/Key, setting.Cfg) and, added in this round when its checks still hit 10s at startup, the feature toggles'
(featuremgmt FeatureManager/FeatureFlag, OpenFeature's InMemoryProvider) and the ORM schema's (xorm Engine, core
Table/Column). Each run on a fresh cluster (caps_vms.py deletes the VM's).

Grafana, with all of those ignores (the others at 10s/16GB), ready / configs loaded (s):

| Grafana MAXTIME | ready | loaded | capped checks | evidence pairs |
|---|---|---|---|---|
| 0.3s (`-r6s`) | 94 | 264 | 16.1% (27% before the ignores) | 20127 |
| 0.6s (`-r6g06`) | 106 | 267 | 12.0% | 20762 |
| 1s (`-r6g1`) | 310 | 449 | 11.3% | 22140 |
| 10s (`-r6g`) | 559 | 727 | - (the run failed: its provisioning reload timed out after 300 s) | - |
| none (`-r6g`, `-r6`) | not within 600 | - | - | - |

So Grafana gets **MAXTIME 0.6s** (its module.py; the user's rule: lower a cap that causes problems): ready as fast as at
0.3s, with 3% more pairs and a quarter fewer capped checks; 1s adds another 7% of pairs but triples the time to ready. (Round 6's first try, only grafana.ini's types ignored, wasn't
ready within 600 s at 10s or uncapped: `-r6`.)

The other modules at 10s/16GB (`-r6s`, `-r6g06`): **no capped checks** for Alertmanager, Caddy and etcd (etcd's longest
6 s, 290 s of search, vs 133 s and 6900 s uncapped before the ignores: same keys and pairs); kube-apiserver 0.3%
(longest 19 s); Prometheus 1.7-2.7% (its remote-write QueueManager and scrape reload, now that the loadgen's queries
reach it: 0-14 pairs at risk). Lost labels: only the known ones (Alertmanager's `/hook` 500, etcd's `/health` 503,
Caddy 1). The configs load ~100 s later than at the old caps (264 vs ~150 s), with Grafana's cap unchanged: the other
modules' longer checks; well within the testbed's limits.

### Recommendation (from rounds 1-4)

| module | now | proposed | why |
|---|---|---|---|
| alertmanager | 0.3s | **3s** | 0.3s → 3s: evidence pairs 17957 → 58640 (×3.3), as many as with no cap; at 3s no check is capped (longest 2.2 s), at 1s 4.8% are; no lost labels beyond the known `/hook` 500; readiness unaffected |
| grafana | 0.3s | 0.3s | the only cap that slows the testbed: ready 63-98 s at 0.3s, ~290 s at 0.6s, ~470 s at 1s, not within 600 s at 3s+; 0.6s/1s add only 11-14% pairs; 27% of checks stay capped at every setting (they need ≫1 s: ignoring `gopkg.in/ini.v1.File`/`Section` and `setting.Cfg` is the way to more, cap follow-up 2) |
| caddy | 2s | 2s (or 0) | no check capped at any setting since its holders are ignored (longest 0.4 s): the cap is moot |
| etcd | 2s / 1GB | 2s / 1GB | 28% capped at 1-10s alike; uncapped, those checks take up to 133 s each (6900 s of search) for 1 more key |
| kube-apiserver | 2s / 1GB | **3s** / 1GB | capped 2.5% (2s) → 1.1% (3s) → 0.9% (10s) → 0; pairs 7217 / 8722 / 8556 / 7069, within run-to-run variation; uncapped its longest check is 22 s |

### Testbed runs, round 4 (on fixed VM copies)

`runs/2026-11-30-vms-r4` (Grafana at 0.3s; the others at the build's caps, 3s, 10s, none) and `-r4g` (Grafana alone at
0.6s). Ready / configs loaded (s): now 63 / 146, 3s 70 / 148, 10s 87 / 200, none 95 / 175, Grafana 0.6s 278 / 352.
Every run passed (reloads included). Numbers in the recommendation above are round 4's. **Caveat:** these copies'
pods that survived the reboot couldn't resolve cluster DNS, so the loadgen querier's queries through Caddy to the
benchmark Prometheus instances failed (Caddy's 11 lost `/16075/prometheus-*` labels); from round 5 on, each run
deletes its VM's cluster first and the testbed deploys a fresh one. paramtrack-e2e had the same DNS problem after its
reboot today; its pods were remade, but the next full run should start from a fresh cluster too.

### Testbed runs, one VM per setting (caps_vms.py), rounds 1-3

`runs/2026-11-30-vms` (round 1: every capped module at the setting), `-r2` (Grafana held at 0.3s, the others at the
setting), `-r3` (Grafana alone at 0.6s); each has `argmatch_stats.md` comparing its settings. dump_ancestors 37a34f8,
paramtrack's IGNORETYPES (roots, holders) and type rows: the next run's argmatch. **Caveat:** the VM copies' benchmark
Prometheus instances weren't running (pods Unknown after the copy booted), so
these runs had less load than the testbed, and Caddy and Prometheus lost their `/16075/prometheus-*` labels (the 11-13
"lost" for Caddy, 3 for Prometheus, in every setting). Round 4 reruns them on fixed copies.

Readiness (seconds from the restart until every module was ready; the testbed gives up at 600) and config load
(until Caddy's concrete config was loaded too):

| round / setting | Grafana | others | ready | configs loaded |
|---|---|---|---|---|
| 1 now | 0.3s | build (AM 0.3s, Caddy/etcd/kube 2s) | 98 | 188 (2026-11-29: 112, 328) |
| 1 t1s | 1s | 1s | 472 | 561 |
| 1 t3s, t10s, none | 3s, 10s, none | same | not ready in 600 (Grafana) | - |
| 2 t3s | 0.3s | 3s | 91 | 195 |
| 2 t10s | 0.3s | 10s | 68 | 154 |
| 2 none | 0.3s | none (MAXTIME 0, MAXMEM 0) | 79 | 166 |
| 3 g0.6s | 0.6s | build | 297 | 385 |

Per module (from the argmatch_stats.md tables; evidence pairs vary run to run by ~10-20% at the same caps, e.g.
Caddy's and kube's):

- **Grafana: only its cap slows the testbed down.** 0.3s → 0.6s → 1s: ready 98 → 297 → 472 s, search time 729 →
  1510 → 2519 s, evidence pairs 32161 → 35708 → 36736 (+11%, +14%), and capped checks stay at 27% at every setting:
  the capped checks need much more than 1 s. Their bytes go to `gopkg.in/ini.v1.File`/`Section` (grafana.ini's
  parsed form, not one of the provisioning roots), xorm's `core.Table` and `featuremgmt.FeatureManager` (the
  capped-functions table). Raising the cap buys little; ignoring those types (cap follow-up 2) is the way to more.
- **Alertmanager: raise to 1s.** 0.3s → 1s: evidence pairs 21070 → 58640 (×2.8), capped checks 10% → 4.8%; 3s, 10s
  and none give the same 58640 pairs (0.7%, 0, 0 capped). Uncapped, every check finishes within 5 s (93% within 1 s),
  search time ~300 s. No notifier stall: lost labels 1 (the `/hook` 500, as 2026-11-29) at every setting.
- **Caddy: no check is capped at any setting, 1s included** (longest 0.4 s): its ignored root and holders
  (`v2.Config`, `v2.Context`) removed what the caps were for (2026-11-15: `/load` > 15 min). Its config load uncapped:
  ~166 s. The cap no longer matters; MAXTIME 0 would do.
- **etcd: keep the caps.** 28% of checks are capped at 1s, 2s, 3s and 10s alike (the watch functions, walking
  `bbolt.DB`); uncapped, those checks take up to 130 s each (6781 s of search) for 1 more key and 1 more pair.
- **kube-apiserver: 3s is enough.** Capped checks 2s 2.2% → 3s 0.5% → 10s 0.6% → none 0; uncapped, 99.6% finish
  within 10 s, the longest 20 s, search time 1849-2291 s capped vs 3593 s uncapped. Evidence pairs 6966 (2s), 9301
  (3s), 8417 (10s), 7381 (none): within run-to-run variation.
- **Prometheus (uncapped, unchanged):** longest check 10-17 s, 89% within 2 s; 3 lost labels are the copies'.

Type rows' effect, compared with 2026-11-29 (by keys): Alertmanager 153 → 674 keys, Prometheus 95 → 222, Caddy
892 → 1036, Grafana 483 → ~510; most of them only via type rows.

### Standalone (caps.py), Alertmanager and Grafana

`runs/2026-11-30-am-grafana` (`argmatch_stats.md`, `health.md`). Ready after (s):

| setting | Grafana | Alertmanager |
|---|---|---|
| nosearch (1ns) | 16 | 2 |
| 0.3s | 49 | 2 |
| 1s | 499 | 2 |
| 3s | not within 1200 | 2 |
| none | exited at startup ("failed to warm up": the alerting warm-up's deadline, as 2026-11-17) | 2 |

- **Alertmanager:** notifications per integration identical at every setting (368 per notifier in the 4 min, as
  without search): no stall even uncapped. Evidence pairs 8572 (0.3s), 18408 (1s, 8.5% capped), 57966 (3s and none, 0
  capped): 1s is borderline (round 1's testbed run at 1s got all 58640, this one a third), 3s gets everything.
- **Grafana:** as in the testbed; uncapped, its checks' p50 is 5.8 s and the longest 39 s.
