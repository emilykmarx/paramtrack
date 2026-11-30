# Whole-config holder types, per module

Types a function can hold that contain (nearly) all of a module's config. argmatch matches every value in one, which
says nothing about which values the function uses (a false positive), and walking it is slow. Candidates for argmatch
to ignore: paramtrack adds each config source's root (module.py CONFIG_SOURCES) to argmatch's IGNORETYPES
(Workflow.argmatch_args), and these are in each module.py's ARGMATCH_ARGS IGNORETYPES.

Picked from the data below (stats/argmatch/argmatch_stats.py's "Types holding much of the config", on
results/runs/2026-11-29-all6-flags): the types through
which one call matched most of the module's keys, keeping the ones whose job is to hold config (configs and
options built from it), not runtime components that reach much of it through pointers (e.g. Prometheus'
scrape.Manager), whose functions may really use what they reach.

| module | holder types (besides the roots) | why |
|---|---|---|
| alertmanager | none | config.Config, the root, holds 99% of its keys (through config.Coordinator); ignoring the root covers it |
| caddy | github.com/caddyserver/caddy/v2.Context | 92% of its keys in one call, in 230 calls: a Caddy context holds the whole loaded config (the root, v2.Config, has 17% of match rows through it), and every app and module holds a context, e.g. caddytls.TLS (92%), caddypki.CA (87%), reverseproxy.Handler (83%) reach the config through theirs |
| etcd | go.etcd.io/etcd/server/v3/embed.Config, go.etcd.io/etcd/server/v3/config.ServerConfig | the root (embed.configYAML) is only the YAML wrapper of embed.Config, which the server holds (embed.Etcd, 70%), and copies into config.ServerConfig (EtcdServer.Cfg: 70%, in 62 calls) |
| grafana | none | no type reaches more than a third of its keys in one call (eval.conditionEvaluator: 33%) (its provisioning configs aren't held whole) |
| kube-apiserver | k8s.io/kubernetes/cmd/kube-apiserver/app/options.CompletedOptions and completedOptions; k8s.io/kubernetes/cmd/kube-apiserver/app.Config; k8s.io/kubernetes/pkg/controlplane.Config, CompletedConfig, completedConfig; k8s.io/kubernetes/pkg/controlplane/apiserver.Config, CompletedConfig, completedConfig; k8s.io/apiserver/pkg/server.Config, RecommendedConfig, CompletedConfig, completedConfig; k8s.io/kube-aggregator/pkg/apiserver.Config, completedConfig; k8s.io/apiextensions-apiserver/pkg/apiserver.Config, completedConfig | the configs the API server builds from its options (the flags root, options.ServerRunOptions) and config files: 51-75% of its keys each, in the few calls that build them (app.(*Config).Complete, controlplane.CompletedConfig.New, ...) |
| prometheus | none yet (see below) | the root, config.Config, has no match rows through it; the 66% types (scrape.Manager, storage/remote.Storage, QueueManager, ...) are runtime components sharing state through pointers |

**Prometheus' 66% types** (80% of needles) all reach the same keys because of pointers back to the scrape manager. In the call that
matched 127 needles (63 keys) through scrape.Manager, the types below it that most of the needles pass through are scrape.scrapePool
(99%), scrape.scrapeMetrics (96%), scrape.MetadataMetricsCollector (95%) and storage.fanout (93%). The paths:
`m.scrapePools[].metrics.targetMetadataCache.TargetsGatherer...`: each scrape pool's metrics have a
MetadataMetricsCollector whose TargetsGatherer is the scrape manager itself, so every pool reaches every other pool's
targets and configs; and `m.scrapePools[].appendable...`: the appender (storage.fanout) leads to tsdb's metrics registry
(config values as metric label values) and to remote storage, whose metadata watcher points back to the manager
(`metadataWatcher.managerGetter`, main.readyScrapeManager). Ignoring the back-pointers (scrape.MetadataMetricsCollector,
main.readyScrapeManager) would cut the cycles without hiding a function's own data; not done yet.



## Data: argmatch_stats.py's "Types holding much of the config" on results/runs/2026-11-29-all6-flags

The types through which one call matched (needles standing for) at least 25% of the module's matched keys (matched in all calls; type rows left out), largest share first: a value holding (nearly) the whole config matches every value in it, which says nothing about which values its function uses, and is slow to walk (candidates for module.py's ARGMATCH_ARGS IGNORETYPES; stats/argmatch/CONFIG_HOLDERS.md). Types the same calls reach the same keys through are one row (a chain of containers). Marked: types in argmatch's IGNORETYPES (module.py's, and the config roots paramtrack adds; argmatch didn't walk them, so they're here only through another way in, e.g. a pointer), and unmarshaler types.

**alertmanager** (153 keys; 5 rows)

| types | most keys in one call | calls at the min share | in the functions (calls) |
|---|---|---|---|
| github.com/prometheus/alertmanager/config.Config<br>github.com/prometheus/alertmanager/config.Coordinator | 152 (99%) | 3 | config.(*Coordinator).notifySubscribers (2); config.(*Coordinator).Reload (1) |
| github.com/prometheus/alertmanager/config.Receiver | 137 (90%) | 3 | config.(*Coordinator).notifySubscribers (2); config.(*Coordinator).Reload (1) |
| github.com/prometheus/alertmanager/notify.MultiStage<br>github.com/prometheus/alertmanager/notify.RoutingStage | 63 (41%) | 20 | notify.RoutingStage.Exec (20) |
| *github.com/prometheus/alertmanager/notify.DedupStage<br>*github.com/prometheus/alertmanager/notify.Integration<br>github.com/prometheus/alertmanager/notify.DedupStage<br>github.com/prometheus/alertmanager/notify.FanoutStage<br>github.com/prometheus/alertmanager/notify.Integration | 56 (37%) | 19 | notify.RoutingStage.Exec (19) |
| *github.com/prometheus/alertmanager/notify.RetryStage<br>github.com/prometheus/alertmanager/notify.RetryStage | 56 (37%) | 18 | notify.RoutingStage.Exec (18) |

**caddy** (892 keys; 22 rows, the top 10)

| types | most keys in one call | calls at the min share | in the functions (calls) |
|---|---|---|---|
| github.com/caddyserver/caddy/v2.Context | 819 (92%) | 230 | caddypki.(*adminAPI).handleAPIEndpoints (30); reverseproxy.(*Handler).doActiveHealthCheck (30); caddypki.(*adminAPI).handleCACerts (30) |
| github.com/caddyserver/caddy/v2/modules/caddytls.TLS | 819 (92%) | 130 | reverseproxy.(*Handler).doActiveHealthCheck (25); reverseproxy.(*Handler).doActiveHealthCheckForAllHosts (25); caddypki.(*adminAPI).handleCACerts (24) |
| *github.com/caddyserver/caddy/v2/modules/caddytls.StorageLoader<br>github.com/caddyserver/caddy/v2/modules/caddytls.StorageLoader | 819 (92%) | 121 | reverseproxy.(*Handler).doActiveHealthCheck (24); reverseproxy.(*Handler).doActiveHealthCheckForAllHosts (24); caddypki.(*adminAPI).handleCACerts (21) |
| *github.com/caddyserver/caddy/v2/modules/caddytls.InternalIssuer<br>github.com/caddyserver/caddy/v2/modules/caddytls.InternalIssuer | 780 (87%) | 230 | caddypki.(*adminAPI).handleCACerts (30); caddypki.(*adminAPI).handleAPIEndpoints (30); reverseproxy.(*Handler).doActiveHealthCheck (30) |
| github.com/caddyserver/caddy/v2/modules/caddypki.CA | 780 (87%) | 230 | caddypki.(*adminAPI).handleCACerts (30); reverseproxy.(*Handler).doActiveHealthCheckForAllHosts (30); caddypki.(*adminAPI).handleAPIEndpoints (30) |
| github.com/caddyserver/certmagic.Config | 780 (87%) | 68 | certmagic.(*Config).loadCertResource (12); certmagic.(*Config).loadCertResourceAnyIssuer (12); certmagic.Config.makeCertificateWithOCSP (8) |
| github.com/caddyserver/caddy/v2/modules/caddyhttp/reverseproxy.Handler | 738 (83%) | 165 | reverseproxy.(*Handler).doActiveHealthCheckForAllHosts (30); reverseproxy.(*Handler).doActiveHealthCheck (30); reverseproxy.(*Handler).handleUpgradeResponse (16) |
| *github.com/caddyserver/caddy/v2/modules/caddyhttp/reverseproxy.Handler | 737 (83%) | 108 | caddypki.(*adminAPI).handleCACerts (15); caddypki.(*adminAPI).handleAPIEndpoints (15); caddytls.(*TLS).Manage (10) |
| github.com/caddyserver/caddy/v2/modules/caddypki.adminAPI | 718 (80%) | 60 | caddypki.(*adminAPI).handleAPIEndpoints (30); caddypki.(*adminAPI).handleCACerts (30) |
| *github.com/caddyserver/caddy/v2/modules/caddytls.TLS | 712 (80%) | 125 | reverseproxy.(*Handler).doActiveHealthCheck (25); reverseproxy.(*Handler).doActiveHealthCheckForAllHosts (25); caddypki.(*adminAPI).handleCACerts (24) |

**etcd** (10 keys; 5 rows)

| types | most keys in one call | calls at the min share | in the functions (calls) |
|---|---|---|---|
| *go.etcd.io/etcd/server/v3/etcdserver.EtcdServer<br>*go.etcd.io/etcd/server/v3/etcdserver.applierV3backend<br>*go.etcd.io/etcd/server/v3/etcdserver.authApplierV3<br>*go.etcd.io/etcd/server/v3/etcdserver.backendQuota<br>*go.etcd.io/etcd/server/v3/etcdserver.corruptionChecker<br>*go.etcd.io/etcd/server/v3/etcdserver.quotaApplierV3<br>*go.etcd.io/etcd/server/v3/etcdserver/api/rafthttp.Transport<br>*go.etcd.io/etcd/server/v3/etcdserver/api/v3compactor.Periodic<br>... 13 more | 7 (70%) | 62 | v3rpc.(*watchServer).Watch (30); v3rpc.(*serverWatchStream).sendLoop (30); embed.(*Etcd).serveClients (1) |
| go.etcd.io/etcd/server/v3/etcdserver/api/v3rpc.serverWatchStream | 7 (70%) | 30 | v3rpc.(*serverWatchStream).sendLoop (30) |
| go.etcd.io/etcd/server/v3/etcdserver/api/v3rpc.watchServer | 7 (70%) | 30 | v3rpc.(*watchServer).Watch (30) |
| go.etcd.io/etcd/server/v3/embed.Etcd | 7 (70%) | 2 | embed.(*Etcd).serveClients (1); embed.(*Etcd).serveMetrics (1) |
| go.opentelemetry.io/otel/sdk/trace.batchSpanProcessor | 3 (30%) | 17 | trace.(*batchSpanProcessor).exportSpans (17) |

**grafana** (483 keys; 37 rows, the top 10)

| types | most keys in one call | calls at the min share | in the functions (calls) |
|---|---|---|---|
| github.com/grafana/grafana/pkg/services/ngalert/eval.conditionEvaluator | 160 (33%) | 60 | eval.(*conditionEvaluator).Evaluate (30); eval.(*conditionEvaluator).EvaluateRaw (30) |
| github.com/prometheus/alertmanager/notify.MultiStage<br>github.com/prometheus/alertmanager/notify.RoutingStage | 144 (30%) | 18 | notify.RoutingStage.Exec (18) |
| github.com/grafana/grafana/pkg/services/datasourceproxy.DataSourceProxyService<br>github.com/grafana/grafana/pkg/services/ngalert/api.AlertingProxy<br>github.com/grafana/grafana/pkg/services/ngalert/api.LotexProm<br>github.com/grafana/grafana/pkg/services/ngalert/api.PrometheusApiHandler | 144 (30%) | 15 | api.(*PrometheusApiHandler).RouteGetGrafanaRuleStatuses (15) |
| github.com/grafana/grafana/pkg/services/ngalert/schedule.recordingRule | 143 (30%) | 89 | schedule.(*recordingRule).doEvaluate (30); schedule.(*recordingRule).buildAndExecutePipeline (30); schedule.(*recordingRule).tryEvaluation (29) |
| *github.com/grafana/grafana/pkg/services/datasources/service.CacheServiceImpl<br>github.com/grafana/grafana/pkg/services/datasources/service.CacheServiceImpl | 141 (29%) | 104 | schedule.(*recordingRule).buildAndExecutePipeline (30); schedule.(*recordingRule).doEvaluate (30); schedule.(*recordingRule).tryEvaluation (29) |
| *github.com/grafana/grafana/pkg/services/ngalert/eval.evaluatorImpl<br>github.com/grafana/grafana/pkg/services/ngalert/eval.evaluatorImpl | 141 (29%) | 89 | schedule.(*recordingRule).buildAndExecutePipeline (30); schedule.(*recordingRule).doEvaluate (30); schedule.(*recordingRule).tryEvaluation (29) |
| *github.com/grafana/grafana/pkg/services/accesscontrol/acimpl.Service<br>*github.com/grafana/grafana/pkg/services/authz/rbac/store.StaticPermissionStore<br>*github.com/grafana/grafana/pkg/services/authz/rbac/store.UnionPermissionStore<br>github.com/grafana/grafana/pkg/services/accesscontrol/acimpl.Service<br>github.com/grafana/grafana/pkg/services/authz/rbac.Service<br>github.com/grafana/grafana/pkg/services/authz/rbac/store.StaticPermissionStore<br>github.com/grafana/grafana/pkg/services/authz/rbac/store.UnionPermissionStore | 141 (29%) | 83 | rbac.(*Service).BatchCheck (15); rbac.(*Service).checkPermission (15); rbac.(*Service).checkInheritedPermissions (15) |
| *github.com/grafana/grafana/pkg/services/apiserver/client.k8sHandler<br>*github.com/grafana/grafana/pkg/services/folder/folderimpl.FolderUnifiedStoreImpl<br>github.com/grafana/grafana/pkg/services/apiserver/client.k8sHandler<br>github.com/grafana/grafana/pkg/services/folder/folderimpl.FolderUnifiedStoreImpl<br>github.com/grafana/grafana/pkg/services/folder/folderimpl.Service | 140 (29%) | 30 | folderimpl.(*Service).GetFolders (15); folderimpl.(*Service).Get (8); alerting.(*defaultAlertRuleProvisioner).getOrCreateFolderFullpath (1) |
| *github.com/grafana/grafana/pkg/services/user/userimpl.Service<br>github.com/grafana/grafana/pkg/services/user/userimpl.Service | 140 (29%) | 30 | folderimpl.(*Service).GetFolders (15); folderimpl.(*Service).Get (8); alerting.(*defaultAlertRuleProvisioner).getOrCreateFolderFullpath (1) |
| *github.com/grafana/grafana/pkg/services/user/userimpl.LegacyService<br>github.com/grafana/grafana/pkg/services/user/userimpl.LegacyService | 140 (29%) | 24 | folderimpl.(*Service).GetFolders (15); folderimpl.(*Service).Get (7); folderimpl.(*Service).returnFirstFolderSearchResult (1) |

**kube-apiserver** (93 keys; 20 rows, the top 10)

| types | most keys in one call | calls at the min share | in the functions (calls) |
|---|---|---|---|
| k8s.io/kubernetes/cmd/kube-apiserver/app.Config | 70 (75%) | 1 | app.(*Config).Complete (1) |
| k8s.io/kubernetes/pkg/controlplane.Config | 51 (55%) | 4 | app.(*Config).Complete (1); controlplane.(*Config).Complete (1); controlplane.(*Config).createLeaseReconciler (1) |
| k8s.io/kubernetes/cmd/kube-apiserver/app/options.CompletedOptions<br>k8s.io/kubernetes/cmd/kube-apiserver/app/options.completedOptions | 50 (54%) | 1 | app.(*Config).Complete (1) |
| k8s.io/kube-aggregator/pkg/apiserver.Config | 48 (52%) | 1 | app.(*Config).Complete (1) |
| k8s.io/kubernetes/pkg/controlplane/apiserver.Config | 47 (51%) | 4 | controlplane.(*Config).createEndpointReconciler (1); controlplane.(*Config).createLeaseReconciler (1); controlplane.(*Config).Complete (1) |
| k8s.io/kube-aggregator/pkg/apiserver.completedConfig | 47 (51%) | 1 | apiserver.completedConfig.NewWithDelegate (1) |
| k8s.io/apiserver/pkg/server.Config | 46 (49%) | 8 | apiserver.completedConfig.NewWithDelegate (1); app.(*Config).Complete (1); controlplane.(*Config).Complete (1) |
| k8s.io/apiextensions-apiserver/pkg/apiserver.Config<br>k8s.io/apiserver/pkg/server.RecommendedConfig | 46 (49%) | 1 | app.(*Config).Complete (1) |
| k8s.io/apiserver/pkg/server.CompletedConfig<br>k8s.io/apiserver/pkg/server.completedConfig | 45 (48%) | 4 | controlplane.CompletedConfig.StorageProviders (1); apiserver.completedConfig.NewWithDelegate (1); apiserver.completedConfig.New (1) |
| k8s.io/kubernetes/pkg/controlplane.CompletedConfig<br>k8s.io/kubernetes/pkg/controlplane.completedConfig | 45 (48%) | 2 | controlplane.CompletedConfig.StorageProviders (1); controlplane.CompletedConfig.New (1) |

**prometheus** (95 keys; 30 rows, the top 10)

| types | most keys in one call | calls at the min share | in the functions (calls) |
|---|---|---|---|
| github.com/prometheus/prometheus/scrape.Manager | 63 (66%) | 442 | remote.(*MetadataWatcher).collect (30); scrape.(*Manager).reload (30); remote.(*shards).sendSamplesWithBackoff (30) |
| github.com/prometheus/prometheus/scrape.scrapePool | 63 (66%) | 407 | scrape.(*scrapePool).sync (30); remote.(*shards).sendSamples (30); remote.(*shards).sendSamplesWithBackoff (30) |
| *github.com/prometheus/prometheus/scrape.Manager | 63 (66%) | 374 | remote.(*MetadataWatcher).collect (30); scrape.(*Manager).reload (30); scrape.(*targetScraper).scrape (30) |
| github.com/prometheus/prometheus/storage/remote.QueueManager | 63 (66%) | 355 | remote.(*MetadataWatcher).collect (30); remote.(*shards).sendSamplesWithBackoff (30); remote.(*QueueManager).sendWriteRequestWithBackoff (30) |
| github.com/prometheus/prometheus/storage/remote.MetadataWatcher | 63 (66%) | 348 | remote.(*MetadataWatcher).collect (30); remote.(*shards).sendSamples (30); remote.(*QueueManager).AppendWatcherMetadata (30) |
| github.com/prometheus/prometheus/storage/remote.Storage | 63 (66%) | 240 | remote.(*QueueManager).AppendWatcherMetadata (30); scrape.(*scrapePool).Sync (30); remote.(*MetadataWatcher).collect (30) |
| github.com/prometheus/prometheus/storage/remote.WriteStorage | 63 (66%) | 238 | scrape.(*Manager).reload (30); remote.(*QueueManager).AppendWatcherMetadata (30); remote.(*MetadataWatcher).collect (30) |
| *github.com/prometheus/prometheus/storage/remote.QueueManager | 63 (66%) | 235 | remote.(*QueueManager).sendMetadataWithBackoff (30); remote.(*QueueManager).AppendWatcherMetadata (30); remote.(*MetadataWatcher).collect (30) |
| github.com/prometheus/prometheus/storage/remote.shards | 63 (66%) | 234 | remote.(*QueueManager).sendMetadataWithBackoff (30); remote.(*QueueManager).AppendWatcherMetadata (30); remote.(*shards).sendSamplesWithBackoff (30) |
| *main.readyScrapeManager<br>main.readyScrapeManager | 61 (64%) | 351 | remote.(*QueueManager).AppendWatcherMetadata (30); v1.(*API).respond (30); remote.(*MetadataWatcher).collect (30) |

