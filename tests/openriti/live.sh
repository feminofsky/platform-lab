#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/../.."
export KUBECONFIG="$PWD/terraform/envs/local-management/kubeconfig"
k=(kubectl --context kind-platform-management)
"${k[@]}" -n openchoreo-control-plane rollout status deploy/backstage --timeout=120s
"${k[@]}" -n openchoreo-control-plane port-forward --address 127.0.0.1 svc/backstage 7007:7007 &
pid=$!
trap 'kill "$pid" 2>/dev/null || true' EXIT
curl -fsS --retry 8 --retry-all-errors http://127.0.0.1:7007/ -o /dev/null
request() {
  local run
  run=$("${k[@]}" -n default create -f - -o name <<YAML
apiVersion: openchoreo.dev/v1alpha1
kind: WorkflowRun
metadata:
  generateName: smoke-
spec:
  workflow:
    kind: ClusterWorkflow
    name: request-scratch
    parameters:
      claim: $1
      size: 1Gi
YAML
)
  "${k[@]}" -n default wait --for=condition=WorkflowCompleted "$run" --timeout=300s
  "${k[@]}" -n default wait --for=condition=WorkflowSucceeded "$run" --timeout=5s
}
probe=unapproved-$RANDOM
request "$probe"
python3 scripts/storage_review.py | grep -Fx "Would propose $probe 1Gi"
[[ -z $("${k[@]}" -n lab-storage get pvc "$probe" --ignore-not-found -o name) ]]
request payments-scratch
uid=$("${k[@]}" -n lab-storage get pvc payments-scratch -o jsonpath='{.metadata.uid}')
[[ -n $uid ]]
request payments-scratch
[[ $uid == "$("${k[@]}" -n lab-storage get pvc payments-scratch -o jsonpath='{.metadata.uid}')" ]]
echo 'Unapproved request stayed plan-only. Approved request created one stable claim.'
make management-status
python3 tests/openriti/catalog.py
[[ -z $("${k[@]}" -n default get workloads.openchoreo.dev,releasebindings.openchoreo.dev -o name) ]]

# First-consumer binding probe, restricted to the disposable CI cluster.
if [[ ${GITHUB_ACTIONS:-} == true ]]; then
  "${k[@]}" create -f - <<'YAML'
apiVersion: v1
kind: Pod
metadata:
  name: scratch-reader
  namespace: lab-storage
spec:
  automountServiceAccountToken: false
  activeDeadlineSeconds: 90
  restartPolicy: Never
  securityContext:
    fsGroup: 65532
    runAsNonRoot: true
    runAsUser: 65532
    seccompProfile: {type: RuntimeDefault}
  volumes:
    - name: scratch
      persistentVolumeClaim: {claimName: payments-scratch}
  containers:
    - name: check
      image: busybox:1.37.0@sha256:adfef5f4800c15bc6e1abf1ea2c6545cf9b4584b28d35014f5b9cd9569b17cdb
      command: ["/bin/sh", "-ec", "echo ok > /data/probe && grep -qx ok /data/probe"]
      volumeMounts: [{name: scratch, mountPath: /data}]
      securityContext:
        readOnlyRootFilesystem: true
        allowPrivilegeEscalation: false
        capabilities: {drop: [ALL]}
YAML
  "${k[@]}" -n lab-storage wait --for=jsonpath='{.status.phase}'=Succeeded pod/scratch-reader --timeout=100s
  "${k[@]}" -n lab-storage wait --for=jsonpath='{.status.phase}'=Bound pvc/payments-scratch --timeout=10s
fi

# Keep synthetic requests out of any operator's real review queue.
if [[ ${GITHUB_ACTIONS:-} == true ]]; then
  run=$("${k[@]}" -n default create -f - -o name <<'YAML'
apiVersion: openchoreo.dev/v1alpha1
kind: WorkflowRun
metadata:
  generateName: receipt-
spec:
  workflow:
    kind: ClusterWorkflow
    name: request-research
    parameters: {slug: ci-probe, duration: 3d}
YAML
)
  "${k[@]}" -n default wait --for=condition=WorkflowSucceeded "$run" --timeout=150s
  python3 scripts/management_research.py | grep -F 'Would propose team-a-env-ci-probe until '
  [[ -z $("${k[@]}" get namespace team-a-env-ci-probe --ignore-not-found -o name) ]]
  echo 'Research request passed validation and stayed preview-only'
fi

# Infrastructure requests on the disposable management cluster.
if [[ ${GITHUB_ACTIONS:-} == true ]]; then
  infra_request() {
    local run
    run=$("${k[@]}" -n infrastructure create -f - -o name <<YAML
apiVersion: openchoreo.dev/v1alpha1
kind: WorkflowRun
metadata:
  generateName: infra-
spec:
  workflow:
    kind: ClusterWorkflow
    name: request-infrastructure
    parameters: {request_id: $1, profile: $2}
YAML
)
    "${k[@]}" -n infrastructure wait --for=condition=WorkflowCompleted "$run" --timeout=360s
    "${k[@]}" -n infrastructure wait --for=condition=WorkflowSucceeded "$run" --timeout=5s
  }
  probe=infra-unapproved-$RANDOM
  infra_request "$probe" compute-small
  python3 scripts/infrastructure_review.py | grep -Fx "Would propose $probe compute-small"
  [[ -z $("${k[@]}" -n lab-infrastructure get configmap "$probe" --ignore-not-found -o name) ]]
  [[ -z $("${k[@]}" -n lab-infrastructure get deployment "$probe" --ignore-not-found -o name) ]]
  infra_request lab-compute compute-small
  "${k[@]}" -n lab-infrastructure rollout status deployment/lab-compute --timeout=120s
  uid=$("${k[@]}" -n lab-infrastructure get deployment lab-compute -o jsonpath='{.metadata.uid}')
  [[ -n $uid ]]
  infra_request lab-compute compute-small
  [[ "$uid" == "$("${k[@]}" -n lab-infrastructure get deployment lab-compute -o jsonpath='{.metadata.uid}')" ]]
  infra_request lab-network network-isolated
  "${k[@]}" -n lab-infrastructure get networkpolicy lab-network -o json | jq -e '.spec.policyTypes | sort == ["Egress","Ingress"]'
  infra_request lab-bucket object-storage-standard
  [[ $("${k[@]}" -n lab-infrastructure get configmap lab-bucket -o jsonpath='{.data.mode}') == oci-intent-only ]]
  [[ -z $("${k[@]}" -n lab-infrastructure get deployment lab-bucket --ignore-not-found -o name) ]]
  runner=system:serviceaccount:workflows-infrastructure:workflow-sa
  shared=system:serviceaccount:workflows-default:workflow-sa
  "${k[@]}" -n workflows-infrastructure get pods -l workflows.argoproj.io/workflow -o json | jq -e '.items | length > 0 and all(.[]; .spec.serviceAccountName == "workflow-sa")'
  "${k[@]}" auth can-i --as="$runner" list secrets -n tf-infrastructure-state
  [[ $("${k[@]}" auth can-i --as="$shared" list secrets -n tf-infrastructure-state) == no ]]
  [[ $("${k[@]}" auth can-i --as="$shared" create deployments -n lab-infrastructure) == no ]]
  "${k[@]}" auth can-i --as="$runner" create deployments -n lab-infrastructure
  for check in 'delete deployments lab-infrastructure' 'create deployments default' 'get secrets tf-storage-state' 'get secrets lab-infrastructure' 'create persistentvolumeclaims lab-storage'; do
    read -r verb resource namespace <<< "$check"
    [[ $("${k[@]}" auth can-i --as="$runner" "$verb" "$resource" -n "$namespace") == no ]]
  done
  echo 'Verified plan-only, idempotent compute, deny policy, OCI intent only and narrow RBAC'
fi
