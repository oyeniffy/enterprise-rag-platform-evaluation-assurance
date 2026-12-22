output "resource_group_name" {
  description = "The resource group that holds this environment."
  value       = azurerm_resource_group.app.name
}

output "location" {
  value = azurerm_resource_group.app.location
}
