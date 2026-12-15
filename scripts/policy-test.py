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
OWNERSHIP = "require-ownership-cel"
POLICIES = ("no-privileged", "no-latest", OWNERSHIP, "require-resources")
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
        elif name == OWNERSHIP:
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
    admitted = json.loads(result.stdout)
    if not corrected and name == OWNERSHIP:
        check_defaults(admitted, {"team": "platform", "cost-centre": "lab"})
        # CREATE fills missing labels. Remove one on UPDATE to exercise CEL in Audit.
        subprocess.run([*K, "-n", NAMESPACE, "label", "pod", name, "team-"], check=True)
    if not corrected and name == "require-resources":
        resources = admitted["spec"]["containers"][0]["resources"]
        if resources.get("requests") != {"cpu": "50m", "memory": "64Mi"} or resources.get("limits"):
            raise RuntimeError(f"Unexpected default resources {resources}")
        print("Admission supplied CPU and memory requests and left limits unset", resources)
    return admitted["metadata"]["uid"]


def check_defaults(pod, labels):
    if any(pod["metadata"].get("labels", {}).get(k) != v for k, v in labels.items()):
        raise RuntimeError(f"Unexpected labels on {pod['metadata']['name']}")
    if pod["spec"].get("securityContext", {}).get("seccompProfile") != {"type": "RuntimeDefault"}:
        raise RuntimeError("Missing RuntimeDefault seccomp profile")
    print("Verified RuntimeDefault and labels", labels)


def check_overrides():
    pod = fixture("mixed-defaults", True)
    pod["metadata"]["labels"] = {"team": "imaging"}
    spec = pod["spec"]
    spec["containers"].append({"name": "sidecar", "image": IMAGE,
                               "resources": {"requests": {"cpu": "15m"}}})
    spec["initContainers"] = [{"name": "init", "image": IMAGE,
                               "resources": {"requests": {"memory": "8Mi"}}}]
    original = spec["containers"][0]["resources"]

    def admit():
        return json.loads(subprocess.check_output(
            [*K, "create", "--dry-run=server", "-f", "-", "-o", "json"],
            text=True, input=json.dumps(pod)))

    admitted = admit()
    check_defaults(admitted, {"team": "imaging", "cost-centre": "lab"})
    app, sidecar = admitted["spec"]["containers"]
    init = admitted["spec"]["initContainers"][0]
    for container in (app, sidecar, init):
        print("Admitted", container["name"], container.get("resources"))
    if ([app["name"], sidecar["name"], init["name"]] != ["sample", "sidecar", "init"]
            or app["resources"] != original
            or sidecar["resources"]["requests"] != {"cpu": "15m", "memory": "64Mi"}
            or init["resources"]["requests"] != {"cpu": "50m", "memory": "8Mi"}):
        raise RuntimeError("Expected only missing requests to change on regular and init containers")
    profile = {"type": "Localhost", "localhostProfile": "profiles/example.json"}
    spec["securityContext"] = {"seccompProfile": profile}
    pod["metadata"]["labels"]["cost-centre"] = "project-a"
    custom = admit()
    if (custom["spec"]["securityContext"]["seccompProfile"] != profile
            or custom["metadata"]["labels"]["cost-centre"] != "project-a"):
        raise RuntimeError("Admission overwrote an explicit seccomp profile or cost centre")
    print("Verified partial requests, init containers, explicit limits, labels and seccomp overrides")


def check_debug_denial():
    # Ephemeral containers are added through a separate update endpoint.
    pod = get("pod", "no-privileged", "-n", NAMESPACE)
    pod["spec"]["ephemeralContainers"] = [
        {"name": "debug", "image": IMAGE, "securityContext": {"privileged": True}}
    ]
    url = f"/api/v1/namespaces/{NAMESPACE}/pods/no-privileged/ephemeralcontainers?dryRun=All"
    result = subprocess.run([*K, "replace", "--raw", url, "-f", "-"],
                            input=json.dumps(pod), text=True, capture_output=True)
    if not result.returncode or MESSAGE not in result.stderr or "kyverno" not in result.stderr.lower():
        raise RuntimeError(f"Expected a privileged debug container denial, got {result.stderr}")
    print("Kyverno rejected a privileged ephemeral container on UPDATE")


def reports(namespace):
    return get("policyreports.wgpolicyk8s.io", "-n", namespace)["items"]


def verify(namespace, pods, corrected):
    # Reports describe current resources. Replacing a Pod gives it a new UID.
    wanted = {(uid, policy): "fail" if not corrected and name == policy else "pass"
              for name, uid in pods.items() for policy in POLICIES}
    deadline = time.monotonic() + 180
    while True:
        observed = {}
        stale = set()
        for report in reports(namespace):
            uid = report.get("scope", {}).get("uid") or report["metadata"]["name"]
            for result in report.get("results", []):
                key = (uid, result["policy"])
                if key in wanted:
                    if result["source"] != "KyvernoValidatingPolicy":
                        # Pruning and updating the existing Pod reports are asynchronous.
                        stale.add((key, result["source"]))
                        continue
                    observed[key] = result["result"]
        if observed == wanted and not stale:
            break
        if time.monotonic() >= deadline:
            for key, expected in wanted.items():
                if observed.get(key) != expected:
                    print(namespace, *key, "expected", expected, "got", observed.get(key))
            raise RuntimeError(f"PolicyReport mismatch in {namespace}, unexpected sources {stale}")
        time.sleep(3)
    for name, uid in pods.items():
        print(f"PolicyReport {namespace}/{name} {uid}",
              *(f"{p}={observed[uid, p]}" for p in POLICIES))


def main(mode):
    if mode not in ("Audit", "Deny"):
        raise ValueError("Supply Audit or Deny")
    for name in (*POLICIES, "no-privileged-debug", "no-latest-debug"):
        policy = get("validatingpolicies.policies.kyverno.io", name)
        actions = policy["spec"]["validationActions"]
        if actions != [mode if name in ("no-privileged", "no-privileged-debug") else "Audit"]:
            raise RuntimeError(f"Unexpected action for {name}: {actions}")
        print(name, "CEL", actions[0])
    hello = get("pods", "-n", "hello", "-l", "app=hello")["items"]
    # A Pod removed by the self-heal demo can still appear during graceful deletion.
    hello = [pod for pod in hello if not pod["metadata"].get("deletionTimestamp")]
    if not hello:
        raise RuntimeError("Missing hello workload")
    verify("hello", {p["metadata"]["name"]: p["metadata"]["uid"] for p in hello}, True)
    subprocess.run([*K, "create", "namespace", NAMESPACE], check=True)
    try:
        check_overrides()
        bad = {}
        for name in POLICIES:
            uid = create(name, False, mode == "Deny")
            if uid:
                bad[name] = uid
        verify(NAMESPACE, bad, False)
        print("Replacing the admitted fixtures with corrected Pods")
        subprocess.run([*K, "-n", NAMESPACE, "delete", "pod", *bad, "--timeout=60s"], check=True)
        fixed = {name: create(name, True, mode == "Deny") for name in POLICIES}
        verify(NAMESPACE, fixed, True)
        if mode == "Deny":
            check_debug_denial()
    finally:
        subprocess.run([*K, "delete", "namespace", NAMESPACE, "--timeout=90s"], check=True)


if __name__ == "__main__":
    main(sys.argv[1])
