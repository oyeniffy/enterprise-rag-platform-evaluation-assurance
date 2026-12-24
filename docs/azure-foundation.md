# Azure foundation (dev)

Terraform in `infra/azure/dev` creates:

- Resource group `rg-ragplatform-dev`
- Monthly budget of 100 with email alerts (alerts do not stop spending)
- Virtual network `vnet-ragplatform-dev` with subnets `snet-aks` and `snet-data`

## Remote state

Terraform cannot create the storage that holds its own state, so a script does it once:

```bash
az login
az provider register -n Microsoft.Storage --wait   # new subscriptions only
az provider register -n Microsoft.Network --wait   # new subscriptions only
bash infra/azure/bootstrap.sh
```

It creates resource group `rg-ragplatform-tfstate` with a storage account
(HTTPS only, TLS 1.2, no public blob access, blob versioning) and writes
`infra/azure/dev/backend.hcl`, which is git-ignored.

## Deploy

In each new terminal (account name is in `backend.hcl`):

```bash
export ARM_SUBSCRIPTION_ID=$(az account show --query id -o tsv)
export ARM_ACCESS_KEY=$(az storage account keys list -g rg-ragplatform-tfstate \
  -n <storage-account-name> --query '[0].value' -o tsv)
export TF_VAR_alert_emails='["you@example.com"]'
cd infra/azure/dev
terraform init -backend-config=backend.hcl
terraform plan -out=tfplan
terraform apply tfplan
```

## Remove

```bash
terraform destroy                                  # dev environment
az group delete --name rg-ragplatform-tfstate      # state storage, last
```

CI runs `terraform fmt -check` and `validate` without Azure credentials.
