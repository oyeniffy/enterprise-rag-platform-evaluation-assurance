output "resource_group_name" {
  description = "The resource group that holds this environment."
  value       = azurerm_resource_group.app.name
}

output "location" {
  value = azurerm_resource_group.app.location
}

output "vnet_name" {
  value = azurerm_virtual_network.app.name
}

output "aks_subnet_id" {
  value = azurerm_subnet.aks.id
}

output "data_subnet_id" {
  value = azurerm_subnet.data.id
}
