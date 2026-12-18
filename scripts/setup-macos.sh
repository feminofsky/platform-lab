#!/usr/bin/env bash
set -euo pipefail

if [[ $(uname -s) != Darwin ]]; then
  echo "Run this setup on macOS." >&2
  exit 1
fi
if ! command -v brew >/dev/null; then
  echo "Install Homebrew from https://brew.sh and follow its shell setup instructions." >&2
  exit 1
fi

brew tap hashicorp/tap
packages=(kind kubernetes-cli helm hashicorp/tap/terraform argocd kyverno cosign gh colima trivy crane)
# Docker Desktop may already supply the client.
if ! command -v docker >/dev/null; then
  packages+=(docker)
fi
brew install "${packages[@]}"

# The standalone Docker CLI needs the Buildx plugin for local image builds.
if ! docker buildx version >/dev/null 2>&1; then
  brew install docker-buildx
  plugins="${DOCKER_CONFIG:-$HOME/.docker}/cli-plugins"
  mkdir -p "$plugins"
  if [[ ! -e "$plugins/docker-buildx" ]]; then
    ln -s "$(brew --prefix)/opt/docker-buildx/bin/docker-buildx" "$plugins/docker-buildx"
  fi
  docker buildx version
fi

kind version
kubectl version --client
helm version --short
terraform version
argocd version --client
kyverno version
cosign version
gh --version
docker --version

# Keep the lab separate from other Docker workloads.
colima start platform-lab --runtime docker --memory 8 --activate=false
bytes=$(docker --context colima-platform-lab info --format '{{.MemTotal}}')
# The guest OS reserves some memory, so Docker reports slightly less than 8 GiB.
if [[ ! $bytes =~ ^[0-9]+$ ]] || (( bytes < 7 * 1024 * 1024 * 1024 )); then
  echo "Check 'colima list'. If the lab was already running, stop it with 'colima stop platform-lab' when safe and rerun setup." >&2
  exit 1
fi
echo "Docker is ready. To use the lab in this shell, run:"
echo "export DOCKER_CONTEXT=colima-platform-lab"
