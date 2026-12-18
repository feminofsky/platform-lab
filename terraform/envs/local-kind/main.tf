terraform {
  required_version = ">= 1.8.0"

  required_providers {
    kind = {
      source  = "tehcyx/kind"
      version = "0.13.0"
    }
  }
}

provider "kind" {}

variable "runtime_audit" {
  description = "Opt in only when creating a fresh kind cluster. Changing this replaces the cluster."
  type        = bool
  default     = false
}

module "cluster" {
  audit_policy    = var.runtime_audit ? abspath("${path.root}/../../../platform/runtime/audit.yaml") : null
  source          = "../../modules/kind-cluster"
  name            = "platform-lab"
  kubeconfig_path = abspath("${path.root}/kubeconfig")
}

output "kubeconfig_path" {
  description = "Pass this file to kubectl --kubeconfig."
  value       = module.cluster.kubeconfig_path
}
