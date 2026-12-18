#!/usr/bin/env bash
# Explicit opt-in. Do not sync a node-level sensor into arbitrary Argo destinations.
set -euo pipefail
cd "$(dirname "$0")/.."
export KUBECONFIG="$PWD/terraform/envs/local-kind/kubeconfig"
context=kind-platform-lab
k=(kubectl --context "$context" -n kube-system)
"${k[@]}" get node platform-lab-worker3 >/dev/null
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
curl --retry 3 -fsSL https://helm.cilium.io/tetragon-1.8.0.tgz -o "$tmp/chart.tgz"
echo "38a10bca4bffd3efac7cbcc7f99b24dbcd3ef76402aa7bbb72c0b2e2dc0c8111  $tmp/chart.tgz" | shasum -a 256 -c -
helm upgrade --install tetragon "$tmp/chart.tgz" --kube-context "$context" -n kube-system \
  --values platform/runtime/tetragon.yaml --wait --timeout 4m
"${k[@]}" rollout status ds/tetragon --timeout=90s
[[ $("${k[@]}" get ds tetragon -o jsonpath='{.status.numberReady}') == 3 ]]
echo 'Tetragon ready on all three workers'
