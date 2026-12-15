"""Exercise Kyverno admission and read real, current PolicyReports on lab kind."""
import json
from pathlib import Path
import subprocess
import sys
import time
import uuid

ROOT = Path(__file__).resolve().parents[1]
K = ["kubectl", "--context=kind-platform-lab",
     f"--kubeconfig={ROOT}/terraform/envs/local-kind/kubeconfig", "--request-timeout=30s"]
NAMESPACE = "scratch-" + uuid.uuid4().hex[:10]
POLICIES = ("no-privileged", "no-latest", "require-ownership", "require-resources")
MESSAGE = "Privileged containers are not allowed. Set securityContext.privileged to false or omit it."
IMAGE = "busybox:1.37.0@sha256:adfef5f4800c15bc6e1abf1ea2c6545cf9b4584b28d35014f5b9cd9569b17cdb"


def get(*args):
    return json.loads(subprocess.check_output([*K, "get", *args, "-o", "json"]))


def fixture(name, corrected):
    container = dict(name="sample", image=IMAGE, command=["sleep", "300"],
                     resources={"requests": {"cpu": "5m", "memory": "4Mi"},
                                "limits": {"cpu": "100m", "memory": "16Mi"}})
    labels = {"team": "platform", "cost-centre": "lab"}
    if not corrected:
        if name == "no-privileged":
            container["securityContext"] = {"privileged": True}
        elif name == "no-latest":
            container["image"] = "busybox:latest"
        elif name == "require-ownership":
            labels.clear()
        elif name == "require-resources":
            del container["resources"]
    # Never let a deliberately unsafe Pod reach a node, even if admission is down.
    return {"apiVersion": "v1", "kind": "Pod",
            "metadata": {"name": name, "namespace": NAMESPACE, "labels": labels},
            "spec": {"automountServiceAccountToken": False, "containers": [container],
                     "schedulingGates": [{"name": "platform-lab.dev/audit-only"}]}}


def create(name, corrected, enforce):
    result = subprocess.run([*K, "create", "-f", "-", "-o", "json"], text=True,
                            input=json.dumps(fixture(name, corrected)), capture_output=True)
    if enforce and name == "no-privileged" and not corrected:
        if not result.returncode or MESSAGE not in result.stderr or "kyverno" not in result.stderr.lower():
            raise RuntimeError(f"Expected a Kyverno privilege denial, got {result.returncode} {result.stderr}")
        print(result.stderr.strip())
        return None
    if result.returncode:
        raise RuntimeError(result.stderr)
    return json.loads(result.stdout)["metadata"]["uid"]


def reports(namespace):
    return get("policyreports.wgpolicyk8s.io", "-n", namespace)["items"]


def verify(namespace, pods, corrected):
    # Reports describe current resources. Replacing a Pod gives it a new UID.
    wanted = {(uid, policy): "fail" if not corrected and name == policy else "pass"
              for name, uid in pods.items() for policy in POLICIES}
    deadline = time.monotonic() + 180
    while True:
        observed = {}
        for report in reports(namespace):
            uid = report.get("scope", {}).get("uid") or report["metadata"]["name"]
            for result in report.get("results", []):
                key = (uid, result["policy"])
                if key in wanted:
                    observed[key] = result["result"]
        if observed == wanted:
            break
        if time.monotonic() >= deadline:
            for key, expected in wanted.items():
                if observed.get(key) != expected:
                    print(namespace, *key, "expected", expected, "got", observed.get(key))
            raise RuntimeError(f"PolicyReport mismatch in {namespace}")
        time.sleep(3)
    for name, uid in pods.items():
        print(f"PolicyReport {namespace}/{name} {uid}",
              *(f"{p}={observed[uid, p]}" for p in POLICIES))


def main(mode):
    if mode not in ("Audit", "Enforce"):
        raise ValueError("Supply Audit or Enforce")
    for name in POLICIES:
        action = get("clusterpolicy", name)["spec"]["rules"][0]["validate"]["failureAction"]
        print(name, action)
        if action != (mode if name == "no-privileged" else "Audit"):
            raise RuntimeError(f"Unexpected action for {name}")
    hello = get("pods", "-n", "hello", "-l", "app=hello")["items"]
    # A Pod removed by the self-heal demo can still appear during graceful deletion.
    hello = [pod for pod in hello if not pod["metadata"].get("deletionTimestamp")]
    if not hello:
        raise RuntimeError("Missing hello workload")
    verify("hello", {p["metadata"]["name"]: p["metadata"]["uid"] for p in hello}, True)
    subprocess.run([*K, "create", "namespace", NAMESPACE], check=True)
    try:
        bad = {}
        for name in POLICIES:
            uid = create(name, False, mode == "Enforce")
            if uid:
                bad[name] = uid
        verify(NAMESPACE, bad, False)
        print("Replacing the admitted fixtures with corrected Pods")
        subprocess.run([*K, "-n", NAMESPACE, "delete", "pod", *bad, "--timeout=60s"], check=True)
        fixed = {name: create(name, True, mode == "Enforce") for name in POLICIES}
        verify(NAMESPACE, fixed, True)
    finally:
        subprocess.run([*K, "delete", "namespace", NAMESPACE, "--timeout=90s"], check=True)


if __name__ == "__main__":
    main(sys.argv[1])
