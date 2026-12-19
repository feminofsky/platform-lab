# OpenRiti management lab

This independent kind cluster demonstrates a developer requesting Terraform-provisioned storage from OpenRiti. Its name is `platform-management`. It has one control-plane node and one worker. It never registers the existing `platform-lab` workload cluster. All resources, including the example claim, live on the management lab. Use synthetic data only.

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

The lab creates only the selected OpenRiti test identities from a checksum-verified upstream template. It assigns fresh passwords and a new OAuth client secret. The built-in developer group is not used. The scratch-requesters group can discover workflows and submit request-scratch in the default namespace. The isolated operator account is `admin@openchoreo.dev` with the separate `login` key. ThunderID bootstraps its database only at installation.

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

## Verify, diagnose and clean up

`make management-test` submits synthetic WorkflowRuns, including the pre-approved fixture. The live test uses the Kubernetes API, so it can also run without an interactive browser. Check the Argo application conditions first on a failed sync. For a pending workflow, inspect the ClusterWorkflowPlane, its agent certificate and the workflow controller before checking container logs. A missing trust anchor or a partial identity seed needs operator investigation. Avoid replacing secrets or signing keys through Git.

Stop the tunnels with Ctrl-C. Run `make management-down` from the same checkout only when ready to discard all management claims, in-cluster Terraform state and temporary users. Terraform asks for confirmation locally. The original workload cluster has a separate lifecycle. Its `make down` is unrelated to this procedure.
