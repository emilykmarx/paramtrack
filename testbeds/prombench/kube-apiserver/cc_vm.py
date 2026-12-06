#!/usr/bin/env python3
"""Runs on the prombench VM: check and apply a flags root config on the API server (the skill's TESTBED.md, next to
this file). A flags config is a JSON object, flag name => value or list (paramtrack's flagkeys.py). The API server reads
its flags only at start, so applying one is a restart: the static pod's command becomes kind's (from its original
manifest) with the config's flags in place of kind's flags of the same names, as paramtrack's testbed does it
(testbeds.KubeAPIServer.flag_args), keeping the image the pod runs. While the API server restarts, the cluster's API is
down.

  cc_vm.py check <config>     parse, complete and validate kind's flags with the config's, as the API server does at
                              start, without serving (the flag check program: paramtrack's flags/check.go with
                              modules/kube-apiserver/flags/, built in the checkout
                              and run in the node, where kind's files are)
  cc_vm.py restart <config>   restart the API server with the config; wait until it serves (if it doesn't within the
                              limit, put back the manifest it ran)
  cc_vm.py apply <config>     the same as restart (no reload)
  cc_vm.py health             the API's /readyz, and pods with restarts or not running
  cc_vm.py shipped            put back kind's manifest (its flags, upstream's image)
"""
import json
import os
import subprocess
import sys
import tempfile
import time

import yaml

CTX = "kind-prombench"
NODE = "prombench-control-plane"
MANIFEST = "/etc/kubernetes/manifests/kube-apiserver.yaml"
ORIGINAL = "/etc/kubernetes/paramtrack-original/kube-apiserver.yaml"  # (testbeds.KubeAPIServer saves kind's there)
K8S = os.path.expanduser("~/go/src/k8s.io/kubernetes")
# A paramtrack checkout on the VM at the commit the skill runs (for flags/ and modules/kube-apiserver/flags/):
# $PARAMTRACK, else the first of these that exists
PARAMTRACK = os.environ.get("PARAMTRACK") or next(
    (p for p in (os.path.expanduser("~/projects/config_tracing/paramtrack"), os.path.expanduser("~/paramtrack")) if os.path.isdir(p)),
    os.path.expanduser("~/projects/config_tracing/paramtrack"))
FLAG_DIR = f"{PARAMTRACK}/modules/kube-apiserver/flags"  # (module.py's FLAG_DIR)
sys.path.insert(0, f"{PARAMTRACK}/flags")
import flagkeys  # noqa: E402  (paramtrack's flags/flagkeys.py: the flag programs)


def run(cmd, timeout=120, check=True, input=None, cwd=None, env=None):
    p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, input=input, cwd=cwd,
                       env={**os.environ, **(env or {})})
    if check and p.returncode != 0:
        sys.exit(f"{' '.join(cmd)[:200]}: exit {p.returncode}\n{p.stderr[-3000:]}")
    return p


def node(*cmd, input=None, check=True, timeout=120):
    return run(["docker", "exec", *(["-i"] if input is not None else []), NODE, *cmd], input=input, check=check,
               timeout=timeout).stdout


def original():
    """kind's manifest (saved before paramtrack's first change, else the one running)"""
    return yaml.safe_load(node("sh", "-c", f"cat {ORIGINAL} 2>/dev/null || cat {MANIFEST}"))


def flag_args(config):
    """The config's flags (as testbeds.KubeAPIServer.flag_args)"""
    args = []
    for name, value in sorted(json.load(open(config)).items()):
        for v in value if isinstance(value, list) else [value]:
            args.append(f"--{name}={json.dumps(v) if isinstance(v, bool) else v}")
    return args


def command(config):
    """kind's command with the config's flags in place of kind's of the same names"""
    flags = flag_args(config)
    names = tuple(f"{a.partition('=')[0]}=" for a in flags)
    kind = original()["spec"]["containers"][0]["command"]
    return [a for a in kind if not a.startswith(names)] + flags


def serving():
    return run(["kubectl", "--context", CTX, "get", "--raw", "/readyz"], check=False, timeout=60).returncode == 0


def replace_manifest(text, limit=900):
    """Remove the running manifest, wait for the API server's container to go, write text, wait until the API serves;
    if it doesn't within limit, put back the manifest that ran before"""
    node("sh", "-c", f"mkdir -p {os.path.dirname(ORIGINAL)} && {{ [ -e {ORIGINAL} ] || cp {MANIFEST} {ORIGINAL}; }}")
    before = node("cat", MANIFEST)
    node("rm", "-f", MANIFEST)
    start = time.time()
    while node("crictl", "ps", "-q", "--name", "^kube-apiserver$").strip():
        if time.time() - start > 300:
            node("sh", "-c", f"cat > {MANIFEST}", input=before)
            sys.exit("the API server still ran 300s after its manifest was removed; put the manifest back")
        time.sleep(3)
    node("sh", "-c", f"cat > {MANIFEST}", input=text)
    start = time.time()
    while not serving():
        if time.time() - start > limit:
            tail = node("sh", "-c", "crictl logs --tail 40 $(crictl ps -a -q --name '^kube-apiserver$' | head -1) 2>&1",
                        check=False)
            node("sh", "-c", f"cat > {MANIFEST}", input=before)
            sys.exit(f"the API isn't serving {limit}s after the restart; put back the manifest it ran before (it may "
                     f"take a few minutes to serve again). Its log ended:\n{tail}")
        time.sleep(3)
    print(f"the API serves after {time.time() - start:.0f}s", flush=True)


def check(config):
    # (in /root, not /tmp: the node's /tmp is a tmpfs, which hides what docker cp writes there)
    with tempfile.TemporaryDirectory() as d:
        os.environ["PATH"] = "/usr/local/go/bin:" + os.environ["PATH"]  # (the VM's Go)
        b = flagkeys.go(K8S, FLAG_DIR, "check", [], build=f"{d}/check_flags")
        if b.returncode != 0:
            sys.exit(f"building the flag check program failed ({b.returncode}):\n{b.stderr[-3000:]}")
        base = "\n".join(command_base()) + "\n"
        with open(f"{d}/base.txt", "w") as f:
            f.write(base)
        run(["docker", "cp", f"{d}/check_flags", f"{NODE}:/root/paramtrack-check_flags"])
        run(["docker", "cp", f"{d}/base.txt", f"{NODE}:/root/paramtrack-base-flags.txt"])
        run(["docker", "cp", config, f"{NODE}:/root/paramtrack-flags.json"])
    p = run(["docker", "exec", NODE, "/root/paramtrack-check_flags", "/root/paramtrack-flags.json",
             "/root/paramtrack-base-flags.txt"], check=False, timeout=300)
    print(p.stdout.strip() or p.stderr.strip()[-2000:])
    sys.exit(p.returncode)


def command_base():
    """kind's flags (its command without the program name)"""
    return original()["spec"]["containers"][0]["command"][1:]


def main():
    cmd, args = sys.argv[1], sys.argv[2:]
    if cmd == "check":
        check(args[0])
    elif cmd in ("restart", "apply"):
        pod = yaml.safe_load(node("cat", MANIFEST, check=False) or yaml.safe_dump(original()))
        pod["spec"]["containers"][0]["command"] = command(args[0])
        replace_manifest(yaml.safe_dump(pod, sort_keys=False))
    elif cmd == "health":
        print("API /readyz:", "ok" if serving() else "NOT SERVING")
        pods = run(["kubectl", "--context", CTX, "get", "pods", "-A", "--no-headers"]).stdout.splitlines()
        bad = [p for p in pods if p.split()[3] not in ("Running", "Completed") or p.split()[4] != "0"]
        print("pods with restarts or not running:" + ("".join(f"\n  {p}" for p in bad) or " none"))
    elif cmd == "shipped":
        replace_manifest(yaml.safe_dump(original(), sort_keys=False))
    else:
        sys.exit(__doc__)


if __name__ == "__main__":
    main()
