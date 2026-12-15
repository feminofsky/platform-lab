# ADR-0004 — Enforce network policy with Cilium and Hubble

**Date** 2026-12-15

**Status** Accepted on merge

## Context

The lab needs Kubernetes NetworkPolicy to be enforced, and a way to see
whether a flow was forwarded or dropped. Current kind can enforce
NetworkPolicy with kindnet, but kindnet has no flow record and is not a CNI
an Oracle Kubernetes Engine cluster would run. [ADR-0002](platform/0002-kind-is-the-local-twin-of-oke.md)
keeps kind-specific settings out of shared workload templates.

## Decision

Disable kind's default CNI and install Cilium 1.20.5 from
`oci://quay.io/cilium/charts/cilium` before waiting for nodes. Enable Hubble
in the agent, plus Hubble relay and Hubble UI. Enforce portable rules
through the Kubernetes NetworkPolicy API. Leave kube-proxy in place.

Keep the local values in [platform/cilium/values.yaml](../../platform/cilium/values.yaml)
and the install in the cluster bootstrap script. Do not manage the Cilium
installation with Argo CD: the nodes are not Ready until the CNI is up. Do
manage CiliumNetworkPolicy and CiliumClusterwideNetworkPolicy with Argo CD,
from [policies/cilium/](../../policies/cilium/), the same way Kyverno policies
are managed. Workload charts do not contain those rules. The HTTP check
fixture stays in [tests/cilium/](../../tests/cilium/) because its namespaces
exist only while that check runs. Run one operator replica on this 8 GiB lab.

## Alternatives

kindnet would enforce NetworkPolicy and skip the extra install, without
flow visibility or a CNI that can move to OKE. Replacing kube-proxy as well
follows a separate kind guide that needs distinct cgroup namespaces and an
explicit API address. Colima does not reliably provide that, and policy
enforcement does not require it. Calico would enforce policy without Hubble.

## Consequences

Changing this setting replaces the kind cluster. `make up` pulls the Cilium
images and installs them before the node wait. A later plan does not recreate
the cluster. Workload charts must not mention Cilium, kind, or localhost.

OKE does not receive this install. A cloud cluster needs its own values,
including operator replica count, and that work is still pending. Revisit
kube-proxy replacement only if a later exercise needs socket load-balancing
and the host can give each kind node its own cgroup namespace.
