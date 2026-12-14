#!/usr/bin/env bash
set -euo pipefail
umask 077
cd "$(dirname "$0")/../infra/kind"
export KUBECONFIG="$PWD/kubeconfig"

# The provider also checks the default kubeconfig on deletion. Isolate it
# while keeping the real Docker CLI contexts available to the kind process.
export DOCKER_CONFIG="${DOCKER_CONFIG:-$HOME/.docker}"
export HOME="$PWD/.lab-home"
mkdir -p "$HOME"

check_nodes() {
  kubectl --context kind-platform-lab wait --for=condition=Ready \
    node/platform-lab-control-plane node/platform-lab-worker --timeout=180s
  kubectl --context kind-platform-lab get nodes -o wide
}

case "${1:-}" in
  status) check_nodes; exit 0 ;;
  validate|plan|up|down) ;;
  *) echo 'Expected validate, plan, up, status or down' >&2; exit 2 ;;
esac

tofu fmt -check
tofu init -input=false -lockfile=readonly
tofu validate
if [[ $1 == validate ]]; then exit 0; fi

# Restrict the lab to a local Docker socket. Use the lab profile on macOS.
if [[ $(uname -s) == Darwin ]]; then
  export DOCKER_CONTEXT=colima-platform-lab
else
  export DOCKER_CONTEXT=default
fi
unset DOCKER_HOST
socket=$(docker context inspect "$DOCKER_CONTEXT" --format '{{.Endpoints.docker.Host}}')
if [[ $socket != unix://* ]]; then
  echo "Expected a local Docker socket for the lab." >&2
  exit 1
fi
docker info >/dev/null

case "$1" in
  plan) tofu plan ;;
  up)
    command -v kubectl >/dev/null || { echo 'kubectl is required' >&2; exit 1; }
    tofu apply
    check_nodes
    ;;
  down) tofu destroy ;;
esac
