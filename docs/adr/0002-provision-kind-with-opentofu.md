# ADR-0002 — Provision the local kind cluster with OpenTofu

**Date** 2026-12-14

**Status** Superseded by [ADR-0003](0003-four-node-terraform-lab.md)

## Context

The lab needs the same disposable Kubernetes topology on a Mac and on a
Linux CI runner. We want to review changes to that topology in a pull request
and give one tool responsibility for creating and removing the cluster.

## Decision

Use OpenTofu with the [tehcyx/kind provider](https://registry.terraform.io/providers/tehcyx/kind/0.13.0/docs)
to manage one local cluster named `platform-lab`. Pin the provider and node
image. Start with one control plane and one worker so we can observe scheduling
on a separate node within the 8 GiB Colima budget. This lab does not model
control-plane high availability.

Keep the cluster lifecycle in `infra/kind/`. Application releases and GitOps
configuration stay outside this state. Use a dedicated kubeconfig and review
the plan before accepting changes.

## Alternatives

- The kind CLI and a YAML file have fewer dependencies. We would need to
  design our own workflow to preview replacement and track ownership.
- A desktop-managed cluster is convenient on a Mac. Its lifecycle would
  differ from the one we need on a disposable Linux runner.

## Consequences

The provider creates and deletes clusters. A topology or image change can
replace the entire cluster and lose its data. Keep the local state, backups
and kubeconfig private because they contain credentials. Never manage the
same cluster from a second state file or checkout.

Revisit this choice if the provider falls behind required Kubernetes versions,
the nodes exceed the laptop memory budget or we need persistent workloads.
