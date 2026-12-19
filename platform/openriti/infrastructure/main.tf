terraform {
  required_version = "= 1.17.3"
  required_providers {
    kubernetes = {
      source  = "hashicorp/kubernetes"
      version = "3.6.0"
    }
  }
  backend "kubernetes" {
    namespace         = "tf-infrastructure-state"
    in_cluster_config = true
  }
}

provider "kubernetes" {}

variable "request_id" {
  type = string
  validation {
    condition     = can(regex("^[a-z][a-z0-9-]{1,22}[a-z0-9]$", var.request_id))
    error_message = "Use 3 to 24 lowercase DNS characters."
  }
}

variable "profile" {
  type = string
  validation {
    condition     = contains(keys(jsondecode(file("${path.module}/profiles.json"))), var.profile)
    error_message = "Choose an approved catalog profile."
  }
}

locals {
  profile = jsondecode(file("${path.module}/profiles.json"))[var.profile]
  mode    = local.profile[0]
  cpu     = local.profile[1]
  memory  = local.profile[2]
  labels = {
    "app.kubernetes.io/managed-by" = "terraform"
    "team"                         = "team-a"
    "cost-centre"                  = "research"
    "infra-request"                = var.request_id
  }
}

# The immutable receipt is not an OCI resource, nor proof of rollout readiness.
resource "kubernetes_config_map_v1" "receipt" {
  metadata {
    name      = var.request_id
    namespace = "lab-infrastructure"
    labels    = local.labels
  }
  data = {
    profile          = var.profile
    mode             = local.mode
    owner            = "team-a"
    cost_centre      = "research"
    requested_cpu    = local.cpu
    requested_memory = local.memory
    cloud_estimate   = "unpriced; no OCI provisioning"
  }
  immutable = true
  lifecycle {
    prevent_destroy = true
  }
}

# A fixed local sandbox; not an OCI VM or developer-provided image.
resource "kubernetes_deployment_v1" "compute" {
  count = local.mode == "lab-compute" ? 1 : 0
  metadata {
    name      = var.request_id
    namespace = "lab-infrastructure"
    labels    = local.labels
  }
  wait_for_rollout = false
  spec {
    replicas = 1
    selector {
      match_labels = { "infra-request" = var.request_id }
    }
    template {
      metadata {
        labels = local.labels
      }
      spec {
        automount_service_account_token = false
        security_context {
          run_as_non_root = true
          run_as_user     = 65532
          run_as_group    = 65532
          seccomp_profile {
            type = "RuntimeDefault"
          }
        }
        container {
          name    = "sandbox"
          image   = "busybox:1.37.0@sha256:adfef5f4800c15bc6e1abf1ea2c6545cf9b4584b28d35014f5b9cd9569b17cdb"
          command = ["/bin/sleep", "3600"]
          resources {
            requests = { cpu = local.cpu, memory = local.memory }
            limits   = { cpu = local.cpu, memory = local.memory }
          }
          security_context {
            allow_privilege_escalation = false
            read_only_root_filesystem  = true
            run_as_non_root            = true
            capabilities {
              drop = ["ALL"]
            }
          }
        }
      }
    }
  }
  lifecycle {
    prevent_destroy = true
  }
}

# This demonstrates a scoped deny-only Kubernetes policy; it is not an OCI VCN.
resource "kubernetes_network_policy_v1" "isolated" {
  count = local.mode == "lab-network" ? 1 : 0
  metadata {
    name      = var.request_id
    namespace = "lab-infrastructure"
    labels    = local.labels
  }
  spec {
    pod_selector {
      match_labels = { "infra-request" = var.request_id }
    }
    policy_types = ["Ingress", "Egress"]
  }
  lifecycle {
    prevent_destroy = true
  }
}

output "catalog_result" {
  value = {
    request_id = var.request_id
    profile    = var.profile
    mode       = local.mode
    cpu        = local.cpu
    memory     = local.memory
    pricing    = "unpriced; no OCI provisioning"
  }
}
