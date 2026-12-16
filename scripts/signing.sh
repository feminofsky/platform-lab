#!/usr/bin/env bash
# Only registry.sh calls this, with the lab kubeconfig and the original user's key path.
set -euo pipefail
umask 077
root=$(cd "$(dirname "$0")/.." && pwd)
mkdir -p "${LAB_KEYS:?}"
cd "$LAB_KEYS"
case "$PWD/" in "$root/"*) echo "Refusing to store a key inside the repo" >&2; exit 1 ;; esac
chmod 700 .
if [[ ${GITHUB_ACTIONS:-} == true ]]; then
  if [[ ! -f passphrase ]]; then openssl rand -hex 32 >passphrase; fi
  COSIGN_PASSWORD=$(cat passphrase)
  export COSIGN_PASSWORD
fi
if [[ ! -e cosign.key && ! -e cosign.pub ]]; then
  cosign generate-key-pair
fi
[[ -s cosign.key && -s cosign.pub ]] || { echo 'Incomplete Cosign key pair' >&2; exit 1; }
chmod 600 cosign.key
# Only a PEM public key may enter Kubernetes.
openssl pkey -pubin -in cosign.pub -pubout | cmp -s - cosign.pub
case "$1" in
  trust)
    [[ $2 =~ ^[0-9]+\.[0-9]+\.[0-9]+\.[0-9]+$ ]]
    k=(kubectl --context kind-platform-lab)
    if [[ -z $("${k[@]}" get ns kyverno --ignore-not-found -o name) ]]; then
      "${k[@]}" create namespace kyverno
    fi
    k+=(-n kyverno)
    if [[ -z $("${k[@]}" get configmap lab-registry --ignore-not-found -o name) ]]; then
      "${k[@]}" create configmap lab-registry --from-file=cosign.pub --from-literal="address=$2" --dry-run=client -o json |
        python3 -c 'import sys,json; print(json.dumps(dict(json.load(sys.stdin), immutable=True)))' |
        "${k[@]}" create -f -
    fi
    if [[ $("${k[@]}" get cm lab-registry -o jsonpath='{.data.cosign\.pub}') != "$(cat cosign.pub)" ||
          $("${k[@]}" get cm lab-registry -o jsonpath='{.data.address}') != "$2" ]]; then
      echo "Lab key or registry address changed. Refusing to replace the trust anchor." >&2
      exit 1
    fi
    ;;
  sign)
    [[ $2 =~ ^localhost:5001/platform-lab/registry-smoke@sha256:[a-f0-9]{64}$ ]]
    cosign sign --yes --key cosign.key --signing-config "$root/scripts/cosign-local.json" "$2"
    cosign verify --key cosign.pub --insecure-ignore-tlog "$2" >/dev/null
    echo "Cosign verified $2"
    ;;
  *) exit 2 ;;
esac
