terraform {
  required_providers {
    kind = {
      source  = "tehcyx/kind"
      version = "0.13.0"
    }
  }
}

variable "name" {
  type        = string
  description = "Name of the local kind cluster."
}

variable "kubeconfig_path" {
  type        = string
  description = "Absolute path to the environment's dedicated kubeconfig."
}

variable "audit_policy" {
  type    = string
  default = null
}

resource "kind_cluster" "this" {
  name            = var.name
  kubeconfig_path = var.kubeconfig_path
  # Nodes stay NotReady until scripts/cilium.sh installs the CNI.
  wait_for_ready = false
  node_image     = "kindest/node:v1.37.0@sha256:a1ed56cfb0e7b93589bdf97c8cd566405a265939e3620fc4f5de89adff580ae5"

  kind_config {
    kind        = "Cluster"
    api_version = "kind.x-k8s.io/v1alpha4"

    networking {
      disable_default_cni = true
    }

    node {
      role = "control-plane"

      dynamic "extra_mounts" {
        for_each = var.audit_policy == null ? [] : [var.audit_policy]
        content {
          host_path      = extra_mounts.value
          container_path = "/etc/kubernetes/runtime-audit.yaml"
          read_only      = true
        }
      }

      kubeadm_config_patches = var.audit_policy == null ? null : [
        <<-YAML
          apiVersion: kubeadm.k8s.io/v1beta4
          kind: ClusterConfiguration
          apiServer:
            extraArgs:
              - {name: audit-policy-file, value: /etc/kubernetes/runtime-audit.yaml}
              - {name: audit-log-path, value: /var/log/lab-audit/events.log}
              - {name: audit-log-maxage, value: "1"}
              - {name: audit-log-maxbackup, value: "2"}
              - {name: audit-log-maxsize, value: "10"}
            extraVolumes:
              - name: audit-policy
                hostPath: /etc/kubernetes/runtime-audit.yaml
                mountPath: /etc/kubernetes/runtime-audit.yaml
                readOnly: true
                pathType: File
              - name: audit-logs
                hostPath: /var/log/lab-audit
                mountPath: /var/log/lab-audit
                pathType: DirectoryOrCreate
        YAML
      ]
    }

    node {
      role = "worker"
    }

    node {
      role = "worker"
    }

    node {
      role = "worker"

      # Label at registration. The scheduling taint is deferred to day 17.
      kubeadm_config_patches = [
        <<-YAML
          apiVersion: kubeadm.k8s.io/v1beta4
          kind: JoinConfiguration
          nodeRegistration:
            kubeletExtraArgs:
              - name: node-labels
                value: "accelerator=sim-gpu"
        YAML
      ]
    }
  }
}

output "kubeconfig_path" {
  description = "Location of the generated kubeconfig, without its contents."
  value       = kind_cluster.this.kubeconfig_path
}
