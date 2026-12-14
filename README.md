# Platform Lab

Build a reproducible local Kubernetes platform that can deploy a sample app
from Git, verify its image signature and reject an unsigned deployment.
The challenge is complete when a fresh cluster can reproduce both outcomes
and be torn down cleanly.

## Run the four-node lab

From the repository root, run **`make up`**. With the prerequisites below
in place, one command initialises Terraform, creates the cluster, waits for
all four nodes, verifies the simulated GPU label and connects a private
loopback registry on `localhost:5001`.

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
- **Linux** — Use Terraform 1.8 or later, kubectl, Helm, curl, Bash, Make and a
  local Docker daemon with Buildx on the default context.

**Upgrading from the two-node lab?** If that cluster still exists, save any
data you need and run `make down` from the original OpenTofu checkout with
its original state before switching versions. Terraform uses separate state.
It will refuse to create a second cluster with the same name.

### Build, push and pull a test image

```sh
make up
make smoke
```

`make up` works with an existing four-node lab. It binds the registry to
`127.0.0.1:5001`, connects it to the kind network and configures containerd
on each node to resolve `localhost:5001` through the registry container.
The `kube-public/local-registry-hosting` ConfigMap advertises the endpoint.
Use this unauthenticated HTTP registry only for disposable lab images.

`make smoke` builds a tiny BusyBox image, pushes it to
`localhost:5001/platform-lab/registry-smoke:1.0.0` and requests its digest.
The Helm chart creates a fresh Pod with `imagePullPolicy: Always` using that
digest. Success requires a completed Pod and the exact log message
`platform-lab registry pull succeeded`. A completed Pod stays available for
inspection until teardown.

```sh
kubectl --kubeconfig terraform/envs/local-kind/kubeconfig -n default \
  get pods -l app.kubernetes.io/name=registry-smoke -o wide
```

The [platform ADR-0002](docs/adr/platform/0002-kind-is-the-local-twin-of-oke.md)
defines the same check for Oracle Kubernetes Engine. Supply an accessible
registry digest for OKE instead of pointing a cloud node at localhost.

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
and confirm the Terraform destroy plan. This also removes the lab registry
and its ephemeral storage. The VM stays running until you stop
it with `colima stop platform-lab` on macOS.

A fresh lab is created automatically. Terraform asks for approval before
replacing an existing cluster. Keep the same checkout for setup and teardown.
State files, backups, kubeconfig and plan output may contain client keys.
Keep them private.

## Reproducible versions

| Component | Pin |
| --- | --- |
| Terraform and Helm in CI | 1.17.3 and 4.3.3 |
| kind provider | 0.13.0 in the root and module, with [checksums](terraform/envs/local-kind/.terraform.lock.hcl) for Linux amd64 and both Mac architectures |
| Kubernetes nodes | v1.37.0 by digest |
| Registry and smoke image base | Distribution 3 and BusyBox 1.37.0 by multi-architecture digest |
| [Registry smoke chart](apps/registry-smoke/chart/Chart.yaml) | 0.1.0, stored in Git with no external dependencies |

Update exact versions and checksums together through a PR. Keep the provider
lock file committed. Add Helm dependencies with exact versions and commit
their generated `Chart.lock` when introducing external charts.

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

Run `make hooks` once per clone to enable the Terraform pre-commit hook. It
checks formatting and validates each local root against the staged files
using the committed lock. It leaves unstaged edits and local state alone.
Run `make validate` to check your working tree. If you already manage hooks,
call `.githooks/pre-commit` from your existing pre-commit script.

Branch from `main` and open a pull request for every change. Record significant
choices using [ADR-0001](docs/adr/0001-record-architecture-decisions.md).

This repository is public. Keep credentials, kubeconfigs, private signing
keys, infrastructure state and real secret values out of Git. Review
`git diff --cached` before committing, including any generated files.
