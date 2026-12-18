#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
export KUBECONFIG="$PWD/terraform/envs/local-kind/kubeconfig"
k=(kubectl --context kind-platform-lab)
obs=("${k[@]}" -n observability)
case ${1:-test} in
  ui) exec "${obs[@]}" port-forward --address 127.0.0.1 deployment/telemetry 3000:3000 ;;
  test) ;;
  *) exit 2 ;;
esac
for app in quota-readers observability; do
  if [[ -n ${EXPECTED_REVISION:-} ]]; then
    "${k[@]}" -n argocd wait "application/$app" --for=jsonpath='{.status.sync.revision}'="$EXPECTED_REVISION" --timeout=180s
  fi
  "${k[@]}" -n argocd wait "application/$app" --for=jsonpath='{.status.sync.status}'=Synced --timeout=180s
done
for deploy in observer telemetry; do
  "${obs[@]}" rollout status "deployment/$deploy" --timeout=300s
done
who=system:serviceaccount:observability:observer
auth() { "${k[@]}" auth can-i --as="$who" "$@"; }
auth get resourcequotas/team-quota -n team-a
for check in 'get secrets' 'list resourcequotas' 'get resourcequotas/other' 'get pods'; do
  read -r verb resource <<< "$check"
  [[ $(auth "$verb" "$resource" -n team-a) == no ]]
done
[[ $(auth get resourcequotas/team-quota -n kube-system) == no ]]
"${obs[@]}" exec -i deploy/telemetry -c synthetic -- python3 -u - < tests/observability/verify.py
