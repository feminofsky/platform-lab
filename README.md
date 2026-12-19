# Platform Lab

Build a reproducible local Kubernetes platform that can deploy a sample app
from Git, verify its image signature and reject an unsigned deployment.
The challenge is complete when a fresh cluster can reproduce both outcomes
and be torn down cleanly.

After Argo CD syncs, run `make sre-test` and `make grafana-ui` to inspect [service reliability, synthetic traces and team quotas](docs/observability.md).

For a fresh cluster, see [runtime security and the containment drill](docs/runtime.md) before the first plan. API audit configuration changes replace kind clusters.

For third-party workloads, see [how to scan, sign and admit a reviewed image](docs/supply-chain.md).

For the separate management cluster, payments status, reviewed research environments and Terraform storage, see the [OpenRiti lab](docs/openriti.md).

## Run the four-node lab

From the repository root, run **`make up`**. With the prerequisites below
in place, one command initialises Terraform, creates the cluster, installs
Cilium, waits for all four nodes, verifies the simulated GPU label and
connects a private loopback registry on `localhost:5001`.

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
  local Docker daemon with Buildx on the default context. Install Cosign
  3.1.6, OpenSSL and Python 3 for signing and admission checks.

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
Cosign signs the digest and verifies the uploaded signature.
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

## Network policy and traffic

`make up` installs [Cilium 1.20.5](docs/adr/0004-cilium-network-enforcement.md)
as the only CNI and turns Hubble on. kind's default CNI is disabled, so the
nodes stay NotReady until that install finishes. kube-proxy stays in place.
Workload charts do not mention Cilium.

```sh
make net-policy
make hubble-ui
```

`make net-policy` creates two namespaces, checks that a client can reach a
server, applies a Kubernetes NetworkPolicy that allows ingress only from the
server's own namespace, and checks that the client then fails. It then
removes that policy and applies the
[Cilium HTTP check](tests/cilium/http-get-only.yaml), which allows
`GET /` from the client namespace and denies other methods. Hubble on the
server's node must show both drops. The check deletes both namespaces when
it finishes.

Argo CD Application `cilium-policies` syncs
[policies/cilium/](policies/cilium/). Add a CiliumNetworkPolicy or
CiliumClusterwideNetworkPolicy there and list it in the kustomization. The
HTTP check is not in that directory: its namespaces exist only for the check.

`make hubble-ui` prints a loopback URL and forwards Hubble UI there. It uses
port 12000 when that port is free. Leave the command running. Stop it with
Ctrl+C. The UI is HTTP and is not exposed outside the machine.

## Bootstrap the root Application

Install the Argo CD CLI (the Mac setup includes it). From a fresh checkout
run `make up` and then `make argocd`. For a running four-node lab, run just
`make argocd`. A separate Terraform root installs the pinned Helm release.
The script signs in through a temporary loopback tunnel, creates the
[bootstrap project](gitops/bootstrap/root-project.yaml) and registers only the
[root Application](gitops/bootstrap/root-app.yaml).
Its temporary CLI session is removed on exit.

Open the UI by keeping this command running in a terminal.

```sh
make argocd-ui
```

Visit [https://127.0.0.1:9090](https://127.0.0.1:9090). The disposable lab
uses a self-signed certificate. The UI service is ClusterIP with no Ingress.
Stop the tunnel with Ctrl+C. For this lab only, obtain the initial password
locally in a private terminal and sign in as `admin`. Keep it out of logs.

```sh
export KUBECONFIG="$PWD/terraform/envs/local-kind/kubeconfig"
argocd admin initial-password -n argocd
argocd login 127.0.0.1:9090 --username admin --insecure
argocd app get root
argocd app get hello
```

### Ownership and ordering

The root watches [gitops/apps](gitops/apps/) on main. Its Kustomization lists
only the resources the parent owns. Add new child manifests to that list
through a PR. Treat changes to this folder as privileged because its
Applications and AppProjects determine what Argo CD can deploy.

The root manages the pre-seeded Kyverno namespace and two projects (wave -3),
then installs [Kyverno](gitops/apps/kyverno.yaml) from Helm (wave -2).
Application health checks hold later waves until child sync and health succeed.
The policy project deploys ValidatingPolicy, MutatingPolicy, GeneratingPolicy and ImageValidatingPolicy from this repository.

| Owner | Wave -1 | Wave 0 |
| --- | --- | --- |
| root | hello Namespace and AppProject, [policies](gitops/apps/kyverno-policies.yaml) | [hello Application](gitops/apps/hello.yaml) |
| hello | Web content ConfigMap | Service and Deployment |

The hello child alone manages the [hello workload](gitops/apps/hello/). Its project
permits only Deployments, ConfigMaps and Services in the hello namespace
from this repository. The controller polls main every 30 seconds with up
to five seconds of jitter. Automatic sync includes self-healing and pruning.

### Demonstrate self-healing

Run `make self-heal` after `make argocd` from a checkout matching the
deployed revision. The demo uses `kubectl edit` with a temporary editor
to increase the live hello Deployment by one replica. It watches for
Argo CD to restore the Git count, then verifies the unchanged commit,
rollout and HTTP response. It never invokes a manual sync. This lab test
requires edit access. Reconciliation corrects drift after a write and
does not prevent administrators from editing the cluster.

Change `spec.replicas` by PR. With the lab running, observe the rollout with
`scripts/check-hello.sh 2` for two replicas. Supply the merge SHA as a second
argument to require that precise Git revision. The check reads Argo status,
Deployment counts and the HTTP response without requesting a sync.
`make down` uninstalls Argo CD before destroying kind and the registry.

PR tests pin the root and its Git children to the proposed commit in a disposable cluster. Normal installs
follow main. To watch a one-to-two replica change in CI, include
`[watch-hello]` in the first merge message. Once the push run reaches the
watch step, merge the scaling PR within 15 minutes. The runner then checks
both Terraform plans and removes the lab.

## Deploy team services through Argo CD

Bootstrap once with `make up` and `make argocd`. The registry setup signs
the demo API image if a verified copy is missing. After bootstrap, open a
PR in [platform-lab-gitops](https://github.com/feminofsky/platform-lab-gitops).
A merge into its main branch is all a developer needs to deploy.

The root Application owns the approved namespaces and AppProjects in wave 1
and three [ApplicationSets](gitops/apps/catalog-sets.yaml) in wave 2.
Each Git directory generator polls every 60 seconds. Each service syncs,
prunes and self-heals independently. Its unprivileged PostSync Job resolves
its own Service through DNS. The API uses the local signed image at admission.

| GitOps path | Permitted destinations | Applications in the example |
| --- | --- | --- |
| `teams/team-a/<namespace>/<service>` | team-a, team-a-research | api, web, notebooks |
| `teams/team-b/<namespace>/<service>` | team-b | portal |
| `platform/<service>` | platform-tools | status |

To add a namespace, add its `platform/team` label in the namespace manifests
and its exact destination in [catalog-projects.yaml](gitops/apps/catalog-projects.yaml).
A new team also needs a fixed-project generator. Update the catalog checks in
the workload repo after the platform PR. Keep the projects and generators
under platform ownership. Workload projects cannot create namespaces, change
policy, grant access or install another ApplicationSet. Repository writers
can edit all teams' folders. Assign team reviewers before delegating writes.

Argo CD deploys workloads. Full CI runs the deliberate admission failures,
cross-team Hubble probe, quota and drift checks on a disposable cluster.
The Make targets below are optional diagnostics, never deployment steps.

## Check local image signatures

To repeat the signature test locally, run `make image-test` after bootstrap. On first use, Cosign
prompts for a passphrase. Use a non-empty one and keep it outside Git.
The encrypted key stays under `~/.config/platform-lab/cosign/` across
rebuilds. CI generates an independent pair under the runner's temporary
directory and removes it at cleanup. Only use these keys for the lab.

`make argocd` seeds the immutable `kyverno/lab-registry` ConfigMap with
the public key and registry container's kind address. It refuses a mismatch.
Rebuild the disposable cluster if you intentionally change keys or replace
the registry. An admission Pod sidecar forwards only its own loopback port
5001 to that registry. The node's containerd mirror handles kubelet pulls
separately. This lab uses HTTP and offline key verification without a public
transparency log. Do not copy those settings to OKE.

The [ImageValidatingPolicy](policies/kyverno/local-image-signatures.yaml)
checks `localhost:5001/` on Pod admission, including init and ephemeral
containers. It pins tags to digests. Other registries are outside its scope.
The live policy uses `Deny` (Enforce). The test runs two distinct builds,
signing only the first. On promotion, CI reuses the exact pair of digests
before and after Argo CD syncs the change. In Audit, both
must run and their PolicyReports must show pass and fail respectively.
In Deny, the signed Pod must run and Kyverno must reject the unsigned Pod
with the signature message. The temporary test namespace is removed afterwards.

## Verify payments releases from GHCR

The [payments policy](policies/kyverno/payments-image-signatures.yaml) applies
to Pods in every namespace when a regular, init or ephemeral container uses
`ghcr.io/feminofsky/payments-service`. It checks the GitHub Actions issuer
and the exact `feminofsky/payments-service` workflow
`.github/workflows/delivery.yml@refs/heads/main`. The public Sigstore trust
roots and transparency log checks stay enabled. Kyverno needs outbound access
to GHCR and Sigstore. Verification errors fail admission for matched images.

Deploy the multi-architecture index digest. Cosign v3 signs it with the
`https://sigstore.dev/cosign/sign/v1` predicate. The same signer attests
CycloneDX SBOMs on individual architecture images. Requiring the signing
predicate prevents an SBOM alone from authorizing deployment. Other repositories
are outside this policy. Protect the workflow and main branch in the application
repo because any release from that workflow on main can be admitted.

[Disposable kind CI](scripts/check-payments.py) starts a signed test Pod in
team-a, checks HTTP readiness and uses server dry runs for three denials.
Keep the pinned bac23f9 index and AMD64 child available in GHCR as test
fixtures. When replacing them, update the pair together. The test never
changes the GitOps catalog. The ApplicationSet manages the actual service.

## Onboard and test a team

The root creates [team-a and team-b](gitops/apps/team-namespaces.yaml)
after the Kyverno policies sync. A non-empty `platform/team` label selects
a workload namespace. Its value is the team identifier, so `a` grants
`team-a-devs` the built-in `view` ClusterRole within that namespace.
The identity provider must supply the group. Keep namespace creation and
label changes under platform control. Changing or removing the label can
change access and remove generated controls.

[team-baseline](policies/kyverno/team-baseline.yaml) reconciles five
resources per team, including on pre-existing labelled namespaces.
Kubernetes and platform infrastructure namespaces are excluded.

| Generated object | Behaviour |
| --- | --- |
| NetworkPolicy `default-deny` | Denies ingress and egress, including within the team, until explicitly allowed |
| NetworkPolicy `allow-dns` | Allows only TCP and UDP port 53 to CoreDNS Pods in kube-system |
| ResourceQuota `team-quota` | 2 CPU and 4 GiB of requests, 4 CPU and 8 GiB of limits, 10 Pods |
| LimitRange `team-defaults` | Each container defaults to 50m and 64 MiB requested, 500m and 256 MiB limited |
| RoleBinding `team-developers` | Binds only the matching developer group to namespace-scoped read access |

Use [Research environments](docs/environments.md) for time-limited team namespaces. Wait for all five objects before
deploying workloads because generation is asynchronous. Keep the generated
objects out of Argo CD manifests so Kyverno alone repairs drift.

To repeat the isolation test locally, run `make team-test` on the disposable
kind lab. The test checks both groups, briefly lowers the default CPU limit
in team-a and waits for Kyverno to restore it. A gated Pod requesting 3 CPU
must fail with the quota error. A temporary rule allows only the team-b
probes to exchange HTTP traffic. The team-a client must resolve that same
Service, fail to connect to its ClusterIP and produce a Hubble drop.
The test removes its probes, Service and temporary allow rule. The team
namespaces and their baselines stay in place.

## Review Pod policies

After `make argocd`, run `make policy-test` with Python 3. The test checks
hello, creates a unique scratch namespace and submits one Pod per violation.
Scheduling gates keep every test Pod off the nodes. It reads PolicyReports by
Pod UID, replaces admitted fixtures with corrected Pods, verifies all four
checks for every replacement and removes the namespace. Reports describe
current objects. The job log preserves the before and after results.

[Kyverno policies](policies/kyverno/) apply directly to workload Pods. A
Deployment may be accepted even when a Pod it creates is denied. Exempt
namespaces are kube-system, kube-public, kube-node-lease, local-path-storage,
argocd and kyverno. Keep write access to those namespaces restricted.

| Policy | Action | Kubernetes Pod Security Standards |
| --- | --- | --- |
| no-privileged | Deny | Baseline Privileged Containers, inherited by Restricted |
| no-latest | Audit | Additional image versioning control, including implicit latest |
| require-ownership-cel | Audit | Additional team and cost-centre attribution |
| require-resources | Audit | Additional CPU and memory requests and limits |

On Pod creation, [default-pod-settings](policies/kyverno/default-pod-settings.yaml)
adds `team=platform`, `cost-centre=lab`, Pod seccomp `RuntimeDefault` and
requests of `50m` CPU and `64Mi` memory per regular and init container.
It fills missing fields only. Supply limits explicitly. A missing limit
still triggers a resource finding.

Run `kyverno test tests --warnings-as-errors` with the pinned CLI. These
fixtures exercise raw Pod input before mutation. The live test also removes
a label after creation to demonstrate an Audit failure. See
[platform ADR-0004](docs/adr/platform/0004-cel-first.md) for the CEL decision.

The [PSS reference](https://kubernetes.io/docs/concepts/security/pod-security-standards/)
defines the privilege rule for regular, init and ephemeral containers.
Debug containers are added via `pods/ephemeralcontainers`. Separate
`no-privileged-debug` and `no-latest-debug` checks apply the same actions to
that UPDATE endpoint. Background scans examine the saved Pod, including
its debug containers. Keep the two privilege actions aligned on promotion.
Ephemeral containers cannot set resources. The resource rule checks the
effective requests after Kubernetes defaulting, including requests copied
from limits.

[The initial Audit run](https://github.com/feminofsky/platform-lab/actions/runs/49430359339)
found one violation on each of four test Pods. All 16 checks passed after
correction. Only `no-privileged` now blocks admission. The test requires
Kyverno to reject the privileged Pod with this message before continuing.

> Privileged containers are not allowed. Set securityContext.privileged to false or omit it.

Start with Audit. Review failures and correct the workloads before promoting
a rule in its own PR. To observe both stages on one CI cluster, include
`[watch-policy]` in the Audit merge message. Only merge the promotion after
the Audit run reaches its watch step and the promotion PR passes. The
watcher waits up to 15 minutes for Argo CD and checks the admission denial.
Revert the promotion through a PR to return to Audit.

### Upgrading an existing lab to Kyverno 1.20

Use `policies.kyverno.io/v1` for all Kyverno policies. Fresh labs use the
current pin automatically. If an older cluster missed the migration, sync
the [CEL migration revision](https://github.com/feminofsky/platform-lab/commit/e38a84ad08f534f1567d32b41c9f10f4a603707d)
on 1.19.2 first. Keep the old project permission until Argo has pruned the
legacy resources. Check the five policy types with the pinned CLI before
advancing the chart.

```bash
kyverno check-legacy-policies --kubeconfig terraform/envs/local-kind/kubeconfig
```

The inventory command queries deprecated endpoints and can print API
warnings even on an empty cluster. Require a successful exit and
`no legacy policy resources found`. Stop on findings and migrate those
resources via Git. CI checks the Helm PreSync job result directly. See [platform ADR-0004](docs/adr/platform/0004-cel-first.md)
for rollback guidance.

CI tests changes to the policy set or Kyverno chart on an existing kind
cluster, then a merge marked `[verify-lab]` tests a clean installation.

## Reproducible versions

| Component | Pin |
| --- | --- |
| Terraform and Helm in CI | 1.17.3 and 4.3.3 |
| Kyverno | Chart 3.10.0, controller and CI CLI v1.20.0 |
| Argo CD | Chart 10.20.12, server and CI CLI v3.6.6, Terraform Helm provider 3.3.0 |
| kind provider | 0.13.0 in the root and module, with [checksums](terraform/envs/local-kind/.terraform.lock.hcl) for Linux amd64 and both Mac architectures |
| Kubernetes nodes | v1.37.0 by digest |
| Cilium | Chart 1.20.5 from `oci://quay.io/cilium/charts/cilium`, Hubble relay and UI enabled |
| Registry and smoke image base | Distribution 3 and BusyBox 1.37.0 by multi-architecture digest |
| [Registry smoke chart](apps/registry-smoke/chart/Chart.yaml) | 0.1.1, stored in Git with no external dependencies |

Update exact versions and checksums together through a PR. Keep the provider
lock file committed. Add Helm dependencies with exact versions and commit
their generated `Chart.lock` when introducing external charts.

## Repository layout

| Path | Purpose |
| --- | --- |
| `terraform/modules/kind-cluster/` | Pinned node image, topology and worker labels |
| `terraform/envs/local-kind/` | Local root module, provider lock and kubeconfig path output |
| `terraform/modules/argocd-bootstrap/` | Port-forward-only Argo CD Helm release |
| `terraform/envs/local-argocd/` | Helm provider bound to the local kind context |
| `gitops/` | Bootstrap manifests and the hello workload |
| `clusters/` | Per-cluster GitOps entry points |
| `platform/` | Cilium values, Argo CD, Helm releases and shared services |
| `apps/` | Sample workloads and their deployment manifests |
| `policies/` | Kyverno admission rules, Cilium network policies, and Cosign verification policies |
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

Branch from `main` and open a pull request for every change. The required
`lifecycle` check runs for all pull requests, including documentation changes.
The fast validation job checks manifests, project boundaries and scripts.
Docs-only and hello-only PRs stop there. Mixed changes, unknown paths,
infrastructure, security, CI and GitOps control changes require the full kind
job. The final gate checks each required result and fails on missing output.
New commits cancel obsolete runs for the same PR. Merges to main and manual
workflow runs exercise the full lab. Workload PRs in the separate repo use
the much shorter `catalog` check and do not rebuild a cluster.
[CODEOWNERS](.github/CODEOWNERS) assigns review ownership to @feminofsky. Record significant
choices using [ADR-0001](docs/adr/0001-record-architecture-decisions.md).

This repository is public. Keep credentials, kubeconfigs, private signing
keys, infrastructure state and real secret values out of Git. Review
`git diff --cached` before committing, including any generated files.
