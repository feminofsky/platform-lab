"""Trusted private-runner adapter. Public CI uses synthetic fixtures only."""
import argparse
from decimal import Decimal, InvalidOperation
import hashlib
import json
import os
from pathlib import Path
import re
import sys

PROFILE = "object-storage-standard"
ROOT_ADDRESS = "module.bucket.oci_objectstorage_bucket.this"
ID = re.compile(r"[a-z][a-z0-9-]{1,22}[a-z0-9]")
REGION = re.compile(r"[a-z]{2}-[a-z0-9-]+-[0-9]+")
NAMESPACE = re.compile(r"[a-z0-9-]{3,64}")
COMPARTMENT = re.compile(r"ocid1\.compartment\.oc1\.\.[a-z0-9]+")
KEY = re.compile(r"ocid1\.key\.oc1\.[a-z0-9-]+\.[a-z0-9.]+")
BUCKET = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9_.-]{2,127}")


def valid(pattern, value):
    if not isinstance(value, str) or not pattern.fullmatch(value):
        raise ValueError("Invalid reviewed configuration")
    return value


def exact(obj, keys):
    if not isinstance(obj, dict) or set(obj) != set(keys):
        raise ValueError("Unexpected catalog fields")


def intent(receipt):
    # A lab receipt is an intent, not cloud approval. Only public-safe identifiers leave the lab.
    m, d = receipt["metadata"], receipt["data"]
    if (receipt.get("kind") != "ConfigMap" or m["namespace"] != "lab-infrastructure"
            or d["profile"] != PROFILE or d["mode"] != "oci-intent-only"
            or d["owner"] != "team-a" or d["cost_centre"] != "research"
            or receipt.get("immutable") is not True):
        raise ValueError("Not an OCI Object Storage intent")
    return {"request_id": valid(ID, m["name"]), "profile": PROFILE, "team": "team-a",
            "cost_centre": "research", "cloud_approval": "required"}


def cost(value):
    # Reviewed estimate supplied in the *private* approval file, never claimed as a live quote.
    if not isinstance(value, str) or not re.fullmatch(r"[0-9]{1,6}(?:\.[0-9]{1,2})?", value):
        raise ValueError("Invalid GBP estimate")
    return Decimal(value)


def configuration(config, name):
    valid(ID, name)
    exact(config, ["region", "namespace", "compartment_id", "kms_key_id", "state_bucket", "state_namespace", "state_region", "approved"])
    region = valid(REGION, config["region"])
    namespace = valid(NAMESPACE, config["namespace"])
    compartment = valid(COMPARTMENT, config["compartment_id"])
    key = valid(KEY, config["kms_key_id"])
    state_bucket = valid(BUCKET, config["state_bucket"])
    state_namespace = valid(NAMESPACE, config["state_namespace"])
    state_region = valid(REGION, config["state_region"])
    approved = config["approved"]
    if not isinstance(approved, dict) or len(approved) > 5 or name not in approved:
        raise ValueError("No exact private cloud approval or catalog limit exceeded")
    for rid, record in approved.items():
        valid(ID, rid)
        exact(record, ["profile", "estimated_monthly_gbp", "approved_monthly_gbp", "review_ref"])
        if record["profile"] != PROFILE or cost(record["estimated_monthly_gbp"]) > cost(record["approved_monthly_gbp"]):
            raise ValueError("Profile or reviewed estimate not approved")
        if cost(record["approved_monthly_gbp"]) <= 0:
            raise ValueError("Positive reviewed budget required")
        valid(re.compile(r"[A-Za-z0-9-]{3,64}"), record["review_ref"])
        if state_namespace == namespace and state_bucket == "eit-team-a-" + rid:
            raise ValueError("State bucket cannot be a workload bucket")
    variables = dict(region=region, namespace=namespace, compartment_id=compartment,
                     kms_key_id=key, request_id=name)
    backend = dict(bucket=state_bucket, namespace=state_namespace, region=state_region,
                   key="catalog/team-a/object-storage/" + name + ".tfstate")
    return variables, backend


def check_plan(plan, variables, backend):
    # Fail closed: only exact create/no-op of the single reviewed bucket. No arbitrary changes.
    if (plan.get("errored") or plan.get("complete") is not True or plan.get("resource_drift")
            or plan.get("deferred_changes") or plan.get("action_invocations")):
        raise ValueError("Plan incomplete, errored or drifted")
    changes = plan.get("resource_changes")
    if not isinstance(changes, list) or len(changes) != 1:
        raise ValueError("Expected a single bucket change")
    resource = changes[0]
    change = resource["change"]
    actions = change["actions"]
    if (resource["address"] != ROOT_ADDRESS or resource["type"] != "oci_objectstorage_bucket"
            or resource.get("mode") != "managed" or resource.get("provider_name") != "registry.terraform.io/oracle/oci"
            or resource.get("previous_address") or change.get("importing")
            or actions not in (["create"], ["no-op"]) or (actions == ["create"] and plan.get("applyable") is not True)):
        raise ValueError("Unexpected resource or action")
    after = change["after"]
    tags = {"managed-by": "terraform", "team": "team-a", "cost-centre": "research",
            "request-id": variables["request_id"], "profile": PROFILE}
    expected = dict(name="eit-team-a-" + variables["request_id"], namespace=variables["namespace"],
                    compartment_id=variables["compartment_id"], kms_key_id=variables["kms_key_id"],
                    access_type="NoPublicAccess", storage_tier="Standard", versioning="Enabled", freeform_tags=tags)
    if not isinstance(after, dict) or any(after.get(k) != v for k, v in expected.items()):
        raise ValueError("Plan deviates from approved bucket configuration")
    unknown = change.get("after_unknown", {})
    if any(unknown.get(k) for k in expected):
        raise ValueError("Policy-relevant value is unknown")
    # Digest the full change, including computed/unknown markers, actual configuration and backend.
    # No raw plan JSON, infrastructure identifiers or state are emitted.
    canonical = json.dumps({"resource_changes": changes, "variables": variables, "backend": backend},
                           sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(canonical.encode()).hexdigest(), actions[0]


def read(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("intent")
    for command in ("prepare", "check-plan"):
        p = sub.add_parser(command)
        p.add_argument("--config", required=True)
        p.add_argument("--request-id", required=True)
        if command == "prepare":
            p.add_argument("--directory", required=True)
        else:
            p.add_argument("--plan", required=True)
            p.add_argument("--expected-digest")
    args = parser.parse_args()
    try:
        if args.command == "intent":
            print(json.dumps(intent(json.load(sys.stdin)), sort_keys=True))
            return
        variables, backend = configuration(read(args.config), args.request_id)
        if args.command == "prepare":
            # The pipeline supplies an empty private temporary directory.
            path = Path(args.directory)
            if not path.is_dir() or any(path.iterdir()):
                raise ValueError("Prepare requires an empty private directory")
            os.umask(0o077)
            (path / "approved.tfvars.json").write_text(json.dumps(variables))
            (path / "backend.hcl").write_text("\n".join(f"{k} = {json.dumps(v)}" for k, v in backend.items()) + "\n")
            return
        digest, action = check_plan(read(args.plan), variables, backend)
        if args.expected_digest is not None and digest != args.expected_digest:
            raise ValueError("Fresh plan differs from the reviewed plan")
        print(json.dumps({"digest": digest, "action": action}, sort_keys=True))
    except (ValueError, KeyError, TypeError, OSError, InvalidOperation):
        # Fail without writing private configuration/plan contents to logs.
        raise SystemExit("OCI catalog validation failed; review private pipeline inputs")


if __name__ == "__main__":
    main()
