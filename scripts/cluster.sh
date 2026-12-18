#!/usr/bin/env bash
set -euo pipefail
umask 077
scripts=$(cd "$(dirname "$0")" && pwd)
cd "$scripts/../terraform/envs/local-kind"

# Keep provider cleanup away from the default kubeconfig. Preserve access
# to Docker's context files even when using a private HOME.
export DOCKER_CONFIG="${DOCKER_CONFIG:-$HOME/.docker}"
export LAB_KEYS="$HOME/.config/platform-lab/cosign"
if [[ ${GITHUB_ACTIONS:-} == true ]]; then LAB_KEYS="${RUNNER_TEMP:?}/lab-cosign"; fi
export HOME="$PWD/.lab-home"
export KUBECONFIG="$PWD/kubeconfig"
mkdir -p "$HOME"

check_nodes() {
  local gpu
  KUBECONFIG=$(terraform output -raw kubeconfig_path)
  kubectl --context kind-platform-lab wait --for=condition=Ready \
    node/platform-lab-control-plane node/platform-lab-worker \
    node/platform-lab-worker2 node/platform-lab-worker3 --timeout=300s
  kubectl --context kind-platform-lab get nodes -L accelerator
  gpu=$(kubectl --context kind-platform-lab get nodes -l accelerator=sim-gpu -o name)
  if [[ "$gpu" != node/platform-lab-worker3 ]]; then
    echo "Expected only platform-lab-worker3 to have accelerator=sim-gpu." >&2
    exit 1
  fi
}

case "${1:-}" in
  status) check_nodes; exit 0 ;;
  validate|plan|apply|destroy|smoke|trust|image-test|vendor-promote) ;;
  *) echo 'Expected validate, plan, apply, status, smoke, trust, image-test, vendor-promote or destroy' >&2; exit 2 ;;
esac

if [[ $1 != smoke && $1 != trust && $1 != image-test && $1 != vendor-promote ]]; then
  terraform fmt -check -recursive ../..
  terraform init -input=false -lockfile=readonly
  terraform validate
  if [[ $1 == validate ]]; then exit 0; fi
fi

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
  plan) terraform plan ;;
  apply)
    command -v kubectl >/dev/null || { echo 'kubectl is required' >&2; exit 1; }
    command -v helm >/dev/null || { echo 'helm is required' >&2; exit 1; }
    # Only auto-approve a fresh lab. Replacements must be reviewed.
    managed=""
    if [[ -f terraform.tfstate ]]; then
      managed=$(terraform state list)
    fi
    if [[ -z $managed ]]; then
      existing=$(docker ps -aq --filter label=io.x-k8s.kind.cluster=platform-lab)
      if [[ -n $existing ]]; then
        echo "A platform-lab cluster already exists outside this state. See README before upgrading." >&2
        exit 1
      fi
      terraform apply -auto-approve
    else
      terraform apply
    fi
    "$scripts/cilium.sh" install
    check_nodes
    "$scripts/registry.sh" up
    ;;
  smoke|trust|image-test|vendor-promote) "$scripts/registry.sh" "$1" ;;
  destroy)
    terraform destroy
    "$scripts/registry.sh" down
    ;;
esac
