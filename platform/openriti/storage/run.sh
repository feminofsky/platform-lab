#!/bin/sh
set -eu
# Treat the two request fields as data. Never execute supplied code or paths.
[ "${#TF_VAR_claim}" -le 30 ]
case "$TF_VAR_claim" in *[!a-z0-9-]*|[!a-z]*|*-|?|??|"") exit 2;; esac
case "$TF_VAR_size" in 1Gi|2Gi) ;; *) exit 2;; esac
cd /work
cp /module/main.tf /module/.terraform.lock.hcl .
terraform init -input=false -lockfile=readonly -backend-config="secret_suffix=${TF_VAR_claim}-claim"
terraform plan -no-color -lock-timeout=60s -input=false -out=/work/plan
if ! grep -Fxq "$TF_VAR_claim $TF_VAR_size" /module/approved.txt; then
  echo 'Plan only. Awaiting an exact Git approval for this claim and size.'
  exit 0
fi
terraform apply -no-color -input=false -lock-timeout=60s /work/plan
echo "Provisioned lab-storage/$TF_VAR_claim $TF_VAR_size"
