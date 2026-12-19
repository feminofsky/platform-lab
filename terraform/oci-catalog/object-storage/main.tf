terraform {
  required_version = "= 1.17.3"
  backend "oci" {
    auth = "InstancePrincipal"
  }
  required_providers {
    oci = {
      source  = "oracle/oci"
      version = "9.15.0"
    }
  }
}

provider "oci" {
  auth   = "InstancePrincipal"
  region = var.region
}

variable "region" {
  type = string
  validation {
    condition     = can(regex("^[a-z]{2}-[a-z0-9-]+-[0-9]+$", var.region))
    error_message = "Provide the reviewed OCI region."
  }
}

variable "request_id" {
  type = string
}
variable "compartment_id" {
  type = string
}
variable "namespace" {
  type = string
}
variable "kms_key_id" {
  type = string
}

module "bucket" {
  source         = "../../modules/oci-catalog-bucket"
  request_id     = var.request_id
  compartment_id = var.compartment_id
  namespace      = var.namespace
  kms_key_id     = var.kms_key_id
}

output "bucket_name" {
  value = module.bucket.bucket_name
}
