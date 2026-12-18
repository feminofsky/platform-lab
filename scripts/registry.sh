#!/usr/bin/env bash
# Called by cluster.sh after it selects the lab's Docker context and kubeconfig.
set -euo pipefail

root=$(cd "$(dirname "$0")/.." && pwd)
name=platform-lab-registry
image=registry:3@sha256:478f5cb50b0be69cec368703677c25cfc92f69b47dc35ad0d79f797f461f00d2
address=localhost:5001
api=http://127.0.0.1:5001/v2
chart="$root/apps/registry-smoke/chart"
kube=(kubectl --context kind-platform-lab)

# Scope cleanup to this checkout. Never replace another container on a collision.
id=$(docker ps -aq --filter "name=^/$name$")
if [[ -n $id ]]; then
  owner=$(docker inspect -f '{{index .Config.Labels "io.platform-lab.checkout"}}' "$id")
  if [[ $owner != "$root" ]]; then
    echo "$name belongs to another checkout. Leaving it untouched." >&2
    exit 1
  fi
fi

case "${1:-}" in
  down)
    if [[ -n $id ]]; then docker rm -fv "$id"; fi
    exit 0
    ;;
  up)
    if [[ -z $id ]]; then
      id=$(docker run -d --name "$name" --restart unless-stopped \
        --network bridge --publish 127.0.0.1:5001:5000 \
        --label "io.platform-lab.checkout=$root" "$image")
    elif [[ $(docker inspect -f '{{.Config.Image}}' "$id") != "$image" ]]; then
      echo "Registry pin changed. Run make down before rebuilding the lab." >&2
      exit 1
    elif [[ $(docker inspect -f '{{.State.Running}}' "$id") != true ]]; then
      docker start "$id"
    fi
    if [[ $(docker inspect -f '{{if .NetworkSettings.Networks.kind}}yes{{end}}' "$id") != yes ]]; then
      docker network connect kind "$id"
    fi
    ;;
  smoke|trust|image-test|vendor-promote)
    if [[ -z $id ]]; then echo 'Run make up first.' >&2; exit 1; fi
    ;;
  *) exit 2 ;;
esac

# Docker may accept and reset a connection before the registry starts listening.
curl --noproxy '*' -fsS --retry 10 --retry-all-errors --retry-delay 1 --max-time 5 "$api/" >/dev/null

if [[ $1 == up ]]; then
  # Each kind node has its own localhost. Map that registry name inside containerd.
  dir="/etc/containerd/certs.d/$address"
  for node in platform-lab-{control-plane,worker,worker2,worker3}; do
    docker exec "$node" mkdir -p "$dir"
    printf '[host."http://%s:5000"]\n  capabilities = ["pull", "resolve"]\n' "$name" |
      docker exec -i "$node" sh -c 'cat > "$1"' sh "$dir/hosts.toml"
  done
  "${kube[@]}" -n kube-public create configmap local-registry-hosting \
    --from-literal="localRegistryHosting.v1=host: \"$address\"
help: \"https://kind.sigs.k8s.io/docs/user/local-registry/\"" \
    --dry-run=client -o yaml | "${kube[@]}" apply -f -
  echo "Registry ready at $address"
  exit 0
fi

if [[ $1 == vendor-promote ]]; then
  ip=$(docker inspect -f '{{.NetworkSettings.Networks.kind.IPAddress}}' "$id")
  [[ -n $ip && -s $LAB_KEYS/cosign.pub ]]
  [[ $("${kube[@]}" -n kyverno get cm lab-registry -o jsonpath='{.data.address}') == "$ip" ]]
  [[ $("${kube[@]}" -n kyverno get cm lab-registry -o jsonpath='{.data.cosign\.pub}') == "$(cat "$LAB_KEYS/cosign.pub")" ]]
  exec python3 -u "$root/scripts/intake.py" promote
fi

if [[ $1 == trust ]]; then
  ip=$(docker inspect -f '{{.NetworkSettings.Networks.kind.IPAddress}}' "$id")
  bash "$root/scripts/signing.sh" trust "$ip"
  # A fresh bootstrap needs the Team A API image before Argo creates its Pods.
  if cosign verify --key "$LAB_KEYS/cosign.pub" --insecure-ignore-tlog \
      "$address/platform-lab/registry-smoke:1.0.0" >/dev/null 2>&1; then
    exit 0
  fi
fi

repo=platform-lab/registry-smoke
build() {
  local tag=$1 digest pushed output
  shift
  docker build "$@" -t "$address/$repo:$tag" "$root/apps/registry-smoke/image" >&2 || exit 1
  output=$(docker push "$address/$repo:$tag" 2>&1) || { echo "$output" >&2; exit 1; }
  echo "$output" >&2
  pushed=$(echo "$output" |
    awk '/digest: sha256:/ {for(i=1;i<=NF;i++) if($i=="digest:") print $(i+1)}')
  digest=$(curl --noproxy '*' -fsSI \
    -H 'Accept: application/vnd.oci.image.index.v1+json, application/vnd.oci.image.manifest.v1+json, application/vnd.docker.distribution.manifest.list.v2+json, application/vnd.docker.distribution.manifest.v2+json' \
    "$api/$repo/manifests/$tag" |
    awk 'tolower($1) == "docker-content-digest:" { sub(/\r$/, "", $2); print $2 }')
  [[ $digest =~ ^sha256:[a-f0-9]{64}$ ]] || { echo 'Registry did not return a digest.' >&2; exit 1; }
  # A second Docker context can own the same host port. Only sign our own build.
  [[ "$pushed" == "$digest" ]] || { echo "Push and registry digests disagree. Check port 5001." >&2; exit 1; }
  echo "$address/$repo@$digest"
}

tag=1.0.0
if [[ $1 == image-test ]]; then tag=signed-probe; fi
pull=$(build "$tag")
bash "$root/scripts/signing.sh" sign "$pull"
if [[ $1 == trust ]]; then exit 0; fi
if [[ $1 == image-test ]]; then
  # A second tag on the same digest would still have the first signature.
  unsigned=$(build unsigned --label "platform-lab.unsigned=$(openssl rand -hex 12)")
  [[ "$pull" != "$unsigned" ]]
  exec python3 -u "$root/scripts/image-test.py" "$pull" "$unsigned"
fi

echo "Testing $pull"
pod=$(helm template "registry-smoke-$(date +%s)-$$" "$chart" --set-string "image=$pull" |
  "${kube[@]}" -n default create -f - -o name)
if ! "${kube[@]}" -n default wait --for=jsonpath='{.status.phase}'=Succeeded --timeout=150s "$pod"; then
  "${kube[@]}" -n default describe "$pod" >&2
  exit 1
fi
"${kube[@]}" -n default get "$pod" -o wide
message=$("${kube[@]}" -n default logs "$pod")
echo "$message"
[[ $message == 'platform-lab registry pull succeeded' ]]
