# OpenTofu 1.11 or Terraform 1.11 and later: the first with values that are used but never written
# to the state ("ephemeral" and "write-only"). Every secret here is one of those.
terraform {
  required_version = ">= 1.11"

  required_providers {
    azurerm = {
      source  = "hashicorp/azurerm"
      version = "~> 4.0"
    }
    azapi = {
      source  = "azure/azapi"
      version = "~> 2.14"
    }
    random = {
      source  = "hashicorp/random"
      version = "~> 3.9"
    }
    tls = {
      source  = "hashicorp/tls"
      version = "~> 4.4"
    }
  }

  # The state's place comes from environments/<name>.backend.hcl (docs/runbooks/cloud-deployment.md).
  backend "azurerm" {
    use_azuread_auth = true
  }
}

provider "azurerm" {
  # Reads and writes blobs and queues as the person or pipeline that is signed in: the storage
  # accounts have no shared keys.
  storage_use_azuread = true
  subscription_id     = var.subscription_id

  features {
    key_vault {
      # A deleted vault can be brought back for 90 days; destroying must not skip that.
      purge_soft_delete_on_destroy = false
    }
    resource_group {
      prevent_deletion_if_contains_resources = true
    }
  }
}

provider "azapi" {
  subscription_id = var.subscription_id
}
