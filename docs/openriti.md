# OpenRiti management lab

This independent kind cluster demonstrates a developer requesting Terraform-provisioned storage from OpenRiti. Its name is `platform-management`. It has one control-plane node and one worker. It never registers the existing `platform-lab` workload cluster. The storage example stays in the management lab. A separate developer catalog shows payments status and accepts Team A research requests. Approved namespaces live in the workload cluster. Use synthetic data only.

## Who owns what?

| Owner | Files and responsibilities |
| --- | --- |
| Terraform | [local-management](../terraform/envs/local-management/main.tf) creates kind. [management-bootstrap](../terraform/envs/management-bootstrap/main.tf) installs Argo CD and the temporary ThunderID provider with independent state. |
| Bootstrap | [management.sh](../scripts/management.sh) installs Cilium 1.20.5 before readiness, initialises the local identity, seeds Argo CD and exchanges public CA certificates for the workflow plane. |
| Management Argo CD | [Root](../platform/openriti/root.yaml) watches [the ordered apps](../platform/openriti/apps) on main. Cert-manager, the OpenRiti control plane including Backstage, then the workflow plane including Argo Workflows install in order. [Catalog](../platform/openriti/catalog.yaml) syncs the storage workflow, configuration and access rules. |
| OpenRiti | [request-scratch](../platform/openriti/storage/workflow.yaml) accepts a name and size. The 1.3.5 charts, API group and namespaces still use the OpenChoreo name. |
| Terraform runner | The fixed module creates a claim in lab-storage using the standard kind storage class. The runner uses a Kubernetes backend in tf-storage-state with a separate state key and lease for each name. |
| GitHub Actions | The [management job](../.github/workflows/management.yml) runs the complete sequence on a disposable runner at the PR revision. It has read-only repository permissions. |

Do not use this single-tenant lab as a shared service. The workflow-plane agent has broad access in the dedicated cluster. The workflow service account has access to the isolated state backend. Keep untrusted workflows and unrelated secrets out of these namespaces. This installation uses local HTTP tunnels, generated identities and temporary storage. It has no enterprise SSO, shared application data plane, cloud billing or OCI credentials.

## Start and sign in

Use the [lab prerequisites](../README.md), Terraform 1.17.3, Python 3 with PyYAML, OpenSSL and the same checkout for all operations. On Mac use the dedicated Colima profile. Allow additional memory if running both clusters. After merging, start from up-to-date main. Only the disposable PR job pins the portal to a candidate commit.

```sh
make management-up
make management-ui
```

Leave the tunnel open. Use http://localhost:7007 and leave port 8090 available for the identity provider. Use the developer account `developer@openchoreo.dev`. In a private terminal, read its generated password once. Do not share or log the output.

```sh
export KUBECONFIG="$PWD/terraform/envs/local-management/kubeconfig"
kubectl --context kind-platform-management -n thunder get secret identity-seed \
  -o go-template='{{index .data "developer-login" | base64decode}}{{"\\n"}}'
```

The lab creates only the selected OpenRiti test identities from a checksum-verified upstream template. It assigns fresh passwords and a new OAuth client secret. The built-in developer group is not used. The scratch-requesters group can discover the Team A catalog, view runs and submit request-scratch and request-research in default. This lab has one team in that namespace. Do not add unrelated tenants to this visibility scope. The isolated operator account is `admin@openchoreo.dev` with the separate `login` key. ThunderID bootstraps its database only at installation.

## Find the payments service

After merging, run `make management-up` to register [developer-catalog](../platform/openriti/developer-catalog.yaml) even on an existing installation. Start the UI as above. From another terminal at the checkout root run the following command.

```sh
make management-status
```

In the default namespace open **Team A → Payments service** (`payments-service`). Allow for the portal catalog refresh. The [status reader](../scripts/management_status.py) writes a UTC snapshot to the component description. For a continuous refresh use `python3 scripts/management_status.py --publish --watch` on a trusted host. It polls every two minutes. Without `--publish` it only prints. Stopping the process leaves the last timestamp visible. Treat older snapshots as historical.

| Field | What to check |
| --- | --- |
| Delivery | Latest [main run](https://github.com/feminofsky/payments-service/actions/workflows/delivery.yml?query=branch%3Amain), source SHA and run ID from public GitHub. No OAuth token or interactive Actions tab is configured. |
| Argo CD | Sync, health and GitOps revision of team-a-payments. Use `make argocd-ui` for [workload Argo CD](https://127.0.0.1:9090/applications/argocd/team-a-payments). |
| Payments | Ready replicas versus desired replicas and the target image digest prefix from the Deployment. A rollout can have older pods. Confirm the full digest in the [reviewed overlay](https://github.com/feminofsky/platform-lab-gitops/tree/main/teams/team-a/team-a/payments). |

These are independent readings. A green build alone says nothing about promotion. Missing clusters, inaccessible resources or GitHub rate limits show as unavailable. The operator uses two explicit local kubeconfigs. The base status script issues only two named GETs to the workload cluster; the opt-in capacity extension uses a temporary operator port-forward. Neither kubeconfig is copied into OpenRiti. Only the management component description is updated. Git owns the remaining metadata.

The [catalog component](../platform/openriti/developer/payments.yaml) is a reference. The OpenRiti controller can report WorkloadNotFound because there is deliberately no local Workload or release binding. Use the Argo CD snapshot for actual deployment health. To release, review the service change, then the delivery workflow's signed digest proposal in [GitOps PRs](https://github.com/feminofsky/platform-lab-gitops/pulls). Workload Argo CD reconciles a merged change. Roll back via a reviewed revert to a previously signed digest.

## View Team A capacity and platform security

On a trusted operator host, run:

```sh
python3 scripts/management_status.py --observability --publish
python3 scripts/management_observe.py
```

The first command also includes the Team A **permanent namespace** CPU and memory request percentages against quota. It reads only fixed, fresh Team A series from the existing Prometheus through a temporary loopback-only kubectl tunnel. It does not expose Team B, ephemeral namespaces, raw labels, logs or traces. A missing, stale, ambiguous or unhealthy quota sample is unavailable, not zero. This is reservation capacity, not application CPU usage or a cost estimate.

The second command is an operator-only runtime-security summary. It distinguishes an absent or stale collector from a drill and a current watch sample. Counts are platform-wide, so they are deliberately excluded from the developer portal and cannot be interpreted as proof of compromise. Use [the runtime runbook](runtime.md#triage) for investigation. The existing Grafana dashboard remains a trusted operator view, not a multi-tenant portal link.

The bridge is still an explicitly started operator process rather than a production integration. It does not install any new agents, grant port-forward to developers, query arbitrary PromQL, open an ingress, or transfer kubeconfigs. For a watched catalog use `python3 scripts/management_status.py --observability --publish --watch`. CI checks the quota reading against a real disposable workload cluster.

## Request a research environment

1. In standalone workflows select **request-research**, enter a public slug such as `lab-demo` and choose 1, 3 or 7 days. Never include private data. Team A and cost centre research are fixed.
2. Success records a receipt without running a pod. Within one day, an operator runs `python3 scripts/management_research.py` for a local preview. No GitHub writes occur by default.
3. To process successful requests as public PRs, an authorised operator can run `python3 scripts/management_research.py --publish --watch` using GitHub CLI. It polls every minute, reads both manifests from one main revision and uses the existing [environment checks](../scripts/environments.py). A single commit proposes the namespace and one destination in team-a-services. A previous PR for that slug, including a declined one, prevents automatic resubmission. If PR creation failed after the branch was created, inspect that branch manually.
4. Review the requester, expiry, cost centre and exact grant. After merge, workload Argo CD reconciles `team-a-env-lab-demo`. Verify baseline access, quota and network policy before onboarding workloads. Expiry is measured from proposal generation in UTC. Use `python3 scripts/environments.py report` for expiry review. Retirement requires a separate reviewed change and prune confirmation.

This requests a namespace through GitOps. It does not allocate cloud infrastructure. The Terraform workflows below cover scratch storage and the separate infrastructure catalog.

## Request storage

1. In the portal choose the default namespace and the standalone workflow **request-scratch**. Enter `payments-scratch` and `1Gi`. Run the workflow. This pair is pre-approved for the lab.
2. Inspect the result using the commands below. The claim may show Pending until a consumer mounts it. Storage belongs to this isolated lab only. The existing payments Deployment has no access to it.
3. Try a different public-safe name and size. A successful unapproved run means that planning succeeded. The [runner](../platform/openriti/storage/run.sh) applies its saved plan only when the exact name and size appear in [approved.txt](../platform/openriti/storage/approved.txt).
4. Review and merge a one-line catalog addition. Wait for storage-catalog to sync the merge revision. Rerun the same request so Terraform makes a fresh plan against current state. The pilot does not resize or delete claims. Quota is four claims and 6 GiB total.

```sh
kubectl --context kind-platform-management -n argocd get applications
kubectl --context kind-platform-management -n default get workflowruns.openchoreo.dev
kubectl --context kind-platform-management -n lab-storage get pvc,resourcequota
python3 scripts/storage_review.py
```

The final command previews unseen requests. The optional operator-side bridge is deliberately off by default. With an authorised GitHub CLI identity, `python3 scripts/storage_review.py --watch --publish` polls successful runs each minute and opens public PRs against feminofsky/platform-lab. It sends only the validated public claim name and size. Do not put client names, personal information or research details into identifiers. Credentials stay off the cluster. A previously closed proposal is never automatically reopened. Recheck team ownership, quota and the requested size before merging. Merge protection and reviewer requirements are repository settings.

## Request infrastructure

See [the Terraform infrastructure catalog runbook](infrastructure-catalog.md). Select the infrastructure namespace in the portal. The new request-infrastructure workflow provisions bounded Kubernetes lab compute or a deny-only policy, or records an OCI intent for resources that need a future cloud connector. Existing scratch storage remains separate.

## Verify, diagnose and clean up

`make management-test` submits synthetic WorkflowRuns, including the pre-approved fixture. The live test uses the Kubernetes API, so it can also run without an interactive browser. Check the Argo application conditions first on a failed sync. For a pending workflow, inspect the ClusterWorkflowPlane, its agent certificate and the workflow controller before checking container logs. A missing trust anchor or a partial identity seed needs operator investigation. Avoid replacing secrets or signing keys through Git.

Stop the tunnels with Ctrl-C. Run `make management-down` from the same checkout only when ready to discard all management claims, in-cluster Terraform state and temporary users. Terraform asks for confirmation locally. The original workload cluster has a separate lifecycle. Its `make down` is unrelated to this procedure.
