resource "azurerm_search_service" "app" {
  name                         = "srch-${local.name}-${local.suffix}"
  resource_group_name          = azurerm_resource_group.app.name
  location                     = azurerm_resource_group.app.location
  sku                          = "free" # one per subscription; no private endpoint
  local_authentication_enabled = false  # Entra ID only, no API keys
  tags                         = local.tags
}

# Create and change indexes, and read and write the documents in them.
resource "azurerm_role_assignment" "search" {
  for_each             = toset(["Search Service Contributor", "Search Index Data Contributor"])
  scope                = azurerm_search_service.app.id
  role_definition_name = each.value
  principal_id         = data.azurerm_client_config.current.object_id
}

output "search_endpoint" {
  value = "https://${azurerm_search_service.app.name}.search.windows.net"
}
