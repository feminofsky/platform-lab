# Platform Lab

Build a reproducible local Kubernetes platform that can deploy a sample app
from Git, verify its image signature and reject an unsigned deployment.
The challenge is complete when a fresh cluster can reproduce both outcomes
and be torn down cleanly.

**Current milestone** — Repository and workstation setup. `make up` and
`make down` are intentionally empty. Neither command changes your machine.

## Prepare a Mac

With [Homebrew](https://brew.sh/) on your PATH, run these commands from the
repository root. The script installs the CLIs, prints their versions and starts
an 8 GiB Colima VM for Docker. It leaves your default Docker context alone.

```sh
bash scripts/setup-macos.sh
export DOCKER_CONTEXT=colima-platform-lab
docker info
kind get clusters
```

An empty cluster list is expected at this stage. Use the same export in each
new lab shell. Stop the VM with `colima stop platform-lab` when finished.

## Repository layout

| Path | Purpose |
| --- | --- |
| `infra/` | OpenTofu infrastructure definitions |
| `clusters/` | kind configuration and per-cluster entry points |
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
