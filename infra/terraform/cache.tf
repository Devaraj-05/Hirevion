# Azure Managed Redis: the queues' streams, locks, limits and LiveKit's own notes. The queues'
# source is the outbox in PostgreSQL, so losing this loses no work, only the place in line.
#
# It is made with azapi because azurerm reads the access keys into the state. LiveKit can sign in
# with a password only, so keys can't be switched off.

resource "azapi_resource" "redis" {
  type      = "Microsoft.Cache/redisEnterprise@2025-07-01"
  name      = "${local.name}-${var.name_suffix}"
  parent_id = azurerm_resource_group.main.id
  location  = azurerm_resource_group.main.location
  tags      = local.tags
  body = {
    sku = { name = var.size.redis_sku }
    properties = {
      minimumTlsVersion   = "1.2"
      highAvailability    = var.size.redis_standby ? "Enabled" : "Disabled"
      publicNetworkAccess = "Disabled"
    }
  }
  response_export_values = ["properties.hostName"]
}

resource "azapi_resource" "redis_database" {
  type      = "Microsoft.Cache/redisEnterprise/databases@2025-07-01"
  name      = "default"
  parent_id = azapi_resource.redis.id
  body = {
    properties = {
      clientProtocol = "Encrypted"
      port           = 10000
      # One shard as every client expects it; the services use several keys in one transaction.
      clusteringPolicy = "NoCluster"
      # A full store must say so instead of dropping a queue's messages.
      evictionPolicy           = "NoEviction"
      accessKeysAuthentication = "Enabled"
      persistence              = { aofEnabled = true, aofFrequency = "1s", rdbEnabled = false }
    }
  }
  response_export_values = []
}

ephemeral "azapi_resource_action" "redis_keys" {
  type                   = "Microsoft.Cache/redisEnterprise/databases@2025-07-01"
  resource_id            = azapi_resource.redis_database.id
  action                 = "listKeys"
  response_export_values = ["primaryKey"]
}
