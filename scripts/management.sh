#!/usr/bin/env bash
# Separate management state, context and registry-free bootstrap.
set -euo pipefail
umask 077
cd "$(dirname "$0")/.."
root=$PWD
infra=$root/terraform/envs/local-management
export KUBECONFIG="$infra/kubeconfig"
ctx=kind-platform-management
k=(kubectl --context "$ctx")
cluster=(terraform -chdir="$infra")
bootstrap=(terraform -chdir="$root/terraform/envs/management-bootstrap")
case "${1:-}" in
  ui)
    "${k[@]}" -n thunder port-forward --address 127.0.0.1 svc/thunder-service 8090:8090 &
    pid=$!
    trap 'kill "$pid" 2>/dev/null || true' EXIT
    "${k[@]}" -n openchoreo-control-plane port-forward --address 127.0.0.1 svc/backstage 7007:7007
    exit ;;
  up|down) ;;
  *) exit 2 ;;
esac
export DOCKER_CONFIG="${DOCKER_CONFIG:-$HOME/.docker}"
export HOME="$infra/.lab-home"
mkdir -p "$HOME"
export DOCKER_CONTEXT=default
if [[ $(uname -s) == Darwin ]]; then export DOCKER_CONTEXT=colima-platform-lab; fi
unset DOCKER_HOST
[[ $(docker context inspect "$DOCKER_CONTEXT" --format '{{.Endpoints.docker.Host}}') == unix://* ]]
docker info >/dev/null
"${cluster[@]}" init -lockfile=readonly -input=false
"${bootstrap[@]}" init -lockfile=readonly -input=false
if [[ $1 == down ]]; then
  if [[ -s terraform/envs/management-bootstrap/terraform.tfstate ]]; then "${bootstrap[@]}" destroy; fi
  "${cluster[@]}" destroy
  exit
fi
ensure() {
  local options=()
  if [[ -z $("$@" state list 2>/dev/null || true) ]]; then options=(-auto-approve); fi
  "$@" apply "${options[@]}"
}
if [[ -z $("${cluster[@]}" state list 2>/dev/null || true) ]]; then
  [[ -z $(docker ps -aq --filter label=io.x-k8s.kind.cluster=platform-management) ]] || {
    echo 'Management cluster already exists outside this state.' >&2; exit 1; }
fi
ensure "${cluster[@]}"
[[ $("${k[@]}" get node platform-management-worker -o name) == node/platform-management-worker ]]
helm upgrade --install cilium oci://quay.io/cilium/charts/cilium --version 1.20.5 \
  --kube-context "$ctx" -n kube-system -f platform/cilium/values.yaml --set hubble.ui.enabled=false \
  --set hubble.relay.enabled=false --wait --timeout 8m
"${k[@]}" wait node --all --for=condition=Ready --timeout=180s
cpns=openchoreo-control-plane
wpns=openchoreo-workflow-plane
for ns in workflows-default workflows-infrastructure infrastructure thunder "$cpns" "$wpns"; do
  "${k[@]}" create ns "$ns" --dry-run=client -o yaml | "${k[@]}" apply -f -
done
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
curl -fsSL --retry 3 https://raw.githubusercontent.com/openchoreo/openchoreo/v1.3.5/install/k3d/common/values-thunder.yaml -o "$tmp/seed"
python3 scripts/management-seed.py "$tmp/seed"
ensure "${bootstrap[@]}"
a=("${k[@]}" -n argocd)
"${a[@]}" apply -f platform/openriti/project.yaml
revision=main
if [[ ${GITHUB_ACTIONS:-} == true ]]; then
  revision=${OPENRITI_REVISION:?}
  [[ $revision =~ ^[0-9a-f]{40}$ ]]
fi
sync_app() {
  sed "s/targetRevision: main/targetRevision: $revision/" "platform/openriti/$1.yaml" | "${a[@]}" apply -f -
}
wait_app() {
  "${a[@]}" wait --for=create "applications.argoproj.io/$1" --timeout=230s
  "${a[@]}" wait --for=jsonpath='{.status.sync.status}'=Synced "applications.argoproj.io/$1" --timeout=230s
  "${a[@]}" wait --for=jsonpath='{.status.health.status}'=Healthy "applications.argoproj.io/$1" --timeout=230s
}
sync_app root
wait_app cert-manager
wait_app "$cpns"
"${k[@]}" -n "$cpns" get secret cluster-gateway-ca -o jsonpath='{.data.ca\.crt}' |
  python3 -c 'import base64,sys; sys.stdout.buffer.write(base64.b64decode(sys.stdin.read()))' >"$tmp/ca"
openssl x509 -in "$tmp/ca" -noout
"${k[@]}" -n "$wpns" create configmap cluster-gateway-ca --from-file=ca.crt="$tmp/ca" \
  --dry-run=client -o yaml | "${k[@]}" apply -f -
wait_app "$wpns"
wait_app management
"${k[@]}" -n "$wpns" get secret cluster-agent-tls -o jsonpath='{.data.ca\.crt}' |
  python3 -c 'import base64,sys; sys.stdout.buffer.write(base64.b64decode(sys.stdin.read()))' >"$tmp/agent"
openssl x509 -in "$tmp/agent" -noout
"${k[@]}" label namespace default infrastructure openchoreo.dev/control-plane=true --overwrite
"${k[@]}" apply -f - <<YAML
apiVersion: openchoreo.dev/v1alpha1
kind: ClusterWorkflowPlane
metadata:
  name: default
spec:
  planeID: default
  clusterAgent:
    clientCA:
      value: |
$(sed 's/^/        /' "$tmp/agent")
  secretStoreRef: {name: default}
YAML
sync_app catalog
wait_app storage-catalog
sync_app developer-catalog
wait_app developer-catalog
sync_app infrastructure-catalog
wait_app infrastructure-catalog
echo "Management lab ready. Use make management-ui to forward the portal."
