# Platform Lab

Build a reproducible local Kubernetes platform that can deploy a sample app
from Git, verify its image signature and reject an unsigned deployment.
The challenge is complete when a fresh cluster can reproduce both outcomes
and be torn down cleanly.

## Run the local cluster

[ADR-0002](docs/adr/0002-provision-kind-with-opentofu.md) describes how
OpenTofu uses [tehcyx/kind](https://registry.terraform.io/providers/tehcyx/kind/0.13.0/docs)
to create one control plane and one worker. GitOps and signature enforcement
are later milestones.

On macOS, install [Homebrew](https://brew.sh/) and run the setup once from
the repository root. It starts the dedicated 8 GiB Colima profile.

```sh
bash scripts/setup-macos.sh
```

On Linux, use a local Docker daemon on the default context, OpenTofu, kubectl,
Bash and Make. Run the following from the repository root on either platform.

```sh
make validate
make plan
make up
make status
kubectl --kubeconfig infra/kind/kubeconfig get pods -A
```

Review the plan and enter `yes` to approve creation. Both
`platform-lab-control-plane` and `platform-lab-worker` should report
`Ready`. Run `make plan` again to check for drift. The cluster uses the
`kind-platform-lab` Kubernetes context. The Make targets select the Docker
context for their own process, leaving the shell's settings intact.

### Tear down

Run `make down` and confirm the destruction plan to remove the cluster
and its data. On macOS, you can then stop the VM with
`colima stop platform-lab`. Restart it with
`colima start platform-lab --activate=false` before using the lab again.

**Protect local credentials.** Use the same checkout for setup and teardown.
Keep the state, backups, kubeconfig and plan output private. The provider
stores client keys in state and may display them during replacement or
destruction. Never paste raw plans into a public PR. Cluster changes can
trigger replacement, so save any data you need first.

## Repository layout

| Path | Purpose |
| --- | --- |
| `infra/` | OpenTofu infrastructure definitions |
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
