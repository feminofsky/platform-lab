# Runtime detection and containment drill

This is a kind exercise for a trusted lab administrator. It requires the dedicated Docker VM, a Linux kernel with BTF and BPF support, and the platform lab's local kubeconfig. Only the dashboard, rules and metrics reader are reconciled by Argo CD. Installation of the node sensors and control-plane audit settings requires explicit opt-in.

## Fresh cluster only

The kind provider replaces a cluster if its mounts or kubeadm settings change. Leave an existing lab alone. For a new lab set the following option before the first plan and retain it throughout its lifecycle. CI sets it only on its disposable runner.

```sh
export TF_VAR_runtime_audit=true
make plan
make up
make runtime-install
make argocd
make runtime-test
make grafana-ui
```

Use the normal bootstrap prerequisites in the README. Stop if a plan proposes unexpected replacement. The Tetragon chart is checksum-verified, with three multi-architecture image digests. Its mount init container needs privileged access and its node agent has powerful kernel capabilities. Only install on a dedicated lab. The chart runs in kube-system and leaves existing workload admission rules intact. Sensors cover the three workers. The control plane is excluded from process monitoring.

## Observe

Run `make runtime-watch` in a separate terminal and open [Grafana](http://127.0.0.1:3000/d/lab-sre). The bottom row distinguishes watch (0) from the most recent drill (1). Avoid running both simultaneously. Stop the watcher with Ctrl-C. It never quarantines workloads. It needs operator access to read Pod metadata and logs, execute Hubble queries on Cilium agents, read the audit file inside the control-plane container and write numeric samples into the telemetry Pod's scratch space. No new service account receives these permissions.

The collector samples every 30 seconds plus query time. It counts shell executions reported by Tetragon, distinct API exec requests, running Pods with no controlling owner, and outbound policy drops reported by Hubble. Watch covers hello, team-a, team-b, team-a-research and platform-tools. The running Pod count is instantaneous. Other signals cover a rolling two-minute window with caps of 1,000 exported events and 500 dropped flows per worker, and 5,000 recent API events. Do not sum overlapping samples. Short-lived Pods, missing attribution, BusyBox applet aliases, intentional diagnostic shells, rotation and rate limits can produce gaps or false positives.

## Triage

1. Check the sample age and mode first. Data older than two minutes is stale. A never-started collector or recreated telemetry Pod has no sample. Drill results are excluded from alerts.
2. For RuntimeFinding check the affected namespace, Pod owner chain, approved Git revision and recent operator actions. Compare worker event times and Pod UIDs with the local audit actor, request time and result. Review policy verdicts in Hubble. A routine rollout or authorised debugging session may explain the signal.
3. For RuntimeCollectorStale check the watcher, audit-enabled cluster configuration, daemon readiness and telemetry rollout. The local Alertmanager webhook sends no external messages.
4. For a suspected incident preserve relevant records privately and seek owner review before any intervention. A denied flow alone is not evidence of compromise. Revert unwanted deployed changes through Git.

The API server logs metadata for selected Pod access, workload and RBAC changes. The active file is /var/log/lab-audit/events.log in the control-plane container with 10 MiB rotation, two backups and a one-day age limit. Request URIs can include exec arguments. Never pass secrets there, publish the log or commit captures. Tetragon JSON exports include only the binary, Pod namespace, name and UID as process fields. Raw records stay local and ephemeral. Neither the watcher nor the dashboard is an immutable audit archive.

## Drill and recovery

`make runtime-test` must create a new runtime-drill namespace. It refuses to adopt an existing one. Two clients first reach a local HTTP fixture. A harmless Bash invocation triggers an eBPF event. Only the disposable candidate can be labelled after the script correlates a running, unmanaged Pod UID with a shell event and a successful audit exec on the same randomly named Pod. A JSON Patch tests the UID and case label at mutation time. The pre-created Cilium policy denies ingress and egress for that combination. The test requires a Hubble policy drop, continued control connectivity and a Prometheus sample. A drill sample records one verified example of each signal, not live totals.

Cleanup requests deletion of the owned namespace even after a failed check. Pod deadlines are seven minutes. If interrupted inspect the namespace ownership before removing a leftover fixture. Stop the watcher and use the lab teardown procedure when finished. Avoid removing a live Cilium or Tetragon installation by deleting shared CRDs.
