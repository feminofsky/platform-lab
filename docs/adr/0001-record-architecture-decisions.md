# ADR-0001 — Record architecture decisions

**Date** 2026-12-14

**Status** Accepted on merge

## Context

A pull request shows what changed. Months later, someone rebuilding the lab
also needs to know why we made a choice and which constraints still apply.
For example, an admission policy can affect every workload on the cluster.
Its rationale should be easy to find alongside the code.

## Decision

Keep short Markdown architecture decision records (ADRs) in `docs/adr/`.
Write one when a change affects a platform boundary, a security policy, an
operational commitment or a choice that would be costly to reverse.
Routine fixes and dependency updates only need a PR description.

1. Use the next four-digit number and a short title, such as
   `0002-choose-a-cluster-runtime.md`. Never reuse a number.
2. Include the date, status, context, decision, alternatives and consequences.
   Explain what would make us reconsider the choice.
3. Propose the record in a pull request to `main`, before or alongside the
   implementation. Mark it **Accepted on merge**. Only merged records count
   as accepted. All changes to `main`, including documentation, go through PRs.
4. To reverse a decision, add a new ADR that links to the old one. Update the
   old status to **Superseded by** with a link back. Preserve its reasoning.

## Alternatives

PR descriptions alone scatter the history across individual changes. A
separate wiki would require readers to match notes to a particular Git revision.

## Consequences

Each checkout carries the reasoning for its version of the platform.
Contributors must maintain the links and resolve numbering conflicts before
merging. If finding decisions becomes difficult, add an index by topic.
