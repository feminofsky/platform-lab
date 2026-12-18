# Reliability and capacity in the local lab

After Argo CD syncs main, run these commands from the platform repository.

```sh
make sre-test
make grafana-ui
```

Open [Reliability and capacity](http://127.0.0.1:3000/d/lab-sre) while the second command runs. Stop the tunnel with Ctrl-C. Grafana has a local anonymous Viewer and no initial administrator. There is no Grafana Service or Ingress. Keep the tunnel on loopback. Anyone with Pod port-forward rights or local access can see the lab data.

## Follow one request

Every ten seconds Prometheus scrapes a synthetic client. The client calls the observer gateway, which checks the status and exact body of the hello Service. A timeout, incorrect body or gateway failure counts as a failed probe. Expand a synthetic log line in the dashboard and select **Trace**. The two spans represent the client and gateway. The BusyBox server itself emits no spans. Only synthetic events go to the OpenTelemetry Collector. The lab does not copy application stdout, request bodies, credentials or research data into Loki.

Prometheus records availability over the samples present in the last 24 hours. The lab objective is 99.9%, about 86.4 seconds of failure per complete day at steady cadence. Remaining budget is one minus the observed failure fraction divided by 0.001. A negative result means overspend. Missing scrapes are separate incidents. Treat a short window after startup, a gap or a restart as incomplete evidence.

## Hello unavailable

1. A continuous minute of failed checks raises HelloUnavailable. FastBudgetBurn fires after two minutes above 14.4 times the target failure rate in both the five-minute and one-hour windows.
2. Check the dashboard's scrape health, then follow the failed trace. A missing gateway span can mean the request never reached the gateway or its telemetry failed to arrive.
3. Check the Argo revision, endpoints and rollout. If hello is healthy, check the observer policy and DNS before changing the application.

```sh
export KUBECONFIG="$PWD/terraform/envs/local-kind/kubeconfig"
kubectl --context kind-platform-lab -n argocd get applications
kubectl --context kind-platform-lab -n hello get deployment,service,endpointslice
kubectl --context kind-platform-lab -n observability get pods,networkpolicies
```

4. Revert an offending change through a reviewed Git PR. Confirm successful probes and a resolved notification in the synthetic container logs. Record impact, times, affected revision and follow-up owner. A historical burn warning may outlast recovery.

## Monitoring gap

Check the seven scrape targets and the age of the last watchdog notification. Alertmanager groups by alert name and team. Its only receiver is a local webhook in the synthetic container. The Watchdog should fire continuously and repeat every five minutes. No external messages are sent. A total outage needs an independent monitor to detect it.

```sh
export KUBECONFIG="$PWD/terraform/envs/local-kind/kubeconfig"
kubectl --context kind-platform-lab -n observability logs deploy/telemetry -c synthetic --tail=20
kubectl --context kind-platform-lab -n observability logs deploy/telemetry -c otel --tail=20
kubectl --context kind-platform-lab -n observability logs deploy/observer --tail=20
make sre-test
```

If quota reads fail, inspect the named Role and binding in the affected namespace, team-quota status and the Cilium API rule. Avoid widening the observer permissions. If log and trace correlation fails, check both collector exporters and the backend readiness endpoints. The smoke test reads back the actual trace using the ID from Loki.

## Capacity and estimated cost

The observer reads only team-quota in team-a, team-a-research, team-b and platform-tools. The chart maps each namespace to its owner. CPU and memory panels show the requests charged against quota. Set both positive hourly rates in Grafana to estimate GBP per hour by team. Zero defaults leave the cost graph empty. This is a reservation estimate excluding control plane, unused node capacity, network and storage. Verify all quota reads before interpreting partial totals.

For an additional namespace, review its owner in platform/observability/values.yaml, the explicit grant list in platform/quota-readers/values.yaml, the quota-readers project destinations and the smoke-test inventory together. Expiring namespaces are excluded by default. No cluster-wide reader is granted.

## Operating limits and rollback

Argo CD deploys two local Helm charts. The telemetry Pod shares a loopback network between backends and has no Kubernetes token. The observer has a separate identity. Network policies allow DNS, the synthetic path, collection and the observer's Kubernetes API connection. Each container has bounded scratch space. The layout trades high availability and durable storage for a small lab footprint. Recreating telemetry resets history, including alert state. Do not expose the stack publicly or use it for production evidence.

To remove the feature, revert the monitoring PR through Git. Check the child applications and grants are gone and the observability namespace has been pruned. Review any data needed before removal. Existing team namespaces and their quotas belong to the platform and stay in place.
