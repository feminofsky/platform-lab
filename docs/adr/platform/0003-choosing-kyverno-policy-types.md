# ADR-0003 — Choosing between ClusterPolicy and ValidatingPolicy

**Series** Platform decisions · **Date** 2026-12-15 · **Status** Superseded by [platform ADR-0004](0004-cel-first.md)

## Context

Pod admission has two separate jobs. It can supply missing settings and
it can decide whether the resulting object meets a rule. The lab pins
Kyverno 1.19.2 to learn both the legacy and CEL policy APIs. Kyverno 1.20
stops executing legacy ClusterPolicies. This decision applies to the lab
during migration.

## Decision

Use `policies.kyverno.io/v1` **ValidatingPolicy** for new validation.
Use **ClusterPolicy** for maintaining existing rules on this pin and for
the strategic merge exercise. For new long-lived mutation rules use
`MutatingPolicy`. Migrate remaining legacy rules before upgrading Kyverno.

| Question | ClusterPolicy | ValidatingPolicy |
| --- | --- | --- |
| How is the rule written? | A named rule matches resources and uses patterns, conditions or patches. | Resource rules select objects and CEL expressions return a Boolean. |
| How do we check ownership? | Both label values must match `?*`, at least one character. | Guard the labels map, then check membership and a non-empty value for each key. |
| How do we report violations? | `validate.failureAction: Audit` | `validationActions: [Audit]` |
| How would we block? | `failureAction: Enforce` | `validationActions: [Deny]` |
| Can it add a missing label? | Yes, a mutate rule can use an add-if-absent anchor. | No. It only checks the object it receives. |

The [mutator](../../../policies/kyverno/default-pod-settings.yaml) runs on
Pod creation. It adds missing labels, Pod seccomp and container requests.
Explicit values survive. Limits remain the workload owner's decision.
The [CEL validator](../../../policies/kyverno/require-ownership-cel.yaml)
checks the resulting Pod on create, update and background scans. An
omitted label gets a default on create. An explicitly empty label or a
label removed later produces an Audit finding. Existing Pods receive no
retroactive defaults.

The lab uses `platform` and `lab` as fallback values. They cannot establish
real ownership or authorise access. Before multi-tenant rollout, derive
these from trusted namespace metadata or require explicit team attribution.
A default seccomp profile also leaves explicit overrides possible. Use
separate validation for required security boundaries.

## Alternatives

Keeping both ownership validators active would double report counts.
Keep the [original rule](https://github.com/feminofsky/platform-lab/blob/4f90397ecfd2538693e3e30d5468eba2125f5fbe/tests/ownership/clusterpolicy.yaml)
in test fixtures only. Using CEL validation alone would leave missing
fields unfilled. Continuing with only legacy rules would block upgrades.

## Consequences and verification

Run `kyverno test tests/ownership` on the pinned CLI. Both validators must
pass complete labels and fail absent, missing or empty labels on the same
raw Pods. Run `make policy-test` on kind to check actual admission, explicit
overrides, updates and PolicyReports. An Audit pass after mutation cannot
prove that the author supplied the values. Check raw manifests in CI when
that distinction matters.

Review this decision when changing Kyverno versions or introducing tenant
billing. Repeat admission tests on OKE before claiming parity per
[ADR-0002](0002-kind-is-the-local-twin-of-oke.md).

## References

- [Kyverno ValidatingPolicy](https://kyverno.io/docs/policy-types/validating-policy/)
- [Migration to CEL](https://kyverno.io/docs/guides/migration-to-cel/)
- [Upgrade guidance](https://kyverno.io/docs/installation/upgrading/)
