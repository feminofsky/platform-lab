variable "request_id" {
  type = string
  validation {
    condition     = can(regex("^[a-z][a-z0-9-]{1,22}[a-z0-9]$", var.request_id))
    error_message = "Use 3 to 24 lowercase DNS characters."
  }
}

variable "compartment_id" {
  type = string
  validation {
    condition     = can(regex("^ocid1\\.compartment\\.oc1\\.\\.[a-z0-9]+$", var.compartment_id))
    error_message = "Provide an approved compartment OCID."
  }
}

variable "namespace" {
  type = string
  validation {
    condition     = can(regex("^[a-z0-9-]{3,64}$", var.namespace))
    error_message = "Provide the approved Object Storage namespace."
  }
}

variable "kms_key_id" {
  type = string
  validation {
    condition     = can(regex("^ocid1\\.key\\.oc1\\.[a-z0-9-]+\\.[a-z0-9.]+$", var.kms_key_id))
    error_message = "Provide an approved OCI Vault master encryption key OCID."
  }
}
