"""Exercise the Git-managed team baseline only on the local kind lab."""
import json
from contextlib import ExitStack
from pathlib import Path
import subprocess
import time
import uuid

ROOT = Path(__file__).resolve().parents[1]
K = ["kubectl", "--context=kind-platform-lab",
     f"--kubeconfig={ROOT}/terraform/envs/local-kind/kubeconfig", "--request-timeout=30s"]
IMAGE = "busybox:1.37.0@sha256:adfef5f4800c15bc6e1abf1ea2c6545cf9b4584b28d35014f5b9cd9569b17cdb"
RUN = "probe-" + uuid.uuid4().hex[:8]
A, B = "team-a", "team-b"


def run(ns, *args, manifest=None, check=True):
    result = subprocess.run([*K, "-n", ns, *args], text=True, capture_output=True,
                            input=json.dumps(manifest) if manifest else None)
    if check and result.returncode:
        raise RuntimeError(f"{ns} {args}: {result.stderr} {result.stdout}")
    return result


def get(ns, kind, name):
    return json.loads(run(ns, "get", kind, name, "-o", "json").stdout)


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def verify_team(ns, other, owner=None):
    owner = owner or ns
    require(get(ns, "namespace", ns)["metadata"]["labels"]["platform/team"] == owner[-1],
            f"Unexpected team label in {ns}")
    deny = get(ns, "networkpolicy", "default-deny")["spec"]
    require(deny["podSelector"] == {} and set(deny["policyTypes"]) == {"Ingress", "Egress"}
            and not deny.get("ingress") and not deny.get("egress"), f"Invalid deny policy in {ns}")
    dns = get(ns, "networkpolicy", "allow-dns")["spec"]
    rule, = dns["egress"]
    require(dns["podSelector"] == {} and dns["policyTypes"] == ["Egress"]
            and rule["to"] == [{"namespaceSelector": {"matchLabels": {"kubernetes.io/metadata.name": "kube-system"}},
                                "podSelector": {"matchLabels": {"k8s-app": "kube-dns"}}}]
            and {(p["protocol"], p["port"]) for p in rule["ports"]} == {("TCP", 53), ("UDP", 53)},
            f"Invalid DNS exception in {ns}")
    binding = get(ns, "rolebinding", "team-developers")
    group = owner + "-devs"
    require(binding["roleRef"]["name"] == "view" and binding["roleRef"]["kind"] == "ClusterRole"
            and [(s["kind"], s["name"]) for s in binding["subjects"]] == [("Group", group)],
            f"Unexpected developer binding in {ns}")
    for target, want in ((ns, "yes"), (other, "no")):
        result = run(target, "auth", "can-i", "get", "pods", "--as=lab-developer",
                     "--as-group=" + group, check=False)
        require(result.stdout.strip() == want, f"{group} in {target}: {result.stdout} {result.stderr}")
    run(ns, "wait", "--for=jsonpath={.status.hard.requests\\.cpu}=2",
        "resourcequota/team-quota", "--timeout=90s")
    print(f"{ns}: deny ingress/egress, DNS only, {group} can read Pods here and cannot in {other}")
    print(run(ns, "get", "resourcequota", "team-quota").stdout.strip())


def verify_repair():
    obj = "limitrange/team-defaults"
    limits = get(A, "limitrange", "team-defaults")["spec"]["limits"]
    require(limits[0]["default"]["cpu"] == "500m", "Unexpected starting CPU limit")
    path = "/spec/limits/0/default/cpu"
    patch = [{"op": "test", "path": path, "value": "500m"},
             {"op": "replace", "path": path, "value": "400m"}]
    changed = json.loads(run(A, "patch", obj, "--type=json", "-p", json.dumps(patch), "-o", "json").stdout)
    require(changed["spec"]["limits"][0]["default"]["cpu"] == "400m", "Drift was not observed")
    run(A, "wait", "--for=jsonpath={.spec.limits[0].default.cpu}=500m", obj, "--timeout=120s")
    print("Kyverno repaired team-a LimitRange CPU drift: 500m -> 400m -> 500m")


def pod(ns, name, server=False):
    container = {"name": "probe", "image": IMAGE, "command": ["sleep", "600"],
                 "securityContext": {"allowPrivilegeEscalation": False, "readOnlyRootFilesystem": True,
                                     "capabilities": {"drop": ["ALL"]}}}
    spec = {"automountServiceAccountToken": False, "restartPolicy": "Never",
            "securityContext": {"runAsNonRoot": True, "runAsUser": 65532},
            "containers": [container]}
    if server:
        spec["volumes"] = [{"name": "www", "emptyDir": {}}]
        container.update(command=["sh", "-c", f"echo {RUN} > /www/index.html && exec busybox httpd -f -p 8080 -h /www"],
                         volumeMounts=[{"name": "www", "mountPath": "/www"}],
                         readinessProbe={"httpGet": {"path": "/", "port": 8080}, "periodSeconds": 2})
    return {"apiVersion": "v1", "kind": "Pod",
            "metadata": {"name": name, "labels": {"team": ns, "cost-centre": "lab", "probe": RUN,
                                                    "role": "server" if server else "client"}}, "spec": spec}


def verify_quota():
    over = pod(A, RUN + "-excess")
    # If quota admission ever regresses, this request still cannot schedule.
    over["spec"]["schedulingGates"] = [{"name": "platform-lab.dev/quota-test"}]
    over["spec"]["containers"][0]["resources"] = {
        "requests": {"cpu": "3", "memory": "64Mi"}, "limits": {"cpu": "3", "memory": "256Mi"}}
    result = run(A, "create", "-f", "-", manifest=over, check=False)
    if result.returncode == 0:
        run(A, "delete", "pod", over["metadata"]["name"])
        raise RuntimeError("An over-budget Pod was admitted")
    print(result.stderr.strip())
    require("exceeded quota: team-quota" in result.stderr and "requests.cpu=3" in result.stderr
            and "requests.cpu=2" in result.stderr, "Expected a CPU request quota rejection")


def verify_network(stack):
    def create(ns, obj):
        name = obj["metadata"]["name"]
        run(ns, "create", "-f", "-", manifest=obj)
        stack.callback(run, ns, "delete", obj["kind"], name, "--ignore-not-found", "--wait=false")

    # Only the two randomly labelled control Pods in team-b can talk to one another.
    selector = {"matchLabels": {"probe": RUN}}
    port = [{"protocol": "TCP", "port": 8080}]
    create(B, {"apiVersion": "networking.k8s.io/v1", "kind": "NetworkPolicy",
               "metadata": {"name": RUN}, "spec": {"podSelector": selector, "policyTypes": ["Ingress", "Egress"],
               "ingress": [{"from": [{"podSelector": selector}], "ports": port}],
               "egress": [{"to": [{"podSelector": selector}], "ports": port}]}})
    create(B, {"apiVersion": "v1", "kind": "Service", "metadata": {"name": RUN},
               "spec": {"selector": {"probe": RUN, "role": "server"},
                        "ports": [{"port": 8080, "targetPort": 8080}]}})
    for ns, name, server in [(B, RUN + "-server", True), (B, RUN, False), (A, RUN, False)]:
        create(ns, pod(ns, name, server))
    for ns in (A, B):
        run(ns, "wait", "--for=condition=Ready", "pods", "-l", "probe=" + RUN, "--timeout=180s")
    client = get(A, "pod", RUN)
    resources = client["spec"]["containers"][0]["resources"]
    require(resources["requests"] == {"cpu": "50m", "memory": "64Mi"}
            and resources["limits"] == {"cpu": "500m", "memory": "256Mi"}, f"Bad defaults: {resources}")
    print("Admitted team-a Pod defaults:", resources)
    ip = get(B, "service", RUN)["spec"]["clusterIP"]
    host = f"{RUN}.{B}.svc.cluster.local"
    for _ in range(12):
        lookup = run(A, "exec", RUN, "--", "nslookup", host, check=False)
        if lookup.returncode == 0 and ip in lookup.stdout:
            break
        time.sleep(2)
    else:
        raise RuntimeError(f"DNS failed: {lookup.stdout} {lookup.stderr}")
    print(f"DNS allowed from team-a: {host} resolved to {ip}")
    request = ("exec", RUN, "--", "wget", "-T", "4", "-qO-", f"http://{ip}:8080/")
    control = run(B, *request)
    require(control.stdout.strip() == RUN, "Wrong response from team-b Service")
    print("team-b control reached the Service and returned", RUN)
    blocked = run(A, *request, check=False)
    require(blocked.returncode != 0, "Unexpected access from team-a to team-b")
    node = client["spec"]["nodeName"]
    agent = run("kube-system", "get", "pods", "-l", "k8s-app=cilium", "--field-selector",
                f"spec.nodeName={node}", "-o", "jsonpath={.items[0].metadata.name}").stdout
    flows = run("kube-system", "exec", agent, "-c", "cilium-agent", "--", "hubble", "observe",
                "--since", "2m", "--namespace", A, "--verdict", "DROPPED", "--output", "compact").stdout
    matches = [line for line in flows.splitlines()
               if f"{A}/{RUN}:" in line and ":8080" in line and "DROPPED" in line]
    require(matches, f"No Hubble drop for the team-a probe: {flows}")
    print("team-a could not reach team-b:", matches[0])


if __name__ == "__main__":
    import os
    from datetime import timedelta
    from environments import inventory, manifest, NAMESPACES, today
    for name, (team, cost, expiry) in inventory((ROOT / NAMESPACES).read_text()).items():
        verify_team(name, B if team == A else A, team)
    # Disposable CI cluster only. Never create a fixture on a developer cluster.
    if os.getenv("GITHUB_ACTIONS") == "true" and os.getenv("GITHUB_WORKFLOW") == "Local Kubernetes":
        sample = manifest(A, RUN, "lab", today() + timedelta(days=7))
        ns = sample["metadata"]["name"]
        run(ns, "create", "-f", "-", manifest=sample)
        try:
            for obj in ["networkpolicy/default-deny", "networkpolicy/allow-dns", "resourcequota/team-quota",
                        "limitrange/team-defaults", "rolebinding/team-developers"]:
                run(ns, "wait", "--for=create", obj, "--timeout=90s")
            verify_team(ns, B, A)
            require(get(ns, "limitrange", "team-defaults")["spec"]["limits"][0]["default"]["cpu"] == "500m",
                    "Missing default CPU limit")
        finally:
            run(ns, "delete", "namespace", ns, "--wait=false")
    verify_team(A, B)
    verify_team(B, A)
    verify_repair()
    verify_quota()
    with ExitStack() as cleanup:
        verify_network(cleanup)
