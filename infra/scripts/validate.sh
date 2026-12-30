#!/usr/bin/env bash
# Checks the cloud's code without an account, and without making anything:
#   bash infra/scripts/validate.sh            everything
#   bash infra/scripts/validate.sh terraform  or: manifests, policies, security
#   bash infra/scripts/validate.sh images     builds each container once (10 GB, half an hour);
#                                             not part of "everything". BUILDER names a builder.
# It needs tofu, tflint, trivy, kubectl and kubeconform on the PATH or in $TOOLS (the versions it
# was written with are in infra/README.md), and Python with the repository's packages.
set -euo pipefail
root="$(cd "$(dirname "$0")/../.." && pwd)"; infra="$root/infra"
[ -z "${TOOLS:-}" ] || PATH="$TOOLS:$PATH"
python="${PYTHON:-python3}"
work="${WORK:-$(mktemp -d)}"; mkdir -p "$work"
export TF_DATA_DIR="${TF_DATA_DIR:-$work/tofu}" TF_IN_AUTOMATION=1
part="${1:-all}"
say() { printf '\n== %s\n' "$*"; }
wants() { [ "$part" = all ] || [ "$part" = "$1" ]; }

if wants terraform; then
  cd "$infra/terraform"
  say "Written in the usual form"; tofu fmt -check -recursive -diff
  say "Makes sense to the providers"; tofu init -backend=false -input=false -no-color >"$work/init.txt" || { cat "$work/init.txt"; exit 1; }
  tofu validate -no-color
  say "Linter"; tflint --init >/dev/null; tflint --format compact
  for environment in dev staging production; do tflint --format compact --var-file="environments/$environment.tfvars"; done
  say "Every environment, planned against made-up providers"
  tofu test -no-color -var-file=environments/people.example.tfvars
fi

if wants manifests; then
  cd "$root"
  for environment in dev staging production; do
    say "Manifests of $environment"
    kubectl kustomize "infra/k8s/overlays/$environment" |
      "$python" infra/scripts/render.py infra/tests/release.example.json "infra/k8s/overlays/$environment/answers.json" \
        --version 1.0.0 >"$work/$environment.yaml"
    kubeconform -strict -summary -kubernetes-version 1.34.0 -schema-location default \
      -schema-location 'https://raw.githubusercontent.com/datreeio/CRDs-catalog/main/{{.Group}}/{{.ResourceKind}}_{{.ResourceAPIVersion}}.json' \
      "$work/$environment.yaml"
  done
fi

if wants policies; then
  say "Our own rules"
  cd "$root" && "$python" -m pytest -q infra/tests -p no:cacheprovider
fi

if wants security; then
  say "Security scanner"
  cd "$root"
  # What it finds and we accept is in .trivyignore.yaml, each with its reason.
  trivy config --quiet --exit-code 1 --severity MEDIUM,HIGH,CRITICAL --ignorefile infra/.trivyignore.yaml \
    --tf-vars infra/terraform/environments/production.tfvars infra/terraform
  "$0" manifests >/dev/null
  trivy config --quiet --exit-code 1 --severity MEDIUM,HIGH,CRITICAL --ignorefile infra/.trivyignore.yaml "$work/production.yaml"
fi
if [ "$part" = images ]; then
  # The same list as a release builds, one after the other, kept in the builder's cache only.
  grep '^hirevion-' "$infra/scripts/release.sh" | while read -r name file target; do
    say "$name"
    options=(--progress=plain --output type=cacheonly -f "$root/$file")
    [ "$target" = - ] || options+=(--target "$target")
    [ -z "${BUILDER:-}" ] || options+=(--builder "$BUILDER")
    docker buildx build "${options[@]}" "$root" </dev/null >"$work/$name.txt" 2>&1 ||
      { tail -n 40 "$work/$name.txt"; exit 1; }
  done
fi
say "Good"
