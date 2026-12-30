# What the release needs to know (infra/scripts/render.py puts these into the manifests). No
# secret is among them.
output "release" {
  description = "Addresses and names for infra/k8s. Save it with: tofu output -json release"
  value = {
    ENVIRONMENT     = var.environment
    LOCATION        = var.location
    LIVEKIT_MODE    = var.livekit_mode
    RESOURCE_GROUP  = azurerm_resource_group.main.name
    CLUSTER         = azurerm_kubernetes_cluster.main.name
    NODE_GROUP      = "${local.name}-nodes"
    CODE_RUNNERS    = azurerm_linux_virtual_machine_scale_set.code_runner.name
    REGISTRY        = azurerm_container_registry.main.login_server
    TENANT_ID       = data.azurerm_client_config.current.tenant_id
    SUBSCRIPTION_ID = var.subscription_id
    VAULT           = azurerm_key_vault.main.name
    DOMAIN          = var.domain
    FRONT_DOOR_ID   = azurerm_cdn_frontdoor_profile.main.resource_guid
    POD_RANGE       = local.pod_range
    STORES_RANGE    = local.subnets.private
    POSTGRES_RANGE  = local.subnets.postgres
    EDGE_RANGE      = local.subnets.edge

    POSTGRES_HOST     = azurerm_postgresql_flexible_server.main.fqdn
    VALKEY_HOST       = azapi_resource.redis.output.properties.hostName
    STORAGE_ACCOUNT   = azurerm_storage_account.main.name
    STORAGE_HOST      = azurerm_storage_account.main.primary_blob_host
    STORAGE_CONTAINER = azurerm_storage_container.files.name
    EGRESS_ACCOUNT    = local.self_hosted_media ? azurerm_storage_account.egress[0].name : ""
    TURN_ADDRESS      = local.self_hosted_media ? azurerm_public_ip.turn[0].name : ""

    METRICS_URL = join("", [
      azurerm_monitor_data_collection_endpoint.metrics.metrics_ingestion_endpoint,
      "/dataCollectionRules/", azurerm_monitor_data_collection_rule.metrics.immutable_id,
      "/streams/Microsoft-PrometheusMetrics/api/v1/write?api-version=2023-04-24",
    ])
    # It names where telemetry goes and lets nobody read any.
    TRACES_TO = nonsensitive(azurerm_application_insights.main.connection_string)

    CLIENT_IDS = { for name in keys(local.in_cluster) : name => azurerm_user_assigned_identity.service[name].client_id }
  }
}

output "name_servers" {
  description = "Enter these at the domain's registrar."
  value       = azurerm_dns_zone.main.name_servers
}

output "outbound_address" {
  description = "Where our requests come from: for ATS vendors and mail servers that want to know."
  value       = azurerm_public_ip.outbound.ip_address
}
