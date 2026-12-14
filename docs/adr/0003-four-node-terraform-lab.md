# ADR-0003 — Provision four kind nodes with Terraform

**Date** 2026-12-14

**Status** Accepted on merge

**Supersedes** [ADR-0002](0002-provision-kind-with-opentofu.md)

## Context

The scheduling exercises require two ordinary workers and a third worker
that simulates a GPU node. The lab now uses the Terraform CLI for both
local development and CI. The previous OpenTofu root managed two nodes.

## Decision

Keep the pinned kind provider and Kubernetes image. Define one control plane
and three workers in a reusable module. The local root owns the Terraform
state and publishes only the kubeconfig path. Set the third worker's
`accelerator=sim-gpu` label through its kubeadm join configuration so it
registers with the label every time the cluster is created.

Leave the worker available for ordinary workloads. The day 17 exercise
will introduce a taint and tolerations.

## Alternatives

A separate `kubectl label` step would leave a window where the node is
registered without its label. Retaining two workers would reduce memory
use but would leave only one ordinary worker for placement exercises.

## Consequences

Each worker runs as a container and consumes part of the local VM budget.
The label enables placement experiments without providing GPU hardware or
device resources. Changes to this topology may replace the whole cluster.

Retire the old cluster with its original checkout and state before switching.
Keep the new state and kubeconfig local. Revisit the design when exercises
require real GPU resources or the local machine cannot support four nodes.
