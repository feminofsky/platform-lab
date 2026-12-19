terraform {
  required_version = "= 1.17.3"
  required_providers {
    kubernetes = {
      source  = "hashicorp/kubernetes"
      version = "3.6.0"
    }
  }
  backend "kubernetes" {
    namespace         = "tf-storage-state"
    in_cluster_config = true
  }
}

provider "kubernetes" {}

variable "claim" {
  type = string
  validation {
    condition     = can(regex("^[a-z][a-z0-9-]{1,28}[a-z0-9]$", var.claim))
    error_message = "Use 3 to 30 lowercase DNS characters."
  }
}
variable "size" {
  type = string
  validation {
    condition     = contains(["1Gi", "2Gi"], var.size)
    error_message = "Choose 1Gi or 2Gi."
  }
}

resource "kubernetes_persistent_volume_claim_v1" "scratch" {
  metadata {
    name      = var.claim
    namespace = "lab-storage"
    labels    = { "app.kubernetes.io/managed-by" = "terraform" }
  }
  spec {
    access_modes       = ["ReadWriteOnce"]
    storage_class_name = "standard"
    resources {
      requests = { storage = var.size }
    }
  }
  wait_until_bound = false
  lifecycle {
    prevent_destroy = true
  }
}
