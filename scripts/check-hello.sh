#!/usr/bin/env bash
# Observe the controller and workload. Never ask Argo to refresh or sync.
set -euo pipefail
cd "$(dirname "$0")/.."
export KUBECONFIG="$PWD/terraform/envs/local-kind/kubeconfig"
k=(kubectl --context kind-platform-lab)
expected=${1:?Supply a replica count}
revision=${2:-}
[[ $expected =~ ^[1-9][0-9]*$ ]] || exit 2
deadline=$((SECONDS + ${HELLO_TIMEOUT:-300}))
previous=""
while (( SECONDS < deadline )); do
  app=$("${k[@]}" -n argocd get application hello -o jsonpath='{.status.sync.revision} {.status.sync.status} {.status.health.status}')
  read -r sha sync health <<<"$app"
  replicas=$("${k[@]}" -n hello get deployment hello -o jsonpath='{.spec.replicas}/{.status.updatedReplicas}/{.status.readyReplicas}/{.status.availableReplicas}')
  if [[ "$previous" != "$app $replicas" ]]; then
    echo "$(date -u +%FT%TZ) hello $app desired/updated/ready/available=$replicas"
    previous="$app $replicas"
  fi
  if [[ $sync == Synced && $health == Healthy && $replicas == "$expected/$expected/$expected/$expected" &&
        -n $sha && ( -z $revision || $revision == "$sha" ) ]]; then
    "${k[@]}" -n hello rollout status deployment/hello --timeout=60s
    "${k[@]}" get --raw /api/v1/namespaces/hello/services/http:hello:http/proxy/ | grep -Fx 'Hello from platform-lab!'
    exit 0
  fi
  sleep 5
done
echo "Timed out waiting for $expected healthy replicas at ${revision:-the tracked revision}" >&2
exit 1
