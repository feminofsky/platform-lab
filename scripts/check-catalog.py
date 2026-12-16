"""Observe generated Applications from Git. Never apply workload manifests here."""
import json
from pathlib import Path
import re
import subprocess
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
REPO = "https://github.com/feminofsky/platform-lab-gitops.git"


def get(ns, kind, *args):
    cmd = ["kubectl", "--context=kind-platform-lab", "--request-timeout=30s",
           f"--kubeconfig={ROOT}/terraform/envs/local-kind/kubeconfig", "-n", ns,
           "get", kind, *args, "-o", "json"]
    return json.loads(subprocess.check_output(cmd))


def inventory():
    # Inspect paths without executing or checking out any service repo content.
    with tempfile.TemporaryDirectory() as tmp:
        subprocess.run(["git", "clone", "--no-checkout", "--depth=1", "--branch=main",
                        REPO, tmp], check=True)
        tree = subprocess.check_output(["git", "-C", tmp, "ls-tree", "-rd", "--name-only",
                                        "HEAD"], text=True)
        revision = subprocess.check_output(["git", "-C", tmp, "rev-parse", "HEAD"], text=True).strip()
    expected = {}
    for path in tree.splitlines():
        parts = path.split("/")
        if len(parts) == 4 and parts[0] == "teams":
            _, team, ns, service = parts
        elif len(parts) == 2 and parts[0] == "platform":
            team, ns, service = "platform", "platform-tools", parts[1]
        else:
            continue
        name = f"{ns}-{service}"
        if name in expected:
            raise RuntimeError(f"Duplicate Application {name}")
        expected[name] = (team + "-services", ns, path)
    if not expected:
        raise RuntimeError("Empty application catalog")
    return revision, expected


def check():
    revision, expected = inventory()
    root = get("argocd", "application", "root")
    owned = {r["name"] for r in root["status"]["resources"] if r["kind"] == "ApplicationSet"}
    grants = {p["metadata"]["name"]: p["spec"] for p in get("argocd", "appprojects")["items"]}
    for project, ns, path in expected.values():
        spec = grants[project]
        if (project not in owned or spec["sourceRepos"] != [REPO] or
                ns not in {d["namespace"] for d in spec["destinations"]} or
                spec.get("clusterResourceWhitelist")):
            raise RuntimeError(f"Invalid project or ownership for {path}")
    deadline = time.monotonic() + 300
    last = None
    while True:
        apps = get("argocd", "applications", "-l", "platform-lab.dev/catalog")["items"]
        pending = set(expected)
        state = {}
        for app in apps:
            meta, spec, status = app["metadata"], app["spec"], app.get("status", {})
            name = meta["name"]
            if name not in expected:
                raise RuntimeError(f"Unexpected catalog Application {name}")
            project, ns, path = expected[name]
            if not any(o["kind"] == "ApplicationSet" and o["name"] == project
                       for o in meta.get("ownerReferences", [])):
                raise RuntimeError(f"Wrong ApplicationSet for {name}")
            if (spec["project"], spec["destination"]["namespace"], spec["source"]["path"]) != expected[name]:
                raise RuntimeError(f"Wrong project, namespace or path for {name}")
            sync = status.get("sync", {})
            op = status.get("operationState", {})
            hooks = op.get("syncResult", {}).get("resources", [])
            state[name] = (sync.get("status"), status.get("health", {}).get("status"), op.get("phase"))
            if (state[name] == ("Synced", "Healthy", "Succeeded") and sync.get("revision") == revision
                    and any(h.get("syncPhase") == "PostSync" and h.get("hookPhase") == "Succeeded" for h in hooks)):
                pending.remove(name)
        if state != last:
            print("Catalog", revision, state)
            last = state
        if not pending:
            break
        if time.monotonic() > deadline:
            raise RuntimeError(f"Missing sync or PostSync check for {sorted(pending)}")
        time.sleep(4)
    if "team-a-api" in expected:
        pods = get("team-a", "pods", "-l", "service=api,component=server")["items"]
        images = [p["spec"]["containers"][0]["image"] for p in pods]
        if not images or not all(re.fullmatch(
                r"localhost:5001/platform-lab/registry-smoke(?::1\.0\.0)?@sha256:[a-f0-9]{64}", i) for i in images):
            raise RuntimeError(f"Expected digest-pinned Team A API Pods, got {images}")
        print("Team A signed API", images)
    print("Verified discovery, ownership, sync, health and DNS hooks for", len(expected), "Applications")


if __name__ == "__main__":
    check()
