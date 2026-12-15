# ADR-0004 — Use CEL for Kyverno policies

**Series** Platform decisions · **Date** 2026-12-15 · **Status** Accepted on merge

Supersedes [platform ADR-0003](0003-choosing-kyverno-policy-types.md).

## Context

The comparison exercise demonstrated equivalent ownership decisions.
Kyverno deprecated the legacy engine in 1.19 and stopped executing its
rules in 1.20. An old object can still exist without protecting a Pod.

## Decision

Use `policies.kyverno.io/v1` for Kyverno policies. Express admission checks
as ValidatingPolicy and creation defaults as MutatingPolicy. Use
GeneratingPolicy for derived resources and ImageValidatingPolicy for
image verification when needed. Keep privileged containers on Deny and
the three other checks on Audit. Defaulting must preserve explicit values,
container order, namespace exclusions and workload-defined limits.

## Rollout and rollback

1. While still on 1.19.2, run the same admission scenarios on the old
   revision and the CEL revision. Require the custom privilege denial,
   matching audit findings and the same defaults and overrides.
2. Let Argo CD prune the old objects after syncing their replacements.
   Confirm CEL readiness, PolicyReport sources and zero legacy policies
   before the controller upgrade. A cluster that missed this stage must
   sync the migration revision first.
3. Upgrade the pinned chart and CLI in a second PR. Keep the Helm legacy
   check enabled. Restrict the policy project to the deployed CEL kinds.
   Test the upgrade and a clean bootstrap separately.
4. For an upgrade regression, roll the chart and CLI back to the previous
   pin through Git, retaining CEL policies. Verify the CRDs and admission
   results. Never rely on a legacy policy for enforcement on 1.20.

## Alternatives

Keeping the deprecated controller would postpone upgrades. Running both
engines permanently would duplicate reports and leave control ownership
unclear. A direct chart upgrade would risk losing enforcement.

## Consequences

CI rejects deprecated policy manifests and checks both CEL evaluation and
live admission. Keep the old examples in Git history. Repeat on OKE before
claiming cloud parity. Revisit on an API change or a change in admission
requirements.

See [migration guidance](https://kyverno.io/docs/guides/migration-to-cel/)
and [upgrade guidance](https://kyverno.io/docs/installation/upgrading/).
