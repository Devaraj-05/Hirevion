#!/usr/bin/env bash
# Brings a version of Hirevion into an environment. docs/runbooks/cloud-deployment.md explains
# every step and what to do when one fails.
#
#   bash infra/scripts/release.sh build    <environment> <version>   images, built and pushed
#   bash infra/scripts/release.sh deploy   <environment> <version>   database first, then services
#   bash infra/scripts/release.sh rollback <environment> <version>   an earlier version's services
#   bash infra/scripts/release.sh show     <environment> <version>   prints what deploy would send
#
# It needs az (signed in), docker, kubectl, kubelogin and tofu, and an address that the
# environment knows (operator_ip_ranges).
set -euo pipefail
root="$(cd "$(dirname "$0")/../.." && pwd)"; infra="$root/infra"
usage() { sed -n '2,12p' "$0"; exit 64; }
[ $# -eq 3 ] || usage
what="$1"; environment="$2"; version="$3"
case "$environment" in dev | staging | production) ;; *) usage ;; esac
[[ "$version" =~ ^[a-zA-Z0-9][a-zA-Z0-9._-]{0,99}$ ]] || { echo "not a version: $version" >&2; exit 64; }
python="${PYTHON:-python3}"
out="$infra/release/$environment"; mkdir -p "$out"

say() { printf '\n== %s\n' "$*"; }
value() { "$python" -c 'import json,sys; print(json.load(open(sys.argv[1], encoding="utf-8"))[sys.argv[2]])' "$out/release.json" "$1"; }

read_terraform() {
  (cd "$infra/terraform" && tofu init -reconfigure -input=false \
    -backend-config="environments/$environment.backend.hcl" >/dev/null && tofu output -json release) >"$out/release.json"
}

# name, container file, target
images() {
  cat <<LIST
hirevion-api backend/api/Dockerfile api
hirevion-code-runner backend/api/Dockerfile code-runner
hirevion-interview-agent backend/interview_agent/Dockerfile -
hirevion-vision-agent backend/vision_agent/Dockerfile -
hirevion-web recruitment-platform/Dockerfile -
hirevion-edge infra/images/edge/Dockerfile -
LIST
}
languages="python node java cpp go csharp"

build() {
  read_terraform
  local registry; registry="$(value REGISTRY)"
  # A version is one state of the source, for good.
  [ -z "$(git -C "$root" status --porcelain)" ] || { echo "commit your changes first" >&2; exit 1; }
  if az acr repository show-tags --name "${registry%%.*}" --repository hirevion-api --output tsv 2>/dev/null | grep -qx "$version"; then
    echo "$version is there already; versions are never built twice" >&2; exit 1
  fi
  az acr login --name "${registry%%.*}"
  while read -r name file target; do
    say "$name"
    local options=(--platform linux/amd64 --pull --provenance=true --sbom=true --push
      --label "org.opencontainers.image.revision=$(git -C "$root" rev-parse HEAD)"
      --file "$root/$file" --tag "$registry/$name:$version")
    [ "$target" = "-" ] || options+=(--target "$target")
    docker buildx build "${options[@]}" "$root" </dev/null
  done < <(images)
  for language in $languages; do
    say "hirevion-code-$language"
    docker buildx build --platform linux/amd64 --pull --push \
      --tag "$registry/hirevion-code-$language:$version" "$root/infrastructure/code-runner/$language"
  done
  say "Known holes in the images"
  # HIGH or CRITICAL with a fix available stops here, as in scripts/gates.sh.
  while read -r name _; do
    trivy image --severity HIGH,CRITICAL --ignore-unfixed --exit-code 1 --quiet "$registry/$name:$version" </dev/null
  done < <(images)
}

manifests() {
  kubectl kustomize "$infra/k8s/overlays/$environment" |
    "$python" "$infra/scripts/render.py" "$out/release.json" "$infra/k8s/overlays/$environment/answers.json" \
      --version "$version" >"$out/$version.yaml"
}

connect() {
  az aks get-credentials --resource-group "$(value RESOURCE_GROUP)" --name "$(value CLUSTER)" \
    --file "$out/kubeconfig" --overwrite-existing --only-show-errors
  export KUBECONFIG="$out/kubeconfig"
  kubelogin convert-kubeconfig --login azurecli
}

# The vendors' keys are put in by a person; without them the pods would hang while starting.
check_secrets() {
  local vault missing=""; vault="$(value VAULT)"
  local names; names="$(az keyvault secret list --vault-name "$vault" --query '[].name' --output tsv)"
  for secret in $(sed -n 's/^ *objectName: //p' "$out/$version.yaml" | sort -u); do
    grep -qx "$secret" <<<"$names" || missing="$missing $secret"
  done
  [ -z "$missing" ] || { echo "not in the vault $vault:$missing" >&2; exit 1; }
}

cluster_programs() {
  say "cert-manager"
  helm upgrade --install cert-manager oci://quay.io/jetstack/charts/cert-manager --version v1.22.0 \
    --namespace cert-manager --create-namespace --wait --timeout 10m \
    --values "$infra/k8s/cert-manager.yaml" \
    --set-string "serviceAccount.annotations.azure\.workload\.identity/client-id=$("$python" -c \
      'import json,sys; print(json.load(open(sys.argv[1], encoding="utf-8"))["CLIENT_IDS"]["cert-manager"])' "$out/release.json")"
}

# The new version's migrations, as a job of its own, before any service changes. The version that
# is running works with the new schema: every migration keeps to that rule.
migrate() {
  say "The database"
  # The accounts, settings and secrets it needs; nothing that runs.
  "$python" - "$out/$version.yaml" >"$out/before.yaml" <<'PY'
import sys, yaml
wanted = {"Namespace", "ServiceAccount", "ConfigMap", "SecretProviderClass", "NetworkPolicy", "CronJob"}
documents = [m for m in yaml.safe_load_all(open(sys.argv[1], encoding="utf-8")) if m and m["kind"] in wanted]
print(yaml.safe_dump_all(documents))
PY
  kubectl apply --server-side --force-conflicts --filename "$out/before.yaml" >/dev/null
  local job; job="migrate-$(tr '[:upper:]._' '[:lower:]--' <<<"$version" | cut -c1-40)-$(date +%s)"
  kubectl --namespace hirevion create job --from=cronjob/migrate "$job"
  # Whichever comes first: it is done, or it has given up.
  for _ in $(seq 1 180); do
    case "$(kubectl --namespace hirevion get job "$job" --output 'jsonpath={.status.conditions[?(@.status=="True")].type}')" in
      *Failed*) kubectl --namespace hirevion logs "job/$job" --tail 40 >&2 || true
        echo "The migration failed and changed nothing; the running version goes on. Stopping." >&2; exit 1 ;;
      *Complete*) kubectl --namespace hirevion logs "job/$job" --tail 3; return ;;
    esac
    sleep 10
  done
  echo "The migration has been running for half an hour: look at job/$job" >&2; exit 1
}

roll_out() {
  say "The services"
  kubectl apply --server-side --force-conflicts --filename "$out/$version.yaml"
  # The agents and LiveKit are new as soon as their new pods are up; the old ones stay beside them
  # until their last interview is over, which this doesn't wait for.
  local failed=""
  for name in api worker web edge collector interview-agent vision-agent; do
    kubectl --namespace hirevion rollout status "deployment/$name" --timeout 15m || failed="$failed $name"
  done
  if kubectl get namespace hirevion-media >/dev/null 2>&1; then
    for name in livekit egress; do
      kubectl --namespace hirevion-media rollout status "deployment/$name" --timeout 15m || failed="$failed $name"
    done
  fi
  [ -z "$failed" ] || { echo "didn't come up:$failed. The old pods still answer. Go back with: release.sh rollback $environment <the version before>" >&2; exit 1; }
}

# The machines that run candidates' code take the version called "current" when they start.
code_runners() {
  say "The code runners"
  local registry group set; registry="$(value REGISTRY)"; group="$(value RESOURCE_GROUP)"; set="$(value CODE_RUNNERS)"
  for name in code-runner $(printf 'code-%s ' $languages); do
    az acr import --name "${registry%%.*}" --source "$registry/hirevion-$name:$version" \
      --image "hirevion-$name:current" --force --output none
  done
  # One after the other: an answer that waits is run by the next.
  for instance in $(az vmss list-instances --resource-group "$group" --name "$set" --query '[].instanceId' --output tsv); do
    az vmss reimage --resource-group "$group" --name "$set" --instance-ids "$instance" --output none
  done
}

smoke() {
  say "Does it answer?"
  local domain; domain="$(value DOMAIN)"
  for address in "https://api.$domain/api/v1/health/ready" "https://app.$domain/" "https://candidate.$domain/" "https://eye.$domain/"; do
    curl --fail --silent --show-error --location --retry 5 --retry-delay 5 --retry-all-errors --max-time 20 --output /dev/null "$address"
    echo "yes: $address"
  done
}

case "$what" in
  build) build ;;
  show) [ -f "$out/release.json" ] || read_terraform; manifests; cat "$out/$version.yaml" ;;
  deploy)
    read_terraform; manifests; check_secrets; connect; cluster_programs; migrate; roll_out; code_runners
    if [ -n "${FIRST_RELEASE:-}" ]; then
      echo "Now let Front Door in: docs/runbooks/cloud-deployment.md, step 7."
    else smoke; fi
    say "$version is live in $environment" ;;
  rollback)
    # The services only. The database stays as it is: the earlier version works with it.
    read_terraform; manifests; check_secrets; connect; roll_out; code_runners; smoke
    say "$version is live again in $environment" ;;
  *) usage ;;
esac
