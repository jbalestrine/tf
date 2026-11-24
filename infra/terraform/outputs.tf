output "app_url" {
  description = "Public HTTPS URL for MasterChief"
  value       = "https://${azurerm_linux_web_app.app.default_hostname}"
}

output "web_app_name" {
  description = "Name of the Linux Web App"
  value       = azurerm_linux_web_app.app.name
}

output "resource_group_name" {
  description = "Resource Group containing MasterChief"
  value       = azurerm_resource_group.rg.name
}

output "storage_account_name" {
  description = "Azure Storage Account providing persistent volume"
  value       = azurerm_storage_account.st.name
}

output "key_vault_name" {
  description = "Azure Key Vault securing application secrets"
  value       = azurerm_key_vault.kv.name
}
