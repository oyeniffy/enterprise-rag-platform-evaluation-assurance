#!/usr/bin/env bash
# Creates the Azure Storage account that holds Terraform state. Costs cents per month.
# Safe to run twice: it reuses what exists. Writes infra/azure/dev/backend.hcl (git-ignored).
# Needs: az login. Changes nothing outside the state resource group.
set -euo pipefail

LOCATION="${LOCATION:-uksouth}"
RG="${STATE_RG:-rg-ragplatform-tfstate}"
CONTAINER="tfstate"
STATE_KEY="dev.tfstate"
OUT="infra/azure/dev/backend.hcl"
TAGS=(project=enterprise-rag-platform purpose=terraform-state managed_by=bootstrap-script)

az account show > /dev/null 2>&1 || { echo "Not signed in. Run: az login" >&2; exit 2; }
echo "Subscription: $(az account show --query name -o tsv)"
echo "Region: $LOCATION   Resource group: $RG"

az group create --name "$RG" --location "$LOCATION" --tags "${TAGS[@]}" --output none

ACCOUNT="$(az storage account list --resource-group "$RG" \
  --query "[?tags.purpose=='terraform-state'].name | [0]" -o tsv)"
if [ -z "$ACCOUNT" ]; then
  ACCOUNT="ragtf$(python -c 'import secrets; print(secrets.token_hex(6))')"
  echo "Creating storage account $ACCOUNT ..."
  az storage account create --name "$ACCOUNT" --resource-group "$RG" --location "$LOCATION" \
    --sku Standard_LRS --kind StorageV2 --min-tls-version TLS1_2 \
    --allow-blob-public-access false --https-only true --tags "${TAGS[@]}" --output none
  az storage account blob-service-properties update --account-name "$ACCOUNT" \
    --resource-group "$RG" --enable-versioning true --output none
else
  echo "Reusing storage account $ACCOUNT"
fi

AZURE_STORAGE_ACCOUNT="$ACCOUNT"
AZURE_STORAGE_KEY="$(az storage account keys list --resource-group "$RG" \
  --account-name "$ACCOUNT" --query "[0].value" -o tsv)"
export AZURE_STORAGE_ACCOUNT AZURE_STORAGE_KEY
az storage container create --name "$CONTAINER" --output none

cat > "$OUT" <<HCL
resource_group_name  = "$RG"
storage_account_name = "$ACCOUNT"
container_name       = "$CONTAINER"
key                  = "$STATE_KEY"
HCL

echo
echo "Done. Wrote $OUT (not a secret, and git-ignored)."
echo "Before running terraform, in the same terminal:"
echo "  export ARM_SUBSCRIPTION_ID=\$(az account show --query id -o tsv)"
echo "  export ARM_ACCESS_KEY=\$(az storage account keys list -g $RG -n $ACCOUNT --query '[0].value' -o tsv)"
echo "To remove everything this script made: az group delete --name $RG"
