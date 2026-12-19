mock_provider "oci" {}

variables {
  request_id     = "synthetic"
  compartment_id = "ocid1.compartment.oc1..aaaaaaaa"
  namespace      = "syntheticnamespace"
  kms_key_id     = "ocid1.key.oc1.uk-london-1.aaaaaaaa"
}

run "private_versioned_bucket" {
  command = plan

  assert {
    condition     = oci_objectstorage_bucket.this.name == "eit-team-a-synthetic"
    error_message = "Expected the deterministic request name."
  }
  assert {
    condition     = oci_objectstorage_bucket.this.access_type == "NoPublicAccess" && oci_objectstorage_bucket.this.versioning == "Enabled" && oci_objectstorage_bucket.this.storage_tier == "Standard"
    error_message = "Bucket must be private, versioned and Standard tier."
  }
  assert {
    condition     = oci_objectstorage_bucket.this.kms_key_id == var.kms_key_id && oci_objectstorage_bucket.this.freeform_tags["team"] == "team-a"
    error_message = "Expected the approved KMS key and fixed team ownership."
  }
}

run "reject_untrusted_id" {
  command = plan
  variables {
    request_id = "../bad"
  }
  expect_failures = [var.request_id]
}
