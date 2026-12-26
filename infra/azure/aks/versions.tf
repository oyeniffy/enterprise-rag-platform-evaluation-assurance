terraform {
  required_version = ">= 1.6"

  required_providers {
    azurerm = {
      source  = "hashicorp/azurerm"
      version = "~> 4.0"
    }
  }

  # Partial configuration: the storage account details come from backend.hcl
  # (written by infra/azure/bootstrap.sh, not committed) and the access key from
  # the ARM_ACCESS_KEY environment variable.
  backend "azurerm" {}
}

provider "azurerm" {
  features {}
  # The subscription comes from ARM_SUBSCRIPTION_ID, never from a file.
  # Providers are registered once by hand; Terraform does not try to register them.
  resource_provider_registrations = "none"
}
