# Resumes, recordings, evidence and reports. The account has no shared keys (each service signs in
# as itself) and no public address: browsers and the desktop reach a file through the edge, with a
# link the API signed for that one file and a few minutes.

resource "azurerm_storage_account" "main" {
  name                = "${local.short_name}files"
  location            = azurerm_resource_group.main.location
  resource_group_name = azurerm_resource_group.main.name

  account_kind             = "StorageV2"
  account_tier             = "Standard"
  account_replication_type = var.size.storage_copies

  shared_access_key_enabled         = false
  default_to_oauth_authentication   = true
  public_network_access_enabled     = false
  allow_nested_items_to_be_public   = false
  cross_tenant_replication_enabled  = false
  local_user_enabled                = false
  https_traffic_only_enabled        = true
  min_tls_version                   = "TLS1_2"
  infrastructure_encryption_enabled = true

  blob_properties {
    # The product deletes recordings when their time is up (governance, PRD section 85). These days
    # are how long a wrong deletion can be undone, and the longest a deleted file can linger.
    versioning_enabled  = true
    change_feed_enabled = true
    delete_retention_policy {
      days = 14
    }
    container_delete_retention_policy {
      days = 14
    }
    # What storage/service.py sets on a developer's PC; here the services have no right to.
    cors_rule {
      allowed_origins    = ["https://${local.hosts.app}", "https://${local.hosts.candidate}", "http://tauri.localhost"]
      allowed_methods    = ["GET", "HEAD", "PUT", "OPTIONS"]
      allowed_headers    = ["content-type", "x-ms-blob-content-type", "x-ms-blob-type", "x-ms-version", "x-ms-date", "x-ms-client-request-id"]
      exposed_headers    = ["etag", "x-ms-request-id"]
      max_age_in_seconds = 3600
    }
  }

  network_rules {
    default_action = "Deny"
    bypass         = ["AzureServices"] # the backup vault
  }

  tags = local.tags

  lifecycle {
    prevent_destroy = true
  }
}

resource "azurerm_storage_container" "files" {
  name                  = "hirevion"
  storage_account_id    = azurerm_storage_account.main.id
  container_access_type = "private"

  lifecycle {
    prevent_destroy = true
  }
}

resource "azurerm_storage_management_policy" "main" {
  storage_account_id = azurerm_storage_account.main.id

  # Recordings are watched in the days after the interview and hardly ever later. "Cool" costs
  # half and opens at once; "archive" would take hours and is never used.
  rule {
    name    = "older-files-cost-less"
    enabled = true
    filters {
      blob_types   = ["blockBlob"]
      prefix_match = ["${azurerm_storage_container.files.name}/"]
    }
    actions {
      base_blob {
        tier_to_cool_after_days_since_modification_greater_than = 30
        tier_to_cold_after_days_since_modification_greater_than = 120
      }
      version {
        delete_after_days_since_creation = 14
      }
    }
  }
}

# Where LiveKit's recorder writes and the media worker reads, for a few minutes per interview
# (third_eye/egress.py). NFS has no keys either; only the cluster's subnets can mount it.
resource "azurerm_storage_account" "egress" {
  count               = local.self_hosted_media ? 1 : 0
  name                = "${local.short_name}egress"
  location            = azurerm_resource_group.main.location
  resource_group_name = azurerm_resource_group.main.name

  account_kind             = "FileStorage"
  account_tier             = "Premium"
  account_replication_type = "LRS"

  infrastructure_encryption_enabled = true

  shared_access_key_enabled       = false
  allow_nested_items_to_be_public = false
  public_network_access_enabled   = false
  local_user_enabled              = false
  min_tls_version                 = "TLS1_2"
  # NFS encrypts between machines by itself ("encryption in transit" of the mount) and is no HTTPS.
  https_traffic_only_enabled = false

  network_rules {
    default_action = "Deny"
    bypass         = ["None"]
  }
  tags = local.tags
}

resource "azurerm_storage_share" "egress" {
  count              = local.self_hosted_media ? 1 : 0
  name               = "egress"
  storage_account_id = azurerm_storage_account.egress[0].id
  enabled_protocol   = "NFS"
  quota              = 100
}
