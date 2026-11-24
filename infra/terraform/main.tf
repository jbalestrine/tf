terraform {
  required_version = ">= 1.5.0"
  required_providers {
    azurerm = {
      source  = "hashicorp/azurerm"
      version = "~> 3.80"
    }
    random = {
      source  = "hashicorp/random"
      version = "~> 3.5"
    }
  }
}

provider "azurerm" {
  features {
    key_vault {
      purge_soft_delete_on_destroy    = false
      recover_soft_deleted_key_vaults = true
    }
  }
}

data "azurerm_client_config" "current" {}

resource "random_string" "suffix" {
  length  = 6
  special = false
  upper   = false
}

locals {
  name_prefix   = "${var.app_name}-${var.environment}"
  unique_suffix = random_string.suffix.result
  storage_name  = substr("stmc${replace(var.environment, "-", "")}${local.unique_suffix}", 0, 24)
  kv_name       = substr("kv-mc-${var.environment}-${local.unique_suffix}", 0, 24)
  secret_key    = length(var.flask_secret_key) > 0 ? var.flask_secret_key : "mc-secret-${random_string.suffix.result}-${sha256(var.app_name)}"
}

resource "azurerm_resource_group" "rg" {
  name     = "rg-${local.name_prefix}"
  location = var.location
  tags = {
    Application = "MasterChief"
    Environment = var.environment
  }
}

resource "azurerm_log_analytics_workspace" "log" {
  name                = "log-${local.name_prefix}-${local.unique_suffix}"
  location            = azurerm_resource_group.rg.location
  resource_group_name = azurerm_resource_group.rg.name
  sku                 = "PerGB2018"
  retention_in_days   = 30
}

resource "azurerm_application_insights" "ai" {
  name                = "ai-${local.name_prefix}-${local.unique_suffix}"
  location            = azurerm_resource_group.rg.location
  resource_group_name = azurerm_resource_group.rg.name
  workspace_id        = azurerm_log_analytics_workspace.log.id
  application_type    = "web"
}

resource "azurerm_storage_account" "st" {
  name                     = local.storage_name
  resource_group_name      = azurerm_resource_group.rg.name
  location                 = azurerm_resource_group.rg.location
  account_tier             = "Standard"
  account_replication_type = "LRS"
  min_tls_version          = "TLS1_2"
}

resource "azurerm_storage_share" "data" {
  name                 = "masterchief-data"
  storage_account_name = azurerm_storage_account.st.name
  quota                = 100
}

resource "azurerm_key_vault" "kv" {
  name                       = local.kv_name
  location                   = azurerm_resource_group.rg.location
  resource_group_name        = azurerm_resource_group.rg.name
  tenant_id                  = data.azurerm_client_config.current.tenant_id
  sku_name                   = "standard"
  soft_delete_retention_days = 7
}

resource "azurerm_key_vault_secret" "flask_secret" {
  name         = "FlaskSecretKey"
  value        = local.secret_key
  key_vault_id = azurerm_key_vault.kv.id
}

resource "azurerm_service_plan" "plan" {
  name                = "plan-${local.name_prefix}-${local.unique_suffix}"
  location            = azurerm_resource_group.rg.location
  resource_group_name = azurerm_resource_group.rg.name
  os_type             = "Linux"
  sku_name            = var.sku_name
}

resource "azurerm_linux_web_app" "app" {
  name                = "app-${local.name_prefix}-${local.unique_suffix}"
  location            = azurerm_resource_group.rg.location
  resource_group_name = azurerm_resource_group.rg.name
  service_plan_id     = azurerm_service_plan.plan.id
  https_only          = true

  identity {
    type = "SystemAssigned"
  }

  site_config {
    always_on        = var.sku_name != "B1"
    http2_enabled    = true
    minimum_tls_version = "1.2"
    app_command_line = "python main.py --host 0.0.0.0 --port 8080"

    application_stack {
      python_version = "3.11"
    }
  }

  app_settings = {
    "PORT"                                  = "8080"
    "WEBSITES_PORT"                         = "8080"
    "SCM_DO_BUILD_DURING_DEPLOYMENT"        = "true"
    "APPLICATIONINSIGHTS_CONNECTION_STRING" = azurerm_application_insights.ai.connection_string
    "FLASK_SECRET_KEY"                      = "@Microsoft.KeyVault(VaultName=${azurerm_key_vault.kv.name};SecretName=FlaskSecretKey)"
  }

  storage_account {
    name         = "masterchiefDataMount"
    type         = "AzureFiles"
    account_name = azurerm_storage_account.st.name
    share_name   = azurerm_storage_share.data.name
    access_key   = azurerm_storage_account.st.primary_access_key
    mount_path   = "/home/site/wwwroot/data"
  }
}

resource "azurerm_key_vault_access_policy" "app_policy" {
  key_vault_id = azurerm_key_vault.kv.id
  tenant_id    = data.azurerm_client_config.current.tenant_id
  object_id    = azurerm_linux_web_app.app.identity[0].principal_id

  secret_permissions = [
    "Get",
    "List",
  ]
}
