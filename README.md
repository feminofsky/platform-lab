# Platform Lab

Build a reproducible local Kubernetes platform that can deploy a sample app
from Git, verify its image signature and reject an unsigned deployment.
The challenge is complete when a fresh cluster can reproduce both outcomes
and be torn down cleanly.

## Run the four-node lab

From the repository root, run **`make up`**. With the prerequisites below
in place, one command initialises Terraform, creates the cluster, waits for
all four nodes and verifies the simulated GPU label.

| Node | Role | Accelerator label |
| --- | --- | --- |
| `platform-lab-control-plane` | Control plane | None |
| `platform-lab-worker` | Worker 1 | None |
| `platform-lab-worker2` | Worker 2 | None |
| `platform-lab-worker3` | Worker 3 | `accelerator=sim-gpu` |

Worker 3 registers with its label through kubeadm. It can run ordinary
pods until the day 17 taint exercise. The label simulates scheduling only.
See [ADR-0003](docs/adr/0003-four-node-terraform-lab.md) for the decision.

### Prerequisites

- **Mac** — With [Homebrew](https://brew.sh/) installed, run
  `bash scripts/setup-macos.sh` once. It installs Terraform and starts the
  dedicated 8 GiB Colima VM. Restart a stopped VM with
  `colima start platform-lab --activate=false`.
- **Linux** — Use Terraform 1.8 or later, kubectl, Bash, Make and a local
  Docker daemon on the default context.

**Upgrading from the two-node lab?** If that cluster still exists, save any
data you need and run `make down` from the original OpenTofu checkout with
its original state before switching versions. Terraform uses separate state.
It will refuse to create a second cluster with the same name.

### Inspect and tear down

```sh
make up
make status
export KUBECONFIG="$(terraform -chdir=terraform/envs/local-kind output -raw kubeconfig_path)"
kubectl get nodes -l accelerator=sim-gpu
make plan
```

The selector should return only `platform-lab-worker3`. A second plan should
report no changes. To remove the cluster and its data, run **`make down`**
and confirm the Terraform destroy plan. The VM stays running until you stop
it with `colima stop platform-lab` on macOS.

A fresh lab is created automatically. Terraform asks for approval before
replacing an existing cluster. Keep the same checkout for setup and teardown.
State files, backups, kubeconfig and plan output may contain client keys.
Keep them private.

## Repository layout

| Path | Purpose |
| --- | --- |
| `terraform/modules/kind-cluster/` | Pinned node image, topology and worker labels |
| `terraform/envs/local-kind/` | Local root module, provider lock and kubeconfig path output |
| `clusters/` | Per-cluster GitOps entry points |
| `platform/` | Argo CD, Helm releases and shared services |
| `apps/` | Sample workloads and their deployment manifests |
| `policies/` | Kyverno admission rules and Cosign verification policies |
| `tests/` | Checks for permitted and rejected deployments |
| `scripts/` | Workstation setup and lab utilities |
| `docs/adr/` | Architecture decision records |
| `.github/workflows/` | GitHub Actions workflows |

## Contributing

Branch from `main` and open a pull request for every change. Record significant
choices using [ADR-0001](docs/adr/0001-record-architecture-decisions.md).

This repository is public. Keep credentials, kubeconfigs, private signing
keys, infrastructure state and real secret values out of Git. Review
`git diff --cached` before committing, including any generated files.
