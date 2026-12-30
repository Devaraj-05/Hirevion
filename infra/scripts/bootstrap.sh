#!/usr/bin/env bash
# Makes the place where Terraform keeps its state, once, before anything else exists.
#   bash infra/scripts/bootstrap.sh
# Sign in first: az login; az account set --subscription <id>. Running it twice changes nothing.
set -euo pipefail
here="$(cd "$(dirname "$0")/.." && pwd)"
location="${LOCATION:-centralindia}"
value() { sed -n "s/^$1 *= *\"\(.*\)\"/\1/p" "$here/terraform/environments/production.backend.hcl"; }
group="$(value resource_group_name)"; account="$(value storage_account_name)"

az group create --name "$group" --location "$location" --output none
# The state names everything we have, so: no shared keys, no public containers, and every earlier
# version kept for a month. It holds no secret (infra/terraform/secrets.tf).
az storage account create --name "$account" --resource-group "$group" --location "$location" \
  --sku Standard_ZRS --kind StorageV2 --min-tls-version TLS1_2 --https-only true \
  --allow-blob-public-access false --allow-shared-key-access false --output none
az storage account blob-service-properties update --account-name "$account" --resource-group "$group" \
  --enable-versioning true --enable-delete-retention true --delete-retention-days 30 --output none
me="$(az ad signed-in-user show --query id --output tsv)"
scope="$(az storage account show --name "$account" --resource-group "$group" --query id --output tsv)"
az role assignment create --assignee-object-id "$me" --assignee-principal-type User \
  --role "Storage Blob Data Contributor" --scope "$scope" --output none
for environment in dev staging production; do
  az storage container create --name "$environment" --account-name "$account" --auth-mode login --output none
done
# What the templates use and a new subscription has switched off.
for provider in Microsoft.ContainerService Microsoft.Cdn Microsoft.DBforPostgreSQL Microsoft.Cache \
  Microsoft.DataProtection Microsoft.AlertsManagement Microsoft.Monitor Microsoft.Insights; do
  az provider register --namespace "$provider" --output none
done
az feature register --namespace Microsoft.Compute --name EncryptionAtHost --output none
echo "The state goes to $account. It may take ten minutes until Azure knows your new right to it."
