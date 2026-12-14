# ADR-0002 — kind is the local twin of OKE

**Series** Platform decisions · **Date** 2026-12-14 · **Status** Accepted on merge

## Context

Developers need short feedback cycles on a laptop. A local test can pass
while a deployment on Oracle Kubernetes Engine (OKE) fails because it assumed
a particular registry, storage class, node name or cloud identity.

## Decision

Every platform capability must work on both kind and OKE. Keep one versioned
workload chart, one application image and the same behavioural tests. Supply
environment-specific values and infrastructure separately. A change that
only works on one target is incomplete.

| Capability | kind | OKE | Shared result |
| --- | --- | --- | --- |
| Image pull | Loopback registry and containerd mapping | Approved registry such as OCIR with configured pull access | The Pod runs the intended image by digest |
| Scheduling | Labelled worker in the lab | A node pool with the appropriate labels and resources | The workload lands on an eligible node |
| Storage | Local test provisioner | Approved CSI storage class | A claim binds and data survives a Pod restart |
| Identity | Test credentials or a local substitute | Workload identity and scoped OCI access | Authorised operations succeed and unauthorised ones fail |

Keep Docker network names, localhost ports, OCI identifiers and credentials
out of shared workload templates. Pin providers, chart versions and image
digests. Review upgrades in a PR with the applicable lock files.

## Verification

1. Run the kind smoke test on each relevant pull request. Capture the image
   digest, Pod result and application output.
2. Publish or copy the same compatible image to an approved registry for
   OKE. Render the same chart with the target repository and digest. Run it
   in a disposable namespace and verify the same output and exit status.
3. Record both results before claiming parity. If OKE is unavailable, mark
   that check pending. Exercise cloud-specific behaviour on OKE itself.

The first smoke test expects a completed Pod whose log reads
`platform-lab registry pull succeeded`. A simulated GPU label tests placement
only. It cannot demonstrate accelerator availability or performance.

## Alternatives

Cloud-only development adds provisioning time and cost to each iteration.
Separate application charts for the two targets make configuration drift
harder to detect.

## Consequences

The platform team owns the environment-specific integrations and maintains
two test targets. A green local run alone cannot establish cloud readiness.
Revisit this decision if a required managed service has no useful local
substitute or the two targets need incompatible Kubernetes APIs.
