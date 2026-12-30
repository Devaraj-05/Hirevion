# The cluster. Three kinds of machines for the services, because they fail and grow differently:
# general (API, web, workers), agents (each interview needs processor time at the right moment)
# and media (LiveKit, one per machine, reached from the internet).

data "azurerm_kubernetes_service_versions" "current" {
  location        = azurerm_resource_group.main.location
  version_prefix  = "1.34"
  include_preview = false
}

resource "azurerm_user_assigned_identity" "cluster" {
  name                = "${local.name}-cluster"
  location            = azurerm_resource_group.main.location
  resource_group_name = azurerm_resource_group.main.name
  tags                = local.tags
}

# It joins machines, load balancers and the edge's private link to our network.
resource "azurerm_role_assignment" "cluster_network" {
  scope                = azurerm_virtual_network.main.id
  role_definition_name = "Network Contributor"
  principal_id         = azurerm_user_assigned_identity.cluster.principal_id
  principal_type       = "ServicePrincipal"
}

# The machines' own identity. It may fetch images and nothing else (registry.tf); made here, so that
# it may do so before the first machine starts. The cluster has to be allowed to hand it out.
resource "azurerm_user_assigned_identity" "machines" {
  name                = "${local.name}-machines"
  location            = azurerm_resource_group.main.location
  resource_group_name = azurerm_resource_group.main.name
  tags                = local.tags
}

resource "azurerm_role_assignment" "cluster_hands_out" {
  scope                = azurerm_user_assigned_identity.machines.id
  role_definition_name = "Managed Identity Operator"
  principal_id         = azurerm_user_assigned_identity.cluster.principal_id
  principal_type       = "ServicePrincipal"
}

resource "azurerm_kubernetes_cluster" "main" {
  name                = local.name
  location            = azurerm_resource_group.main.location
  resource_group_name = azurerm_resource_group.main.name
  node_resource_group = "${local.name}-nodes"
  dns_prefix          = local.name
  kubernetes_version  = data.azurerm_kubernetes_service_versions.current.latest_version
  sku_tier            = var.size.kubernetes_tier

  # Small fixes by themselves, at night; a new minor version is a person's decision.
  automatic_upgrade_channel = "patch"
  node_os_upgrade_channel   = "NodeImage"

  role_based_access_control_enabled = true
  # People sign in with Entra ID. There is no cluster password that could leak, or be in the state.
  local_account_disabled       = true
  oidc_issuer_enabled          = true
  workload_identity_enabled    = true
  azure_policy_enabled         = true
  run_command_enabled          = false
  image_cleaner_enabled        = true
  image_cleaner_interval_hours = 48

  azure_active_directory_role_based_access_control {
    azure_rbac_enabled     = true
    tenant_id              = data.azurerm_client_config.current.tenant_id
    admin_group_object_ids = [var.admin_group_id]
  }

  api_server_access_profile {
    authorized_ip_ranges = concat(var.operator_ip_ranges, ["${azurerm_public_ip.outbound.ip_address}/32"])
  }

  identity {
    type         = "UserAssigned"
    identity_ids = [azurerm_user_assigned_identity.cluster.id]
  }

  kubelet_identity {
    client_id                 = azurerm_user_assigned_identity.machines.client_id
    object_id                 = azurerm_user_assigned_identity.machines.principal_id
    user_assigned_identity_id = azurerm_user_assigned_identity.machines.id
  }

  network_profile {
    network_plugin      = "azure"
    network_plugin_mode = "overlay"
    network_data_plane  = "cilium"
    network_policy      = "cilium"
    pod_cidr            = local.pod_range
    service_cidr        = local.service_range
    dns_service_ip      = cidrhost(local.service_range, 10)
    load_balancer_sku   = "standard"
    outbound_type       = "userAssignedNATGateway"
  }

  # Kubernetes' own programs, and nothing of ours.
  default_node_pool {
    name                         = "system"
    vm_size                      = var.size.system_nodes.vm
    vnet_subnet_id               = azurerm_subnet.main["cluster"].id
    zones                        = var.size.zones
    auto_scaling_enabled         = true
    min_count                    = var.size.system_nodes.min
    max_count                    = var.size.system_nodes.max
    max_pods                     = 110
    os_sku                       = "AzureLinux"
    only_critical_addons_enabled = true
    temporary_name_for_rotation  = "systemtmp"
    upgrade_settings {
      max_surge = "33%"
    }
  }

  auto_scaler_profile {
    # A machine is emptied for good only when its interviews are over (seconds; default 600).
    max_graceful_termination_sec = local.drain_minutes * 60
    scale_down_unneeded          = "15m"
    expander                     = "least-waste"
  }

  key_vault_secrets_provider {
    secret_rotation_enabled  = true
    secret_rotation_interval = "5m"
  }

  storage_profile {
    file_driver_enabled = true
    disk_driver_enabled = true
  }

  monitor_metrics {}

  oms_agent {
    log_analytics_workspace_id      = azurerm_log_analytics_workspace.main.id
    msi_auth_for_monitoring_enabled = true
  }

  # Interviews are rare on a Sunday night in India.
  maintenance_window_auto_upgrade {
    frequency   = "Weekly"
    interval    = 1
    day_of_week = "Sunday"
    start_time  = "00:30"
    utc_offset  = "+05:30"
    duration    = 6
  }
  maintenance_window_node_os {
    frequency   = "Weekly"
    interval    = 1
    day_of_week = "Sunday"
    start_time  = "00:30"
    utc_offset  = "+05:30"
    duration    = 6
  }

  tags = local.tags

  depends_on = [
    azurerm_role_assignment.cluster_hands_out,
    azurerm_role_assignment.cluster_pulls,
    azurerm_role_assignment.cluster_network,
    azurerm_subnet_nat_gateway_association.main,
    azurerm_nat_gateway_public_ip_association.main,
  ]

  lifecycle {
    ignore_changes = [kubernetes_version, default_node_pool[0].node_count]
  }
}

locals {
  # Longer than the longest interview (90 minutes) and what may come after it.
  drain_minutes = 150

  node_pools = merge(
    {
      general = { size = var.size.general_nodes, subnet = "cluster", taints = [], public = false }
      agents  = { size = var.size.agent_nodes, subnet = "cluster", taints = ["hirevion/for=agents:NoSchedule"], public = false }
    },
    local.self_hosted_media ? {
      media = { size = var.size.media_nodes, subnet = "media", taints = ["hirevion/for=media:NoSchedule"], public = true }
    } : {}
  )
}

resource "azurerm_kubernetes_cluster_node_pool" "main" {
  for_each              = local.node_pools
  name                  = each.key
  kubernetes_cluster_id = azurerm_kubernetes_cluster.main.id
  vm_size               = each.value.size.vm
  vnet_subnet_id        = azurerm_subnet.main[each.value.subnet].id
  zones                 = var.size.zones
  os_sku                = "AzureLinux"
  max_pods              = 60

  auto_scaling_enabled = true
  min_count            = each.value.size.min
  max_count            = each.value.size.max

  node_labels = { "hirevion/for" = each.key }
  node_taints = each.value.taints

  # Voice and pictures come straight to these machines; a load balancer in between would hide
  # who sends them and break the connection when it moves.
  node_public_ip_enabled = each.value.public
  dynamic "node_network_profile" {
    for_each = each.value.public ? [1] : []
    content {
      dynamic "allowed_host_ports" {
        for_each = local.media_ports
        content {
          protocol   = upper(allowed_host_ports.value.protocol)
          port_start = tonumber(split("-", allowed_host_ports.value.ports)[0])
          port_end   = tonumber(reverse(split("-", allowed_host_ports.value.ports))[0])
        }
      }
    }
  }

  # An upgrade empties a machine only when its interviews are over, and leaves it alone if they
  # aren't after that time.
  upgrade_settings {
    max_surge                     = "33%"
    drain_timeout_in_minutes      = local.drain_minutes
    undrainable_node_behavior     = "Cordon"
    node_soak_duration_in_minutes = 0
  }

  temporary_name_for_rotation = "${substr(each.key, 0, 6)}tmp"
  tags                        = local.tags

  lifecycle {
    ignore_changes = [node_count]
  }
}
