#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
export KUBECONFIG="$PWD/terraform/envs/local-kind/kubeconfig"
k=(kubectl --context kind-platform-lab)
version=1.20.5
chart=oci://quay.io/cilium/charts/cilium
image=busybox:1.37.0@sha256:adfef5f4800c15bc6e1abf1ea2c6545cf9b4584b28d35014f5b9cd9569b17cdb

install() {
  command -v helm >/dev/null || { echo 'helm is required' >&2; exit 1; }
  command -v kubectl >/dev/null || { echo 'kubectl is required' >&2; exit 1; }
  local ready=0
  for _ in {1..30}; do
    if "${k[@]}" get nodes >/dev/null 2>&1; then
      ready=1
      break
    fi
    sleep 2
  done
  if [[ $ready != 1 ]]; then
    echo 'Kubernetes API is not reachable.' >&2
    exit 1
  fi
  helm upgrade --install cilium "$chart" \
    --version "$version" \
    --namespace kube-system \
    --values "$PWD/platform/cilium/values.yaml" \
    --wait --timeout 10m
  "${k[@]}" -n kube-system rollout status daemonset/cilium --timeout=300s
  "${k[@]}" -n kube-system rollout status deployment/cilium-operator --timeout=300s
  "${k[@]}" -n kube-system rollout status deployment/hubble-relay --timeout=300s
  "${k[@]}" -n kube-system rollout status deployment/hubble-ui --timeout=300s
}

ui() {
  local svc_port port=""
  svc_port=$("${k[@]}" -n kube-system get svc hubble-ui -o jsonpath='{.spec.ports[0].port}')
  for candidate in 12000 12001 12080; do
    if (echo >/dev/tcp/127.0.0.1/"$candidate") >/dev/null 2>&1; then
      continue
    fi
    port=$candidate
    break
  done
  if [[ -z $port ]]; then
    echo 'No free loopback port in 12000, 12001 or 12080.' >&2
    exit 1
  fi
  echo "Hubble UI: http://127.0.0.1:${port}" >&2
  exec "${k[@]}" -n kube-system port-forward --address 127.0.0.1 svc/hubble-ui "${port}:${svc_port}"
}

wait_phase() {
  local ns=$1 name=$2 phase=""
  for _ in {1..40}; do
    phase=$("${k[@]}" get pod -n "$ns" "$name" -o jsonpath='{.status.phase}' 2>/dev/null || true)
    case $phase in
      Succeeded|Failed)
        printf '%s' "$phase"
        return 0
        ;;
    esac
    sleep 1
  done
  echo "Pod ${ns}/${name} stayed in ${phase:-unknown}." >&2
  "${k[@]}" describe pod -n "$ns" "$name" >&2 || true
  return 1
}

client_pod() {
  local name=$1
  local method=${2:-GET}
  local command='["wget", "-qO-", "-T", "8", "http://server.net-b.svc.cluster.local:8080/"]'
  if [[ $method == POST ]]; then
    command='["wget", "-qO-", "-T", "8", "--post-data=ping", "http://server.net-b.svc.cluster.local:8080/"]'
  fi
  "${k[@]}" apply -f - <<EOF
apiVersion: v1
kind: Pod
metadata:
  name: ${name}
  namespace: net-a
  labels:
    app: client
    team: platform
    cost-centre: lab
spec:
  restartPolicy: Never
  automountServiceAccountToken: false
  securityContext:
    runAsNonRoot: true
    runAsUser: 65532
    runAsGroup: 65532
    seccompProfile:
      type: RuntimeDefault
  containers:
    - name: client
      image: ${image}
      command: ${command}
      securityContext:
        allowPrivilegeEscalation: false
        readOnlyRootFilesystem: true
        capabilities:
          drop: ["ALL"]
      resources:
        requests:
          cpu: 5m
          memory: 4Mi
        limits:
          cpu: 100m
          memory: 16Mi
EOF
}

prove() {
  command -v kubectl >/dev/null || { echo 'kubectl is required' >&2; exit 1; }
  cleanup() {
    "${k[@]}" delete ns net-a net-b --wait=true --ignore-not-found --timeout=60s >/dev/null 2>&1 || true
  }
  trap cleanup EXIT
  cleanup
  "${k[@]}" apply -f - <<EOF
apiVersion: v1
kind: Namespace
metadata:
  name: net-a
---
apiVersion: v1
kind: Namespace
metadata:
  name: net-b
---
apiVersion: v1
kind: Pod
metadata:
  name: server
  namespace: net-b
  labels:
    app: server
    team: platform
    cost-centre: lab
spec:
  automountServiceAccountToken: false
  securityContext:
    runAsNonRoot: true
    runAsUser: 65532
    runAsGroup: 65532
    seccompProfile:
      type: RuntimeDefault
  containers:
    - name: server
      image: ${image}
      command: ["/bin/sh", "-c", "echo ok > /www/index.html && exec /bin/busybox httpd -f -p 8080 -h /www"]
      ports:
        - name: http
          containerPort: 8080
      readinessProbe:
        httpGet:
          path: /
          port: http
        periodSeconds: 2
      securityContext:
        allowPrivilegeEscalation: false
        readOnlyRootFilesystem: true
        capabilities:
          drop: ["ALL"]
      resources:
        requests:
          cpu: 5m
          memory: 4Mi
        limits:
          cpu: 100m
          memory: 16Mi
      volumeMounts:
        - name: www
          mountPath: /www
  volumes:
    - name: www
      emptyDir: {}
---
apiVersion: v1
kind: Service
metadata:
  name: server
  namespace: net-b
spec:
  selector:
    app: server
  ports:
    - name: http
      port: 8080
      targetPort: http
EOF
  "${k[@]}" -n kube-system rollout status deployment/coredns --timeout=180s
  "${k[@]}" -n net-b wait --for=condition=Ready pod/server --timeout=180s
  client_pod client-open
  local open
  open=$(wait_phase net-a client-open)
  if [[ $open != Succeeded ]]; then
    echo 'Client could not reach the server before a NetworkPolicy existed.' >&2
    "${k[@]}" logs -n net-a client-open >&2 || true
    exit 1
  fi
  "${k[@]}" apply -f - <<'EOF'
apiVersion: networking.k8s.io/v1
kind: NetworkPolicy
metadata:
  name: allow-same-namespace
  namespace: net-b
spec:
  podSelector: {}
  policyTypes:
    - Ingress
  ingress:
    - from:
        - podSelector: {}
EOF
  client_pod client-closed
  local closed
  closed=$(wait_phase net-a client-closed)
  if [[ $closed != Failed ]]; then
    echo 'NetworkPolicy did not deny ingress from net-a.' >&2
    "${k[@]}" logs -n net-a client-closed >&2 || true
    exit 1
  fi
  local node agent flows
  node=$("${k[@]}" get pod -n net-b server -o jsonpath='{.spec.nodeName}')
  agent=$("${k[@]}" get pod -n kube-system -l k8s-app=cilium --field-selector "spec.nodeName=${node}" -o jsonpath='{.items[0].metadata.name}')
  flows=$("${k[@]}" exec -n kube-system "$agent" -c cilium-agent -- hubble observe --since 5m --last 50 --verdict DROPPED --namespace net-b --output compact 2>&1) || {
    echo 'hubble observe failed.' >&2
    printf '%s\n' "$flows" >&2
    exit 1
  }
  printf '%s\n' "$flows"
  if ! printf '%s\n' "$flows" | grep -q DROPPED; then
    echo 'Hubble did not record a dropped flow in net-b.' >&2
    exit 1
  fi
  echo 'NetworkPolicy denied cross-namespace ingress and Hubble recorded the drop.'
  "${k[@]}" -n net-b delete networkpolicy allow-same-namespace --wait=true
  "${k[@]}" apply -f "$PWD/policies/cilium/http-get-only.yaml"
  "${k[@]}" -n net-b wait --for=condition=Valid ciliumnetworkpolicy/http-get-only --timeout=60s
  client_pod client-get GET
  local got
  got=$(wait_phase net-a client-get)
  if [[ $got != Succeeded ]]; then
    echo 'CiliumNetworkPolicy did not allow HTTP GET /.' >&2
    "${k[@]}" logs -n net-a client-get >&2 || true
    exit 1
  fi
  client_pod client-post POST
  local posted
  posted=$(wait_phase net-a client-post)
  if [[ $posted != Failed ]]; then
    echo 'CiliumNetworkPolicy did not deny HTTP POST /.' >&2
    "${k[@]}" logs -n net-a client-post >&2 || true
    exit 1
  fi
  flows=$("${k[@]}" exec -n kube-system "$agent" -c cilium-agent -- hubble observe --since 2m --last 50 --namespace net-b --verdict DROPPED --output compact 2>&1) || {
    echo 'hubble observe failed.' >&2
    printf '%s\n' "$flows" >&2
    exit 1
  }
  printf '%s\n' "$flows"
  if ! printf '%s\n' "$flows" | grep -q 'POST'; then
    echo 'Hubble did not record a dropped HTTP POST.' >&2
    exit 1
  fi
  echo 'CiliumNetworkPolicy allowed HTTP GET / and Hubble recorded the denied POST.'
}

case "${1:-}" in
  install) install ;;
  ui) ui ;;
  prove) prove ;;
  *) echo 'Expected install, ui or prove' >&2; exit 2 ;;
esac
