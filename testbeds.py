"""paramtrack's testbed for its dynamic phase: prombench, with Caddy's ingress controller in place of ingress-nginx, in
a kind cluster on a GCE VM. Each module in prombench (COMPONENTS: the cluster's etcd and API server, Prometheus as
prometheus-meta, Caddy's ingress controller, Alertmanager, Grafana) runs either instrumented, if the run instruments it (built with argmatch
and contexttrack, run with a concrete config per config root, or else its shipped configs, its events and argmatch's
matches collected), or stock (upstream's image, the shipped configs). See README.md.

Also run on the VM by PrombenchVM: testbeds.py --out DIR [--instrument MODULE [--config MODULE:ROOT=FILE ...
[--files MODULE:ROOT=DIR]] [--stacklog MODULE=FILE --matchfile MODULE=FILE] ...]
"""

import argparse
import base64
import collections
import hashlib
import ipaddress
import json
import os
import re
import shlex
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time

import common
from common import CT, VM_VERSIONS, log_command, popen, run, say, source_version, write_versions

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "testbeds", "prombench"))
import upstream  # noqa: E402
sys.path.insert(0, os.path.join(HERE, "testbeds", "prombench", "kube-apiserver"))
import fixtures  # noqa: E402  (kube-apiserver's: the servers its configs point at)

# The testbed's name, as testbed.json records it
NAME = "prombench-caddyICingress"
# An instrumented module's outputs, in <out_dir>/<module>/ (matches.stats.log: argmatch's per-check lines, which
# argmatch wrote to the pod log before 2026-11-29; tls.keys: the TLS secrets of every connection it made or accepted,
# in NSS key log format, for decrypting a packet capture of the run, e.g. Wireshark's tls.keylog_file: Component.env)
OUTPUTS = ("events.jsonl", "matches.csv", "matches.calls.csv", "matches.chans.csv", "matches.stats.log", "tls.keys")

# argmatch build args for both runs, as in argmatch-labels/bootstrap-example/bootstrap.sh: search all of each
# receiver (no types ignored), except the fields of the standard library's and generic message plumbing's types
# (IGNORELIBS, since 2026-11-29: argmatch's -ignorelibs and -plumbing), and spread each function's 30 checks out. A
# module's module.py can override some (its ARGMATCH_ARGS: argmatch_args). OUT is each module's (Component.build).
# MAXTIME 10s and MAXMEM 16GB (since 2026-11-30, user's choice): safety caps against a check that never ends, not
# budgets: in the caps experiment (argmatch-experiment/RESULTS.md), uncapped, 99.4-100% of each module's checks
# finished within 10 s (Grafana's and etcd's once argmatch skipped what made theirs slow: their module.py's
# IGNORETYPES). MAXMEM at 1GB had become the cap that stopped kube-apiserver's and etcd's checks once MAXTIME was
# raised: it counts the whole program's heap growth (garbage included) or the bytes a check read, not memory the check
# holds (argmatch's README), so under load it acted as a time cap.
ARGMATCH_ARGS = {
    "MATCH": "", "MATCHFILE": "", "FUNC": "", "STACKLOG": "", "RECVONLY": "1", "DEPTH": "10", "MAXELEMS": "64",
    "MAXCALLS": "30", "IGNORELIBS": "true", "IGNORETYPES": "", "MAXMEM": "16GB", "MAXTIME": "10s",
    "OUT": "/argmatch-out/matches.csv", "STATS": "true",
}



def argmatch_args(mod):
    """A module's argmatch build args: ARGMATCH_ARGS, with its module.py's ARGMATCH_ARGS over them"""
    return {**ARGMATCH_ARGS, **getattr(mod, "ARGMATCH_ARGS", {})}


EXPERIMENT = f"{CT}/dump_ancestors/argmatch/experiment"
# This run's ID, which each deployment's pod template is annotated with (Component.configure)
RUN_ID = time.strftime("%Y%m%dT%H%M%S")


class Component:
    """A module in prombench (its paramtrack module name: NAME), as one deployment. Instrumented if given configs (one
    per config root of its module.py's CONFIG_SOURCES the run covers): built from DOCKERFILE under argmatch and contexttrack (the
    checkout SRC, relative to $CT or absolute, is in the build context), run as TAG with CONFTAMER_EVENTS and
    argmatch's output in /argmatch-out/<NAME>/ (the host's upstream.ARGMATCH_OUT/<NAME>), and with the configs; given
    none ({}), with its shipped configs (SHIPPED_CONFIGS: e.g. a baseline run's). Otherwise stock: STOCK_IMAGE, with the
    shipped configs. Its files go to <out_dir>/<NAME>/.

    To add a module to the testbed, subclass this and add the class to COMPONENTS (its order is the start order; etcd
    and the API server come first). The subclass sets:
    - NAME: the module's directory under modules/ (and its --module name);
    - DOCKERFILE (usually modules/<NAME>/argmatch.Dockerfile, built FROM the builder image and the stock image, from
      $CT), SRC (the checkout, relative to $CT), TAG, STOCK_IMAGE, and BUILD_ARGS / BUILD_CONTEXTS if it needs them;
    - NS, DEPLOY, CONTAINER, LABEL: where it runs (a deployment, unless it overrides stop and start, as StaticPod);
    - SHIPPED_CONFIGS: root => the testbed's own config file, under testbeds/prombench/<NAME>/, for each root the
      testbed ships a config for.
    And overrides:
    - configure (required): super().configure(), then mount_argmatch_out() if instrumented (unless the deployment
      already mounts /argmatch-out), then install every root's config, the shipped one where the run has none
      ({**SHIPPED_CONFIGS, **self.configs}), with its files (self.files_of): set_config_map, mount_config_map, set_flag.
      It runs for stock runs too, so it must also undo what an instrumented run installed (e.g. a flag);
    - ready (required): whether it can take the workload;
    - reload: what a config reload is for the module (instrumented only), so the code that runs on one runs; a reload
      that fails sets reload_error, which fails the run at the capture (after finish_reload);
    - if needed: apply_config (a config loaded after start, e.g. through an admin API), workload (traffic of its own),
      check_capture (the config is still the concrete one), finish_reload (a reload running in the background).
    testbeds/prombench/README.md lists each module's class and deployment."""

    NAME = DOCKERFILE = SRC = TAG = STOCK_IMAGE = NS = DEPLOY = CONTAINER = LABEL = None
    SHIPPED_CONFIGS = {}  # The testbed's own config for each config root it sets: root => file under HERE
    BUILD_ARGS = {}
    BUILD_CONTEXTS = {}  # docker build's named contexts besides $CT: name => directory
    CTX = upstream.CTX

    def __init__(self, out_dir, configs=None, files=None, stacklog=None, matchfile=None, argmatch_args=None,
                 argmatch_env=None):
        """configs: root => concrete config; files: root => the directory of files its config refers to;
        argmatch_env: argmatch's run-time settings over the build's (KEY => value, run as ARGMATCH_KEY: argmatch's
        README, "Overriding at run time"), e.g. {"MAXTIME": "1s"} (argmatch-experiment/caps_vms.py)"""
        self.argmatch_args = {**ARGMATCH_ARGS, **(argmatch_args or {})}
        self.argmatch_env = argmatch_env or {}
        self.out = f"{out_dir}/{self.NAME}"
        self.instrumented = configs is not None
        self.configs, self.files_of = configs or dict(self.SHIPPED_CONFIGS), files or {}
        self.stacklog, self.matchfile = stacklog, matchfile
        # A module with one root (Prometheus, Caddy): its config and files
        self.config = next(iter(self.configs.values())) if len(self.configs) == 1 else None
        self.files = next(iter(self.files_of.values()), None) if len(self.configs) == 1 else None
        self.host_out = f"{upstream.ARGMATCH_OUT}/{self.NAME}"  # mounted at /argmatch-out in the container
        self.pod_out = f"/argmatch-out/{self.NAME}"
        os.makedirs(self.out, exist_ok=True)

    def what(self):
        return f"{self.NAME} ({'instrumented' if self.instrumented else 'stock'})"

    def k(self, *args, timeout=120, log=None):
        return run(["kubectl", "--context", self.CTX, "-n", self.NS, *args], timeout=timeout, log=log)

    def exec(self, *cmd, stdin=None, timeout=60):
        full = ["kubectl", "--context", self.CTX, "-n", self.NS, "exec", *(["-i"] if stdin else []), self.DEPLOY,
                "-c", self.CONTAINER, "--", *cmd]
        log_command(full + (["<", stdin.name] if stdin else []))
        return subprocess.run(full, stdin=stdin, capture_output=True, text=stdin is None, timeout=timeout)

    # -- build

    def build(self):
        upstream.ensure_builder(self.out)  # the image the Dockerfiles build FROM
        # (What the image is built from, the module's checkout on this machine, is in the run's VM_VERSIONS: it may
        # differ from the checkout the graph was built from, in paramtrack's LOCAL_VERSIONS)
        checkout = os.path.join(CT, self.SRC)
        say(f"{self.NAME}: building from {checkout} at {(source_version(checkout) or {}).get('describe')}")
        if self.stacklog:
            overrides = {"STACKLOG": self.in_build_context(self.stacklog, "paramtrack-stacklog.txt"),
                         "MATCHFILE": self.in_build_context(self.matchfile, "paramtrack-matches.txt")}
        else:
            # argmatch needs -func or -stacklog: name a function that doesn't exist
            overrides = {"FUNC": "main.paramtrackNone", "MATCH": "paramtrack-none"}
        a = {**self.argmatch_args, "OUT": f"{self.pod_out}/matches.csv", **overrides}
        cmd = ["docker", "build", "--progress=plain", "-f", self.DOCKERFILE, "--build-arg",
               f"BUILDER={upstream.BUILDER_TAG}"]  # (every Dockerfile builds FROM it)
        for k, v in sorted(self.BUILD_ARGS.items()):
            cmd += ["--build-arg", f"{k}={v}"]
        for k, v in sorted(self.BUILD_CONTEXTS.items()):
            cmd += ["--build-context", f"{k}={v}"]
        for k, v in sorted(a.items()):
            cmd += ["--build-arg", f"ARGMATCH_{k}={v}"]
        say(f"building {self.TAG} (about 5 minutes if what argmatch instruments changed)")
        run(cmd + ["-t", self.TAG, "."], cwd=CT, log=f"{self.out}/build.log", timeout=2400)

    def in_build_context(self, path, name):
        """Copies a file into the module's checkout, which the Dockerfile copies to /src; returns its path there.
        (The build reads the stack log and match file at build time.)"""
        shutil.copy(path, os.path.join(CT, self.SRC, name))
        return f"/src/{name}"

    # -- restart

    def stop(self):
        """Scales the deployment to 0 and waits for its pod to be gone (no more writes to its outputs)"""
        self.k("scale", self.DEPLOY, "--replicas=0")
        cmd = ["kubectl", "--context", self.CTX, "-n", self.NS, "wait", "--for=delete", "pod", "-l", self.LABEL,
               "--timeout=600s"]
        log_command(cmd)
        subprocess.run(cmd, capture_output=True, timeout=660)

    def configure(self):
        """While stopped: the image, contexttrack's environment (instrumented: env()) or none (stock), and no earlier
        outputs"""
        image = self.TAG if self.instrumented else self.STOCK_IMAGE
        self.k("set", "image", self.DEPLOY, f"{self.CONTAINER}={image}")
        # (argmatch's run-time settings: this run's, and none left from an earlier run's)
        spec, i = self.container_spec()
        old = [e["name"] for e in spec["containers"][i].get("env") or [] if e["name"].startswith("ARGMATCH_")]
        env = {f"ARGMATCH_{k}": v for k, v in self.argmatch_env.items()} if self.instrumented else {}
        if gone := [f"{n}-" for n in old if n not in env]:
            self.k("set", "env", self.DEPLOY, "-c", self.CONTAINER, *gone)
        if self.instrumented:
            self.k("set", "env", self.DEPLOY, "-c", self.CONTAINER, *(f"{k}={v}" for k, v in self.env().items()),
                   *(f"{k}={v}" for k, v in sorted(env.items())))
            # Writable by any user: Caddy's ingress controller runs as root but drops every capability
            run(["sudo", "mkdir", "-p", self.host_out], timeout=60)
            run(["sudo", "chmod", "777", self.host_out], timeout=60)
            run(["sudo", "rm", "-f"] + [f"{self.host_out}/{f}" for f in OUTPUTS], timeout=60)
        else:
            self.k("set", "env", self.DEPLOY, "-c", self.CONTAINER, *(f"{k}-" for k in self.env()))
        # The same rollout every run (a new ReplicaSet, the deployment's status updates), whatever the cluster's state:
        # otherwise only a run that changes the pod template (e.g. the first after a deploy: image, env, mount) rolls
        # out, and its API server sees messages (labels) the next run's doesn't
        patch = {"spec": {"template": {"metadata": {"annotations": {"paramtrack/run": RUN_ID}}}}}
        self.k("patch", self.DEPLOY, "--type", "strategic", "-p", json.dumps(patch))

    def env(self):
        """contexttrack's environment for the instrumented module: CONFTAMER_EVENTS, where it records the events, and
        CONFTAMER_KEYLOG, where crypto/tls (with conftamer's go-keylog.patch, in the module's Dockerfile) appends the
        TLS secrets of each connection the module makes or accepts. Both in /argmatch-out/<module>/ (OUTPUTS)."""
        return {"CONFTAMER_EVENTS": f"{self.pod_out}/events.jsonl", "CONFTAMER_KEYLOG": f"{self.pod_out}/tls.keys"}

    def start(self):
        self.k("scale", self.DEPLOY, "--replicas=1")

    def mount_argmatch_out(self):
        """Mounts the node's /argmatch-out (the host's upstream.ARGMATCH_OUT, which kind mounts on the control-plane
        node, where prombench's main-node pods run) at /argmatch-out in the container, unless it is already (for
        deployments upstream's manifests don't mount it in, as patch 0002 does for prometheus-meta)"""
        spec = json.loads(self.k("get", self.DEPLOY, "-o", "json"))["spec"]["template"]["spec"]
        if any(v["name"] == "argmatch-out" for v in spec.get("volumes") or []):
            return
        i = next(i for i, c in enumerate(spec["containers"]) if c["name"] == self.CONTAINER)
        ops = [{"op": "add", "path": "/spec/template/spec/volumes/-",
                "value": {"name": "argmatch-out", "hostPath": {"path": "/argmatch-out", "type": "Directory"}}},
               {"op": "add", "path": f"/spec/template/spec/containers/{i}/volumeMounts/-",
                "value": {"name": "argmatch-out", "mountPath": "/argmatch-out"}}]
        self.k("patch", self.DEPLOY, "--type", "json", "-p", json.dumps(ops))
        say(f"{self.NAME}: mounted /argmatch-out")

    def set_config_map(self, name, configs, files=()):
        """Sets the ConfigMap's data to the configs (key => config file) and the files in the directories files (as
        other keys, binary ones as binaryData), removing earlier runs' keys; creates the ConfigMap if there's none"""
        data, binary = {key: open(config).read() for key, config in configs.items()}, {}
        for d in filter(None, files):
            for n in sorted(os.listdir(d)):
                content = open(f"{d}/{n}", "rb").read()
                try:
                    data[n] = content.decode()
                except UnicodeDecodeError:
                    binary[n] = base64.b64encode(content).decode()
        if subprocess.run(["kubectl", "--context", self.CTX, "-n", self.NS, "get", "configmap", name],
                          capture_output=True, timeout=60).returncode != 0:
            self.k("create", "configmap", name)
        # (a merge patch sets the keys it names; null removes one)
        have = json.loads(self.k("get", "configmap", name, "-o", "json"))
        patch = {"data": {**{k: None for k in have.get("data") or {}}, **data},
                 "binaryData": {**{k: None for k in have.get("binaryData") or {}}, **binary}}
        with tempfile.NamedTemporaryFile("w", suffix=".json") as f:  # (can be too long for a command line)
            json.dump(patch, f)
            f.flush()
            self.k("patch", "configmap", name, "--type", "merge", "--patch-file", f.name)

    def container_spec(self):
        """The deployment's pod spec, and the index of CONTAINER in it"""
        spec = json.loads(self.k("get", self.DEPLOY, "-o", "json"))["spec"]["template"]["spec"]
        return spec, next(i for i, c in enumerate(spec["containers"]) if c["name"] == self.CONTAINER)

    def mount_config_map(self, name, path):
        """Mounts the ConfigMap at path in the container, unless a volume of its name is mounted already"""
        spec, i = self.container_spec()
        if any(v["name"] == name for v in spec.get("volumes") or []):
            return
        ops = [{"op": "add", "path": "/spec/template/spec/volumes/-", "value": {"name": name, "configMap": {"name": name}}},
               {"op": "add", "path": f"/spec/template/spec/containers/{i}/volumeMounts/-",
                "value": {"name": name, "mountPath": path}}]
        self.k("patch", self.DEPLOY, "--type", "json", "-p", json.dumps(ops))
        say(f"{self.NAME}: mounted ConfigMap {name} at {path}")

    def set_flag(self, flag, value):
        """Sets the container's --flag=value argument (replacing any earlier one), or removes it (value None)"""
        spec, i = self.container_spec()
        args = [a for a in spec["containers"][i].get("args") or [] if not a.startswith(f"{flag}=")]
        args += [f"{flag}={value}"] if value is not None else []
        ops = [{"op": "add", "path": f"/spec/template/spec/containers/{i}/args", "value": args}]
        self.k("patch", self.DEPLOY, "--type", "json", "-p", json.dumps(ops))

    def ready(self):
        """Whether it's ready to take the workload (polled after start)"""
        raise NotImplementedError

    def apply_config(self):
        """Once ready: anything left to apply the config (Caddy's admin /load)"""

    # -- workload

    def check_events(self):
        events = f"{self.host_out}/events.jsonl"
        if not os.path.exists(events) or os.path.getsize(events) == 0:
            raise RuntimeError(f"{self.NAME}: no events in {events} (is CONFTAMER_EVENTS set?)")

    def workload(self, out_dir, duration):
        """Starts the module's own workload, if it has one (instrumented only), for duration seconds; returns its
        process (stopped at the capture), or None"""
        return None

    reload_error = None  # why the reload failed (set by reload or finish_reload), or None

    def reload(self):
        """Starts reloading the config (instrumented only), so the code that runs on a config change runs. Sets
        reload_error if it fails"""

    def finish_reload(self):
        """Waits for the reload to finish, if it's in the background (then sets reload_error if it failed). Called
        twice (at the capture, and again on the way out): the second call does nothing"""

    # -- capture

    def capture(self):
        for f in OUTPUTS:
            if os.path.exists(f"{self.host_out}/{f}"):
                run(["sudo", "cp", f"{self.host_out}/{f}", f"{self.out}/{f}"], timeout=120)
                run(["sudo", "chown", f"{os.getuid()}:{os.getgid()}", f"{self.out}/{f}"], timeout=60)
            else:
                open(f"{self.out}/{f}", "w").close()

    def check_capture(self):
        """At the capture: fail if the module isn't running the concrete config anymore"""

    def logs(self):
        self.k("logs", "--timestamps", self.DEPLOY, "-c", self.CONTAINER, log=f"{self.out}/pod.log", timeout=300)

    def summarize(self):
        if os.path.getsize(f"{self.out}/events.jsonl") == 0:
            raise RuntimeError(f"no events in {self.out}/events.jsonl; see {self.out}/pod.log")
        n_events = sum(1 for _ in open(f"{self.out}/events.jsonl"))
        n_calls = max(0, sum(1 for _ in open(f"{self.out}/matches.calls.csv")) - 1)
        say(f"{self.NAME}: {n_events} events; {n_calls} lines of argmatch calls")


class PrometheusMeta(Component):
    """Prometheus as prombench's prometheus-meta, built from prometheus/prombench-argmatch.Dockerfile. The config is the
    prometheus-meta ConfigMap's prometheus.yaml, its files the ConfigMap's other keys (so they appear in CONFIG_DIR).
    Stock: shipped-config.yaml (upstream's ConfigMap at upstream.UPSTREAM_COMMIT). Its alert rules (the alert-rules
    ConfigMap, which the config's rule_files read) are set from the prepared tree every run (set_alert_rules). The
    reload: the experiment's reload_on_vm.sh, which reloads a changed config and then the concrete config again."""

    NAME = "prometheus"
    VERSION = "v3.2.1"
    DOCKERFILE = f"{CT}/prometheus/prombench-argmatch.Dockerfile"
    SRC = "prometheus"
    BUILD_ARGS = {"VERSION": VERSION}
    TAG = "prometheus-conftamer:v3.2.1"
    STOCK_IMAGE = "quay.io/prometheus/prometheus:v3-distroless"  # upstream's manifest's
    SHIPPED_CONFIGS = {"config": f"{HERE}/testbeds/prombench/prometheus/shipped-config.yaml"}
    NS, DEPLOY, CONTAINER, LABEL = "default", "deploy/prometheus-meta", "prometheus", "app=prometheus-meta"
    CONFIG_DIR = "/etc/prometheus/config"  # where prometheus-meta mounts its ConfigMap

    def configure(self):
        super().configure()
        self.set_config_map("prometheus-meta", {"prometheus.yaml": self.config}, [self.files])
        self.set_alert_rules()

    def set_alert_rules(self):
        """Sets the alert-rules ConfigMap to its manifest's in the prepared tree (with patch 0004's rules), so a cluster
        deployed before a change to the rules runs them. Renders the infra tool's templating it uses: {{ .VAR }}
        (upstream.VARS) and the {{"{{"}} escapes of the rules' own templates."""
        v = upstream.VARIANTS["caddy"]
        upstream.ensure_tree(v)
        manifest = open(f"{v.tree}/prombench/manifests/cluster-infra/3b_prometheus-meta.yaml").read()
        doc = next(d for d in manifest.split("\n---\n") if re.search(r"^  name: alert-rules$", d, re.M))
        body = doc.split("  prombench.rules.yml: |\n", 1)[1]
        rules = "".join((line[4:] if line.strip() else "") + "\n" for line in body.splitlines())
        rules = re.sub(r"\{\{ \.(\w+) \}\}", lambda m: {**upstream.VARS, "DOMAIN_NAME": v.domain}[m.group(1)], rules)
        rules = rules.replace('{{"{{"}}', "{{").replace('{{"}}"}}', "}}")
        with tempfile.NamedTemporaryFile("w", suffix=".yml") as f:
            f.write(rules)
            f.flush()
            self.set_config_map("alert-rules", {"prombench.rules.yml": f.name})

    def ready(self):
        # Through the API server's service proxy (the stock image is distroless: no wget to exec)
        cmd = ["kubectl", "--context", self.CTX, "get", "--raw",
               "/api/v1/namespaces/default/services/prometheus-meta:prom-web/proxy/prometheus-meta/-/ready"]
        return subprocess.run(cmd, capture_output=True, timeout=60).returncode == 0

    def reload(self):
        self.reloader = popen(["bash", f"{EXPERIMENT}/reload_on_vm.sh", f"{self.out}/reload.log",
                               common.testbed_agent("config-reload")])
        say(f"{self.NAME}: config reload started")

    def finish_reload(self):
        r = getattr(self, "reloader", None)
        if r is None:
            return
        self.reloader = None
        # Let it finish, since it restores the config map; killing it restores it too (its EXIT trap)
        try:
            r.wait(timeout=300)
        except subprocess.TimeoutExpired:
            r.terminate()
            r.wait(timeout=60)
            self.reload_error = "config reloads not done after 300s; stopped them"
            return
        if r.returncode != 0:
            self.reload_error = f"config reload failed (exit {r.returncode}); see {self.out}/reload.log"


class CaddyController(Component):
    """Caddy's ingress controller, built from modules/caddy/argmatch.Dockerfile. The config is Caddy's JSON config,
    which the controller otherwise generates from the cluster's Ingresses and its ConfigMap (stock: that generated
    config). Once the controller has loaded its own config (generated-config.json), the concrete config is loaded in
    its place through Caddy's admin API (POST /load, which validates and provisions it and rolls back on failure); the
    controller doesn't reload while its generated config is unchanged, and the run fails if the running config isn't
    the concrete config at the capture. Just before the load, every certificate Caddy has stored is made expired
    (expire_certificates), so the load renews the ones the config manages in every run. The reload: the concrete
    config loaded again (forced: Caddy skips an unchanged config)."""

    NAME = "caddy"
    DOCKERFILE = f"{HERE}/modules/caddy/argmatch.Dockerfile"
    SRC = "caddyserver-ingress"
    TAG = "caddy-ingress-conftamer:latest"
    STOCK_IMAGE = "caddy/ingress:v0.2.1"  # the checkout's Helm chart's
    # (the controller's generated config, as testbeds/prombench/caddy/TESTBED.md says; stock runs it as generated)
    SHIPPED_CONFIGS = {"caddy": f"{HERE}/testbeds/prombench/caddy/shipped-config.json"}
    NS, DEPLOY, CONTAINER = "caddy-system", "deploy/caddy-caddy-ingress-controller", "caddy-ingress-controller"
    LABEL = "app.kubernetes.io/name=caddy-ingress-controller"
    SERVICE = "svc/caddy-caddy-ingress-controller"
    CONFIG_DIR = "/tmp/paramtrack-files"  # where the config's files go in the controller's container (emptyDir /tmp)
    CONFIG_IN_POD = "/tmp/paramtrack-config.json"
    OWN_ADMIN = "127.0.0.1:2019"  # where the admin API listens under the controller's own config

    def copy_in(self, path, dest):
        """Copies a local file into the controller's container (kubectl cp: `kubectl exec -i ... cat > file` sometimes
        truncates stdin at 32 or 64 KiB), and checks its md5 there"""
        pod = self.k("get", "pod", "-l", self.LABEL, "-o", "jsonpath={.items[0].metadata.name}").strip()
        self.k("cp", "-c", self.CONTAINER, path, f"{pod}:{dest}", timeout=300)
        want = hashlib.md5(open(path, "rb").read()).hexdigest()
        p = self.exec("md5sum", dest)
        if p.returncode != 0 or p.stdout.split()[:1] != [want]:
            raise RuntimeError(f"copying {path} into the controller failed: md5 {p.stdout.strip()} {p.stderr[-300:]}, "
                               f"want {want}")

    @staticmethod
    def admin_address(cfg):
        """Where the admin API listens, per a Caddy config (default localhost:2019, which is 127.0.0.1's)"""
        listen = (cfg.get("admin") or {}).get("listen") or "127.0.0.1:2019"
        if listen.startswith("unix/"):
            raise RuntimeError(f"the config's admin API listens on a unix socket ({listen}), which the testbed can't "
                               "reach with wget")
        # (busybox wget tries localhost's ::1 first; Caddy's default listens on 127.0.0.1 only)
        return listen.removeprefix("tcp/").replace("localhost:", "127.0.0.1:")

    def running_config(self, admin):
        p = self.exec("wget", "-qO-", "-U", common.testbed_agent("config-reload"), f"http://{admin}/config/")
        return json.loads(p.stdout) if p.returncode == 0 and p.stdout.strip() else None

    def load_config(self, admin, force=False):
        """POSTs the config in the container to the admin API's /load; returns (ok, response)"""
        p = self.exec("wget", "-qO-", "-S", "-U", common.testbed_agent("config-reload"),
                      "--header", "Content-Type: application/json",
                      *(["--header", "Cache-Control: must-revalidate"] if force else []),
                      f"--post-file={self.CONFIG_IN_POD}", f"http://{admin}/load",
                      timeout=1200)  # (under argmatch, provisioning a large config can take minutes)
        return p.returncode == 0, (p.stdout + p.stderr).strip()

    def ready(self):
        """Once the controller's own config is loaded (else it could replace the concrete config when it loads it)"""
        running = self.running_config(self.OWN_ADMIN)
        if running and running.get("apps"):
            open(f"{self.out}/generated-config.json", "w").write(json.dumps(running, indent=2) + "\n")
            return True
        return False

    def expire_certificates(self, cfg):
        """Makes every certificate Caddy has stored expired, so that loading the config renews the ones it manages
        (otherwise whether a run renews them depends on when they were last issued: the internal CA's last 12 hours).
        Each stored leaf certificate is re-signed by the CA that issued it, with the same key, names and extensions and
        the same lifetime, ending an hour ago. Only certificates from CAs whose intermediate key Caddy stored (its
        internal issuer's CAs) can be re-signed; the rest are left alone. Writes expire-certificates.log."""
        from cryptography import x509
        from cryptography.hazmat.primitives import serialization
        import datetime

        def storage_namespaces(v):
            if isinstance(v, dict):
                if v.get("module") == "secret_store":
                    yield next((x for k, x in v.items() if k.lower() == "namespace"), None) or self.NS
                for x in v.values():
                    yield from storage_namespaces(x)
            elif isinstance(v, list):
                for x in v:
                    yield from storage_namespaces(x)

        log = []
        for ns in sorted(set(storage_namespaces(cfg)) | {self.NS}):
            p = subprocess.run(["kubectl", "--context", self.CTX, "-n", ns, "get", "secrets", "-o", "json"],
                               capture_output=True, text=True, timeout=120)
            if p.returncode != 0:
                log.append(f"{ns}: can't list secrets: {p.stderr.strip()[-200:]}")
                continue
            stored = {s["metadata"]["name"]: base64.b64decode((s.get("data") or {}).get("value", ""))
                      for s in json.loads(p.stdout)["items"]}
            # The CAs whose intermediate certificate and key are stored, by the intermediate's subject
            cas = {}
            for name, value in stored.items():
                if name.startswith("caddy.ingress--pki.authorities.") and name.endswith(".intermediate.crt"):
                    key = stored.get(name[:-len(".crt")] + ".key")
                    if key:
                        crt = x509.load_pem_x509_certificate(value)
                        cas[crt.subject] = (crt, serialization.load_pem_private_key(key, None))
            for name, value in sorted(stored.items()):
                if not (name.startswith("caddy.ingress--certificates.") and name.endswith(".crt")):
                    continue
                leaf = x509.load_pem_x509_certificate(value)  # (the chain's first)
                if leaf.issuer not in cas:
                    log.append(f"{ns}/{name}: issuer {leaf.issuer.rfc4514_string()} isn't a stored CA; left alone")
                    continue
                ca, ca_key = cas[leaf.issuer]
                end = datetime.datetime.utcnow() - datetime.timedelta(hours=1)
                b = (x509.CertificateBuilder().subject_name(leaf.subject).issuer_name(leaf.issuer)
                     .public_key(leaf.public_key()).serial_number(x509.random_serial_number())
                     .not_valid_before(end - (leaf.not_valid_after - leaf.not_valid_before)).not_valid_after(end))
                for ext in leaf.extensions:
                    b = b.add_extension(ext.value, ext.critical)
                new = b.sign(ca_key, leaf.signature_hash_algorithm)
                pem = new.public_bytes(serialization.Encoding.PEM) + ca.public_bytes(serialization.Encoding.PEM)
                with tempfile.NamedTemporaryFile("w", suffix=".json") as f:
                    json.dump({"data": {"value": base64.b64encode(pem).decode()}}, f)
                    f.flush()
                    run(["kubectl", "--context", self.CTX, "-n", ns, "patch", "secret", name, "--type", "merge",
                         "--patch-file", f.name], timeout=60)
                log.append(f"{ns}/{name}: expired (was valid until {leaf.not_valid_after}Z; now {end:%Y-%m-%d %H:%M}Z)")
        open(f"{self.out}/expire-certificates.log", "w").write("\n".join(log) + "\n")
        n, alone = (sum(s in line for line in log) for s in (": expired (", "; left alone"))
        say(f"{self.NAME}: expired {n} stored certificates ({alone} left alone; see {self.out}/expire-certificates.log)")

    def apply_config(self):
        if not self.instrumented:
            return
        self.cfg = json.load(open(self.config))
        self.expire_certificates(self.cfg)
        self.exec("mkdir", "-p", self.CONFIG_DIR)
        for n in sorted(os.listdir(self.files)) if self.files else []:
            self.copy_in(f"{self.files}/{n}", f"{self.CONFIG_DIR}/{n}")
        self.copy_in(self.config, self.CONFIG_IN_POD)
        ok, resp = self.load_config(self.OWN_ADMIN)
        open(f"{self.out}/load.log", "w").write(resp + "\n")
        if not ok:
            raise RuntimeError(f"the admin API rejected the concrete config (see {self.out}/load.log): {resp[-1500:]}")
        self.admin = self.admin_address(self.cfg)
        say(f"{self.NAME}: concrete config loaded")

    def reload(self):
        ok, resp = self.load_config(self.admin, force=True)
        open(f"{self.out}/reload.log", "w").write(resp + "\n")
        if ok:
            say(f"{self.NAME}: config reloaded")
        else:
            self.reload_error = f"config reload failed; see {self.out}/reload.log"

    def check_capture(self):
        running = self.running_config(self.admin)
        if running != self.cfg:
            if running is not None:
                open(f"{self.out}/running-config.json", "w").write(json.dumps(running, indent=2) + "\n")
            raise RuntimeError(f"the running config isn't the concrete config at the capture (see "
                               f"{self.out}/running-config.json): did the controller replace it?")


class StaticPod(Component):
    """A module that runs as kind's static pod on the control-plane node (NODE): kubeadm's manifest MANIFEST in the
    node, which the kubelet runs as the pod DEPLOY. Stopping it removes the manifest (saved first, the first time, at
    ORIGINAL, outside the kubelet's manifests directory) and waits for its container (CRI_NAME) to be gone; starting it
    writes the manifest to run (manifest(): the original if stock) and waits until it serves (serving()). Restarted
    only if instrumented or not running the original. The subclass sets MANIFEST, ORIGINAL, CRI_NAME, SERVE_WITHIN,
    DEPLOY, CONTAINER, and overrides manifest (instrument_pod helps) and serving."""

    NODE = f"{upstream.CLUSTER}-control-plane"
    NS = "kube-system"
    MANIFEST = ORIGINAL = CRI_NAME = None
    SERVE_WITHIN = 900  # seconds to serve after start (instrumented, it starts slowly)

    def node(self, *cmd, input=None, timeout=120, check=True):
        full = ["docker", "exec", *(["-i"] if input is not None else []), self.NODE, *cmd]
        log_command(full)
        p = subprocess.run(full, input=input, capture_output=True, text=True, timeout=timeout)
        if check and p.returncode != 0:
            raise RuntimeError(f"exit {p.returncode}: {' '.join(full)}: {p.stderr.strip()[-1000:]}")
        return p.stdout

    def manifest(self, original):
        """The static pod manifest to run: the original (stock), or the instrumented one"""
        raise NotImplementedError

    def serving(self):
        raise NotImplementedError

    def before_stop(self):
        """Anything to do before it stops, while it still runs (e.g. needs the cluster's API)"""

    def instrument_pod(self, pod, command):
        """pod (the parsed original manifest) with the instrumented image, command, contexttrack's environment
        (env()), /argmatch-out mounted, and patient probes (under argmatch it starts and answers slowly: let the kubelet
        wait, up to 20 minutes to start, rather than restart it); returns its container"""
        c = pod["spec"]["containers"][0]
        c["image"], c["imagePullPolicy"], c["command"] = self.TAG, "Never", command
        c["env"] = [{"name": k, "value": v} for k, v in self.env().items()] + [
            {"name": f"ARGMATCH_{k}", "value": v} for k, v in sorted(self.argmatch_env.items())]
        c.setdefault("volumeMounts", []).append({"name": "argmatch-out", "mountPath": "/argmatch-out"})
        pod["spec"].setdefault("volumes", []).append(
            {"name": "argmatch-out", "hostPath": {"path": "/argmatch-out", "type": "Directory"}})
        for probe, failures in (("startupProbe", 120), ("livenessProbe", 30), ("readinessProbe", 30)):
            if probe in c:
                c[probe].update(failureThreshold=failures, timeoutSeconds=60)
        return c

    def stop(self):
        """Saves the original manifest (first time), then removes the running one, unless it's already the one to
        run"""
        self.node("sh", "-c", f"mkdir -p {os.path.dirname(self.ORIGINAL)} && "
                              f"{{ [ -e {self.ORIGINAL} ] || cp {self.MANIFEST} {self.ORIGINAL}; }}")
        self.original = self.node("cat", self.ORIGINAL)
        current = self.node("cat", self.MANIFEST, check=False)
        self.before_stop()
        self.restart = self.instrumented or current != self.original
        if not self.restart:
            return
        self.node("rm", "-f", self.MANIFEST)
        start = time.time()
        while self.node("crictl", "ps", "-q", "--name", f"^{self.CRI_NAME}$").strip():
            if time.time() - start > 300:
                raise RuntimeError(f"{self.NAME}: still running 300s after its manifest was removed")
            time.sleep(5)
        say(f"{self.NAME}: stopped")

    def start(self):
        if not self.restart:
            return
        self.node("sh", "-c", f"cat > {self.MANIFEST}", input=self.new_manifest)
        start = time.time()
        while not self.serving():
            if time.time() - start > self.SERVE_WITHIN:
                tail = self.node("sh", "-c", f"crictl logs --tail 40 $(crictl ps -a -q --name '^{self.CRI_NAME}$' | "
                                 "head -1) 2>&1", check=False)
                raise RuntimeError(f"{self.NAME}: not serving {self.SERVE_WITHIN}s after start; its log ends:\n{tail}")
            time.sleep(5)
        self.served = True
        say(f"{self.NAME}: serving after {time.time() - start:.0f}s")

    def ready(self):
        return True  # (start waited until it serves)

    def restore(self):
        """After a failed restart: the original manifest back, if this run stopped the pod and it didn't come back
        (no manifest yet, or the new one never served: e.g. its config didn't load)"""
        if not getattr(self, "restart", False) or getattr(self, "served", False):
            return
        try:
            self.node("cp", self.ORIGINAL, self.MANIFEST, check=False)
            say(f"{self.NAME}: put back the original manifest after the failed restart")
        except subprocess.TimeoutExpired:
            pass

    def check_capture(self):
        image = self.k("get", self.DEPLOY, "-o", "jsonpath={.spec.containers[0].image}").strip()
        if image != self.TAG:
            raise RuntimeError(f"{self.NAME}: running {image} at the capture, not {self.TAG}")


class Etcd(StaticPod):
    """etcd, built from modules/etcd/argmatch.Dockerfile: the cluster's own, kubeadm's static pod on the control-plane
    node (registry.k8s.io/etcd:3.5.15-0, the checkout's version), which kubeadm configures by flags only.
    Instrumented: kubeadm's manifest with TAG's image, CONFTAMER_EVENTS, /argmatch-out mounted, patient probes, and the
    command `etcd --config-file=<the config>`, the config in /argmatch-out/<NAME>/config/ and its files in
    /argmatch-out/<NAME>/files/ (the host's upstream.ARGMATCH_OUT/<NAME>/...; etcd then ignores its
    flags, so a config repeats the ones it needs: SHIPPED_CONFIGS' is kubeadm's flags as a file). A config names the
    node's IP as NODE_IP (kind assigns the nodes' IPs in the order they start), which configure replaces with
    kubeadm's (its --advertise-client-urls). Stock: kubeadm's manifest.
    The API server stores everything in it, so it stops last and starts first (COMPONENTS' order), and start() waits
    until it's healthy (its metrics listener's /health, from the node). No reload: etcd reads its config only at
    start."""

    NAME = "etcd"
    DOCKERFILE = f"{HERE}/modules/etcd/argmatch.Dockerfile"
    SRC = "etcd-paramtrack"
    TAG = "etcd-conftamer:v3.5.15"
    DEPLOY, CONTAINER = f"pod/etcd-{StaticPod.NODE}", "etcd"
    MANIFEST = "/etc/kubernetes/manifests/etcd.yaml"  # in NODE
    ORIGINAL = "/etc/kubernetes/paramtrack-original/etcd.yaml"
    CRI_NAME = "etcd"
    SHIPPED_CONFIGS = {"config": f"{HERE}/testbeds/prombench/etcd/shipped-config.json"}
    NODE_IP = "NODE_IP"  # in a config: the node's IP, which differs between clusters (configure fills it in)
    HEALTH = "http://127.0.0.1:2381/health"  # (kubeadm's --listen-metrics-urls, which the shipped config keeps)

    def config_path(self, base):
        return f"{base}/config/config{os.path.splitext(self.config)[1]}"

    def manifest(self, original):
        if not self.instrumented:
            return original
        import yaml
        pod = yaml.safe_load(original)
        self.instrument_pod(pod, ["etcd", f"--config-file={self.config_path(self.pod_out)}"])
        return yaml.safe_dump(pod, sort_keys=False)

    def serving(self):
        out = self.node("curl", "-s", "-m", "30", self.HEALTH, check=False, timeout=60)
        return '"health":"true"' in out

    def configure(self):
        if self.instrumented:
            # The node's IP (kubeadm's advertise address) for the config's NODE_IP
            ip = re.search(r"--advertise-client-urls=https://([0-9.]+):2379", self.original)
            if not ip:
                raise RuntimeError(f"{self.NAME}: no --advertise-client-urls IP in {self.ORIGINAL}")
            run(["sudo", "mkdir", "-p", self.host_out], timeout=60)
            run(["sudo", "chmod", "777", self.host_out], timeout=60)
            run(["sudo", "rm", "-rf", f"{self.host_out}/config", f"{self.host_out}/files"] +
                [f"{self.host_out}/{f}" for f in OUTPUTS], timeout=60)
            os.makedirs(f"{self.host_out}/config")
            with open(self.config_path(self.host_out), "w") as f:
                f.write(open(self.config).read().replace(self.NODE_IP, ip.group(1)))
            if self.files:  # (the config refers to them as /argmatch-out/etcd/files/<name>)
                shutil.copytree(self.files, f"{self.host_out}/files", symlinks=True)
        self.new_manifest = self.manifest(self.original)


class KubeAPIServer(StaticPod):
    """The Kubernetes API server, built from modules/kube-apiserver/argmatch.Dockerfile: the cluster's own, kind's static
    pod on the control-plane node (NODE), whose version upstream.NODE_IMAGE pins to the checkout's. Instrumented: kind's
    manifest with TAG's image, CONFTAMER_EVENTS, /argmatch-out mounted, patient probes, and each root's config passed
    by its flag (FLAGS; the flags root's config as the flags themselves: FLAG_ROOT); the configs are in /argmatch-out/<NAME>/config/ and their files in .../files/<root>/ (the
    host's upstream.ARGMATCH_OUT/<NAME>/...). Stock: kind's manifest (saved before the first change: ORIGINAL).
    Stopping it stops the cluster's API, so it stops last and starts first (COMPONENTS' order), and start() waits until
    it serves. The reload (reload_files): the config files it reloads on a change (RELOADED) rewritten, and
    the API server's reload counters checked (RELOAD_METRIC). Instrumented, it has fixtures (testbeds/prombench/kube-apiserver/fixtures.py: an OIDC issuer, an
    authorization webhook, an audit webhook backend, an OTLP collector, a KMS plugin), installed before it restarts and
    reached by name (hostAliases), and a workload of its own: requests with the issuer's tokens (fixtures.workload)."""

    NAME = "kube-apiserver"
    DOCKERFILE = f"{HERE}/modules/kube-apiserver/argmatch.Dockerfile"
    SRC = os.path.expanduser("~/go/src/k8s.io/kubernetes")  # module.py's MODULE_DIR (outside $CT)
    BUILD_CONTEXTS = {"kubernetes": SRC}
    TAG = "kube-apiserver-conftamer:v1.31.1"
    DEPLOY, CONTAINER = f"pod/kube-apiserver-{StaticPod.NODE}", "kube-apiserver"
    MANIFEST = "/etc/kubernetes/manifests/kube-apiserver.yaml"  # in NODE
    ORIGINAL = "/etc/kubernetes/paramtrack-original/kube-apiserver.yaml"
    CRI_NAME = "kube-apiserver"
    # Each root's flag (modules/kube-apiserver/documentedkeys/README.md, "The six files in scope")
    FLAGS = {"authentication": "--authentication-config", "authorization": "--authorization-config",
             "encryption": "--encryption-provider-config", "audit_policy": "--audit-policy-file",
             "egress_selector": "--egress-selector-config-file", "tracing": "--tracing-config-file"}
    # kind sets none of the roots' flags: shipped, every root is unset (SHIPPED_CONFIGS {}), and the API server runs
    # with kind's own flags
    # Flags of kind's that a root's config replaces (the API server refuses both)
    REPLACED = {"authorization": ("--authorization-mode",)}
    # Flags a root's config needs to take effect: the audit policy applies only with an audit backend; the
    # encryption config is reloaded (polled every minute) only when asked
    EXTRA_FLAGS = {"audit_policy": ["--audit-log-path=/argmatch-out/kube-apiserver/audit.log",
                                    "--audit-log-maxsize=200", "--audit-log-maxbackup=1",
                                    # the fixtures' audit webhook backend (its kubeconfig: configure)
                                    "--audit-webhook-config-file=/argmatch-out/kube-apiserver/config/audit-webhook.kubeconfig",
                                    "--audit-webhook-batch-max-wait=5s"],
                   "encryption": ["--encryption-provider-config-automatic-reload=true"]}
    RELOADED = ("authentication", "authorization", "encryption")
    # The root whose config is flags themselves (module.py's "flags" root; flags/flagkeys.py): a JSON object,
    # flag name => value (or a list: the flag once per element), passed on the command line in place of kind's
    FLAG_ROOT = "flags"
    # Marks the node once the API server has run with an encryption config: it encrypts the resources the config
    # names (configmaps, in the fixtures' configs) as they're written, and an API server without the config can't read
    # them back (InternalError: "identity transformer tried to read encrypted data"), so a run without one redeploys
    # the cluster (Prombench.run). A new cluster's node has no mark.
    ENCRYPTED = "/etc/kubernetes/paramtrack-original/encrypted"

    @classmethod
    def encrypted(cls):
        """Whether the node is marked (ENCRYPTED)"""
        return subprocess.run(["docker", "exec", cls.NODE, "test", "-e", cls.ENCRYPTED], capture_output=True,
                              timeout=60).returncode == 0

    def config_path(self, root, base):
        return f"{base}/config/{root}{os.path.splitext(self.configs[root])[1]}"

    def manifest(self, original):
        """The static pod manifest to run: kind's (stock), or kind's with the instrumented image and configs"""
        if not self.instrumented:
            return original
        import yaml
        unknown = set(self.configs) - set(self.FLAGS) - {self.FLAG_ROOT}
        if unknown:
            raise RuntimeError(f"{self.NAME}: no flag for roots {', '.join(sorted(unknown))} (FLAGS)")
        pod = yaml.safe_load(original)
        flags = self.flag_args()
        # (the flags the file roots' configs set: the flags root mustn't set them too)
        owned = {f for r in self.configs if r != self.FLAG_ROOT
                 for f in [self.FLAGS[r], *self.REPLACED.get(r, ()), *(a.partition("=")[0] for a in self.EXTRA_FLAGS.get(r, []))]}
        clash = sorted({a.partition("=")[0] for a in flags} & owned)
        if clash:
            raise RuntimeError(f"{self.NAME}: the flags root sets {', '.join(clash)}, which the file roots' configs set")
        drop = tuple(f"{f}=" for r in self.configs for f in self.REPLACED.get(r, ())) + \
            tuple(f"{a.partition('=')[0]}=" for a in flags)
        cmd = [a for a in pod["spec"]["containers"][0]["command"] if not a.startswith(drop)]
        for root in sorted(set(self.configs) - {self.FLAG_ROOT}):
            cmd.append(f"{self.FLAGS[root]}={self.config_path(root, self.pod_out)}")
            cmd += self.EXTRA_FLAGS.get(root, [])
        cmd += flags
        c = self.instrument_pod(pod, cmd)
        c["volumeMounts"].append({"name": "paramtrack-kms", "mountPath": fixtures.KMS_DIR})
        pod["spec"]["volumes"].append(
            {"name": "paramtrack-kms", "hostPath": {"path": fixtures.KMS_DIR, "type": "DirectoryOrCreate"}})
        # The fixtures' names (the kubelet adds them to a host-network pod's hosts file too)
        pod["spec"]["hostAliases"] = [{"ip": "127.0.0.1", "hostnames": fixtures.HOSTS}]
        return yaml.safe_dump(pod, sort_keys=False)

    def flag_args(self):
        """The flags root's config as command-line arguments (FLAG_ROOT), e.g. {"etcd-prefix": "/x", "etcd-servers":
        ["https://a", "https://b"]} => --etcd-prefix=/x --etcd-servers=https://a --etcd-servers=https://b"""
        if self.FLAG_ROOT not in self.configs:
            return []
        args = []
        for name, value in sorted(json.load(open(self.configs[self.FLAG_ROOT])).items()):
            for v in value if isinstance(value, list) else [value]:
                args.append(f"--{name}={json.dumps(v) if isinstance(v, bool) else v}")
        return args

    def serving(self):
        return subprocess.run(["kubectl", "--context", self.CTX, "get", "--raw", "/readyz"], capture_output=True,
                              timeout=90).returncode == 0

    def before_stop(self):
        if self.instrumented:  # (while the API server is up: the fixtures' RBAC binding)
            fixtures.install(self.NODE, run, say, upstream.load, self.SRC, self.CTX)

    def configure(self):
        if self.instrumented:
            run(["sudo", "mkdir", "-p", self.host_out], timeout=60)
            run(["sudo", "chmod", "777", self.host_out], timeout=60)
            run(["sudo", "rm", "-rf", f"{self.host_out}/config", f"{self.host_out}/files", f"{self.host_out}/audit.log"]
                + [f"{self.host_out}/{f}" for f in OUTPUTS], timeout=60)
            os.makedirs(f"{self.host_out}/config")
            for root, path in self.configs.items():
                shutil.copy(path, self.config_path(root, self.host_out))
            if "encryption" in self.configs:
                self.node("touch", self.ENCRYPTED)
            with open(f"{self.host_out}/config/audit-webhook.kubeconfig", "w") as f:
                f.write(fixtures.kubeconfig(fixtures.AUDIT_URL, ca=False))
            for root, d in self.files_of.items():
                if d:
                    shutil.copytree(d, f"{self.host_out}/files/{root}")
        self.new_manifest = self.manifest(self.original)

    def workload(self, out_dir, duration):
        return popen([sys.executable, f"{HERE}/testbeds/prombench/kube-apiserver/fixtures.py", "workload", self.CTX,
                      str(duration), f"{self.out}/jwt-workload.log"])

    # Each reloaded root's reload counter, by status ("success", "failure"):
    # apiserver_<root>_config_controller_automatic_reloads_total{status="..."}
    RELOAD_METRIC = re.compile(r'^apiserver_(authentication|authorization|encryption)_config_controller_automatic_'
                               r'reloads_total\{[^}]*status="(\w+)"[^}]*\} (\S+)$', re.M)
    RELOAD_WITHIN = 180  # (s) for one reload: the API server polls the files every minute

    def reload(self):
        roots = [r for r in self.RELOADED if r in self.configs]
        if roots:
            self.reloader = threading.Thread(target=self.reload_files, args=(roots,), daemon=True)
            self.reloader.start()
            say(f"{self.NAME}: config reload started: {', '.join(roots)}")

    def reload_files(self, roots):
        """Rewrites the roots' config files so the API server reloads them, and waits until its counters show each
        one reloaded (RELOAD_METRIC); sets reload_error if one fails or doesn't within RELOAD_WITHIN.
        - authentication, encryption: a newline appended. They reload on any change to the file's bytes (the same
          config). Not a comment: the files may be JSON, which then wouldn't parse.
        - authorization: it rebuilds only for a different config (the same one parsed is a no-op, with no success
          counted), so its first webhook's timeout is changed by a second, and then put back (a second reload)."""
        try:
            changed = {}
            before = self.reload_counts()
            for root in roots:
                path = self.config_path(root, self.host_out)
                text = open(path).read()
                new = self.changed_authorization(text, path) if root == "authorization" else None
                if root == "authorization" and new is None:
                    raise RuntimeError("the authorization config has no webhook whose timeout the reload could "
                                       "change (without a change, it doesn't reload)")
                if new is not None:
                    changed[path] = text
                write_atomically(path, new if new is not None else text + "\n")
            self.wait_reloaded(roots, before)
            if changed:
                before = self.reload_counts()
                for path, text in changed.items():
                    write_atomically(path, text)
                changed = {}
                self.wait_reloaded(["authorization"], before)
            say(f"{self.NAME}: config reloaded: {', '.join(roots)}")
        except (RuntimeError, OSError, subprocess.SubprocessError) as e:
            self.reload_error = str(e)
        finally:
            for path, text in changed.items():  # (the concrete config back, whatever failed)
                write_atomically(path, text)

    @staticmethod
    def changed_authorization(text, path):
        """The authorization config with its first webhook's timeout changed by a second (1s-30s), in the file's
        format; None if it has no webhook"""
        import yaml
        cfg = yaml.safe_load(text)
        for a in cfg.get("authorizers", []):
            m = re.fullmatch(r"(\d+)s", str(a.get("webhook", {}).get("timeout", "")))
            if a.get("type") == "Webhook" and m:
                n = int(m.group(1))
                a["webhook"]["timeout"] = f"{n + 1 if n < 30 else n - 1}s"
                return json.dumps(cfg, indent=2) + "\n" if path.endswith(".json") else yaml.safe_dump(cfg)
        return None

    def reload_counts(self):
        """(root, status) => the API server's reload count (RELOAD_METRIC)"""
        metrics = self.k("get", "--raw", "/metrics", timeout=120)
        return collections.Counter({(root, status): float(n) for root, status, n in self.RELOAD_METRIC.findall(metrics)})

    def wait_reloaded(self, roots, before):
        """Waits until each root's success count is above before's; raises if a failure is counted, or at
        RELOAD_WITHIN"""
        deadline = time.time() + self.RELOAD_WITHIN
        while True:
            now = self.reload_counts()
            failed = [r for r in roots if now[r, "failure"] > before[r, "failure"]]
            if failed:
                raise RuntimeError(f"the API server failed to reload {', '.join(failed)} (see the failed reload in "
                                   f"{self.out}/pod.log)")
            waiting = [r for r in roots if now[r, "success"] <= before[r, "success"]]
            if not waiting:
                return
            if time.time() > deadline:
                raise RuntimeError(f"the API server didn't reload {', '.join(waiting)} within {self.RELOAD_WITHIN}s")
            time.sleep(5)

    def finish_reload(self):
        r = getattr(self, "reloader", None)
        if r is None:
            return
        self.reloader = None
        r.join(timeout=2 * self.RELOAD_WITHIN + 60)
        if r.is_alive():
            self.reload_error = "the reload thread didn't finish"

    def capture(self):
        super().capture()
        if os.path.exists(f"{self.host_out}/audit.log"):
            run(["sudo", "cp", f"{self.host_out}/audit.log", f"{self.out}/audit.log"], timeout=300)
            run(["sudo", "chown", f"{os.getuid()}:{os.getgid()}", f"{self.out}/audit.log"], timeout=60)



class Alertmanager(Component):
    """Prometheus' Alertmanager, built from modules/alertmanager/argmatch.Dockerfile (upstream's v0.27.0, the version
    prombench runs). The config is the alertmanager-config ConfigMap's alertmanager.yml, its files the ConfigMap's
    other keys (so they appear next to it, in /etc/alertmanager/). Stock: shipped-config.yml (the ConfigMap at
    upstream.UPSTREAM_COMMIT with this testbed's patches: patch 0004's route notifies on its always-firing alert every 10s).
    Prometheus sends it alerts; it notifies the webhook receiver, prombench's amgithubnotifier (which answers 500: it
    can't reach GitHub). The web config, if a run has one (upstream's manifest sets none, so shipped has none), is the
    ConfigMap's web.yml, passed with --web.config.file; its files go in the ConfigMap too. The cluster TLS config
    isn't installed: clustering is off (modules/alertmanager/ignore-cluster_tls.txt). The reload: POST /-/reload."""

    NAME = "alertmanager"
    DOCKERFILE = f"{HERE}/modules/alertmanager/argmatch.Dockerfile"
    SRC = "alertmanager-paramtrack"
    TAG = "alertmanager-conftamer:v0.27.0"
    STOCK_IMAGE = "quay.io/prometheus/alertmanager:v0.27.0"  # upstream's manifest's
    SHIPPED_CONFIGS = {"config": f"{HERE}/testbeds/prombench/alertmanager/shipped-config.yml"}
    NS, DEPLOY, CONTAINER, LABEL = "default", "deploy/alertmanager", "alertmanager", "app=alertmanager"

    def configure(self):
        super().configure()
        if self.instrumented:
            self.mount_argmatch_out()
        configs = {**self.SHIPPED_CONFIGS, **self.configs}  # (roots the run has no config for: shipped)
        if "cluster_tls" in configs:
            raise RuntimeError(f"{self.NAME}: can't install a cluster_tls config (clustering is off)")
        keys = {"config": "alertmanager.yml", "web": "web.yml"}
        self.set_config_map("alertmanager-config", {keys[r]: c for r, c in configs.items()},
                            [self.files_of.get(r) for r in keys])
        self.set_flag("--web.config.file", "/etc/alertmanager/web.yml" if "web" in configs else None)

    def ready(self):
        # (--web.external-url's path, /alertmanager, prefixes its routes)
        cmd = ["kubectl", "--context", self.CTX, "get", "--raw",
               "/api/v1/namespaces/default/services/alertmanager:am-web/proxy/alertmanager/-/ready"]
        return subprocess.run(cmd, capture_output=True, timeout=60).returncode == 0

    def reload(self):
        """POST /-/reload: rereads the config file (the web config is reread on every request anyway)"""
        p = self.exec("wget", "-qO-", "-U", common.testbed_agent("config-reload"), "--post-data=",
                      "localhost:9093/alertmanager/-/reload", timeout=120)
        open(f"{self.out}/reload.log", "w").write(f"exit {p.returncode}\n{p.stdout}{p.stderr}")
        if p.returncode == 0:
            say(f"{self.NAME}: config reloaded")
        else:
            self.reload_error = f"config reload failed; see {self.out}/reload.log"


class Grafana(Component):
    """Grafana, built from modules/grafana/argmatch.Dockerfile (upstream's v13.1.0, the version contexttrack's Grafana
    patches were made against). Stock, it runs grafana/grafana:13.1.0 in place of the 11.0.0 prombench ships, so that
    stock and instrumented runs are the same version. Its config is prombench's: the deployment's GF_* environment
    variables and the provisioning files, mounted from ConfigMaps under GF_PATHS_PROVISIONING (/opt/grafana-provision):
    datasources (prometheus-meta and loki) and dashboards (the dashboards ConfigMap's JSON). Each root
    (modules/grafana/module.py: the provisioning file kinds) is one ConfigMap's file, its files the ConfigMap's other
    keys; prombench has no plugins or alerting ConfigMap, so a run with those roots creates and mounts one, left empty
    when a later run has none. Shipped: upstream's datasources and dashboards files (testbeds/prombench/grafana/). The
    workload's dashboard viewer queries prometheus-meta through it. The reload: the admin API's provisioning reload."""

    NAME = "grafana"
    DOCKERFILE = f"{HERE}/modules/grafana/argmatch.Dockerfile"
    SRC = "grafana-paramtrack"
    TAG = "grafana-conftamer:13.1.0"
    STOCK_IMAGE = "grafana/grafana:13.1.0"
    NS, DEPLOY, CONTAINER, LABEL = "default", "deploy/grafana-core", "grafana-core", "app=grafana,component=core"
    SHIPPED_CONFIGS = {"datasources": f"{HERE}/testbeds/prombench/grafana/shipped-datasources.yaml",
                       "dashboards": f"{HERE}/testbeds/prombench/grafana/shipped-dashboards.yaml"}
    PROVISIONING = "/opt/grafana-provision"
    # root => its ConfigMap and the file's key in it (upstream's, for the ConfigMaps prombench has)
    CONFIG_MAPS = {"datasources": ("grafana-datasource-provision", "prometheus-datasource.yaml"),
                   "dashboards": ("grafana-dashboard-provision", "prometheus-dashboard.yaml"),
                   "plugins": ("grafana-plugins-provision", "plugins.yaml"),
                   "alerting": ("grafana-alerting-provision", "alerting.yaml")}

    # The app plugins Grafana 13.1.0 preinstalls by default (its built-in preinstall list, installed from grafana.com in
    # the background at startup), installed before startup instead: else a slow startup (an instrumented run 2) can
    # provision a plugins config naming them before they're installed ("plugin not installed"; 2026-11-17)
    PREINSTALL_SYNC = "grafana-exploretraces-app,grafana-lokiexplore-app,grafana-metricsdrilldown-app,grafana-pyroscope-app"
    RELOAD_TRIES = 3  # (reload)

    def configure(self):
        super().configure()
        if self.instrumented:
            self.mount_argmatch_out()
        self.k("set", "env", self.DEPLOY, "-c", self.CONTAINER, f"GF_PLUGINS_PREINSTALL_SYNC={self.PREINSTALL_SYNC}")
        configs = {**self.SHIPPED_CONFIGS, **self.configs}  # (roots the run has no config for: shipped, or none)
        for root, (name, key) in self.CONFIG_MAPS.items():
            if root in configs:
                self.set_config_map(name, {key: configs[root]}, [self.files_of.get(root)])
                self.mount_config_map(name, f"{self.PROVISIONING}/{root}")
            elif root not in self.SHIPPED_CONFIGS:
                self.set_config_map(name, {})  # (empty: Grafana provisions nothing of this kind)

    def ready(self):
        # (GF_SERVER_SERVE_FROM_SUB_PATH: under /grafana)
        cmd = ["kubectl", "--context", self.CTX, "get", "--raw",
               "/api/v1/namespaces/default/services/grafana:grafana-web/proxy/grafana/api/health"]
        return subprocess.run(cmd, capture_output=True, timeout=60).returncode == 0

    def reload(self):
        """The admin API's provisioning reload (POST /api/admin/provisioning/<root>/reload) for each root the run has a
        config for, as the admin (whose password is the container's GF_SECURITY_ADMIN_PASSWORD). A failed reload is
        retried (RELOAD_TRIES in all): Grafana's SQLite can be busy with another writer (a 500, "database is locked
        (SQLITE_BUSY)" in its log: the alerting reload in the 2026-11-29 run's step 5, slowed by argmatch)"""
        log, ok = [], True
        for root in sorted(self.configs):
            url = f"http://admin:$GF_SECURITY_ADMIN_PASSWORD@localhost:3000/grafana/api/admin/provisioning/{root}/reload"
            agent = common.testbed_agent("config-reload")
            for attempt in range(1, self.RELOAD_TRIES + 1):
                if attempt > 1:
                    time.sleep(10)
                p = self.exec("sh", "-c", f'wget -qO- -U {agent} --post-data= "{url}"', timeout=300)
                log.append(f"{root}: exit {p.returncode} (attempt {attempt})\n{p.stdout}{p.stderr}")
                if p.returncode == 0:
                    break
            ok = ok and p.returncode == 0
        open(f"{self.out}/reload.log", "w").write("\n".join(log) + "\n")
        if ok:
            say(f"{self.NAME}: provisioning reloaded: {', '.join(sorted(self.configs))}")
        else:
            self.reload_error = f"provisioning reload failed; see {self.out}/reload.log"


# The modules prombench runs, by paramtrack module name (modules/<name>/), in the order they start (and stop in reverse):
# the API server first, as the others' restarts go through it
COMPONENTS = {c.NAME: c for c in (Etcd, KubeAPIServer, PrometheusMeta, CaddyController, Alertmanager, Grafana)}


class PacketCapture:
    """Packet captures of a run, the ground truth for which messages crossed the wire (`Prombench(pcap=True)`), in
    <out_dir>/pcap/, laid out as conftamer's contexttrack/debug/pcap_messages.py reads a run (its docstring):
      <node>/pcap/any.pcap[N]      tcpdump -i any -y LINUX_SLL2 in the kind node's network namespace (-C: rotated)
      <node>/pcap/tcpdump.err      tcpdump's stderr (its dropped-packet count, at the end)
      <node>/pcap/links.start.txt  `ip -o link` (interface names)
      <node>/pcap/conntrack.log    `conntrack -E -e NEW -p tcp -o timestamp` (each end's view of a NATed connection)
      <node>/pcap/listen.start.txt `ss -tlnpH`, and ss.log: `ss -tnpH` every SS_EVERY seconds (which host-network
                                   process has which socket)
      cluster/{services,pods,nodes}.json at the end, and pods-watch.json (`kubectl get pods --watch
                                   --output-watch-events`, from the start: pods deleted during the run)
      window.json                  {"start", "end"}: when every node's capture was running (Unix seconds)
    Captured in each node's network namespace, since pod-to-pod traffic on a node never reaches the host's kind
    bridge; a pod's own loopback (its network namespace's) isn't captured. Started before the modules restart, so the
    captures see the handshakes of the connections the restarted modules make and accept (their TLS secrets are in
    each module's tls.keys)."""

    SS_EVERY = 5
    ROTATE_MB = 1000
    BUFFER_KB = 131072  # (tcpdump -B: the default 2 MB dropped packets on the control-plane node, 2026-12-02)
    MAX_DROPPED = 0.001  # the share of a node's packets the kernel may drop (a warning) before the run fails

    def __init__(self, out_dir):
        self.dir = f"{out_dir}/pcap"
        self.procs = []  # (name, Popen)
        self.tcpdumps = {}  # node => Popen
        self.done = threading.Event()
        self.ss = None

    def nodes(self):
        return run(["kind", "get", "nodes", "--name", upstream.CLUSTER], timeout=60).split()

    def start(self):
        nodes = self.nodes()
        os.makedirs(f"{self.dir}/cluster", exist_ok=True)
        self.procs.append(("pods watch", popen(
            ["kubectl", "--context", upstream.CTX, "get", "pods", "-A", "--watch", "--output-watch-events", "-o",
             "json"], stdout=open(f"{self.dir}/cluster/pods-watch.json", "w"),
            stderr=open(f"{self.dir}/cluster/pods-watch.err", "w"))))
        for n in nodes:
            d = f"{self.dir}/{n}/pcap"
            os.makedirs(d, exist_ok=True)
            os.chmod(d, 0o777)  # (tcpdump writes rotated files as its -Z user)
            open(f"{d}/links.start.txt", "w").write(run(["docker", "exec", n, "ip", "-o", "link"], timeout=60))
            open(f"{d}/listen.start.txt", "w").write(run(["docker", "exec", n, "ss", "-tlnpH"], timeout=60))
            pid = run(["docker", "inspect", "-f", "{{.State.Pid}}", n], timeout=60).strip()
            # (tcpdump's own pid in tcpdump.pid, to stop it with: sudo doesn't relay a SIGTERM sent to it)
            self.tcpdumps[n] = popen(
                ["sudo", "sh", "-c", 'echo $$ > "$0"; exec nsenter -t "$1" -n tcpdump -i any -y LINUX_SLL2 -s 0 -U '
                 f'-B {self.BUFFER_KB} -C {self.ROTATE_MB} -Z root -w "$2"', f"{d}/tcpdump.pid", pid, f"{d}/any.pcap"],
                stdout=subprocess.DEVNULL, stderr=open(f"{d}/tcpdump.err", "w"))
            self.procs.append((f"{n} conntrack", popen(
                ["docker", "exec", n, "conntrack", "-E", "-e", "NEW", "-p", "tcp", "-o", "timestamp"],
                stdout=open(f"{d}/conntrack.log", "w"), stderr=open(f"{d}/conntrack.err", "w"))))
        self.ss = threading.Thread(target=self.poll_ss, args=(nodes,), daemon=True)
        self.ss.start()
        # tcpdump says "listening on any" once it's capturing
        deadline = time.time() + 30
        for n, p in self.tcpdumps.items():
            while "listening on" not in open(f"{self.dir}/{n}/pcap/tcpdump.err").read():
                if p.poll() is not None or time.time() > deadline:
                    raise RuntimeError(f"tcpdump on {n} didn't start; see {self.dir}/{n}/pcap/tcpdump.err")
                time.sleep(0.5)
        self.started = time.time()
        say(f"capturing packets on {', '.join(nodes)} in {self.dir}")

    def poll_ss(self, nodes):
        logs = {n: open(f"{self.dir}/{n}/pcap/ss.log", "a") for n in nodes}
        while not self.done.is_set():
            for n in nodes:
                p = subprocess.run(["docker", "exec", n, "ss", "-tnpH"], capture_output=True, text=True, timeout=60)
                logs[n].write(p.stdout)
                logs[n].flush()
            self.done.wait(self.SS_EVERY)

    def stop(self):
        """Snapshots the cluster, stops the captures, and raises if a tcpdump exited early or dropped packets"""
        if self.ss is None:
            return
        for what in ("services", "pods", "nodes"):
            p = subprocess.run(["kubectl", "--context", upstream.CTX, "get", what, "-A", "-o", "json"],
                               capture_output=True, text=True, timeout=120)
            if p.returncode == 0:
                open(f"{self.dir}/cluster/{what}.json", "w").write(p.stdout)
            else:
                say(f"warning: no cluster/{what}.json: {p.stderr.strip()[-300:]}")
        with open(f"{self.dir}/window.json", "w") as f:
            json.dump({"start": self.started, "end": time.time()}, f)
        self.done.set()
        self.ss.join(timeout=120)
        self.ss = None
        early = [n for n, p in self.tcpdumps.items() if p.poll() is not None]
        for n, p in self.tcpdumps.items():
            if p.poll() is None:  # (tcpdump writes its counts on SIGTERM)
                subprocess.run(["sudo", "kill", "-TERM", open(f"{self.dir}/{n}/pcap/tcpdump.pid").read().strip()],
                               timeout=60)
        for _, p in self.procs:
            if p.poll() is None:
                p.terminate()
        for n, p in [*self.procs, *self.tcpdumps.items()]:
            try:
                p.wait(timeout=60)
            except subprocess.TimeoutExpired:
                if n in self.tcpdumps:
                    subprocess.run(["sudo", "kill", "-KILL", open(f"{self.dir}/{n}/pcap/tcpdump.pid").read().strip()],
                                   timeout=60)
                p.kill()
        if early:
            raise RuntimeError(f"tcpdump exited before the end of the run on {', '.join(early)}; see their "
                               f"{self.dir}/<node>/pcap/tcpdump.err")
        drops = {}
        for n in self.tcpdumps:
            err = open(f"{self.dir}/{n}/pcap/tcpdump.err").read()
            m, c = re.search(r"(\d+) packets? dropped by kernel", err), re.search(r"(\d+) packets? captured", err)
            if not (m and c):
                raise RuntimeError(f"tcpdump on {n} reported no counts; see {self.dir}/{n}/pcap/tcpdump.err")
            if int(m[1]):
                drops[n] = (int(m[1]), int(c[1]))
        if not drops:
            say(f"packet captures in {self.dir}: no packets dropped")
            return
        what = ", ".join(f"{n}: {k} of {k + c}" for n, (k, c) in drops.items())
        if any(k > self.MAX_DROPPED * (k + c) for k, c in drops.values()):
            raise RuntimeError(f"tcpdump dropped packets (more than {self.MAX_DROPPED:.1%} of a node's): {what}")
        say(f"warning: tcpdump dropped packets (pcap_messages' truth.report.txt counts them): {what}")


class Prombench:
    """One run of prombench, in the kind cluster on the machine this runs on (upstream.py deploys it if there's none,
    or it's another variant). Builds the instrumented modules' images and loads them; restarts every module, the
    instrumented ones with their concrete configs and the rest stock; once all are ready (and Caddy's concrete config
    is loaded), runs the workload for `wait` seconds: a simulated person views Grafana's dashboards through Caddy's
    ingress (the experiment's view_dashboards.py), the loadgen querier queries the benchmark Prometheus instances
    through it, and a client outside the cluster scrapes the fake-webservers through it (fake_webserver_client); `RELOAD_AFTER` seconds in, each instrumented module reloads its config. Then captures each
    instrumented module's outputs in <out_dir>/<module>/ (OUTPUTS, logs), and which address was which pod, node or
    service then (ADDRESSES); every module's pod log is in <out_dir>/<module>/pod.log. (`wait` counts from when every
    config is loaded, not from the restart: under argmatch, loading a large config can take minutes, which would
    otherwise shorten the workload.)"""

    RELOAD_AFTER = 30
    READY_WITHIN = 600
    # At the capture: {"time", "addresses": IP => the pods, nodes and services that had it, "backends": service =>
    # its pods' IPs}, so the events' addresses (a received request's conn.remote, a sent request's host) can be named.
    # A pod on the host network has its node's IP, so an IP can have several names.
    ADDRESSES = "addresses.json"

    def __init__(self, wait=240, pcap=False):
        self.wait = wait
        self.pcap = pcap  # whether to capture packets (PacketCapture)

    def run(self, out_dir, modules):
        """modules: module name => {configs, files, stacklog, matchfile, argmatch_args} for each instrumented module
        (the others run stock); configs: config root => concrete config (none: the shipped configs); files: config root
        => its files' directory.
        With a stacklog, argmatch instruments its functions and searches for the strings in
        matchfile; without, it instruments nothing (contexttrack still records events). argmatch_args: the module's
        argmatch build args that differ from ARGMATCH_ARGS."""
        unknown = set(modules) - set(COMPONENTS)
        if unknown:
            raise RuntimeError(f"prombench doesn't run {', '.join(sorted(unknown))} (COMPONENTS: "
                               f"{', '.join(COMPONENTS)})")
        comps = [cls(out_dir, **modules.get(name, {})) for name, cls in COMPONENTS.items()]
        instrumented = [c for c in comps if c.instrumented]
        say("modules: " + ", ".join(c.what() for c in comps))
        # What the instrumented images are built from, on this machine (the VM): the tools' and the instrumented
        # modules' checkouts
        write_versions(f"{out_dir}/{VM_VERSIONS}", {c.NAME: os.path.join(CT, c.SRC) for c in instrumented})
        for c in instrumented:
            c.build()
        have = upstream.cluster_variant()
        api = next(c for c in comps if isinstance(c, KubeAPIServer))
        if have == "caddy" and KubeAPIServer.encrypted() and "encryption" not in api.configs:
            have = "data encrypted by an earlier run's encryption config, which this run doesn't have"
        if have != "caddy":
            say(f"prombench cluster: {have or 'none'}; deploying the caddy variant (about 5 minutes)")
            upstream.deploy("caddy", f"{out_dir}/deploy")
        for c in instrumented:
            upstream.load(c.TAG)
        capture = PacketCapture(out_dir) if self.pcap else None
        if capture:
            capture.start()
        try:
            self.restart_and_run(out_dir, comps, instrumented, capture)
        finally:
            if capture:
                capture.stop()

    def restart_and_run(self, out_dir, comps, instrumented, capture):
        """run's restart of the modules, workload and capture of their outputs (capture: the packet captures, which
        stop when the modules' outputs are captured)"""
        for c in reversed(comps):
            c.stop()
        try:
            for c in comps:
                c.configure()
                c.start()
        except BaseException:
            # A static pod left stopped (no manifest) would leave the cluster without its API: put kind's back
            for c in comps:
                if isinstance(c, StaticPod):
                    c.restore()
            raise
        say("modules restarted")
        start = time.time()
        helpers = []  # background processes, stopped at the capture
        try:
            waiting = list(comps)
            while waiting:
                waiting = [c for c in waiting if not c.ready()]
                if waiting and time.time() - start > self.READY_WITHIN:
                    raise RuntimeError(f"not ready {self.READY_WITHIN}s after the restart: "
                                       f"{', '.join(c.NAME for c in waiting)} (see their pod logs)")
                if waiting:
                    time.sleep(5)
            say(f"ready after {time.time() - start:.0f}s")
            for c in comps:
                c.apply_config()
            loaded = time.time()
            say(f"configs loaded {loaded - start:.0f}s after the restart")
            pf = popen(["kubectl", "--context", upstream.CTX, "-n", CaddyController.NS, "port-forward",
                        CaddyController.SERVICE, "3000:80"],
                       stdout=open(f"{out_dir}/port-forward.log", "w"), stderr=subprocess.STDOUT)
            wait_for_port(pf, 3000, f"{out_dir}/port-forward.log")
            viewer = popen([sys.executable, f"{EXPERIMENT}/view_dashboards.py", "--url",
                            "http://localhost:3000/grafana", "--duration", str(self.wait),
                            "--user-agent", common.testbed_agent("dashboard-viewer")],
                           stdout=open(f"{out_dir}/viewer.log", "w"), stderr=subprocess.STDOUT)
            helpers += [pf, viewer, self.fake_webserver_client(out_dir)]
            helpers += [p for c in instrumented if (p := c.workload(out_dir, self.wait))]
            reloaded = False
            while (t := time.time() - loaded) < self.wait:
                if not reloaded and t >= self.RELOAD_AFTER:
                    for c in instrumented:
                        c.check_events()  # (early: is contexttrack recording?)
                    for c in instrumented:
                        c.reload()
                    reloaded = True
                check_viewer(viewer, out_dir)
                time.sleep(5)
            check_viewer(viewer, out_dir)
            say(f"capturing after {time.time() - loaded:.0f}s of workload")
            if capture:
                capture.stop()  # (just before the events are copied: messages after it are in neither)
            for c in instrumented:
                c.capture()
            for c in instrumented:
                c.check_capture()
            for c in instrumented:
                c.finish_reload()
            failed = [f"{c.NAME}: {c.reload_error}" for c in instrumented if c.reload_error]
            if failed:
                raise RuntimeError(f"config reloads failed: {'; '.join(failed)}")
            self.record_addresses(out_dir)
        finally:
            for p in helpers:
                p.terminate()
            for c in instrumented:
                c.finish_reload()
            for c in comps:
                try:
                    c.logs()
                except RuntimeError as e:
                    say(f"{c.NAME}: no pod log: {e}")
        for c in instrumented:
            c.summarize()


    def fake_webserver_client(self, out_dir):
        """Starts the workload's fake-webserver client (testbeds/prombench/fake_webserver_client.py): from outside the
        cluster (this machine), through Caddy's NodePort on a node's IP, to the fake-webservers' Ingress (patch 0103),
        for the whole workload"""
        ip = upstream.kubectl("get", "nodes", "-o", "jsonpath={.items[0].status.addresses[?(@.type=='InternalIP')]"
                              ".address}").strip()
        port = upstream.kubectl("-n", CaddyController.NS, "get", CaddyController.SERVICE, "-o",
                                "jsonpath={.spec.ports[?(@.port==80)].nodePort}").strip()
        url = f"http://{ip}:{port}/fake-webserver/metrics"
        say(f"fake-webserver client: {url}")
        return popen([sys.executable, f"{HERE}/testbeds/prombench/fake_webserver_client.py", url,
                      common.testbed_agent("fake-webserver-client"), str(self.wait)],
                     stdout=open(f"{out_dir}/fake-webserver-client.log", "w"), stderr=subprocess.STDOUT)

    def record_addresses(self, out_dir):
        """Writes ADDRESSES: each pod's, node's and service's IPs, as the cluster has them now ("addresses"), and each
        service's backend IPs, from its EndpointSlices ("backends": "<namespace>/<service>" => IPs). Only warns if it
        can't (it's for naming addresses afterwards, not for the run)"""
        def get(*what):
            p = subprocess.run(["kubectl", "--context", upstream.CTX, "get", *what, "-o", "json"], capture_output=True,
                               text=True, timeout=120)
            if p.returncode != 0:
                raise RuntimeError(f"kubectl get {' '.join(what)}: {p.stderr.strip()[-300:]}")
            return json.loads(p.stdout)["items"]
        try:
            names = collections.defaultdict(set)
            for pod in get("pods", "-A"):
                name = f"pod {pod['metadata']['namespace']}/{pod['metadata']['name']}"
                for ip in pod.get("status", {}).get("podIPs") or []:
                    names[ip["ip"]].add(name + (" (host network)" if pod["spec"].get("hostNetwork") else ""))
            for node in get("nodes"):
                for a in node.get("status", {}).get("addresses") or []:
                    if a["type"] in ("InternalIP", "ExternalIP"):
                        names[a["address"]].add(f"node {node['metadata']['name']}")
                # The gateway of its pod network (kindnet's: the CIDR's first address), which the node's own
                # processes (the kubelet, host-network pods such as kube-apiserver) reach its pods from
                for cidr in node["spec"].get("podCIDRs") or []:
                    net = ipaddress.ip_network(cidr, strict=False)
                    names[str(net.network_address + 1)].add(
                        f"node {node['metadata']['name']} (pod network gateway: its host-network clients)")
            for svc in get("services", "-A"):
                for ip in svc["spec"].get("clusterIPs") or []:
                    if ip != "None":
                        names[ip].add(f"service {svc['metadata']['namespace']}/{svc['metadata']['name']}")
            backends = collections.defaultdict(set)
            for es in get("endpointslices", "-A"):
                svc = (es["metadata"].get("labels") or {}).get("kubernetes.io/service-name")
                if svc:
                    for e in es.get("endpoints") or []:
                        backends[f"{es['metadata']['namespace']}/{svc}"].update(e.get("addresses") or [])
            with open(f"{out_dir}/{self.ADDRESSES}", "w") as f:
                json.dump({"time": time.strftime("%Y-%m-%d %H:%M:%S %z"),
                           "addresses": {ip: sorted(n) for ip, n in sorted(names.items())},
                           "backends": {s: sorted(ips) for s, ips in sorted(backends.items())}}, f, indent=1)
            say(f"addresses of {len(names)} IPs in {out_dir}/{self.ADDRESSES}")
        except (RuntimeError, subprocess.TimeoutExpired, json.JSONDecodeError, KeyError, ValueError) as e:
            say(f"warning: no {self.ADDRESSES}: {e}")


def wait_for_port(proc, port, log, within=60):
    """Waits until localhost:port accepts connections (a port-forward, proc, is listening); raises if proc exits or
    after within seconds"""
    deadline = time.time() + within
    while True:
        try:
            with socket.create_connection(("localhost", port), timeout=2):
                return
        except OSError:
            if proc.poll() is not None:
                raise RuntimeError(f"the port-forward to localhost:{port} exited ({proc.returncode}); see {log}")
            if time.time() > deadline:
                raise RuntimeError(f"nothing listening on localhost:{port} after {within}s; see {log}")
            time.sleep(1)


def write_atomically(path, text):
    """Writes the file whole, by renaming a new file over it: a reader (e.g. the API server polling its config files)
    never sees it empty or half written, as `open(path, "w")` lets it (2026-11-30: the API server read the
    authorization config truncated, "at least one authorization mode must be defined", and counted a failed reload)"""
    tmp = f"{path}.paramtrack-tmp"
    with open(tmp, "w") as f:
        f.write(text)
    os.chmod(tmp, os.stat(path).st_mode)
    os.replace(tmp, path)


def check_viewer(viewer, out_dir):
    """Fails the run if the workload's dashboard viewer (view_dashboards.py) exited with an error: without it, the
    dashboards' messages (Caddy's /grafana route, Grafana's dashboard API, Prometheus' query API) are missing"""
    if viewer.poll() not in (None, 0):
        raise RuntimeError(f"the dashboard viewer failed (exit {viewer.returncode}); see {out_dir}/viewer.log")


class PrombenchVM:
    """Prombench on a GCE VM (`vm`): copies this code and the run's inputs there, runs Prombench on it (main), and
    copies the outputs back. The VM needs what testbeds/prombench/vm_setup.sh installs and clones, at the same paths
    as here. Its GCE project and zone: project and zone, else $PARAMTRACK_VM_PROJECT and $PARAMTRACK_VM_ZONE, else
    PROJECT and ZONE."""

    ZONE = os.environ.get("PARAMTRACK_VM_ZONE") or "us-central1-b"
    PROJECT = os.environ.get("PARAMTRACK_VM_PROJECT") or "conftamer"
    REMOTE = "/tmp/paramtrack-testbed"
    # Files under HERE that the testbed reads, besides its code and patches
    FILES = ["modules/caddy/argmatch.Dockerfile", "modules/kube-apiserver/argmatch.Dockerfile",
             "modules/etcd/argmatch.Dockerfile", "testbeds/prombench/etcd/shipped-config.json",
             "modules/alertmanager/argmatch.Dockerfile", "modules/grafana/argmatch.Dockerfile",
             "testbeds/prombench/alertmanager/shipped-config.yml",
             "testbeds/prombench/grafana/shipped-datasources.yaml", "testbeds/prombench/grafana/shipped-dashboards.yaml",
             *(f"testbeds/prombench/kube-apiserver/{f}" for f in ("fixtures.py", "ca.crt", "server.crt", "server.key",
                                                                   "jwt.key")),
             "testbeds/prombench/prometheus/shipped-config.yaml", "testbeds/prombench/caddy/shipped-config.json",
             "testbeds/prombench/fake_webserver_client.py"]

    POLL = 30  # seconds between checks on the run
    GIVE_UP = 1200  # seconds of failed ssh calls before giving up

    def __init__(self, wait=240, vm=None, pcap=False, project=None, zone=None):
        self.wait = wait
        self.vm = vm
        self.project = project or self.PROJECT
        self.zone = zone or self.ZONE
        self.pcap = pcap  # Prombench's

    def ssh(self, command, timeout, stdin=None, stdout=None, log=True):
        """Runs command on the VM, retrying while ssh itself fails (exit 255, e.g. the network dropped) for up to
        GIVE_UP seconds. stdin and stdout are files (stdin is rewound for each try). log=False leaves it out of the
        commands log (for polls)."""
        cmd = ["gcloud", "compute", "ssh", "--zone", self.zone, self.vm, "--project", self.project, "--command",
               command, "--", "-o", "ServerAliveInterval=30", "-o", "ConnectTimeout=30"]
        if log:
            log_command(cmd)
        start = time.time()
        while True:
            if stdin:
                stdin.seek(0)
            if stdout:
                stdout.seek(0)
                stdout.truncate()
            # In its own process group, so that a timeout kills ssh too, not only gcloud: a surviving ssh kept reading
            # stdin, moving the file offset the next try shares
            p = subprocess.Popen(cmd, stdin=stdin, stdout=stdout or subprocess.PIPE, stderr=subprocess.PIPE,
                                 start_new_session=True)
            try:
                out, err = p.communicate(timeout=timeout)
                code, err = p.returncode, err.decode(errors="replace").strip()
            except subprocess.TimeoutExpired:
                os.killpg(p.pid, signal.SIGKILL)
                p.communicate()
                code, err = 255, f"timed out after {timeout}s"
            if code == 0:
                return None if stdout else out.decode(errors="replace")
            if code != 255:
                raise RuntimeError(f"exit {code} on {self.vm}: {command}\n{err[-2000:]}")
            if time.time() - start > self.GIVE_UP:
                raise RuntimeError(f"ssh to {self.vm} failing for {self.GIVE_UP}s: {err[-500:]}")
            say(f"ssh to {self.vm} failed ({err.splitlines()[-1] if err else 'exit 255'}); retrying")
            time.sleep(self.POLL)

    def run(self, out_dir, modules):
        """As Prombench.run; out_dir gets the VM run's out/ (testbed.log, vm-commands.log, <module>/...)"""
        if not self.vm:
            raise RuntimeError("the prombench testbed needs --vm")
        inputs = {"testbeds.py": f"{HERE}/testbeds.py", "common.py": f"{HERE}/common.py",
                  "testbeds/prombench/upstream.py": f"{HERE}/testbeds/prombench/upstream.py"}
        for d in ("patches", "patches-caddy"):
            for p in sorted(os.listdir(f"{HERE}/testbeds/prombench/{d}")):
                inputs[f"testbeds/prombench/{d}/{p}"] = f"{HERE}/testbeds/prombench/{d}/{p}"
        for d in self.FILES:
            inputs[d] = f"{HERE}/{d}"
        args = ["python3", "testbeds.py", "--out", "out", "--wait", str(self.wait)] + (["--pcap"] if self.pcap else [])
        dirs = {}
        for name, m in sorted(modules.items()):
            args += ["--instrument", name]
            for k, v in (m.get("argmatch_args") or {}).items():
                if ARGMATCH_ARGS.get(k) != v:
                    args += ["--argmatch-arg", f"{name}:{k}={v}"]
            for k, v in sorted((m.get("argmatch_env") or {}).items()):
                args += ["--argmatch-env", f"{name}:{k}={v}"]
            for root, path in sorted(m["configs"].items()):
                config = f"inputs/{name}/{root}/config{os.path.splitext(path)[1]}"
                inputs[config] = path
                args += ["--config", f"{name}:{root}={config}"]
            if m.get("stacklog"):
                inputs |= {f"inputs/{name}/stacklog.txt": m["stacklog"], f"inputs/{name}/matches.txt": m["matchfile"]}
                args += ["--stacklog", f"{name}=inputs/{name}/stacklog.txt",
                         "--matchfile", f"{name}=inputs/{name}/matches.txt"]
            for root, path in sorted((m.get("files") or {}).items()):
                if path:
                    dirs[f"inputs/{name}/{root}/files"] = path
                    args += ["--files", f"{name}:{root}=inputs/{name}/{root}/files"]
        # Reattach to a run of the same inputs that started on the VM and whose outputs weren't fetched yet (e.g. after
        # this machine lost its ssh access mid-run): skip the copy, and the start below is skipped too
        digest = _inputs_digest(inputs, dirs, args)
        state = self.ssh(f"cat {self.REMOTE}/inputs.sha256 2>/dev/null; [ -e {self.REMOTE}/out/testbed.log ] && "
                         f"echo started; [ -e {self.REMOTE}/fetched ] && echo fetched; true", timeout=120).split()
        if digest in state and "started" in state and "fetched" not in state:
            say(f"reattaching to the run of these inputs already on {self.vm}")
        else:
            self.copy_inputs(inputs, dirs, digest)
        self.start_and_fetch(out_dir, modules, args)

    def copy_inputs(self, inputs, dirs, digest):
        """Copy the run's inputs (VM path => local path; dirs: whole directories) to the VM's REMOTE, with their
        digest in REMOTE/inputs.sha256"""
        with tempfile.TemporaryDirectory() as tmp:
            for name, path in inputs.items():
                os.makedirs(os.path.dirname(f"{tmp}/{name}"), exist_ok=True)
                shutil.copy(path, f"{tmp}/{name}")
            for name, path in dirs.items():
                shutil.copytree(path, f"{tmp}/{name}", symlinks=True)
            # (gzip: the modules' stack logs are over 1 GB together, and plain, they didn't upload within the timeout)
            cmd = ["tar", "-C", tmp, "-I", "gzip -1", "-cf", "-", "."]
            log_command(cmd + [f"# {n} = {p}" for n, p in sorted({**inputs, **dirs}.items())])
            tar = subprocess.run(cmd, capture_output=True, check=True).stdout
        say(f"copying inputs to {self.vm} ({len(tar) / 1e6:.0f} MB)")
        # (timeout: at least 200 kB/s; the VM's upload was that slow on 2026-11-22)
        self.ssh(f"rm -rf {self.REMOTE} && mkdir -p {self.REMOTE}/out && tar -C {self.REMOTE} -xzf - && "
                 f"echo {digest} > {self.REMOTE}/inputs.sha256", timeout=300 + len(tar) // 200_000,
                 stdin=_bytes_file(tar))

    def start_and_fetch(self, out_dir, modules, args):
        """Start the run on the VM (unless it started already), follow its log until it exits, and fetch its out/"""
        # Start the run detached on the VM, so that it survives ssh dropping; it writes out/testbed.log and, when it
        # exits, out/exit. The builder image if missing (up to 40 min) + each instrumented module's build (up to 40
        # min) + deploying (if there's no cluster, about 5 min) or loading + up to 10 min to be ready + up to 20 min to
        # load Caddy's config + the wait + the capture.
        limit = 2400 + 2400 * max(1, len(modules)) + 3600 + 600 + 1200 + self.wait + 900
        inner = f"timeout {limit} {shlex.join(args)} > out/testbed.log 2>&1; echo $? > out/exit"
        # (If ssh drops after starting it, the retry mustn't start it again)
        self.ssh(f"cd {self.REMOTE} && {{ [ -e out/testbed.log ] || (setsid nohup bash -c {shlex.quote(inner)} "
                 f"> /dev/null 2>&1 < /dev/null &); }}", timeout=120)
        say(f"testbed started on {self.vm}; its log is {self.REMOTE}/out/testbed.log there")
        try:
            # Print the run's new log lines as they appear, until it exits
            n_lines, deadline = 0, time.time() + limit + 300
            while True:
                time.sleep(self.POLL)
                out = self.ssh(f"cd {self.REMOTE}/out && tail -n +{n_lines + 1} testbed.log; "
                               f"echo; echo \"@@exit $(cat exit 2>/dev/null)\"", timeout=120, log=False)
                body, _, status = out.rstrip("\n").rpartition("\n@@exit ")
                lines = body.split("\n")[:-1]  # the last is the blank line echoed before the status
                for line in lines:
                    print(f"  [{self.vm}] {line}", flush=True)
                n_lines += len(lines)
                if status.strip():
                    code = int(status)
                    break
                if time.time() > deadline:
                    raise RuntimeError(f"testbed on {self.vm} still running after {limit + 300}s")
        finally:
            # Compressed: argmatch's matches.csv repeats rows for every call, so it compresses about 75x (run 2's
            # 5 GB of outputs: 66 MB, in about 15 s in all, against 3.5 minutes uncompressed). argmatch's dedup.py
            # doesn't help: keeping the call column, which join.py needs, it removed 0.3% of rows, in 11 minutes.
            say(f"copying outputs from {self.vm}")
            with open(f"{out_dir}/.outputs.tar.zst", "wb") as f:
                # (packet captures: GBs more)
                self.ssh(f"set -o pipefail; tar -C {self.REMOTE}/out -cf - . | zstd -q -T0 -3",
                         timeout=3600 if self.pcap else 900, stdout=f)
            run(["tar", "-C", out_dir, "--zstd", "-xf", f"{out_dir}/.outputs.tar.zst"], timeout=300)
            os.remove(f"{out_dir}/.outputs.tar.zst")
            self.ssh(f"touch {self.REMOTE}/fetched", timeout=120)
        if code != 0:
            raise RuntimeError(f"testbed on {self.vm} exited {code}; see {out_dir}/testbed.log")


def _inputs_digest(inputs, dirs, args):
    """A sha256 of a VM run's inputs (as Prombench's VM run copies them: path => local file; dirs: path => local
    directory, symlinks as their targets) and its command"""
    h = hashlib.sha256(json.dumps(args).encode())
    files = dict(inputs)
    for name, path in dirs.items():
        for root, ds, fs in os.walk(path):
            ds.sort()
            for f in sorted(fs) + [d for d in ds if os.path.islink(f"{root}/{d}")]:
                files[f"{name}/{os.path.relpath(f'{root}/{f}', path)}"] = f"{root}/{f}"
    for name, path in sorted(files.items()):
        h.update(f"\0{name}\0".encode())
        h.update(os.readlink(path).encode() if os.path.islink(path) else open(path, "rb").read())
    return h.hexdigest()


def _bytes_file(data):
    f = tempfile.TemporaryFile()
    f.write(data)
    f.seek(0)
    return f


# Earlier testbeds, as runs recorded them in testbed.json: each ran one module instrumented, the other stock (the same
# as this testbed with that module). The docker testbed and prombench-nginxingress-prom (earlier prombench), whose
# Prometheus ran behind ingress-nginx, were removed 2026-11-15.
RENAMED = {"prombench-caddy": ["caddy"], "prombench-caddyICingress-caddyIC": ["caddy"]}


def recorded(settings):
    """A testbed.json's settings in today's terms: an earlier testbed's name becomes NAME and its module; argmatch's
    args, recorded for all modules before 2026-11-15, become each module's; no shipped modules before 2026-11-16"""
    settings = {"shipped": [], **settings}
    if settings.get("testbed") in RENAMED:
        settings = {**settings, "modules": RENAMED[settings["testbed"]], "testbed": NAME}
    a = settings.get("argmatch_args")
    if a and all(isinstance(v, str) for v in a.values()):
        settings = {**settings, "argmatch_args": {m: a for m in settings.get("modules", [])}}
    return settings


def main():
    """Runs Prombench here; used by PrombenchVM on the VM"""
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    for flag in ("--config", "--files"):
        ap.add_argument(flag, action="append", default=[], metavar="MODULE:ROOT=PATH")
    for flag in ("--stacklog", "--matchfile"):
        ap.add_argument(flag, action="append", default=[], metavar="MODULE=PATH")
    ap.add_argument("--wait", type=int, default=240)
    ap.add_argument("--argmatch-arg", action="append", default=[], metavar="MODULE:KEY=VALUE")
    ap.add_argument("--argmatch-env", action="append", default=[], metavar="MODULE:KEY=VALUE",
                    help="argmatch's run-time setting ARGMATCH_KEY for an instrumented module (Component's argmatch_env)")
    ap.add_argument("--instrument", action="append", default=[], metavar="MODULE",
                    help="A module to instrument (the others run stock): with its --configs, or its shipped configs")
    ap.add_argument("--pcap", action="store_true", help="Capture packets on every node (PacketCapture), in <out>/pcap")
    a = ap.parse_args()
    os.makedirs(a.out, exist_ok=True)
    # (PrombenchVM copies out/ back into the step's directory, next to its commands.log)
    common.COMMANDS_LOG = os.path.abspath(f"{a.out}/vm-commands.log")
    log_command(sys.argv)
    modules = {name: {"configs": {}} for name in a.instrument}
    for key, values in (("configs", a.config), ("files", a.files)):
        for v in values:
            spec, _, path = v.partition("=")
            name, _, root = spec.partition(":")
            modules.setdefault(name, {}).setdefault(key, {})[root] = os.path.abspath(path)
    for key, values in (("stacklog", a.stacklog), ("matchfile", a.matchfile)):
        for v in values:
            name, _, path = v.partition("=")
            modules.setdefault(name, {})[key] = os.path.abspath(path)
    for key, values in (("argmatch_args", a.argmatch_arg), ("argmatch_env", a.argmatch_env)):
        for v in values:
            name, _, kv = v.partition(":")
            k, _, val = kv.partition("=")
            modules.setdefault(name, {}).setdefault(key, {})[k] = val
    if set(modules) - set(a.instrument):
        sys.exit(f"modules not given --instrument: {', '.join(sorted(set(modules) - set(a.instrument)))}")
    Prombench(wait=a.wait, pcap=a.pcap).run(os.path.abspath(a.out), modules)


if __name__ == "__main__":
    main()
