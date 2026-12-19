import copy
import json
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
import oci_catalog as policy


def config():
    return dict(region="uk-london-1", namespace="syntheticnamespace",
                compartment_id="ocid1.compartment.oc1..example", kms_key_id="ocid1.key.oc1.uk-london-1.example",
                state_bucket="example-private-state", state_namespace="syntheticnamespace", state_region="uk-london-1",
                approved={"example": dict(profile=policy.PROFILE, estimated_monthly_gbp="5.00",
                                          approved_monthly_gbp="10.00", review_ref="TICKET-123")})


def plan(variables):
    values = dict(name="eit-team-a-" + variables["request_id"], namespace=variables["namespace"],
                  compartment_id=variables["compartment_id"], kms_key_id=variables["kms_key_id"],
                  access_type="NoPublicAccess", storage_tier="Standard", versioning="Enabled",
                  freeform_tags={"managed-by": "terraform", "team": "team-a",
                                 "cost-centre": "research", "request-id": variables["request_id"], "profile": policy.PROFILE})
    return dict(complete=True, applyable=True, resource_changes=[dict(address=policy.ROOT_ADDRESS, type="oci_objectstorage_bucket",
                mode="managed", provider_name="registry.terraform.io/oracle/oci", change=dict(actions=["create"], before=None, after=values, after_unknown={"id": True}))])


class CatalogPolicyTests(unittest.TestCase):
    def test_lab_intent_is_not_cloud_approval(self):
        receipt = dict(kind="ConfigMap", immutable=True, metadata=dict(namespace="lab-infrastructure", name="example"),
                       data=dict(profile=policy.PROFILE, mode="oci-intent-only", owner="team-a", cost_centre="research"))
        self.assertEqual(policy.intent(receipt)["cloud_approval"], "required")
        receipt["immutable"] = False
        with self.assertRaises(ValueError):
            policy.intent(receipt)
        unapproved = config()
        unapproved["approved"] = {}
        with self.assertRaises(ValueError):
            policy.configuration(unapproved, "example")

    def test_approval_and_state_isolation(self):
        v, b = policy.configuration(config(), "example")
        self.assertEqual(v["request_id"], "example")
        self.assertEqual(b["key"], "catalog/team-a/object-storage/example.tfstate")
        for bad in ("../test", "another", "bad\nname"):
            with self.assertRaises(ValueError):
                policy.configuration(config(), bad)
        cfg = config()
        cfg["state_bucket"] = "eit-team-a-example"
        with self.assertRaises(ValueError):
            policy.configuration(cfg, "example")

    def test_budget_and_fixed_profile(self):
        for key, bad in (("estimated_monthly_gbp", "11"), ("approved_monthly_gbp", "0"),
                         ("estimated_monthly_gbp", "NaN"), ("profile", "compute-small"),
                         ("review_ref", " ")):
            cfg = config()
            cfg["approved"]["example"][key] = bad
            with self.assertRaises(ValueError):
                policy.configuration(cfg, "example")

    def test_exact_plan_digest_and_drift(self):
        v, b = policy.configuration(config(), "example")
        p = plan(v)
        digest, action = policy.check_plan(p, v, b)
        self.assertEqual(len(digest), 64)
        self.assertEqual(action, "create")
        self.assertEqual(policy.check_plan(copy.deepcopy(p), v, b)[0], digest)
        p["resource_changes"][0]["change"]["after_unknown"]["additional"] = True
        self.assertNotEqual(policy.check_plan(p, v, b)[0], digest)
        p["resource_drift"] = [{}]
        with self.assertRaises(ValueError):
            policy.check_plan(p, v, b)

    def test_deny_public_wrong_identity_or_destroy(self):
        v, b = policy.configuration(config(), "example")
        for field, bad in (("access_type", "ObjectRead"), ("kms_key_id", "wrong"),
                           ("versioning", "Disabled"), ("compartment_id", "wrong"),
                           ("freeform_tags", {"team": "team-b"})):
            p = plan(v)
            p["resource_changes"][0]["change"]["after"][field] = bad
            with self.assertRaises(ValueError):
                policy.check_plan(p, v, b)
        for actions in (["delete"], ["delete", "create"], ["update"]):
            p = plan(v)
            p["resource_changes"][0]["change"]["actions"] = actions
            with self.assertRaises(ValueError):
                policy.check_plan(p, v, b)
        p = plan(v)
        p["resource_changes"][0]["change"]["after_unknown"]["name"] = True
        with self.assertRaises(ValueError):
            policy.check_plan(p, v, b)

    def test_deny_extra_resource_and_incomplete_plan(self):
        v, b = policy.configuration(config(), "example")
        p = plan(v)
        p["resource_changes"].append(copy.deepcopy(p["resource_changes"][0]))
        with self.assertRaises(ValueError):
            policy.check_plan(p, v, b)
        p = plan(v)
        p["complete"] = False
        with self.assertRaises(ValueError):
            policy.check_plan(p, v, b)
