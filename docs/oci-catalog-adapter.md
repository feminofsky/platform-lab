# OCI Terraform catalog adapter — Object Storage pilot

This is an execution adapter for the OpenRiti object-storage-standard intent, not activation of OCI access. The public Platform Lab validates the real OCI provider resource with mock tests. No cloud runner, credentials, API requests, resources or costs are introduced by the public PR.

## Ownership and approval path

1. OpenRiti request-infrastructure records a local OCI intent after its lab Git approval.
2. A trusted operator reads the immutable receipt and previews the handoff (no write or dispatch):

   ```sh
   export KUBECONFIG="$PWD/terraform/envs/local-management/kubeconfig"
   kubectl --context kind-platform-management -n lab-infrastructure get cm lab-bucket -o json |
     python3 scripts/oci_catalog.py intent
   ```

3. In a separately controlled **private** execution repository, the platform team reviews the actual requester, purpose, data classification, retention, tenancy/compartment, access requirements, current OCI regional pricing and projected versioning/requests/egress costs. An approved entry in private-catalog/approved.json is separate from the public lab approval. The sample file has **no approved requests**.
4. Run the private pipeline with the exact reviewed request ID; plan-only is the default. The apply option still needs the protected apply environment's approval.
5. The plan job reads the actual OCI resource/state and publishes only its action and a digest. The apply job replans at the same reviewed repository commit, rejects drift and changes in the complete resource-change digest, applies that saved plan, and refreshes to verify no change. A no-op is valid. A failure after apply does not imply the bucket was not created: investigate state privately.

The first offering is a private, versioned, Standard-tier bucket, encrypted with a separately approved Vault key, with fixed team/cost-centre/request tags and prevent_destroy. No public access, preauthenticated requests, object copies, workload IAM grants, compute or network resources are created. NoPublicAccess blocks anonymous access; it does not itself make the regional API endpoint private. Configure private access/service gateway and IAM separately for consumers.

## Private pipeline onboarding (not activated)

Copy the module, root, script and [template](../examples/oci-catalog/private-pipeline.yml) into a controlled private execution repository from a reviewed commit. Place the template under .github/workflows there. Do **not** attach self-hosted OCI runners to the public repository. GitHub-hosted public validation has no cloud identity.

- Use one ephemeral runner pool for plan, one for apply, both private OCI instances with different dynamic groups and tightly scoped instance principal policies. Use protected main and restrict runner groups to trusted execution workflows; no jobs on untrusted pull requests. Preinstall Terraform 1.17.3, Python and jq from reviewed sources. Require manual reviewer approval for oci-catalog-apply, prevent self-review, disallow administrative bypass and restrict deployments to main. Enable OCI_CATALOG_EXECUTION_ENABLED only after these checks; plan and apply are disabled until then.
- Use a separate pre-provisioned private, encrypted, versioned state bucket. Terraform's native OCI backend uses a deterministic per-request key and an object lock. Restrict the state object/lock permissions to that state bucket, segregated from workload resources. The plan identity needs backend lock/object permissions but only read access to the target bucket; apply identity may create/read the scoped workload bucket, with no bucket delete, public access changes, IAM policy creation or arbitrary object access. Have OCI security review exact dynamic-group policies and tenancy Security Zones; do not bind broad tenancy-admin permissions. OCI Object Storage service must be authorized to use the approved KMS key; confirm key region and permissions independently.
- Generate and review the **root** provider lock in a trusted dependency-update pipeline, using the exact OCI provider version declared in main.tf. Commit it in the private repository; actual execution requires -lockfile=readonly and refuses a missing lock. Public mock validation may generate an ephemeral lock because no provider could be downloaded locally. Do not commit state, plans, private credentials or unredacted results.
- Commit private-catalog/approved.json through protected PRs using [the empty example](../examples/oci-catalog/approved.example.json) as a schema. Replace placeholders with the real reviewed environment. Approved entries are keyed by the exact request ID and have profile, estimated_monthly_gbp, approved_monthly_gbp, review_ref. Both GBP values are strings representing the operator's reviewed estimate and ceiling (not live pricing). The adapter rejects missing approval, mismatched profile, estimates above the ceiling and more than five approved entries. This limits the inventory and is not an OCI service quota or spending cap. OCI budgets, alerts, policies, service quotas and actual versioned storage/request usage remain independent controls.

Example private entry (illustrative values, not an OCI quote):

```json
{
  "example-compute-data": {
    "profile": "object-storage-standard",
    "estimated_monthly_gbp": "5.00",
    "approved_monthly_gbp": "10.00",
    "review_ref": "TICKET-123"
  }
}
```

The public CI validates code and schema only, and never executes the private template. Full integration is pending private repo, runner identities, policy review, provider lock, KMS and state bucket provisioning and an explicitly authorised OCI sandbox plan. The portal currently shows intent only; do not display provisioned until a private execution receipt has been verified and safely connected to the portal. Compute/GPU, database, networking, DNS and Vault IAM adapters are subsequent offerings.
