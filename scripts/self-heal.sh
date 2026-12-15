#!/usr/bin/env bash
# An intentional, temporary drift test, limited to the disposable kind context.
set -euo pipefail
cd "$(dirname "$0")/.."
export KUBECONFIG="$PWD/terraform/envs/local-kind/kubeconfig"
k=(kubectl --context kind-platform-lab)
argo=("${k[@]}" -n argocd)
hello=("${k[@]}" -n hello)

# Prove the parent owns the child before making the one live edit.
"${argo[@]}" get application root -o jsonpath='{range .status.resources[*]}{.kind}/{.name}{"\n"}{end}' |
  grep -Fx 'Application/hello'
for app in root hello; do
  policy=$("${argo[@]}" get application "$app" -o jsonpath='{.spec.syncPolicy.automated.prune}/{.spec.syncPolicy.automated.selfHeal}')
  [[ $policy == true/true ]] || { echo "$app must prune and self-heal" >&2; exit 1; }
done
revision=$("${argo[@]}" get application hello -o jsonpath='{.status.sync.revision}')
[[ -n $revision ]]
expected=$(awk '$1=="replicas:" {print $2}' gitops/apps/hello/deployment.yaml)
scripts/check-hello.sh "$expected" "$revision"
before=$("${hello[@]}" get deployment hello -o jsonpath='{.metadata.generation}')
export ORIGINAL="$expected" DRIFT=$((expected+1))

tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
# kubectl supplies its live YAML to this noninteractive editor. Change spec only.
cat >"$tmp/editor" <<'EDITOR'
#!/usr/bin/env bash
set -eu
awk '
  /^spec:$/ {in_spec=1}
  /^status:$/ {in_spec=0}
  in_spec && /^  replicas: / && $2 == ENVIRON["ORIGINAL"] {
    print "  replicas: " ENVIRON["DRIFT"]
    changed++
    next
  }
  {print}
  END {if (changed != 1) exit 1}
' "$1" > "$1.edited"
mv "$1.edited" "$1"
EDITOR
chmod +x "$tmp/editor"
echo "Git specifies $expected replicas. Editing the live Deployment to $DRIFT."
KUBE_EDITOR="$tmp/editor" "${hello[@]}" edit deployment/hello

# Require the live drift and a subsequent generation that restored the Git count.
deadline=$((SECONDS+150))
seen=false
last=""
while (( SECONDS < deadline )); do
  live=$("${hello[@]}" get deployment hello -o jsonpath='{.metadata.generation} {.spec.replicas}')
  read -r gen count <<<"$live"
  if [[ $live != "$last" ]]; then
    echo "$(date -u +%FT%TZ) deployment/hello generation=$gen replicas=$count"
    last=$live
  fi
  if [[ $count == "$DRIFT" && $gen -gt $before ]]; then
    seen=true
    edited=$gen
  elif [[ $seen == true && $count == "$expected" && $gen -gt $edited ]]; then
    scripts/check-hello.sh "$expected" "$revision"
    "${argo[@]}" get application hello -o jsonpath='{.status.operationState.phase}{" "}{.status.operationState.message}{"\n"}'
    echo "Self-heal verified at unchanged Git revision $revision"
    exit 0
  fi
  sleep 1
done
echo 'Did not observe both the drift and its automatic correction.' >&2
exit 1
