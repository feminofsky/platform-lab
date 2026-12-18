# Third-party image intake

Use the [catalog](../supply-chain/catalog.json) to review each Linux child manifest before a team runs it. Start with Wolfi Base. The AMD64 and ARM64 builds have separate digests, scan results and signatures.

## Run the lab

Install Trivy, crane and Cosign alongside the [lab prerequisites](../README.md). CI pins the binaries by checksum. On macOS use the lab Colima profile and make sure Docker Desktop is not forwarding port 5001. Unset any `TRIVY_*` overrides.

```sh
make vendor-scan
# On a fresh lab, establish the registry, signing key and Argo CD trust first.
make up
make smoke
make argocd
make vendor-promote
make vendor-test
```

The scan needs no cluster. Promotion repeats the scans for both architectures before copying anything. It checks the registry address and public key against Kyverno's trust configuration. Enter the lab key passphrase when prompted. Each copy gets a retention tag, but the deployment reference uses the verified digest. For example, the initial AMD64 reference is

```text
localhost:5001/platform-lab/vendor/wolfi-base@sha256:f40f55d3d0d1173e24e20d01edc257837358924597926ee04ddf56c809c30fab
```

Use the reference printed by promotion for your worker architecture. Keep lab registry addresses out of shared charts. The lab uses a single architecture per cluster.

The test creates a temporary restricted team namespace, starts a non-root Pod, checks its admitted digest and deletes the namespace. It expects Kyverno to reject direct imports through normal, init and ephemeral containers. Disposable CI also signs a copy with no attestations and checks the evidence denial separately in the default namespace.

## Review a new pin

1. Inspect the upstream index with `crane manifest cgr.dev/chainguard/wolfi-base:latest`. Select the Linux child digests, excluding attestation manifests. Use tags only for discovery. Independently review the publisher and digest before approval.
2. Update the catalog. The importer accepts named public Chainguard images with Wolfi package data. Run `python3 scripts/intake.py render`, review the policy diff and run `make vendor-scan`.
3. Open a PR. Check both architecture jobs and the disposable cluster admission tests. Keep old workload pins in mind when retiring an image. Removing a pin blocks new Pods including replacement replicas after Argo CD sync.
4. After review, promote into each lab that needs the new image and check admission before rolling workloads. The PR registry and signing key disappear with the runner.

Trivy must recognise the exact source, platform and supported OS, list OS packages and use a vulnerability database updated within 48 hours. The gate rejects unknown severity, HIGH and CRITICAL findings, including unfixed issues. LOW and MEDIUM findings do not block. The importer signs a CycloneDX inventory, a receipt and the image with the lab Cosign key. It verifies the returned predicates and subject digest. The receipt records the source, target, architecture, exceptions, approval time, Trivy version, database update and hashes of the catalog and inventory.

## Handle findings

The read-only workflow runs on relevant PRs, manually and daily at 05:23 UTC on the default branch. Successful jobs retain unsigned scan receipts and inventories for seven days. A failed scan blocks that promotion. It does not revoke an old signature or evict running Pods. On a new finding, review the failing digest, replace or remove it in Git, confirm policy sync, then roll or contain affected workloads. Revert only to a pin that still passes the gate.

The default exception list is empty. A HIGH exception requires a reviewed entry with `digest`, `package`, `version`, `cve`, `ticket`, `owner`, `reason`, `issued` and `expires`. Use UTC calendar dates in YYYY-MM-DD format. Approval lasts up to 14 days, ending at midnight at the start of the expiry date. The rendered team policy stops admitting that digest at the earliest expiry. Renewals require review and a new render. Expired, future, unused or duplicate exceptions fail checks. CRITICAL findings cannot be waived.

## Trust boundary

- Team namespaces carry the `platform/team` label. Their Pod allowlist retains one pinned public BusyBox digest for the existing starter, DNS hooks and probes. It also permits the signed lab smoke image and verified first-party GHCR releases. Infrastructure namespaces keep their existing sources.
- The vendor evidence policy applies across namespaces to the lab vendor path. It requires the lab signature, signed inventory and signed approval for the target. This proves lab intake only. Upstream authorship and build provenance require independent verification.
- The registry uses HTTP on the local loopback port and kind network without authentication. Signing uses a local key without a transparency log. Do not expose this registry or reuse the lab key in a shared environment.
