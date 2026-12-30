# Copies of the files that a mistake, a program gone wrong or a stolen sign-in in the storage
# account can't reach. The database's copies are the server's own (database.tf); Redis holds
# nothing that isn't in the database.

resource "azurerm_data_protection_backup_vault" "main" {
  name                = local.name
  location            = azurerm_resource_group.main.location
  resource_group_name = azurerm_resource_group.main.name
  datastore_type      = "VaultStore"
  # Production's copies are in the partner region too, and can be restored there.
  redundancy                   = local.production ? "GeoRedundant" : "LocallyRedundant"
  cross_region_restore_enabled = local.production ? true : null
  soft_delete                  = "On"
  retention_duration_in_days   = 14
  tags                         = local.tags

  identity {
    type = "SystemAssigned"
  }
}

resource "azurerm_role_assignment" "backup" {
  scope                = azurerm_storage_account.main.id
  role_definition_name = "Storage Account Backup Contributor"
  principal_id         = azurerm_data_protection_backup_vault.main.identity[0].principal_id
  principal_type       = "ServicePrincipal"
}

resource "azurerm_data_protection_backup_policy_blob_storage" "files" {
  name     = "files"
  vault_id = azurerm_data_protection_backup_vault.main.id
  # Every night at 01:30 in India, kept for 30 days. That is also the longest a file that a
  # candidate had erased lives on in a copy: the privacy notice and the DPDP register say so.
  backup_repeating_time_intervals  = ["R/2027-01-01T20:00:00+00:00/P1D"]
  time_zone                        = "India Standard Time"
  vault_default_retention_duration = "P30D"
}

resource "azurerm_data_protection_backup_instance_blob_storage" "files" {
  name                            = "files"
  vault_id                        = azurerm_data_protection_backup_vault.main.id
  location                        = azurerm_resource_group.main.location
  storage_account_id              = azurerm_storage_account.main.id
  storage_account_container_names = [azurerm_storage_container.files.name]
  backup_policy_id                = azurerm_data_protection_backup_policy_blob_storage.files.id
  depends_on                      = [azurerm_role_assignment.backup]
}
