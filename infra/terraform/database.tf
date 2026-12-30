# PostgreSQL 17 with pgvector. It has an address inside the network only. Row-level security, not
# this server, keeps organisations apart; the administrator here is no superuser, and the
# migrations need none (docs/architecture/adr/0171-the-cloud-as-code.md, "Proved").

resource "azurerm_postgresql_flexible_server" "main" {
  name                = "${local.name}-${var.name_suffix}"
  location            = azurerm_resource_group.main.location
  resource_group_name = azurerm_resource_group.main.name
  version             = "17"

  delegated_subnet_id           = azurerm_subnet.main["postgres"].id
  private_dns_zone_id           = azurerm_private_dns_zone.main["postgres"].id
  public_network_access_enabled = false

  administrator_login               = "hirevion_admin"
  administrator_password_wo         = ephemeral.random_password.database["postgres-admin-password"].result
  administrator_password_wo_version = var.secrets_version

  sku_name          = var.size.postgres_sku
  storage_mb        = var.size.postgres_storage_mb
  auto_grow_enabled = true
  zone              = var.size.zones[0]

  # Any minute of the last weeks can be brought back; the copy in the partner region is for the
  # day the whole region is gone (docs/runbooks/cloud-disaster-recovery.md).
  backup_retention_days        = var.size.backup_days
  geo_redundant_backup_enabled = local.production

  dynamic "high_availability" {
    for_each = var.size.postgres_standby ? [1] : []
    content {
      mode                      = "ZoneRedundant"
      standby_availability_zone = var.size.zones[1]
    }
  }

  # Sunday, 02:00 in India.
  maintenance_window {
    day_of_week  = 6
    start_hour   = 20
    start_minute = 30
  }

  tags       = local.tags
  depends_on = [azurerm_private_dns_zone_virtual_network_link.main]

  lifecycle {
    prevent_destroy = true
    # After a failover the standby is the main one. That is no reason to move it back.
    ignore_changes = [zone, high_availability[0].standby_availability_zone]
  }
}

resource "azurerm_postgresql_flexible_server_configuration" "main" {
  for_each = {
    "azure.extensions"                    = "VECTOR,PG_TRGM,CITEXT"
    "require_secure_transport"            = "ON"
    "ssl_min_protocol_version"            = "TLSv1.2"
    "log_min_duration_statement"          = "1000"
    "log_connections"                     = "ON"
    "log_checkpoints"                     = "ON"
    "connection_throttle.enable"          = "ON"
    "idle_in_transaction_session_timeout" = "300000"
  }
  name      = each.key
  server_id = azurerm_postgresql_flexible_server.main.id
  value     = each.value
}

resource "azurerm_postgresql_flexible_server_database" "main" {
  name      = "hirevion"
  server_id = azurerm_postgresql_flexible_server.main.id
  charset   = "UTF8"
  collation = "en_US.utf8"

  lifecycle {
    prevent_destroy = true
  }
}
