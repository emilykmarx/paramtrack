#!/usr/bin/env python3
"""The VM side of caps.py (README.md): builds each module's instrumented image as a paramtrack run's step 5 does
(testbeds.py's Component.build), then runs it standalone in docker once per setting (argmatch's run-time settings,
ARGMATCH_* environment variables, e.g. MAXTIME=1s), with its concrete configs and a workload of its own, and writes
each run's outputs where stats/argmatch/argmatch_stats.py reads a paramtrack run's step 5:
  out/<setting>/<module>/5-matches/      events.jsonl, matches*.csv, matches.stats.log (testbeds.OUTPUTS)
  out/<setting>/testbed/5-matches/       testbed.json (argmatch_args: the build's, with the setting's over them)
  out/<setting>/testbed/5-matches/<module>/  pod.log, health.json (Standalone.health), the workload's logs

Run by caps.py through PrombenchVM, as testbeds.py is: from the VM's copy of the inputs, with testbeds.py's arguments
(its main() parses them) and --experiment experiment.json ({"settings": {label: {KEY: value}}, "wait": seconds}).
The container's settings (image aside) come from the module's deployment in the VM's prombench cluster (its pod spec:
env, args, ConfigMap and Secret volumes), read only; the cluster isn't changed."""

import base64
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import urllib.request

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))  # (the VM's copy of paramtrack's files)
sys.path.insert(0, HERE)
import common  # noqa: E402
import testbeds  # noqa: E402
from common import run, say  # noqa: E402

NETWORK = "argmatch-experiment"
RELOAD_AFTER = testbeds.Prombench.RELOAD_AFTER  # (testbeds.Prombench is replaced by Experiment below)
READY_WITHIN = 1200  # seconds: past testbeds.Prombench.READY_WITHIN (600), so a slow start is measured, not cut off


def kubectl_json(*args):
    return json.loads(run(["kubectl", "--context", testbeds.upstream.CTX, *args, "-o", "json"], timeout=120))


class Standalone:
    """One module's container, run standalone in docker with a setting's ARGMATCH_* overrides. Module subclasses set
    PORT (the container's), URL_PATH (its base path), READY (the path that answers 200 once it's ready) and
    install_configs; they may add a workload and health measures."""

    PORT = URL_PATH = READY = None
    HOST_PORT = None

    def __init__(self, comp, setting, env, out, wait):
        self.c, self.setting, self.env, self.wait = comp, setting, env, wait
        self.name = f"capexp-{comp.NAME}"
        self.run_dir = out  # out/<setting>
        self.files = f"{out}/testbed/5-matches/{comp.NAME}"  # pod.log, health.json, workload logs
        self.outputs = f"{out}/{comp.NAME}/5-matches"  # mounted at the container's /argmatch-out/<NAME>
        self.vols = f"{self.files}/volumes"
        for d in (self.files, self.outputs, self.vols):
            os.makedirs(d, exist_ok=True)
        os.chmod(self.outputs, 0o777)
        self.health = {"setting": setting, "env": env}
        self.helpers = []

    @property
    def base(self):
        return f"http://127.0.0.1:{self.HOST_PORT}{self.URL_PATH}"

    # -- the container, from the cluster's pod spec

    def volume_dir(self, vol):
        """The host directory standing for a pod volume: its ConfigMap's or Secret's files, or an empty directory"""
        d = f"{self.vols}/{vol['name']}"
        os.makedirs(d, exist_ok=True)
        os.chmod(d, 0o777)
        if "configMap" in vol or "secret" in vol:
            kind, name = ("configmap", vol["configMap"]["name"]) if "configMap" in vol else ("secret", vol["secret"]["secretName"])
            obj = kubectl_json("-n", self.c.NS, "get", kind, name)
            data = {k: v.encode() for k, v in (obj.get("data") or {}).items()} if kind == "configmap" else \
                {k: base64.b64decode(v) for k, v in (obj.get("data") or {}).items()}
            data |= {k: base64.b64decode(v) for k, v in (obj.get("binaryData") or {}).items()}
            items = (vol.get("configMap") or vol.get("secret")).get("items")
            for k, v in data.items():
                path = next((i["path"] for i in items if i["key"] == k), None) if items else k
                if path:
                    os.makedirs(os.path.dirname(f"{d}/{path}"), exist_ok=True)
                    open(f"{d}/{path}", "wb").write(v)
        return d

    def docker_args(self):
        """docker run's arguments for the module's container: the deployment's env, command and args, volumes (its
        ConfigMaps' and Secrets' contents as files, others empty), and user, with TAG's image"""
        dep = kubectl_json("-n", self.c.NS, "get", self.c.DEPLOY)
        spec = dep["spec"]["template"]["spec"]
        ctr = next(c for c in spec["containers"] if c["name"] == self.c.CONTAINER)
        self.spec = ctr
        args = ["--name", self.name, "--network", NETWORK, "-p", f"127.0.0.1:{self.HOST_PORT}:{self.PORT}"]
        env = {}
        for e in ctr.get("env") or []:
            if "value" in e:
                env[e["name"]] = e["value"]
            elif ref := (e.get("valueFrom") or {}).get("secretKeyRef"):
                env[e["name"]] = base64.b64decode(kubectl_json("-n", self.c.NS, "get", "secret", ref["name"])["data"][ref["key"]]).decode()
            elif ref := (e.get("valueFrom") or {}).get("configMapKeyRef"):
                env[e["name"]] = kubectl_json("-n", self.c.NS, "get", "configmap", ref["name"])["data"][ref["key"]]
            else:
                say(f"{self.c.NAME}: env {e['name']} not set standalone (from {e.get('valueFrom')})")
        env |= self.extra_env()
        env["CONFTAMER_EVENTS"] = f"{self.c.pod_out}/events.jsonl"
        env |= {f"ARGMATCH_{k}": v for k, v in self.env.items()}
        for k, v in sorted(env.items()):
            args += ["-e", f"{k}={v}"]
        vols = {v["name"]: v for v in spec.get("volumes") or []}
        for m in ctr.get("volumeMounts") or []:
            vol = vols[m["name"]]
            if vol.get("hostPath", {}).get("path") == "/argmatch-out" or m["mountPath"] == "/argmatch-out":
                continue  # (below)
            if "hostPath" in vol:
                say(f"{self.c.NAME}: hostPath volume {m['name']} ({vol['hostPath']['path']}) left out standalone")
                continue
            src = self.volume_dir(vol)
            if m.get("subPath"):
                src = f"{src}/{m['subPath']}"
                if not any(k in vol for k in ("configMap", "secret")):  # (a directory in an empty volume)
                    os.makedirs(src, exist_ok=True)
                    os.chmod(src, 0o777)
            args += ["-v", f"{src}:{m['mountPath']}{':ro' if m.get('readOnly') else ''}"]
        args += ["-v", f"{os.path.abspath(self.outputs)}:{self.c.pod_out}"]
        args += self.extra_mounts()
        user = (ctr.get("securityContext") or {}).get("runAsUser") or (spec.get("securityContext") or {}).get("runAsUser")
        if user is not None:
            args += ["--user", str(user)]
        cmd = ctr.get("command") or []
        if cmd:
            args += ["--entrypoint", cmd[0]]
        return args + [self.c.TAG] + cmd[1:] + self.container_args(ctr.get("args") or [])

    def extra_env(self):
        return {}

    def extra_mounts(self):
        return []

    def container_args(self, args):
        return args

    def install_configs(self):
        """Puts the run's concrete configs (and their files) where the container reads them, over the cluster's
        (self.vols/<volume>/): as the module's testbeds.py Component.configure installs them"""
        raise NotImplementedError

    # -- the run

    def start(self):
        subprocess.run(["docker", "rm", "-f", self.name], capture_output=True, timeout=120)
        args = self.docker_args()
        self.install_configs()
        run(["docker", "run", "-d", *args], timeout=120)
        self.started = time.time()
        say(f"{self.c.NAME} [{self.setting}]: started ({', '.join(f'{k}={v}' for k, v in self.env.items()) or 'build settings'})")

    def running(self):
        p = subprocess.run(["docker", "inspect", "-f", "{{.State.Running}} {{.State.ExitCode}} {{.State.OOMKilled}}",
                            self.name], capture_output=True, text=True, timeout=60)
        return p.stdout.split() if p.returncode == 0 else ["false", "?", "?"]

    def get(self, path, timeout=10):
        with urllib.request.urlopen(urllib.request.Request(f"{self.base}{path}", headers={
                "User-Agent": common.testbed_agent("capexp")}), timeout=timeout) as r:
            return r.read()

    def ready(self):
        try:
            self.get(self.READY)
            return True
        except Exception:
            return False

    def run(self):
        """Start, wait until ready, run the workload for `wait` seconds (reloading the config RELOAD_AFTER seconds in,
        as the testbed does), capture"""
        self.start()
        try:
            while not self.ready():
                state = self.running()
                if state[0] != "true":
                    raise RuntimeError(f"{self.c.NAME}: the container exited ({state}); see its log")
                if time.time() - self.started > READY_WITHIN:
                    raise RuntimeError(f"{self.c.NAME}: not ready after {READY_WITHIN}s")
                time.sleep(2)
            ready = time.time()
            self.health["ready_s"] = round(ready - self.started, 1)
            say(f"{self.c.NAME} [{self.setting}]: ready after {self.health['ready_s']}s")
            self.check_settings()
            self.helpers += self.workload()
            reloaded = False
            while time.time() - ready < self.wait:
                if not reloaded and time.time() - ready >= RELOAD_AFTER:
                    self.c.reload_error = None
                    self.c.reload()
                    self.health["reload"] = self.c.reload_error or "ok"
                    reloaded = True
                if self.running()[0] != "true":
                    raise RuntimeError(f"{self.c.NAME}: the container exited during the workload; see its log")
                time.sleep(5)
            self.measure()
        except Exception as e:
            self.health["error"] = str(e)
            raise
        finally:
            for p in self.helpers:
                p.terminate() if hasattr(p, "terminate") else p.set()
            state = self.running()
            self.health["container"] = {"running": state[0], "exit": state[1], "oom": state[2]}
            subprocess.run(["docker", "stop", "-t", "30", self.name], capture_output=True, timeout=120)
            with open(f"{self.files}/pod.log", "w") as f:
                subprocess.run(["docker", "logs", "--timestamps", self.name], stdout=f, stderr=subprocess.STDOUT,
                               timeout=600)
            self.log_health()
            json.dump(self.health, open(f"{self.files}/health.json", "w"), indent=2)
            subprocess.run(["docker", "rm", "-f", self.name], capture_output=True, timeout=120)
            # (The container's user wrote some files: ours again, and its volumes, not needed after, removed)
            run(["sudo", "rm", "-rf", self.vols], timeout=300)
            run(["sudo", "chown", "-R", f"{os.getuid()}:{os.getgid()}", self.files, self.outputs], timeout=300)
            for f in testbeds.OUTPUTS:  # (as Component.capture: an empty file for an output not written)
                if not os.path.exists(f"{self.outputs}/{f}"):
                    open(f"{self.outputs}/{f}", "w").close()

    def check_settings(self):
        """Early check: argmatch took the setting's environment variables (it says so on stderr when it starts)"""
        if not self.env:
            return
        log = subprocess.run(["docker", "logs", self.name], capture_output=True, text=True, timeout=120)
        line = next((l for l in (log.stdout + log.stderr).splitlines() if "settings from the environment" in l), "")
        missing = [k for k in self.env if f"ARGMATCH_{k}" not in line]
        if missing:
            raise RuntimeError(f"{self.c.NAME}: argmatch didn't report using {missing} (its line: {line!r})")

    def workload(self):
        """Starts the module's own traffic; returns what to stop at the capture (processes, or threading.Events)"""
        return []

    def measure(self):
        """At the end of the workload: the module's health measures, into self.health"""

    def log_health(self):
        """From the pod log, into self.health: the module's own error lines worth noticing (LOG_ERRORS)"""
        text = open(f"{self.files}/pod.log", errors="replace").read()
        self.health["log_errors"] = {p: len(re.findall(p, text)) for p in self.LOG_ERRORS}

    LOG_ERRORS = ()


class Alertmanager(Standalone):
    """Its config ConfigMap (alertmanager.yml, web.yml, their files), as testbeds.Alertmanager.configure; the workload
    is prometheus-meta's: its always-firing alert (patch 0004), one per benchmark Prometheus, resent every 5 s.
    Health: notifications per integration (its metrics), against the setting with no search"""

    PORT, HOST_PORT, URL_PATH, READY = 9093, 19093, "/alertmanager", "/-/ready"
    LOG_ERRORS = (r"level=(?:error|ERROR)", r"Notify for alerts failed", r"context deadline exceeded")
    ALERTS = [{"labels": {"alertname": "benchmarkPrometheusAlwaysFiring", "severity": "info", "job": "prometheus",
                          "namespace": f"prombench-{testbeds.upstream.VARS['PR_NUMBER']}", "prometheus": p},
               "annotations": {"description": "Always firing (argmatch-experiment's stand-in for prometheus-meta)"}}
              for p in ("test-pr-16075", "test-v3.2.1")]

    def install_configs(self):
        configs = {**self.c.SHIPPED_CONFIGS, **self.c.configs}
        vol = next(m for m in self.spec["volumeMounts"] if m["mountPath"].rstrip("/") == "/etc/alertmanager")
        d = f"{self.vols}/{vol['name']}"
        keys = {"config": "alertmanager.yml", "web": "web.yml"}
        for root, path in configs.items():
            shutil.copy(path, f"{d}/{keys[root]}")
            if fd := self.c.files_of.get(root):
                for n in os.listdir(fd):
                    shutil.copy(f"{fd}/{n}", f"{d}/{n}")

    def container_args(self, args):
        args = [a for a in args if not a.startswith("--web.config.file=")]
        return args + (["--web.config.file=/etc/alertmanager/web.yml"] if "web" in self.c.configs else [])

    def workload(self):
        stop = threading.Event()

        def post():
            body = json.dumps(self.ALERTS).encode()
            while not stop.wait(5):
                try:
                    urllib.request.urlopen(urllib.request.Request(
                        f"{self.base}/api/v2/alerts", data=body, method="POST",
                        headers={"Content-Type": "application/json",
                                 "User-Agent": common.testbed_agent("capexp-alerts")}), timeout=30).read()
                    self.health["alerts_posted"] = self.health.get("alerts_posted", 0) + 1
                except Exception as e:
                    self.health["alerts_failed"] = self.health.get("alerts_failed", 0) + 1
                    self.health["alerts_error"] = str(e)
        threading.Thread(target=post, daemon=True).start()
        return [stop]

    def measure(self):
        text = self.get("/metrics", timeout=60).decode()
        for name in ("alertmanager_notifications_total", "alertmanager_notifications_failed_total"):
            self.health[name] = {m.group(1): float(m.group(2)) for m in re.finditer(
                rf'^{name}{{[^}}]*integration="([^"]+)"[^}}]*}} (\S+)$', text, re.M) if float(m.group(2))}
        m = re.search(r"^alertmanager_alerts_received_total{[^}]*status=\"firing\"[^}]*} (\S+)$", text, re.M)
        self.health["alerts_received"] = float(m.group(1)) if m else None


class Grafana(Standalone):
    """Its provisioning files, as testbeds.Grafana.configure (with GF_PLUGINS_PREINSTALL_SYNC); the workload is the
    testbed's dashboard viewer (view_dashboards.py), on Grafana directly instead of through Caddy. Its datasources'
    servers (prometheus-meta, loki) aren't there standalone, so their queries fail fast. Health: the time to ready,
    the alerting warm-up, and the viewer's queries"""

    PORT, HOST_PORT, URL_PATH, READY = 3000, 13000, "/grafana", "/api/health"
    LOG_ERRORS = (r"failed to warm up", r"context deadline exceeded", r"SQLITE_BUSY", r"level=error")

    def extra_env(self):
        return {"GF_PLUGINS_PREINSTALL_SYNC": self.c.PREINSTALL_SYNC}

    def extra_mounts(self):
        """The provisioning ConfigMaps the deployment doesn't mount (a run's plugins and alerting, which the testbed
        adds), mounted as configure does"""
        mounted = {m["mountPath"] for m in self.spec.get("volumeMounts") or []}
        out = []
        for root, (name, key) in self.c.CONFIG_MAPS.items():
            path = f"{self.c.PROVISIONING}/{root}"
            if path not in mounted:
                os.makedirs(f"{self.vols}/{name}", exist_ok=True)
                out += ["-v", f"{self.vols}/{name}:{path}"]
        return out

    def install_configs(self):
        configs = {**self.c.SHIPPED_CONFIGS, **self.c.configs}
        mounts = {m["mountPath"]: m["name"] for m in self.spec.get("volumeMounts") or []}
        for root, (name, key) in self.c.CONFIG_MAPS.items():
            vol = mounts.get(f"{self.c.PROVISIONING}/{root}", name)
            d = f"{self.vols}/{vol}"
            os.makedirs(d, exist_ok=True)
            for n in os.listdir(d):  # (the cluster's, from an earlier run)
                os.remove(f"{d}/{n}")
            if root in configs:
                shutil.copy(configs[root], f"{d}/{key}")
                if fd := self.c.files_of.get(root):
                    for n in os.listdir(fd):
                        shutil.copy(f"{fd}/{n}", f"{d}/{n}")

    def workload(self):
        viewer = subprocess.Popen(
            [sys.executable, f"{testbeds.EXPERIMENT}/view_dashboards.py", "--url", self.base,
             "--duration", str(self.wait), "--user-agent", common.testbed_agent("dashboard-viewer")],
            stdout=open(f"{self.files}/viewer.log", "w"), stderr=subprocess.STDOUT)
        return [viewer]

    def measure(self):
        self.health["viewer"] = open(f"{self.files}/viewer.log", errors="replace").read().strip().splitlines()[-3:]


STANDALONE = {"alertmanager": Alertmanager, "grafana": Grafana}


class Experiment:
    """Stands in for testbeds.Prombench in testbeds.main(): builds the modules' images, then runs each standalone
    once per setting"""

    def __init__(self, wait=240):
        self.exp = json.load(open(EXPERIMENT_FILE))

    def run(self, out_dir, modules):
        missing = set(modules) - set(STANDALONE)
        if missing:
            raise RuntimeError(f"no standalone harness for {', '.join(sorted(missing))} (STANDALONE)")
        common.write_versions(f"{out_dir}/{common.VM_VERSIONS}",
                              {n: os.path.join(common.CT, testbeds.COMPONENTS[n].SRC) for n in modules})
        comps = {}
        for name, spec in sorted(modules.items()):
            c = testbeds.COMPONENTS[name](f"{out_dir}/build", **spec)
            c.TAG = c.TAG.replace(":", "-capexp:", 1)  # (not the tag the cluster's runs build)
            c.build()
            comps[name] = c
        if subprocess.run(["docker", "network", "inspect", NETWORK], capture_output=True).returncode != 0:
            run(["docker", "network", "create", NETWORK], timeout=60)
        failed = []
        for label, env in self.exp["settings"].items():
            for name, c in comps.items():
                out = f"{out_dir}/{label}"
                tb = f"{out}/testbed/5-matches"
                os.makedirs(tb, exist_ok=True)
                settings = json.load(open(f"{tb}/testbed.json")) if os.path.exists(f"{tb}/testbed.json") else {
                    "testbed": "argmatch-experiment (standalone docker)", "modules": [], "argmatch_args": {}}
                settings["modules"] = sorted(set(settings["modules"]) | {name})
                settings["argmatch_args"][name] = {**c.argmatch_args, **env}
                settings["wait"] = self.exp["wait"]
                json.dump(settings, open(f"{tb}/testbed.json", "w"), indent=2)
                c.out = f"{tb}/{name}"  # (its reload.log)
                try:
                    STANDALONE[name](c, label, env, out, self.exp["wait"]).run()
                except Exception as e:
                    say(f"{name} [{label}]: FAILED: {e}")
                    failed.append(f"{name} [{label}]")
        if failed:
            raise RuntimeError(f"failed: {', '.join(failed)}")


EXPERIMENT_FILE = None

if __name__ == "__main__":
    i = sys.argv.index("--experiment")
    EXPERIMENT_FILE = os.path.abspath(sys.argv[i + 1])
    del sys.argv[i:i + 2]
    testbeds.Prombench = Experiment
    testbeds.main()
