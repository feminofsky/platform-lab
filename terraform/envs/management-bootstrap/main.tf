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
    config_path    = abspath("${path.root}/../local-management/kubeconfig")
    config_context = "kind-platform-management"
  }
}

module "argocd" {
  source = "../../modules/argocd-bootstrap"
}

# Local OIDC bootstrap uses a pre-install database job. Credentials are
# runtime Secret mounts and never Helm values or Terraform inputs.
resource "helm_release" "identity" {
  name       = "thunder"
  namespace  = "thunder"
  repository = "oci://ghcr.io/thunder-id/helm-charts"
  chart      = "thunderid"
  version    = "1.0.1"
  values     = [file("${path.module}/thunder.yaml")]
  wait       = true
  atomic     = true
  timeout    = 480
}
