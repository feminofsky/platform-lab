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

module "cluster" {
  source          = "../../modules/kind-cluster"
  name            = "platform-lab"
  kubeconfig_path = abspath("${path.root}/kubeconfig")
}

output "kubeconfig_path" {
  description = "Pass this file to kubectl --kubeconfig."
  value       = module.cluster.kubeconfig_path
}
