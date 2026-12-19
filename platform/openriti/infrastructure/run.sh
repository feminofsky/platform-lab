#!/bin/sh
set -eu
[ "${#TF_VAR_request_id}" -le 24 ]
case "$TF_VAR_request_id" in *[!a-z0-9-]*|[!a-z]*|*-|?|??|"") exit 2;; esac
case "$TF_VAR_profile" in compute-small|compute-medium|network-isolated|database-dev|object-storage-standard|gpu-dev|dns-private|vault-read) ;; *) exit 2;; esac
# Read all reviewed inputs from one projected ConfigMap generation.
snapshot=$(readlink -f /module/..data)
cd /work
cp "$snapshot/main.tf" "$snapshot/profiles.json" "$snapshot/.terraform.lock.hcl" "$snapshot/approved.txt" .
# Kubernetes backend reserves trailing -<number> for state chunks. Always terminate with a literal suffix.
terraform init -input=false -lockfile=readonly -backend-config="secret_suffix=infra-$TF_VAR_request_id-receipt"
terraform plan -no-color -lock-timeout=60s -input=false -out=/work/plan
if ! grep -Fxq "$TF_VAR_request_id $TF_VAR_profile" approved.txt; then
  echo 'Plan only. Awaiting an exact Git approval for this request and profile.'
  exit 0
fi
terraform apply -no-color -input=false -lock-timeout=60s /work/plan
case "$TF_VAR_profile" in
  compute-*|network-isolated) echo 'Applied lab resources; verify workload readiness separately.' ;;
  *) echo 'Recorded OCI intent only. No cloud resource or access was provisioned.' ;;
esac
