# Short-lived AKS environment, kept in its own state so it can be destroyed on its own.
# It needs the dev environment (the Azure OpenAI account) to exist first.

data "azurerm_subscription" "current" {}

locals {
  name   = "ragplatform-aks"
  suffix = substr(sha1(data.azurerm_subscription.current.id), 0, 6)

  tags = {
    project     = "enterprise-rag-platform"
    environment = "aks-demo"
    managed_by  = "terraform"
  }
}

data "azurerm_cognitive_account" "openai" {
  name                = "oai-ragplatform-dev-${local.suffix}"
  resource_group_name = "rg-ragplatform-dev"
}

resource "azurerm_resource_group" "aks" {
  name     = "rg-${local.name}"
  location = var.location
  tags     = local.tags
}

resource "azurerm_container_registry" "app" {
  name                = "acrragplatform${local.suffix}"
  resource_group_name = azurerm_resource_group.aks.name
  location            = azurerm_resource_group.aks.location
  sku                 = "Basic"
  admin_enabled       = false # no registry passwords
  tags                = local.tags
}

resource "azurerm_kubernetes_cluster" "app" {
  name                      = "aks-ragplatform-demo"
  resource_group_name       = azurerm_resource_group.aks.name
  location                  = azurerm_resource_group.aks.location
  dns_prefix                = "ragplatform-demo"
  sku_tier                  = "Free"
  oidc_issuer_enabled       = true
  workload_identity_enabled = true
  tags                      = local.tags

  default_node_pool {
    name       = "system"
    node_count = 1
    vm_size    = var.node_size
  }

  identity {
    type = "SystemAssigned"
  }

  # Cilium enforces the NetworkPolicy objects; without an engine they are silently ignored.
  network_profile {
    network_plugin      = "azure"
    network_plugin_mode = "overlay"
    network_data_plane  = "cilium"
    network_policy      = "cilium"
  }
}

resource "azurerm_role_assignment" "pull" {
  scope                = azurerm_container_registry.app.id
  role_definition_name = "AcrPull"
  principal_id         = azurerm_kubernetes_cluster.app.kubelet_identity[0].object_id
}

# The application's own identity: it can call the model and nothing else.
resource "azurerm_user_assigned_identity" "app" {
  name                = "id-${local.name}-app"
  resource_group_name = azurerm_resource_group.aks.name
  location            = azurerm_resource_group.aks.location
  tags                = local.tags
}

resource "azurerm_federated_identity_credential" "app" {
  name                = "rag-app"
  resource_group_name = azurerm_resource_group.aks.name
  parent_id           = azurerm_user_assigned_identity.app.id
  audience            = ["api://AzureADTokenExchange"]
  issuer              = azurerm_kubernetes_cluster.app.oidc_issuer_url
  subject             = "system:serviceaccount:rag:rag-app" # namespace rag, account rag-app
}

resource "azurerm_role_assignment" "openai" {
  scope                = data.azurerm_cognitive_account.openai.id
  role_definition_name = "Cognitive Services OpenAI User"
  principal_id         = azurerm_user_assigned_identity.app.principal_id
}

data "azurerm_search_service" "app" {
  name                = "srch-ragplatform-dev-${local.suffix}"
  resource_group_name = "rg-ragplatform-dev"
}

# The app creates its own index, so it needs both roles on this one service.
resource "azurerm_role_assignment" "search" {
  for_each             = toset(["Search Service Contributor", "Search Index Data Contributor"])
  scope                = data.azurerm_search_service.app.id
  role_definition_name = each.value
  principal_id         = azurerm_user_assigned_identity.app.principal_id
}
