#!/usr/bin/env bash
set -euo pipefail
umask 077
cd "$(dirname "$0")/.."
export KUBECONFIG="$PWD/terraform/envs/local-kind/kubeconfig"
tf=(terraform -chdir=terraform/envs/local-argocd)
k=(kubectl --context kind-platform-lab)
server=("${k[@]}" -n argocd)

init() {
  "${tf[@]}" init -input=false -lockfile=readonly
  "${tf[@]}" validate
}

case "${1:-}" in
  ui)
    exec "${server[@]}" port-forward --address 127.0.0.1 svc/argocd-server 9090:443
    ;;
  destroy)
    if [[ -f terraform/envs/local-argocd/terraform.tfstate ]]; then
      init
      "${tf[@]}" destroy
    fi
    exit 0
    ;;
  validate) init; exit 0 ;;
  install) ;;
  *) echo 'Expected install, ui, validate or destroy' >&2; exit 2 ;;
esac

command -v argocd >/dev/null || { echo 'Install the Argo CD CLI first.' >&2; exit 1; }
"${k[@]}" get nodes >/dev/null
bash scripts/cluster.sh trust
init
if [[ -f terraform/envs/local-argocd/terraform.tfstate ]]; then
  "${tf[@]}" apply
else
  "${tf[@]}" apply -auto-approve
fi
"${server[@]}" rollout status deployment/argocd-server --timeout=180s
[[ $("${server[@]}" get svc argocd-server -o jsonpath='{.spec.type}') == ClusterIP ]]
[[ -z $("${server[@]}" get ingress -o name) ]]

# A temporary port and config keep the automation separate from interactive sessions.
tmp=$(mktemp -d)
cleanup() {
  if [[ -n ${pid:-} ]]; then
    kill "$pid" 2>/dev/null || true
    wait "$pid" 2>/dev/null || true
  fi
  rm -rf "$tmp"
}
trap cleanup EXIT
"${server[@]}" port-forward --address 127.0.0.1 svc/argocd-server :443 >"$tmp/forward" 2>&1 &
pid=$!
for i in {1..60}; do
  port=$(sed -n 's/^Forwarding from 127\.0\.0\.1:\([0-9]*\) .*/\1/p' "$tmp/forward")
  if [[ -n $port ]] && curl --noproxy '*' -kfsS --max-time 3 "https://127.0.0.1:$port/healthz" >/dev/null; then break; fi
  if ! kill -0 "$pid" 2>/dev/null; then cat "$tmp/forward" >&2; exit 1; fi
  sleep 1
done
kill -0 "$pid"
[[ -n $port ]] || { echo 'Port forwarding failed' >&2; exit 1; }
cli=(argocd --config "$tmp/config")
# Pass the generated lab password on stdin, never in arguments or logs.
"${server[@]}" get secret argocd-initial-admin-secret \
  -o go-template='{{.data.password | base64decode}}{{"\n"}}' |
  "${cli[@]}" login "127.0.0.1:$port" --username admin --insecure --skip-test-tls
"${cli[@]}" account get-user-info
# Seed only the root project and Application. The controller creates the children.
"${k[@]}" apply -f gitops/bootstrap/root-project.yaml
manifest=gitops/bootstrap/root-app.yaml
if [[ -n ${HELLO_PREVIEW_SHA:-} ]]; then
  [[ ${GITHUB_ACTIONS:-} == true && ${GITHUB_EVENT_NAME:-} == pull_request ]] || exit 2
  # Render Git children from the same PR commit as the root in disposable CI.
  [[ $HELLO_PREVIEW_SHA =~ ^[0-9a-f]{40}$ ]] || exit 2
  cat >"$tmp/preview.yaml" <<PATCH
spec:
  source:
    targetRevision: "$HELLO_PREVIEW_SHA"
    kustomize:
      patches:
        - target:
            group: argoproj.io
            kind: Application
            labelSelector: platform-lab.dev/source=git
          patch: |-
            - op: replace
              path: /spec/source/targetRevision
              value: "$HELLO_PREVIEW_SHA"
PATCH
  "${k[@]}" patch --local -f "$manifest" --type=merge --patch-file="$tmp/preview.yaml" -o yaml >"$tmp/root.yaml"
  manifest="$tmp/root.yaml"
fi
"${cli[@]}" app create --file "$manifest" --upsert
# A healthy status from the previous revision can survive an upsert.
if [[ -n ${HELLO_PREVIEW_SHA:-} ]]; then
  "${server[@]}" wait --for=jsonpath='{.status.sync.revision}'="$HELLO_PREVIEW_SHA" application/root --timeout=300s
fi
# Health can look green between waves. First require a completed root sync.
"${server[@]}" wait --for=jsonpath='{.status.operationState.phase}'=Succeeded application/root --timeout=300s
"${server[@]}" wait --for=jsonpath='{.status.health.status}'=Healthy application/root --timeout=300s
"${cli[@]}" app wait root --health --sync --timeout 300
for app in kyverno kyverno-policies cilium-policies hello; do
  "${cli[@]}" app wait "$app" --health --sync --timeout 300
done
"${k[@]}" wait --for=jsonpath='{.status.conditionStatus.ready}'=true \
  validatingpolicies.policies.kyverno.io/no-privileged \
  validatingpolicies.policies.kyverno.io/no-latest \
  validatingpolicies.policies.kyverno.io/no-privileged-debug \
  validatingpolicies.policies.kyverno.io/no-latest-debug \
  validatingpolicies.policies.kyverno.io/require-resources \
  validatingpolicies.policies.kyverno.io/require-ownership-cel \
  generatingpolicies.policies.kyverno.io/team-baseline \
  mutatingpolicies.policies.kyverno.io/default-pod-settings --timeout=120s
"${k[@]}" wait --for=jsonpath='{.status.conditionStatus.ready}'=true imagevalidatingpolicies.policies.kyverno.io/local-image-signatures --timeout=120s
namespaces=$(python3 -c 'import yaml; print(" ".join(o["metadata"]["name"] for o in yaml.safe_load_all(open("gitops/apps/team-namespaces.yaml"))))')
for ns in $namespaces; do
  for obj in networkpolicy/default-deny networkpolicy/allow-dns resourcequota/team-quota limitrange/team-defaults rolebinding/team-developers; do
    "${k[@]}" -n "$ns" wait --for=create "$obj" --timeout=120s
  done
done
"${k[@]}" -n hello rollout status deployment/hello --timeout=180s
"${k[@]}" -n hello get deployment hello
python3 -u scripts/check-catalog.py
