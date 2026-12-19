# Terraform infrastructure self-service (lab)

The management cluster installs the infrastructure catalog through Argo CD. The portal offers **request-infrastructure** under standalone workflows in the infrastructure namespace. Team A and cost centre research are fixed; the developer selects a public synthetic request ID and one profile.

| Profile | What Terraform actually creates after review | Capacity |
| --- | --- | --- |
| compute-small | Restricted single-replica BusyBox sandbox Deployment plus receipt | 100 millicores, 128 MiB |
| compute-medium | Same sandbox, larger reservation | 250 millicores, 256 MiB |
| network-isolated | Label-scoped deny-only NetworkPolicy plus receipt | No public access |
| database-dev | Immutable OCI request record only | Unpriced |
| object-storage-standard | Immutable OCI request record only | Unpriced |
| gpu-dev | Immutable OCI request record only | Unpriced |
| dns-private | Immutable OCI request record only | Unpriced |
| vault-read | Immutable OCI request record only | Unpriced |

Existing request-scratch provisions persistent storage in lab-storage. Research namespaces use GitOps. Neither the catalog nor the receipt provisions an OCI VM, VCN, database, bucket, GPU, DNS record, Vault secret or IAM grant. No OCI provider credentials exist here. No cloud cost is estimated; compute numbers are reservations, not OCPU or pricing.

## Workflow

1. Run `make management-up` from updated main and `make management-ui`.
2. Select the infrastructure namespace and request-infrastructure and enter a synthetic ID, e.g. `example-compute`, with `compute-small`. The runner plans against a per-name Kubernetes state secret/lease in tf-infrastructure-state (suffix infra-ID-receipt, including for IDs ending in digits). A successful unapproved run is plan-only.
3. From the operator host, preview requests with `python3 scripts/infrastructure_review.py`. For explicit public PR creation only, use `python3 scripts/infrastructure_review.py --publish --watch`. Never place names of people, clients, confidential research or credentials in identifiers. The operator must verify who requested it and the plan before approving. The bridge validates the catalog revision and only proposes an append to approved.txt.
4. Merge a reviewed approval, wait for infrastructure-catalog to sync main, then submit the same exact ID/profile again. Terraform creates and applies a fresh saved plan only when approved.txt contains that exact pair. Check the result with the commands below. A repeated apply uses the same state; resizing, changing profiles and deletion are not supported.

```sh
export KUBECONFIG="$PWD/terraform/envs/local-management/kubeconfig"
kubectl --context kind-platform-management -n argocd get application infrastructure-catalog
kubectl --context kind-platform-management -n lab-infrastructure get configmaps,deployments,networkpolicies
kubectl --context kind-platform-management -n lab-infrastructure get resourcequota
```

The fixtures lab-compute / compute-small, lab-network / network-isolated and lab-bucket / object-storage-standard are pre-reviewed lab examples. A receipt is not evidence of rollout readiness. Validate Deployment readiness separately. An OCI-intent-only receipt is a handoff record, not an actual cloud resource or access grant.

## Trust and limits

The fixed workflow runs under the OpenRiti-managed workflow-sa in workflows-infrastructure, separate from workflows-default, with a distinct state namespace and get/create rights for only ConfigMaps, Deployments and NetworkPolicies in lab-infrastructure. It cannot update or delete those resources or read scratch state. The state backend necessarily allows state secret and lease writes within its own namespace; do not store unrelated secrets there. No new cross-cluster trust, public ingress, developer kubectl permissions or cloud credentials. The namespace enforces restricted Pod Security, default-deny networking and quotas: at most two compute Deployments/Pods, 500m CPU and 512Mi memory total. The approval inventory limits the catalog to eight entries, two compute and three network profiles. The lab network policy selects only the requested identifier; it does not create a new network. It does not override existing deny by opening connectivity.

This is a single-team proof of concept, with a trusted workflow-plane agent and operator host. Git approvals are append-only in CI, and Git branch protection/reviewer configuration remains an operator responsibility. Preventing updates/deletion is deliberate: unexpected drift or replacement requires human remediation. State, workload and receipt resources are ephemeral to the management lab. Use management-down only when ready to discard that entire lab.

## OCI implementation boundary

A future OCI adapter must use a **different** Terraform backend, reviewed pinned modules/provider, isolated identity per service offering and compartment, private network defaults, actual region/SKU pricing and limits, Terraform plan policy and verified approval-to-apply provenance. It should reconcile a reviewed intent into a real OCI resource and publish status only after provider verification. Never reuse the lab approvals as cloud execution permission.
