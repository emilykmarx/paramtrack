# Example


The example below samples one full key per "coverage tier" (see STATISTICS.md), and shows it traced through the inputs and outputs of the workflow, for each step it gets through.

The rows come from the full run `results/runs/2026-11-30-all6-caps` ([scripts/full_run.sh](../scripts/full_run.sh)), whose Prometheus config is [concreteconfig/prometheus/config/config.yaml](../concreteconfig/prometheus/config/config.yaml).

| Tier | Full key | Concrete config value |
|---|---|---|
| not documented | `scrape_configs.basic_auth.password_ref` | (not set) |
| documented | `remote_write.sigv4.role_arn` | (not set) |
| in concrete config | `global.scrape_interval` | `5s` |
| searched | `alerting.alertmanagers.kubernetes_sd_configs.tls_config.ca_file` | `/var/run/secrets/kubernetes.io/serviceaccount/ca.crt` |
| matched | `remote_write.sigv4.access_key` | `ccfg-remote-write-sigv4-access-key` |

### Module source code
The struct field each key's last segment comes from:

<small>

```
# prometheus/common@v0.62.0 config/http_config.go:140, in type BasicAuth
PasswordRef string `yaml:"password_ref,omitempty" json:"password_ref,omitempty"`
# prometheus/sigv4@v0.1.1 sigv4_config.go:30, in type SigV4Config
RoleARN string `yaml:"role_arn,omitempty"`
# prometheus config/config.go:442, in type GlobalConfig
ScrapeInterval model.Duration `yaml:"scrape_interval,omitempty"`
# prometheus/common@v0.62.0 config/http_config.go:1115, in type TLSConfig
CAFile string `yaml:"ca_file,omitempty" json:"ca_file,omitempty"`
# prometheus/sigv4@v0.1.1 sigv4_config.go:27, in type SigV4Config
AccessKey string `yaml:"access_key,omitempty"`
```

</small>

### `unmarshaler_subgraph.text`
The vertex holding each field, with the field's `Tags` and `FieldKinds` entries (`github.com/prometheus` prefix cut):

<small>

```
common/config.BasicAuth   Tags[PasswordRef]='yaml:"password_ref,omitempty" json:"password_ref,omitempty"'  FieldKinds[PasswordRef]=string
sigv4.SigV4Config         Tags[RoleARN]='yaml:"role_arn,omitempty"'                                        FieldKinds[RoleARN]=string
/config.GlobalConfig      Tags[ScrapeInterval]='yaml:"scrape_interval,omitempty"'                          FieldKinds[ScrapeInterval]=number
common/config.TLSConfig   Tags[CAFile]='yaml:"ca_file,omitempty" json:"ca_file,omitempty"'                 FieldKinds[CAFile]=string
sigv4.SigV4Config         Tags[AccessKey]='yaml:"access_key,omitempty"'                                    FieldKinds[AccessKey]=string
```

</small>

### `full_keys.yaml`
<table width="100%" style="table-layout: fixed"><tr><td valign="top" width="50%">

Each key's line, with its parents' lines:

<small>

```
scrape_configs:  # 172 keys: 147 documented
    basic_auth:  # 6 keys: 4 documented
        password_ref: {}  # not documented; string
global:  # 16 keys: 16 documented
    scrape_interval: {}  # documented; number
alerting:  # 156 keys: 131 documented
    alertmanagers:  # 149 keys: 124 documented
        kubernetes_sd_configs:  # 67 keys: 55 documented
            tls_config:  # 13 keys: 10 documented
                ca_file: {}  # documented; string
remote_write:  # 98 keys: 85 documented
    sigv4:  # 6 keys: 5 documented
        access_key: {}  # documented; string
        role_arn: {}  # documented; string
```

</small>

</td><td valign="top" width="50%">

### concrete config
Notice `password_ref` and `role_arn` aren't set.

<small>

```
global:
  scrape_interval: 5s

alerting:
  alertmanagers:
  - kubernetes_sd_configs:
    - role: pod
      ...
      tls_config:
        ca_file: /var/run/secrets/kubernetes.io/serviceaccount/ca.crt

remote_write:
- url: http://prometheus-sink.prombench-16075.svc:9011/sink/prw
  name: ccfg-remote-write-name-11
  ...
  sigv4:
    region: ccfg-remote-write-sigv4-region
    access_key: ccfg-remote-write-sigv4-access-key
    secret_key: ccfg-remote-write-sigv4-secret-key
    profile: ccfg-remote-write-sigv4-profile
```

</small>

</td></tr></table>

### `configkeys.csv`
(long cells shortened with `...`, `github.com/prometheus` prefix cut, Unmarshaler and Num Unmarshalers columns removed).

Notice the two keys not in the concrete config have no concrete key or values.

| <small>full key</small> | <small>concrete key</small> | <small>values</small> | <small>value kind</small> | <small>Unmarshaler Path</small> | <small>section</small> | <small>section keys</small> |
|---|---|---|---|---|---|---|
| <small>`scrape_configs.basic_auth.password_ref`</small> |  |  | <small>`string`</small> | <small>`/config.Config => /config.ScrapeConfig => common/config.HTTPClientConfig => common/config.BasicAuth`</small> | <small>`scrape_configs.basic_auth @ common/config.BasicAuth`</small> | <small>`scrape_configs.basic_auth.password; scrape_configs.basic_auth.password_file; scrape_configs.basic_auth.password_ref; scrape_configs.basic_auth.username; scrape_configs.basic_auth.username_file; scrape_configs.basic_auth.username_ref`</small> |
| <small>`remote_write.sigv4.role_arn`</small> |  |  | <small>`string`</small> | <small>`/config.Config => /config.RemoteWriteConfig => sigv4.SigV4Config`</small> | <small>`remote_write.sigv4 @ sigv4.SigV4Config`</small> | <small>`remote_write.sigv4.access_key; remote_write.sigv4.profile; remote_write.sigv4.region; remote_write.sigv4.role_arn; remote_write.sigv4.secret_key; remote_write.sigv4.use_fips_sts_endpoint`</small> |
| <small>`global.scrape_interval`</small> | <small>`global.scrape_interval`</small> | <small>`["5s"]`</small> | <small>`number`</small> | <small>`/config.Config => /config.GlobalConfig`</small> | <small>`global @ /config.GlobalConfig`</small> | <small>`global.body_size_limit; global.evaluation_interval; global.external_labels.*; ...; global.scrape_interval; ...`</small> |
| <small>`alerting.alertmanagers.kubernetes_sd_configs.tls_config.ca_file`</small> | <small>`alerting.alertmanagers.kubernetes_sd_configs.tls_config.ca_file`</small> | <small>`["/var/run/secrets/kubernetes.io/serviceaccount/ca.crt"]`</small> | <small>`string`</small> | <small>`/config.Config => /config.AlertingConfig => /config.AlertmanagerConfigs => /config.AlertmanagerConfig => /discovery/kubernetes.SDConfig => common/config.HTTPClientConfig => common/config.TLSConfig`</small> | <small>`alerting.alertmanagers.kubernetes_sd_configs.tls_config @ common/config.TLSConfig`</small> | <small>`alerting.alertmanagers.kubernetes_sd_configs.tls_config.ca; alerting.alertmanagers.kubernetes_sd_configs.tls_config.ca_file; ...; alerting.alertmanagers.kubernetes_sd_configs.tls_config.server_name`</small> |
| <small>`remote_write.sigv4.access_key`</small> | <small>`remote_write.sigv4.access_key`</small> | <small>`["ccfg-remote-write-sigv4-access-key"]`</small> | <small>`string`</small> | <small>`/config.Config => /config.RemoteWriteConfig => sigv4.SigV4Config`</small> | <small>`remote_write.sigv4 @ sigv4.SigV4Config`</small> | <small>`remote_write.sigv4.access_key; remote_write.sigv4.profile; remote_write.sigv4.region; remote_write.sigv4.role_arn; remote_write.sigv4.secret_key; remote_write.sigv4.use_fips_sts_endpoint`</small> |

<table width="100%" style="table-layout: fixed"><tr><td valign="top" width="50%">

### `param_values.txt`

Notice `5s` isn't there: `--strings-only` leaves out numbers, so `global.scrape_interval`'s rows stop here.

<small>

```
/var/run/secrets/kubernetes.io/serviceaccount/ca.crt
ccfg-remote-write-sigv4-access-key
```

</small>

</td><td valign="top" width="50%">

### `param_keys.txt`

Notice `/var/run/secrets/kubernetes.io/serviceaccount/ca.crt` is an ambiguous value: 4 concrete keys (the service account's CA, which every in-cluster client's TLS config names). Most values stand for one key: the concrete config gives each key its own value, named after the key, where it can.

<small>

```
/var/run/secrets/kubernetes.io/serviceaccount/ca.crt:alerting.alertmanagers.tls_config.ca_file,alerting.alertmanagers.kubernetes_sd_configs.tls_config.ca_file,scrape_configs.tls_config.ca_file,scrape_configs.kubernetes_sd_configs.tls_config.ca_file
ccfg-remote-write-sigv4-access-key:remote_write.sigv4.access_key
```

</small>

</td></tr></table>

### `events.jsonl` (`stacklog.txt` is a reformatted version)
The request that contains `remote_write.sigv4.access_key` (other fields, e.g. `ancestry` and `call_chain`, omitted; the rest of `stack` omitted):

<small>

```
{"kind": "Request sent", "message": {"req.Method": "POST", "req.URL.Host": "prometheus-sink.prombench-16075.svc:9011", "req.URL.Path": "/sink/prw", "req.URL.RawQuery": ""}, "context": {"source": "req.Context()", "type": "context.Context", "context_id": "id:469"}, "request_id": {"method": "POST", "host": "prometheus-sink.prombench-16075.svc:9011", "path": "/sink/prw"}, "api_id": "github.com/prometheus"}
goroutine 1042 [running]:
net/http.(*Transport).roundTrip(...)
net/http.(*Transport).RoundTrip(...)
sigv4.(*sigV4RoundTripper).RoundTrip(...)
	/go/pkg/mod/github.com/prometheus/sigv4@v0.1.1/sigv4.go:151 +0x943
go.opentelemetry.io/contrib/instrumentation/net/http/otelhttp.(*Transport).RoundTrip(...)
net/http.send(...)
```

</small>

Notice `sigV4RoundTripper.RoundTrip` appears in the chain, so argmatch will instrument it.

### `matches.csv`
Notice `/var/run/secrets/kubernetes.io/serviceaccount/ca.crt` has no rows of its own: it's in a value of one of the config's own types (`config.AlertmanagerConfig`, and `kubernetes.SDConfig` in it), which argmatch walks only until its first match, and then reports as a type row. The Alertmanager config's first match is `http`, its `scheme`, so the CA path isn't reached, e.g. (300 such rows each in `notifier.Manager`'s `sendAll`, `sendOne` and `sendOneBatch`):

| <small>needle</small> | <small>function</small> | <small>expression</small> | <small>call</small> | <small>types</small> |
|---|---|---|---|---|
| <small>`argmatch-unmarshaler:github.com/prometheus/prometheus/config.AlertmanagerConfig @ http`</small> | <small>`prometheus/notifier.(*Manager).Run`</small> | <small>`n.alertmanagers["config-3"].cfg`</small> | <small>`308`</small> | <small>`prometheus/notifier.Manager,prometheus/notifier.alertmanagerSet,prometheus/config.AlertmanagerConfig`</small> |

So `alerting.alertmanagers.kubernetes_sd_configs.tls_config.ca_file` stays in the "searched" tier, but it still gets evidence: step 7 expands a type row into the keys under the type at its needle's key, which include this one.

`ccfg-remote-write-sigv4-access-key` has 40 match rows, in 20 calls, all of `sigV4RoundTripper.RoundTrip` (functions in generic message plumbing such as otelhttp's `Transport.RoundTrip` aren't instrumented). One of its matches (the `types` column runs to the end of the row):


| <small>needle</small> | <small>function</small> | <small>expression</small> | <small>call</small> | <small>types</small> |
|---|---|---|---|---|
| <small>`ccfg-remote-write-sigv4-access-key`</small> | <small>`sigv4.(*sigV4RoundTripper).RoundTrip`</small> | <small>`rt.signer.Credentials.creds.AccessKeyID`</small> | <small>`584`</small> | <small>`sigv4.sigV4RoundTripper,github.com/aws/aws-sdk-go/aws/signer/v4.Signer,github.com/aws/aws-sdk-go/aws/credentials.Credentials,github.com/aws/aws-sdk-go/aws/credentials.Value`</small> |

### `matches.calls.csv`
Call 584's row (columns `call,function,ancestry,stack`), with its ancestry and stack shortened:

<small>

```
584,sigv4.(*sigV4RoundTripper).RoundTrip,
  ancestry: goroutine 1042
            created by prometheus/storage/remote.(*shards).start in goroutine 91
            [originating from goroutine 91]:
            prometheus/storage/remote.(*shards).start(...)
            prometheus/storage/remote.(*QueueManager).Start(...)
            prometheus/storage/remote.(*WriteStorage).ApplyConfig(...)
            ...
  stack:    goroutine 1042 [running]:
            sigv4.(*sigV4RoundTripper).RoundTrip(...)
            	/go/pkg/mod/github.com/prometheus/sigv4@v0.1.1/sigv4.go:105 +0x11c
            go.opentelemetry.io/contrib/instrumentation/net/http/otelhttp.(*Transport).RoundTrip(...)
            net/http.send(...)
            ...
            prometheus/storage/remote.(*Client).Store(...)
            ...
```

</small>

### `joined.csv`
The request above. Its response (`Response received`, `/sink/prw`) has rows for other needles, but none for this one, so `label_keys.csv` has no response rows for this section:

| <small>message_kind</small> | <small>message_label</small> | <small>needle</small> |
|---|---|---|
| <small>`Request sent`</small> | <small>`{api_id: github.com/prometheus, method: POST, path: /sink/prw}`</small> | <small>`ccfg-remote-write-sigv4-access-key`</small> |

### `label_keys.csv`
The request's rows for the section of `remote_write.sigv4.access_key`. `section_keys` is the same in each: `remote_write.sigv4.access_key; remote_write.sigv4.profile; remote_write.sigv4.region; remote_write.sigv4.role_arn; remote_write.sigv4.secret_key; remote_write.sigv4.use_fips_sts_endpoint`.

- **Evidence rows** (the first 3): `access_key`, `region` and `secret_key` were matched in calls that join with the request, so each has confidence 1.
- **Inferred rows** (the last 3): the section's other keys weren't matched for the request, so each gets the share of the section that's evidence: 3 of its 6 keys (`confidence_all` 0.5), and 3 of its 4 eligible keys (`confidence_eligible` 0.75). `profile` is eligible (the concrete config sets it, and its value was searched for) but wasn't matched: with static credentials, the signer doesn't use the profile. `role_arn` and `use_fips_sts_endpoint` aren't set, so they aren't eligible, nor `unambiguous` (a key without a value can't be).

| <small>message_kind</small> | <small>message_label</small> | <small>needle</small> | <small>concrete_key</small> | <small>full_key</small> | <small>section</small> | <small>evidence</small> | <small>eligible</small> | <small>unambiguous</small> | <small>confidence_all</small> | <small>confidence_eligible</small> |
|---|---|---|---|---|---|---|---|---|---|---|
| <small>`Request sent`</small> | <small>`{api_id: github.com/prometheus, method: POST, path: /sink/prw}`</small> | <small>`ccfg-remote-write-sigv4-access-key`</small> | <small>`remote_write.sigv4.access_key`</small> | <small>`remote_write.sigv4.access_key`</small> | <small>`remote_write.sigv4 @ sigv4.SigV4Config`</small> | <small>`True`</small> | <small>`True`</small> | <small>`True`</small> | <small>`1`</small> | <small>`1`</small> |
| <small>`Request sent`</small> | <small>`{api_id: github.com/prometheus, method: POST, path: /sink/prw}`</small> | <small>`ccfg-remote-write-sigv4-region`</small> | <small>`remote_write.sigv4.region`</small> | <small>`remote_write.sigv4.region`</small> | <small>`remote_write.sigv4 @ sigv4.SigV4Config`</small> | <small>`True`</small> | <small>`True`</small> | <small>`True`</small> | <small>`1`</small> | <small>`1`</small> |
| <small>`Request sent`</small> | <small>`{api_id: github.com/prometheus, method: POST, path: /sink/prw}`</small> | <small>`ccfg-remote-write-sigv4-secret-key`</small> | <small>`remote_write.sigv4.secret_key`</small> | <small>`remote_write.sigv4.secret_key`</small> | <small>`remote_write.sigv4 @ sigv4.SigV4Config`</small> | <small>`True`</small> | <small>`True`</small> | <small>`True`</small> | <small>`1`</small> | <small>`1`</small> |
| <small>`Request sent`</small> | <small>`{api_id: github.com/prometheus, method: POST, path: /sink/prw}`</small> |  |  | <small>`remote_write.sigv4.profile`</small> | <small>`remote_write.sigv4 @ sigv4.SigV4Config`</small> | <small>`False`</small> | <small>`True`</small> | <small>`True`</small> | <small>`0.5`</small> | <small>`0.75`</small> |
| <small>`Request sent`</small> | <small>`{api_id: github.com/prometheus, method: POST, path: /sink/prw}`</small> |  |  | <small>`remote_write.sigv4.role_arn`</small> | <small>`remote_write.sigv4 @ sigv4.SigV4Config`</small> | <small>`False`</small> | <small>`False`</small> | <small>`False`</small> | <small>`0.5`</small> | <small>`0.75`</small> |
| <small>`Request sent`</small> | <small>`{api_id: github.com/prometheus, method: POST, path: /sink/prw}`</small> |  |  | <small>`remote_write.sigv4.use_fips_sts_endpoint`</small> | <small>`remote_write.sigv4 @ sigv4.SigV4Config`</small> | <small>`False`</small> | <small>`False`</small> | <small>`False`</small> | <small>`0.5`</small> | <small>`0.75`</small> |

### Packet captures
Here are the corresponding messages from a packet capture running alongside the workflow (from the 2026-11-04 run, whose concrete config had other values, e.g. `AKIAFUZZPROMETHEUSMETA` as `remote_write.sigv4.access_key`). In this case, the request contains the value corresponding to the key that influenced it, but that will not always be the case  (e.g. if the key influenced the message in some way other than being copied into it, e.g. in how a received message is handled)
<img alt="Wireshark request" src="remote_write_req_wireshark.png" width="70%">
<img alt="Wireshark response" src="remote_write_resp_wireshark.png" width="50%">
