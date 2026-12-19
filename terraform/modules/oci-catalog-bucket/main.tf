locals {
  name = "eit-team-a-${var.request_id}"
}

resource "oci_objectstorage_bucket" "this" {
  compartment_id = var.compartment_id
  namespace      = var.namespace
  name           = local.name
  access_type    = "NoPublicAccess"
  storage_tier   = "Standard"
  versioning     = "Enabled"
  kms_key_id     = var.kms_key_id

  freeform_tags = {
    managed-by  = "terraform"
    team        = "team-a"
    cost-centre = "research"
    request-id  = var.request_id
    profile     = "object-storage-standard"
  }

  lifecycle {
    prevent_destroy = true
  }
}

output "bucket_name" {
  value = oci_objectstorage_bucket.this.name
}
