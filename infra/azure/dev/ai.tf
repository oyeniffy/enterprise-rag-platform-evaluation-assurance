data "azurerm_client_config" "current" {}

locals {
  # Globally unique names need a suffix; this one is stable per subscription.
  suffix = substr(sha1(data.azurerm_subscription.current.id), 0, 6)
}

resource "azurerm_cognitive_account" "openai" {
  name                  = "oai-${local.name}-${local.suffix}"
  location              = azurerm_resource_group.app.location
  resource_group_name   = azurerm_resource_group.app.name
  kind                  = "OpenAI"
  sku_name              = "S0"
  custom_subdomain_name = "oai-${local.name}-${local.suffix}"
  local_auth_enabled    = false # Entra ID only, no API keys
  tags                  = local.tags
}

resource "azurerm_cognitive_deployment" "chat" {
  name                   = "chat"
  cognitive_account_id   = azurerm_cognitive_account.openai.id
  version_upgrade_option = "NoAutoUpgrade" # evaluation results stay comparable

  model {
    format  = "OpenAI"
    name    = "gpt-4.1-mini"
    version = "2025-04-14"
  }

  sku {
    name     = "GlobalStandard"
    capacity = 20 # thousand tokens per minute
  }
}

resource "azurerm_role_assignment" "openai_user" {
  scope                = azurerm_cognitive_account.openai.id
  role_definition_name = "Cognitive Services OpenAI User"
  principal_id         = data.azurerm_client_config.current.object_id
}

resource "azurerm_key_vault" "app" {
  name                       = "kv-ragp-${var.environment}-${local.suffix}"
  location                   = azurerm_resource_group.app.location
  resource_group_name        = azurerm_resource_group.app.name
  tenant_id                  = data.azurerm_client_config.current.tenant_id
  sku_name                   = "standard"
  rbac_authorization_enabled = true
  soft_delete_retention_days = 7
  purge_protection_enabled   = false # dev only, so destroy stays clean
  tags                       = local.tags
}

output "openai_endpoint" {
  value = azurerm_cognitive_account.openai.endpoint
}

output "openai_deployment" {
  value = azurerm_cognitive_deployment.chat.name
}

output "key_vault_name" {
  value = azurerm_key_vault.app.name
}

resource "azurerm_cognitive_deployment" "embedding" {
  name                   = "embedding"
  cognitive_account_id   = azurerm_cognitive_account.openai.id
  version_upgrade_option = "NoAutoUpgrade" # changing the model means re-indexing

  model {
    format  = "OpenAI"
    name    = "text-embedding-3-small"
    version = "1"
  }

  sku {
    name     = "GlobalStandard"
    capacity = 50 # thousand tokens per minute
  }

  # Azure rejects two deployment changes on one account at the same time.
  depends_on = [azurerm_cognitive_deployment.chat]
}

output "openai_embedding_deployment" {
  value = azurerm_cognitive_deployment.embedding.name
}
