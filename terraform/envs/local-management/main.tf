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

resource "kind_cluster" "management" {
  name            = "platform-management"
  kubeconfig_path = abspath("${path.root}/kubeconfig")
  wait_for_ready  = false
  node_image      = "kindest/node:v1.37.0@sha256:a1ed56cfb0e7b93589bdf97c8cd566405a265939e3620fc4f5de89adff580ae5"

  kind_config {
    kind        = "Cluster"
    api_version = "kind.x-k8s.io/v1alpha4"
    networking {
      disable_default_cni = true
    }
    node {
      role = "control-plane"
    }
    node {
      role = "worker"
    }
  }
}
