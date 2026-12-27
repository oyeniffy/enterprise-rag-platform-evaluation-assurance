output "resource_group_name" {
  value = azurerm_resource_group.aks.name
}

output "cluster_name" {
  value = azurerm_kubernetes_cluster.app.name
}

output "registry_name" {
  value = azurerm_container_registry.app.name
}

output "registry_login_server" {
  value = azurerm_container_registry.app.login_server
}

output "app_client_id" {
  value = azurerm_user_assigned_identity.app.client_id
}

output "openai_endpoint" {
  value = data.azurerm_cognitive_account.openai.endpoint
}

output "search_endpoint" {
  value = "https://${data.azurerm_search_service.app.name}.search.windows.net"
}
