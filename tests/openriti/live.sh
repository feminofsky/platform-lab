#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/../.."
export KUBECONFIG="$PWD/terraform/envs/local-management/kubeconfig"
k=(kubectl --context kind-platform-management)
"${k[@]}" -n openchoreo-control-plane rollout status deploy/backstage --timeout=120s
"${k[@]}" -n openchoreo-control-plane port-forward --address 127.0.0.1 svc/backstage 7007:7007 &
pid=$!
trap 'kill "$pid" 2>/dev/null || true' EXIT
curl -fsS --retry 8 --retry-all-errors http://127.0.0.1:7007/ -o /dev/null
request() {
  local run
  run=$("${k[@]}" -n default create -f - -o name <<YAML
apiVersion: openchoreo.dev/v1alpha1
kind: WorkflowRun
metadata:
  generateName: smoke-
spec:
  workflow:
    kind: ClusterWorkflow
    name: request-scratch
    parameters:
      claim: $1
      size: 1Gi
YAML
)
  "${k[@]}" -n default wait --for=condition=WorkflowCompleted "$run" --timeout=300s
  "${k[@]}" -n default wait --for=condition=WorkflowSucceeded "$run" --timeout=5s
}
probe=unapproved-$RANDOM
request "$probe"
[[ -z $("${k[@]}" -n lab-storage get pvc "$probe" --ignore-not-found -o name) ]]
request payments-scratch
uid=$("${k[@]}" -n lab-storage get pvc payments-scratch -o jsonpath='{.metadata.uid}')
[[ -n $uid ]]
request payments-scratch
[[ $uid == "$("${k[@]}" -n lab-storage get pvc payments-scratch -o jsonpath='{.metadata.uid}')" ]]
echo 'Unapproved request stayed plan-only. Approved request created one stable claim.'
