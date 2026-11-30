# Whole-config holder types, per module

Types a function can hold that contain (nearly) all of a module's config. argmatch matches every value in one, which
says nothing about which values the function uses (a false positive), and walking it is slow. Candidates for argmatch
to ignore: step 5's match file has an `argmatch-ignoretype:` line for each config source's root (module.py
CONFIG_SOURCES), and these would be added per module.

Picked from the data below (stats/argmatch/argmatch_stats.py's "Types holding much of the config", on
results/runs/2026-11-29-all6-flags): the types through
which one call matched most of the module's needles, keeping the ones whose job is to hold config (configs and
options built from it), not runtime components that reach much of it through pointers (e.g. Prometheus'
scrape.Manager), whose functions may really use what they reach.

| module | holder types (besides the roots) | why |
|---|---|---|
| alertmanager | none | config.Config, the root, holds 99% (through config.Coordinator); ignoring the root covers it |
| caddy | github.com/caddyserver/caddy/v2.Context | 93% in one call, in 230 calls: a Caddy context holds the whole loaded config (the root, v2.Config, has 17% of match rows through it), and every app and module holds a context, e.g. caddytls.TLS (93%), caddypki.CA (89%), reverseproxy.Handler (85%) reach the config through theirs |
| etcd | go.etcd.io/etcd/server/v3/embed.Config, go.etcd.io/etcd/server/v3/config.ServerConfig | the root (embed.configYAML) is only the YAML wrapper of embed.Config, which the server holds (embed.Etcd, 70%), and copies into config.ServerConfig (EtcdServer.Cfg: 70%, in 62 calls) |
| grafana | none | no type reaches more than 25% of its needles in one call (its provisioning configs aren't held whole) |
| kube-apiserver | k8s.io/kubernetes/cmd/kube-apiserver/app/options.CompletedOptions and completedOptions; k8s.io/kubernetes/cmd/kube-apiserver/app.Config; k8s.io/kubernetes/pkg/controlplane.Config, CompletedConfig, completedConfig; k8s.io/kubernetes/pkg/controlplane/apiserver.Config, CompletedConfig, completedConfig; k8s.io/apiserver/pkg/server.Config, RecommendedConfig, CompletedConfig, completedConfig; k8s.io/kube-aggregator/pkg/apiserver.Config, completedConfig; k8s.io/apiextensions-apiserver/pkg/apiserver.Config, completedConfig | the configs the API server builds from its options (the flags root, options.ServerRunOptions) and config files: 46-78% each, in the few calls that build them (app.(*Config).Complete, controlplane.CompletedConfig.New, ...) |
| prometheus | none yet (see below) | the root, config.Config, has no match rows through it; the 80% types (scrape.Manager, storage/remote.Storage, QueueManager, ...) are runtime components sharing state through pointers |

**Prometheus' 80% types** all reach the same needles because of pointers back to the scrape manager. In the call that
matched 127 needles through scrape.Manager, the types below it that most of them pass through are scrape.scrapePool
(99%), scrape.scrapeMetrics (96%), scrape.MetadataMetricsCollector (95%) and storage.fanout (93%). The paths:
`m.scrapePools[].metrics.targetMetadataCache.TargetsGatherer...`: each scrape pool's metrics have a
MetadataMetricsCollector whose TargetsGatherer is the scrape manager itself, so every pool reaches every other pool's
targets and configs; and `m.scrapePools[].appendable...`: the appender (storage.fanout) leads to tsdb's metrics registry
(config values as metric label values) and to remote storage, whose metadata watcher points back to the manager
(`metadataWatcher.managerGetter`, main.readyScrapeManager). Ignoring the back-pointers (scrape.MetadataMetricsCollector,
main.readyScrapeManager) would cut the cycles without hiding a function's own data; not done yet.



## Data: argmatch_stats.py's "Types holding much of the config" on results/runs/2026-11-29-all6-flags

The types through which one call matched at least 25% of the module's needles (matched in all calls; type rows left out), largest share first: a value holding (nearly) the whole config matches every value in it, which says nothing about which values its function uses, and is slow to walk (candidates for module.py's ARGMATCH_IGNORE_TYPES; stats/argmatch/CONFIG_HOLDERS.md). Types the same calls reach the same needles through are one row (a chain of containers). Marked: ignored by step 5's match file (a root, or ARGMATCH_IGNORE_TYPES; argmatch then didn't walk it, so it's only here from an earlier run), and unmarshaler types.

**alertmanager** (726 needles; 6 rows)

| types | most needles in one call | calls at the min share | in the functions (calls) |
|---|---|---|---|
| github.com/prometheus/alertmanager/config.Config<br>github.com/prometheus/alertmanager/config.Coordinator | 718 (99%) | 3 | config.(*Coordinator).notifySubscribers (2); config.(*Coordinator).Reload (1) |
| github.com/prometheus/alertmanager/config.Receiver | 701 (97%) | 3 | config.(*Coordinator).notifySubscribers (2); config.(*Coordinator).Reload (1) |
| github.com/prometheus/alertmanager/notify.RoutingStage | 327 (45%) | 19 | notify.RoutingStage.Exec (19) |
| github.com/prometheus/alertmanager/notify.MultiStage | 326 (45%) | 19 | notify.RoutingStage.Exec (19) |
| *github.com/prometheus/alertmanager/notify.DedupStage<br>*github.com/prometheus/alertmanager/notify.Integration<br>github.com/prometheus/alertmanager/notify.DedupStage<br>github.com/prometheus/alertmanager/notify.FanoutStage<br>github.com/prometheus/alertmanager/notify.Integration | 318 (44%) | 17 | notify.RoutingStage.Exec (17) |
| *github.com/prometheus/alertmanager/notify.RetryStage<br>github.com/prometheus/alertmanager/notify.RetryStage | 318 (44%) | 16 | notify.RoutingStage.Exec (16) |

**caddy** (937 needles; 21 rows, the top 10)

| types | most needles in one call | calls at the min share | in the functions (calls) |
|---|---|---|---|
| github.com/caddyserver/caddy/v2.Context | 869 (93%) | 230 | caddypki.(*adminAPI).handleCACerts (30); caddypki.(*adminAPI).handleAPIEndpoints (30); reverseproxy.(*Handler).doActiveHealthCheck (30) |
| github.com/caddyserver/caddy/v2/modules/caddytls.TLS | 869 (93%) | 130 | reverseproxy.(*Handler).doActiveHealthCheck (25); reverseproxy.(*Handler).doActiveHealthCheckForAllHosts (25); caddypki.(*adminAPI).handleCACerts (24) |
| *github.com/caddyserver/caddy/v2/modules/caddytls.StorageLoader<br>github.com/caddyserver/caddy/v2/modules/caddytls.StorageLoader | 840 (90%) | 121 | reverseproxy.(*Handler).doActiveHealthCheckForAllHosts (24); reverseproxy.(*Handler).doActiveHealthCheck (24); caddypki.(*adminAPI).handleCACerts (21) |
| github.com/caddyserver/caddy/v2/modules/caddypki.CA | 832 (89%) | 225 | reverseproxy.(*Handler).doActiveHealthCheck (30); caddypki.(*adminAPI).handleCACerts (30); caddypki.(*adminAPI).handleAPIEndpoints (30) |
| *github.com/caddyserver/caddy/v2/modules/caddytls.InternalIssuer<br>github.com/caddyserver/caddy/v2/modules/caddytls.InternalIssuer | 832 (89%) | 223 | caddypki.(*adminAPI).handleAPIEndpoints (30); caddypki.(*adminAPI).handleCACerts (30); reverseproxy.(*Handler).doActiveHealthCheck (29) |
| github.com/caddyserver/certmagic.Config | 832 (89%) | 68 | certmagic.(*Config).loadCertResourceAnyIssuer (12); certmagic.(*Config).loadCertResource (12); certmagic.(*Config).manageOne (8) |
| github.com/caddyserver/caddy/v2/modules/caddyhttp/reverseproxy.Handler | 794 (85%) | 129 | reverseproxy.(*Handler).doActiveHealthCheckForAllHosts (30); reverseproxy.(*Handler).doActiveHealthCheck (30); reverseproxy.(*Handler).handleUpgradeResponse (16) |
| *github.com/caddyserver/caddy/v2/modules/caddyhttp/reverseproxy.Handler | 793 (85%) | 72 | caddypki.(*adminAPI).handleCACerts (15); caddypki.(*adminAPI).handleAPIEndpoints (15); caddytls.(*TLS).Manage (10) |
| *github.com/caddyserver/caddy/v2/modules/caddytls.TLS | 760 (81%) | 125 | reverseproxy.(*Handler).doActiveHealthCheck (25); reverseproxy.(*Handler).doActiveHealthCheckForAllHosts (25); caddypki.(*adminAPI).handleCACerts (24) |
| *github.com/caddyserver/caddy/v2/modules/caddyhttp/reverseproxy.CopyResponseHeadersHandler<br>github.com/caddyserver/caddy/v2/modules/caddyhttp/reverseproxy.CopyResponseHeadersHandler | 756 (81%) | 113 | reverseproxy.(*Handler).doActiveHealthCheckForAllHosts (24); reverseproxy.(*Handler).doActiveHealthCheck (24); caddypki.(*adminAPI).handleCACerts (20) |

**etcd** (10 needles; 5 rows)

| types | most needles in one call | calls at the min share | in the functions (calls) |
|---|---|---|---|
| *go.etcd.io/etcd/server/v3/etcdserver.EtcdServer<br>*go.etcd.io/etcd/server/v3/etcdserver.applierV3backend<br>*go.etcd.io/etcd/server/v3/etcdserver.authApplierV3<br>*go.etcd.io/etcd/server/v3/etcdserver.backendQuota<br>*go.etcd.io/etcd/server/v3/etcdserver.corruptionChecker<br>*go.etcd.io/etcd/server/v3/etcdserver.quotaApplierV3<br>*go.etcd.io/etcd/server/v3/etcdserver/api/rafthttp.Transport<br>*go.etcd.io/etcd/server/v3/etcdserver/api/v3compactor.Periodic<br>... 13 more | 7 (70%) | 62 | v3rpc.(*serverWatchStream).sendLoop (30); v3rpc.(*watchServer).Watch (30); embed.(*Etcd).serveMetrics (1) |
| go.etcd.io/etcd/server/v3/etcdserver/api/v3rpc.serverWatchStream | 7 (70%) | 30 | v3rpc.(*serverWatchStream).sendLoop (30) |
| go.etcd.io/etcd/server/v3/etcdserver/api/v3rpc.watchServer | 7 (70%) | 30 | v3rpc.(*watchServer).Watch (30) |
| go.etcd.io/etcd/server/v3/embed.Etcd | 7 (70%) | 2 | embed.(*Etcd).serveClients (1); embed.(*Etcd).serveMetrics (1) |
| go.opentelemetry.io/otel/sdk/trace.batchSpanProcessor | 3 (30%) | 17 | trace.(*batchSpanProcessor).exportSpans (17) |

**grafana** (571 needles; 1 rows)

| types | most needles in one call | calls at the min share | in the functions (calls) |
|---|---|---|---|
| github.com/prometheus/alertmanager/notify.RoutingStage | 143 (25%) | 3 | notify.RoutingStage.Exec (3) |

**kube-apiserver** (120 needles; 30 rows, the top 10)

| types | most needles in one call | calls at the min share | in the functions (calls) |
|---|---|---|---|
| k8s.io/kubernetes/cmd/kube-apiserver/app.Config | 93 (78%) | 1 | app.(*Config).Complete (1) |
| k8s.io/kubernetes/pkg/controlplane.Config | 72 (60%) | 4 | controlplane.(*Config).createLeaseReconciler (1); app.(*Config).Complete (1); controlplane.(*Config).createEndpointReconciler (1) |
| k8s.io/kube-aggregator/pkg/apiserver.Config | 67 (56%) | 1 | app.(*Config).Complete (1) |
| k8s.io/kubernetes/pkg/controlplane/apiserver.Config | 66 (55%) | 4 | controlplane.(*Config).Complete (1); controlplane.(*Config).createEndpointReconciler (1); controlplane.(*Config).createLeaseReconciler (1) |
| k8s.io/kubernetes/pkg/controlplane.CompletedConfig<br>k8s.io/kubernetes/pkg/controlplane.completedConfig | 66 (55%) | 2 | controlplane.CompletedConfig.StorageProviders (1); controlplane.CompletedConfig.New (1) |
| k8s.io/kube-aggregator/pkg/apiserver.completedConfig | 66 (55%) | 1 | apiserver.completedConfig.NewWithDelegate (1) |
| k8s.io/apiserver/pkg/server.Config | 65 (54%) | 8 | controlplane.(*Config).createLeaseReconciler (1); apiserver.completedConfig.NewWithDelegate (1); apiserver.completedConfig.New (1) |
| k8s.io/apiextensions-apiserver/pkg/apiserver.Config<br>k8s.io/apiserver/pkg/server.RecommendedConfig | 65 (54%) | 1 | app.(*Config).Complete (1) |
| k8s.io/apiserver/pkg/server.CompletedConfig<br>k8s.io/apiserver/pkg/server.completedConfig | 64 (53%) | 4 | controlplane.CompletedConfig.New (1); controlplane.CompletedConfig.StorageProviders (1); apiserver.completedConfig.NewWithDelegate (1) |
| k8s.io/apiextensions-apiserver/pkg/apiserver.completedConfig | 64 (53%) | 1 | apiserver.completedConfig.New (1) |

**prometheus** (159 needles; 35 rows, the top 10)

| types | most needles in one call | calls at the min share | in the functions (calls) |
|---|---|---|---|
| github.com/prometheus/prometheus/scrape.Manager | 127 (80%) | 479 | scrape.(*targetScraper).scrape (30); remote.(*QueueManager).sendMetadataWithBackoff (30); scrape.(*scrapePool).sync (30) |
| github.com/prometheus/prometheus/scrape.scrapePool | 127 (80%) | 407 | scrape.(*targetScraper).scrape (30); remote.(*shards).sendSamples (30); scrape.(*scrapePool).Sync (30) |
| github.com/prometheus/prometheus/storage/remote.Storage | 127 (80%) | 406 | remote.(*QueueManager).sendMetadataWithBackoff (30); remote.(*QueueManager).sendWriteRequestWithBackoff (30); scrape.(*targetScraper).scrape (30) |
| *github.com/prometheus/prometheus/scrape.Manager | 127 (80%) | 374 | scrape.(*targetScraper).scrape (30); remote.(*QueueManager).sendMetadataWithBackoff (30); scrape.(*scrapePool).sync (30) |
| github.com/prometheus/prometheus/storage/remote.MetadataWatcher | 127 (80%) | 346 | remote.(*QueueManager).sendMetadataWithBackoff (30); remote.(*QueueManager).sendWriteRequestWithBackoff (30); remote.(*shards).sendSamplesWithBackoff (30) |
| github.com/prometheus/prometheus/storage/remote.QueueManager | 127 (80%) | 323 | remote.(*QueueManager).sendMetadataWithBackoff (30); remote.(*shards).sendSamples (30); remote.(*shards).sendSamplesWithBackoff (30) |
| github.com/prometheus/prometheus/storage/remote.WriteStorage | 127 (80%) | 240 | v1.(*API).respond (30); remote.(*MetadataWatcher).collect (30); scrape.(*Manager).reload (30) |
| *github.com/prometheus/prometheus/storage/remote.QueueManager | 127 (80%) | 219 | remote.(*QueueManager).AppendWatcherMetadata (30); remote.(*shards).sendSamples (30); remote.(*QueueManager).sendMetadataWithBackoff (30) |
| github.com/prometheus/prometheus/storage/remote.shards | 127 (80%) | 218 | remote.(*shards).sendSamplesWithBackoff (30); remote.(*shards).sendSamples (30); remote.(*QueueManager).AppendWatcherMetadata (30) |
| *main.readyScrapeManager<br>main.readyScrapeManager | 126 (79%) | 388 | scrape.(*scrapePool).sync (30); remote.(*MetadataWatcher).collect (30); remote.(*shards).sendSamplesWithBackoff (30) |

