terraform {
  required_version = ">= 1.8.0"
  required_providers {
    helm = {
      source  = "hashicorp/helm"
      version = "3.3.0"
    }
  }
}

# Keep Helm in a separate state so the Kubernetes API exists before provider init.
provider "helm" {
  kubernetes = {
    config_path    = abspath("${path.root}/../local-kind/kubeconfig")
    config_context = "kind-platform-lab"
  }
}

module "argocd" {
  source = "../../modules/argocd-bootstrap"
}
