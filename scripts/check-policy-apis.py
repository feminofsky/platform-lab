"""Reject legacy policy resources in Git and in the rendered Argo CD source."""
from pathlib import Path
import subprocess
import sys

import yaml

LEGACY = {"ClusterPolicy", "Policy", "CleanupPolicy", "ClusterCleanupPolicy", "PolicyException"}


def check(doc, source):
    if not isinstance(doc, dict):
        return
    kind = doc.get("kind")
    # Grafana provisioning uses a numeric apiVersion. Only string group names match here.
    version = str(doc.get("apiVersion", ""))
    if kind == "List":
        for item in doc["items"]:
            check(item, source)
    if (version.startswith("kyverno.io/") and kind in LEGACY or
            version.startswith("policies.kyverno.io/") and version != "policies.kyverno.io/v1"):
        raise SystemExit(f"{source} uses unsupported {version} {kind}. Use policies.kyverno.io/v1.")


def scan(text, source):
    for doc in yaml.safe_load_all(text):
        check(doc, source)


if __name__ == "__main__":
    for path in subprocess.check_output(["git", "ls-files", "-z"], text=True).split("\0"):
        file = Path(path)
        if file.suffix in {".yaml", ".yml", ".json"} and "templates" not in file.parts:
            scan(file.read_text(), path)
    scan(sys.stdin.read(), "rendered Kyverno policies")
    print("Kyverno policy API check passed")
