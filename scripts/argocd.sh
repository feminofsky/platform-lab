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
    exec "${server[@]}" port-forward --address 127.0.0.1 svc/argocd-server 8080:443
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
"${k[@]}" apply -f gitops/bootstrap/project.yaml
manifest=gitops/bootstrap/hello.yaml
# PR previews use an immutable revision. Normal lab installs always follow main.
if [[ -n ${HELLO_PREVIEW_SHA:-} ]]; then
  [[ $HELLO_PREVIEW_SHA =~ ^[0-9a-f]{40}$ ]] || exit 2
  sed "s/targetRevision: main/targetRevision: $HELLO_PREVIEW_SHA/" "$manifest" >"$tmp/hello.yaml"
  manifest="$tmp/hello.yaml"
fi
"${cli[@]}" app create --file "$manifest" --upsert
"${cli[@]}" app wait hello --health --sync --timeout 300
"${k[@]}" -n hello rollout status deployment/hello --timeout=180s
"${k[@]}" -n hello get deployment hello
