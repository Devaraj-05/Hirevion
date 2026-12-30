# Plans every environment against made-up providers: no account, no network, nothing is created.
# It proves that the pieces fit together and that the promises in the comments are kept.

mock_provider "azurerm" {
  mock_data "azurerm_client_config" {
    defaults = {
      tenant_id       = "11111111-1111-1111-1111-111111111111"
      object_id       = "22222222-2222-2222-2222-222222222222"
      subscription_id = "33333333-3333-3333-3333-333333333333"
    }
  }
  mock_data "azurerm_kubernetes_service_versions" {
    defaults = { latest_version = "1.34.2" }
  }

  # The provider reads these ids before it plans, so they must look like real ones.
  mock_resource "azurerm_application_insights" {
    defaults = { id = "/subscriptions/33333333-3333-3333-3333-333333333333/resourceGroups/made-up/providers/Microsoft.Insights/components/x" }
  }
  mock_resource "azurerm_cdn_frontdoor_custom_domain" {
    defaults = { id = "/subscriptions/33333333-3333-3333-3333-333333333333/resourceGroups/made-up/providers/Microsoft.Cdn/profiles/x/customDomains/x" }
  }
  mock_resource "azurerm_cdn_frontdoor_endpoint" {
    defaults = { id = "/subscriptions/33333333-3333-3333-3333-333333333333/resourceGroups/made-up/providers/Microsoft.Cdn/profiles/x/afdEndpoints/x" }
  }
  mock_resource "azurerm_cdn_frontdoor_firewall_policy" {
    defaults = { id = "/subscriptions/33333333-3333-3333-3333-333333333333/resourceGroups/made-up/providers/Microsoft.Network/frontDoorWebApplicationFirewallPolicies/x" }
  }
  mock_resource "azurerm_cdn_frontdoor_origin" {
    defaults = { id = "/subscriptions/33333333-3333-3333-3333-333333333333/resourceGroups/made-up/providers/Microsoft.Cdn/profiles/x/originGroups/x/origins/x" }
  }
  mock_resource "azurerm_cdn_frontdoor_origin_group" {
    defaults = { id = "/subscriptions/33333333-3333-3333-3333-333333333333/resourceGroups/made-up/providers/Microsoft.Cdn/profiles/x/originGroups/x" }
  }
  mock_resource "azurerm_cdn_frontdoor_profile" {
    defaults = { id = "/subscriptions/33333333-3333-3333-3333-333333333333/resourceGroups/made-up/providers/Microsoft.Cdn/profiles/x" }
  }
  mock_resource "azurerm_container_registry" {
    defaults = { id = "/subscriptions/33333333-3333-3333-3333-333333333333/resourceGroups/made-up/providers/Microsoft.ContainerRegistry/registries/x" }
  }
  mock_resource "azurerm_data_protection_backup_policy_blob_storage" {
    defaults = { id = "/subscriptions/33333333-3333-3333-3333-333333333333/resourceGroups/made-up/providers/Microsoft.DataProtection/backupVaults/x/backupPolicies/x" }
  }
  mock_resource "azurerm_data_protection_backup_vault" {
    defaults = { id = "/subscriptions/33333333-3333-3333-3333-333333333333/resourceGroups/made-up/providers/Microsoft.DataProtection/backupVaults/x" }
  }
  mock_resource "azurerm_dns_zone" {
    defaults = { id = "/subscriptions/33333333-3333-3333-3333-333333333333/resourceGroups/made-up/providers/Microsoft.Network/dnsZones/x" }
  }
  mock_resource "azurerm_key_vault" {
    defaults = { id = "/subscriptions/33333333-3333-3333-3333-333333333333/resourceGroups/made-up/providers/Microsoft.KeyVault/vaults/x" }
  }
  mock_resource "azurerm_kubernetes_cluster" {
    defaults = {
      id = "/subscriptions/33333333-3333-3333-3333-333333333333/resourceGroups/made-up/providers/Microsoft.ContainerService/managedClusters/x"
      kubelet_identity = {
        client_id                 = "77777777-7777-7777-7777-777777777777"
        object_id                 = "88888888-8888-8888-8888-888888888888"
        user_assigned_identity_id = "/subscriptions/33333333-3333-3333-3333-333333333333/resourceGroups/made-up/providers/Microsoft.ManagedIdentity/userAssignedIdentities/x"
      }
    }
  }
  mock_resource "azurerm_log_analytics_workspace" {
    defaults = { id = "/subscriptions/33333333-3333-3333-3333-333333333333/resourceGroups/made-up/providers/Microsoft.OperationalInsights/workspaces/x" }
  }
  mock_resource "azurerm_monitor_action_group" {
    defaults = { id = "/subscriptions/33333333-3333-3333-3333-333333333333/resourceGroups/made-up/providers/Microsoft.Insights/actionGroups/x" }
  }
  mock_resource "azurerm_monitor_data_collection_endpoint" {
    defaults = { id = "/subscriptions/33333333-3333-3333-3333-333333333333/resourceGroups/made-up/providers/Microsoft.Insights/dataCollectionEndpoints/x" }
  }
  mock_resource "azurerm_monitor_data_collection_rule" {
    defaults = { id = "/subscriptions/33333333-3333-3333-3333-333333333333/resourceGroups/made-up/providers/Microsoft.Insights/dataCollectionRules/x" }
  }
  mock_resource "azurerm_monitor_workspace" {
    defaults = {
      id                              = "/subscriptions/33333333-3333-3333-3333-333333333333/resourceGroups/made-up/providers/Microsoft.Monitor/accounts/x"
      default_data_collection_rule_id = "/subscriptions/33333333-3333-3333-3333-333333333333/resourceGroups/made-up/providers/Microsoft.Insights/dataCollectionRules/x"
    }
  }
  mock_resource "azurerm_nat_gateway" {
    defaults = { id = "/subscriptions/33333333-3333-3333-3333-333333333333/resourceGroups/made-up/providers/Microsoft.Network/natGateways/x" }
  }
  mock_resource "azurerm_network_security_group" {
    defaults = { id = "/subscriptions/33333333-3333-3333-3333-333333333333/resourceGroups/made-up/providers/Microsoft.Network/networkSecurityGroups/x" }
  }
  mock_resource "azurerm_postgresql_flexible_server" {
    defaults = { id = "/subscriptions/33333333-3333-3333-3333-333333333333/resourceGroups/made-up/providers/Microsoft.DBforPostgreSQL/flexibleServers/x" }
  }
  mock_resource "azurerm_private_dns_zone" {
    defaults = { id = "/subscriptions/33333333-3333-3333-3333-333333333333/resourceGroups/made-up/providers/Microsoft.Network/privateDnsZones/x" }
  }
  mock_resource "azurerm_public_ip" {
    defaults = {
      id         = "/subscriptions/33333333-3333-3333-3333-333333333333/resourceGroups/made-up/providers/Microsoft.Network/publicIPAddresses/x"
      ip_address = "198.51.100.9"
    }
  }
  mock_resource "azurerm_resource_group" {
    defaults = { id = "/subscriptions/33333333-3333-3333-3333-333333333333/resourceGroups/made-up" }
  }
  mock_resource "azurerm_storage_account" {
    defaults = { id = "/subscriptions/33333333-3333-3333-3333-333333333333/resourceGroups/made-up/providers/Microsoft.Storage/storageAccounts/x" }
  }
  mock_resource "azurerm_storage_container" {
    defaults = { id = "/subscriptions/33333333-3333-3333-3333-333333333333/resourceGroups/made-up/providers/Microsoft.Storage/storageAccounts/x/blobServices/default/containers/x" }
  }
  mock_resource "azurerm_subnet" {
    defaults = { id = "/subscriptions/33333333-3333-3333-3333-333333333333/resourceGroups/made-up/providers/Microsoft.Network/virtualNetworks/x/subnets/x" }
  }
  mock_resource "azurerm_user_assigned_identity" {
    defaults = {
      id           = "/subscriptions/33333333-3333-3333-3333-333333333333/resourceGroups/made-up/providers/Microsoft.ManagedIdentity/userAssignedIdentities/x"
      principal_id = "55555555-5555-5555-5555-555555555555"
      client_id    = "66666666-6666-6666-6666-666666666666"
    }
  }
  mock_resource "azurerm_virtual_network" {
    defaults = { id = "/subscriptions/33333333-3333-3333-3333-333333333333/resourceGroups/made-up/providers/Microsoft.Network/virtualNetworks/x" }
  }
}
mock_provider "azapi" {
  mock_resource "azapi_resource" {
    defaults = {
      id     = "/subscriptions/33333333-3333-3333-3333-333333333333/resourceGroups/made-up/providers/Microsoft.Cache/redisEnterprise/x"
      output = { properties = { hostName = "made-up.centralindia.redis.azure.net" } }
    }
  }
}
mock_provider "random" {}
mock_provider "tls" {
  mock_resource "tls_private_key" {
    # The public half of a key that was thrown away.
    defaults = { public_key_openssh = "ssh-rsa AAAAB3NzaC1yc2EAAAADAQABAAABAQC1QJS4bLWxCGv9lrvZrBT2POLB06DRZkH5ZPdd1wXmMUVYbKRMe53UVpxZGwEfbg8a4iMImtpE/lTuhtK4v65bYeO3dpRvsT0D9TtPtO6U+P+aqknzztXZqgCgVYDO9qYQp3wStprzhw65b2slwn5xnncY4WT+QD+eaGDOe9x9RIPYKw2sJ9Nh5+CJ9NnKp813RtIMKl135BASc2o/gQRDP8+ke8WNL3RGY55oVs130E3rYxz0Gn7EwvyqX/a33BK1H+YU6Wbn8GgFvxvuz++wh9gxMzRYphqt/Batn/1Kj+I0x5lBqucCDLlRvzESBMdHCt96GYjsLXXC7Anveaqp" }
  }
}

variables {
  subscription_id    = "33333333-3333-3333-3333-333333333333"
  admin_group_id     = "44444444-4444-4444-4444-444444444444"
  operator_ip_ranges = ["203.0.113.7/32"]
  alert_emails       = ["alerts@example.com"]
  environment        = "production"
  domain             = "hirevion.example"
  name_suffix        = "in01"
  monthly_budget     = 1000
  budget_start       = "2027-01-01"
  size = {
    zones               = ["1", "2", "3"]
    kubernetes_tier     = "Standard"
    system_nodes        = { vm = "Standard_D2as_v5", min = 2, max = 3 }
    general_nodes       = { vm = "Standard_D4as_v5", min = 2, max = 6 }
    agent_nodes         = { vm = "Standard_D8as_v5", min = 2, max = 6 }
    media_nodes         = { vm = "Standard_D4as_v5", min = 2, max = 5 }
    code_runners        = { vm = "Standard_D4as_v5", count = 2 }
    postgres_sku        = "GP_Standard_D4ds_v5"
    postgres_storage_mb = 131072
    postgres_standby    = true
    backup_days         = 35
    redis_sku           = "Balanced_B3"
    redis_standby       = true
    storage_copies      = "ZRS"
  }
}

run "production" {
  command = plan

  assert {
    condition     = azurerm_postgresql_flexible_server.main.public_network_access_enabled == false
    error_message = "The database has a public address."
  }
  assert {
    condition     = azurerm_postgresql_flexible_server.main.high_availability[0].mode == "ZoneRedundant"
    error_message = "The database has no standby in another zone."
  }
  assert {
    condition     = azurerm_postgresql_flexible_server.main.backup_retention_days == 35 && azurerm_postgresql_flexible_server.main.geo_redundant_backup_enabled
    error_message = "The database can't be brought back from 35 days ago, or from another region."
  }
  assert {
    condition     = !azurerm_storage_account.main.public_network_access_enabled && !azurerm_storage_account.main.shared_access_key_enabled
    error_message = "The files have a public address or a shared key."
  }
  assert {
    condition     = azapi_resource.redis.body.properties.publicNetworkAccess == "Disabled" && azapi_resource.redis_database.body.properties.clientProtocol == "Encrypted"
    error_message = "Redis is public, or speaks without TLS."
  }
  assert {
    condition     = azurerm_key_vault.main.purge_protection_enabled && azurerm_key_vault.main.network_acls[0].default_action == "Deny"
    error_message = "The vault can be purged, or anybody may knock."
  }
  assert {
    condition     = azurerm_kubernetes_cluster.main.local_account_disabled && !contains(azurerm_kubernetes_cluster.main.api_server_access_profile[0].authorized_ip_ranges, "0.0.0.0/0")
    error_message = "The cluster has a password of its own, or is open to the internet."
  }
  assert {
    condition     = length(azurerm_management_lock.main) == 1
    error_message = "Production can be deleted by accident."
  }
  # The first apply comes before the cluster has made the edge's private link.
  assert {
    condition     = length(azurerm_cdn_frontdoor_origin.edge) == 0
    error_message = "Front Door would look for a private link that isn't there yet."
  }
}

run "after_the_first_release" {
  command = plan
  variables {
    edge_ready = true
  }
  assert {
    condition     = length(azurerm_cdn_frontdoor_route.main) == 1 && azurerm_cdn_frontdoor_route.main[0].forwarding_protocol == "HttpsOnly"
    error_message = "Front Door doesn't pass requests on over TLS."
  }
}

run "every_alert_of_the_developers_is_there" {
  command = plan
  assert {
    condition     = length(azurerm_monitor_alert_prometheus_rule_group.signals.rule) == 15
    error_message = "hirevion-alerts.json has another number of rules now; look whether Azure takes them all (20 a group at most)."
  }
  assert {
    condition     = alltrue([for rule in azurerm_monitor_alert_prometheus_rule_group.signals.rule : can(regex(" [<>] [0-9.]+$", rule.expression))])
    error_message = "An alert has no limit."
  }
}

run "only_media_machines_are_public" {
  command = plan
  assert {
    condition     = [for name, pool in azurerm_kubernetes_cluster_node_pool.main : name if pool.node_public_ip_enabled] == ["media"]
    error_message = "Machines other than the media ones have public addresses."
  }
  assert {
    condition     = length(azurerm_network_security_rule.media) == 4
    error_message = "The media ports changed; docs/runbooks/cloud-deployment.md lists them."
  }
}

run "livekit_cloud_needs_no_media_machines" {
  command = plan
  variables {
    livekit_mode = "cloud"
  }
  assert {
    condition     = !contains(keys(azurerm_kubernetes_cluster_node_pool.main), "media") && length(azurerm_public_ip.turn) == 0 && length(azurerm_storage_account.egress) == 0
    error_message = "LiveKit Cloud would pay for machines nobody uses."
  }
  assert {
    condition     = !contains(keys(azurerm_cdn_frontdoor_custom_domain.main), "livekit")
    error_message = "LiveKit Cloud has an address of its own."
  }
}

run "the_whole_internet_is_never_an_operator" {
  command = plan
  variables {
    operator_ip_ranges = ["0.0.0.0/0"]
  }
  expect_failures = [var.operator_ip_ranges]
}

run "logs_long_enough_for_the_eu" {
  command = plan
  variables {
    log_retention_days = 183
  }
  assert {
    condition     = azurerm_log_analytics_workspace.main.retention_in_days == 183 && azurerm_application_insights.main.retention_in_days == 365
    error_message = "The logs are gone before six months are over."
  }
}
