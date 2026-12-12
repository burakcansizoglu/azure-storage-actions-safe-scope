terraform {
  required_version = ">= 1.8.0"
  required_providers {
    azurerm = { source = "hashicorp/azurerm", version = "~> 4.0" }
    azapi   = { source = "Azure/azapi", version = "~> 2.0" }
    random  = { source = "hashicorp/random", version = "~> 3.6" }
  }
}

variable "subscription_id" { type = string }
variable "location" {
  type    = string
  default = "northeurope"
}
variable "run_id" {
  type    = string
  default = "nx-blog-storage-actions"
}

provider "azurerm" {
  subscription_id                 = var.subscription_id
  resource_provider_registrations = "none"
  storage_use_azuread              = true
  features {}
}
provider "azapi" { subscription_id = var.subscription_id }

resource "random_id" "suffix" { byte_length = 4 }
locals {
  suffix = random_id.suffix.hex
  tags   = { RunId = var.run_id, Purpose = "NextrazenBlogLab", DeleteAfterLab = "true" }
}
resource "azurerm_resource_group" "lab" {
  name     = "nx-blog-sa-${local.suffix}"
  location = var.location
  tags     = local.tags
}
resource "azurerm_storage_account" "lab" {
  name                            = "nxblogsa${local.suffix}"
  resource_group_name             = azurerm_resource_group.lab.name
  location                        = azurerm_resource_group.lab.location
  account_tier                    = "Standard"
  account_replication_type        = "LRS"
  account_kind                    = "StorageV2"
  min_tls_version                 = "TLS1_2"
  allow_nested_items_to_be_public = false
  shared_access_key_enabled       = false
  network_rules {
    default_action = "Allow"
    bypass         = ["AzureServices"]
  }
  tags                            = local.tags
}
resource "azapi_resource" "task" {
  type      = "Microsoft.StorageActions/storageTasks@2023-01-01"
  name      = "nxtask${local.suffix}"
  parent_id = azurerm_resource_group.lab.id
  location  = var.location
  tags      = local.tags
  body = {
    identity = { type = "SystemAssigned" }
    properties = {
      description = "Synthetic canary tags; no delete or immutability operation"
      enabled     = true
      action = {
        if = {
          condition = "[[and(equals(Container.Name, 'fixtures'), endsWith_cs(Name, '.json'))]]"
          operations = [{
            name       = "SetBlobTags"
            parameters = { stage = "raw", review = "canary" }
            onSuccess  = "continue"
            onFailure  = "break"
          }]
        }
      }
    }
  }
}
resource "azurerm_role_assignment" "task_data" {
  scope                = azurerm_storage_account.lab.id
  role_definition_name = "Storage Actions Blob Data Operator"
  principal_id         = azapi_resource.task.output.identity.principalId
}
output "resource_group" { value = azurerm_resource_group.lab.name }
output "storage_account" { value = azurerm_storage_account.lab.name }
output "storage_task_id" { value = azapi_resource.task.id }
