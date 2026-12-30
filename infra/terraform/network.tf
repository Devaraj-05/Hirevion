# One private network. The stores have no public address at all: they are reached through private
# endpoints in it. From the internet come only Front Door's private link (edge.tf) and, straight
# to the media nodes, the sound and pictures of interviews.

locals {
  address_space = "10.40.0.0/16"
  subnets = {
    cluster  = "10.40.0.0/20"  # nodes; pods have an address range of their own
    media    = "10.40.16.0/24" # nodes that the internet reaches for WebRTC
    private  = "10.40.17.0/24" # private endpoints of the stores
    postgres = "10.40.18.0/24" # delegated to the database
    edge     = "10.40.19.0/24" # the edge's load balancer and its private link
    runner   = "10.40.20.0/24" # machines that run candidates' code
  }
  pod_range     = "10.244.0.0/16"
  service_range = "10.41.0.0/16"

  # LiveKit's ports. Every connection shares the four UDP ports; TCP and TURN are for candidates
  # whose network lets no UDP out.
  media_ports = {
    udp      = { protocol = "Udp", ports = "7882-7885" }
    tcp      = { protocol = "Tcp", ports = "7881" }
    turn_udp = { protocol = "Udp", ports = "3478" }
    turn_tls = { protocol = "Tcp", ports = "5349" } # and 443 on its load balancer (edge.tf)
  }

  private_zones = merge(
    {
      blob     = "privatelink.blob.core.windows.net"
      vault    = "privatelink.vaultcore.azure.net"
      registry = "privatelink.azurecr.io"
      redis    = "privatelink.redis.azure.net"
      postgres = "hirevion-${var.environment}.private.postgres.database.azure.com"
    },
    local.self_hosted_media ? { file = "privatelink.file.core.windows.net" } : {}
  )
}

resource "azurerm_virtual_network" "main" {
  name                = local.name
  location            = azurerm_resource_group.main.location
  resource_group_name = azurerm_resource_group.main.name
  address_space       = [local.address_space]
  tags                = local.tags
}

resource "azurerm_subnet" "main" {
  for_each             = local.subnets
  name                 = each.key
  resource_group_name  = azurerm_resource_group.main.name
  virtual_network_name = azurerm_virtual_network.main.name
  address_prefixes     = [each.value]

  # What goes out does so through the NAT gateway below, with an address we know.
  default_outbound_access_enabled = false
  # Azure Private Link puts the edge's address into this subnet and asks for this to be off there.
  private_link_service_network_policies_enabled = each.key != "edge"
  # Without this the runner's rules below would not apply to the private endpoints.
  private_endpoint_network_policies = each.key == "private" ? "NetworkSecurityGroupEnabled" : "Disabled"

  dynamic "delegation" {
    for_each = each.key == "postgres" ? [1] : []
    content {
      name = "postgres"
      service_delegation {
        name    = "Microsoft.DBforPostgreSQL/flexibleServers"
        actions = ["Microsoft.Network/virtualNetworks/subnets/join/action"]
      }
    }
  }
}

# --- What leaves ---

resource "azurerm_public_ip" "outbound" {
  name                = "${local.name}-outbound"
  location            = azurerm_resource_group.main.location
  resource_group_name = azurerm_resource_group.main.name
  allocation_method   = "Static"
  sku                 = "Standard"
  zones               = var.size.zones
  tags                = local.tags
}

resource "azurerm_nat_gateway" "main" {
  name                = local.name
  location            = azurerm_resource_group.main.location
  resource_group_name = azurerm_resource_group.main.name
  sku_name            = "Standard"
  tags                = local.tags
}

resource "azurerm_nat_gateway_public_ip_association" "main" {
  nat_gateway_id       = azurerm_nat_gateway.main.id
  public_ip_address_id = azurerm_public_ip.outbound.id
}

resource "azurerm_subnet_nat_gateway_association" "main" {
  # The media nodes have public addresses of their own; the others have none.
  for_each       = toset(["cluster", "edge", "runner"])
  subnet_id      = azurerm_subnet.main[each.key].id
  nat_gateway_id = azurerm_nat_gateway.main.id
}

# --- Who may talk to whom ---

resource "azurerm_network_security_group" "main" {
  for_each            = local.subnets
  name                = "${local.name}-${each.key}"
  location            = azurerm_resource_group.main.location
  resource_group_name = azurerm_resource_group.main.name
  tags                = local.tags
}

resource "azurerm_subnet_network_security_group_association" "main" {
  for_each                  = local.subnets
  subnet_id                 = azurerm_subnet.main[each.key].id
  network_security_group_id = azurerm_network_security_group.main[each.key].id
}

resource "azurerm_network_security_rule" "media" {
  for_each                    = local.self_hosted_media ? local.media_ports : {}
  name                        = "media-${replace(each.key, "_", "-")}"
  description                 = "Sound and pictures of interviews. Every packet is encrypted, and LiveKit answers only connections that signalling announced."
  resource_group_name         = azurerm_resource_group.main.name
  network_security_group_name = azurerm_network_security_group.main["media"].name
  priority                    = 100 + 10 * index(keys(local.media_ports), each.key)
  direction                   = "Inbound"
  access                      = "Allow"
  protocol                    = each.value.protocol
  source_address_prefix       = "Internet"
  source_port_range           = "*"
  destination_address_prefix  = local.subnets.media
  destination_port_range      = each.value.ports
}

# Candidates' code runs here. The containers have no network at all; these rules are for the day
# somebody breaks out of one: from this subnet only the four places below can be reached.
locals {
  runner_may_reach = {
    stores     = { priority = 100, to = local.subnets.private, ports = ["443", "10000"], protocol = "Tcp" }
    names      = { priority = 110, to = "168.63.129.16/32", ports = ["53"], protocol = "*" }
    packages   = { priority = 120, to = "Internet", ports = ["80", "443"], protocol = "Tcp" }
    monitoring = { priority = 130, to = "AzureMonitor", ports = ["443"], protocol = "Tcp" }
  }
}

resource "azurerm_network_security_rule" "runner_out" {
  for_each                    = local.runner_may_reach
  name                        = "out-${each.key}"
  resource_group_name         = azurerm_resource_group.main.name
  network_security_group_name = azurerm_network_security_group.main["runner"].name
  priority                    = each.value.priority
  direction                   = "Outbound"
  access                      = "Allow"
  protocol                    = each.value.protocol
  source_address_prefix       = local.subnets.runner
  source_port_range           = "*"
  destination_address_prefix  = each.value.to
  destination_port_ranges     = each.value.ports
}

resource "azurerm_network_security_rule" "runner_out_nothing_else" {
  name                        = "out-nothing-else"
  resource_group_name         = azurerm_resource_group.main.name
  network_security_group_name = azurerm_network_security_group.main["runner"].name
  priority                    = 4000
  direction                   = "Outbound"
  access                      = "Deny"
  protocol                    = "*"
  source_address_prefix       = "*"
  source_port_range           = "*"
  destination_address_prefix  = "*"
  destination_port_range      = "*"
}

resource "azurerm_network_security_rule" "runner_in_nothing" {
  name                        = "in-nothing"
  resource_group_name         = azurerm_resource_group.main.name
  network_security_group_name = azurerm_network_security_group.main["runner"].name
  priority                    = 4000
  direction                   = "Inbound"
  access                      = "Deny"
  protocol                    = "*"
  source_address_prefix       = "*"
  source_port_range           = "*"
  destination_address_prefix  = "*"
  destination_port_range      = "*"
}

# The database answers the cluster and nobody else, not even the rest of this network.
resource "azurerm_network_security_rule" "postgres_from_cluster" {
  name                        = "in-cluster"
  resource_group_name         = azurerm_resource_group.main.name
  network_security_group_name = azurerm_network_security_group.main["postgres"].name
  priority                    = 100
  direction                   = "Inbound"
  access                      = "Allow"
  protocol                    = "Tcp"
  source_address_prefix       = local.subnets.cluster
  source_port_range           = "*"
  destination_address_prefix  = local.subnets.postgres
  destination_port_ranges     = ["5432", "6432"]
}

resource "azurerm_network_security_rule" "postgres_itself" {
  for_each                    = toset(["Inbound", "Outbound"])
  name                        = "${lower(each.key)}-standby"
  description                 = "The database and its standby copy talk to each other."
  resource_group_name         = azurerm_resource_group.main.name
  network_security_group_name = azurerm_network_security_group.main["postgres"].name
  priority                    = 110
  direction                   = each.key
  access                      = "Allow"
  protocol                    = "Tcp"
  source_address_prefix       = local.subnets.postgres
  source_port_range           = "*"
  destination_address_prefix  = local.subnets.postgres
  destination_port_ranges     = ["5432", "6432"]
}

resource "azurerm_network_security_rule" "postgres_from_nobody_else" {
  name                        = "in-nobody-else"
  resource_group_name         = azurerm_resource_group.main.name
  network_security_group_name = azurerm_network_security_group.main["postgres"].name
  priority                    = 4000
  direction                   = "Inbound"
  access                      = "Deny"
  protocol                    = "*"
  source_address_prefix       = "VirtualNetwork"
  source_port_range           = "*"
  destination_address_prefix  = local.subnets.postgres
  destination_port_range      = "*"
}

# --- The names of the stores inside the network ---

resource "azurerm_private_dns_zone" "main" {
  for_each            = local.private_zones
  name                = each.value
  resource_group_name = azurerm_resource_group.main.name
  tags                = local.tags
}

resource "azurerm_private_dns_zone_virtual_network_link" "main" {
  for_each              = local.private_zones
  name                  = each.key
  resource_group_name   = azurerm_resource_group.main.name
  private_dns_zone_name = azurerm_private_dns_zone.main[each.key].name
  virtual_network_id    = azurerm_virtual_network.main.id
  tags                  = local.tags
}

locals {
  private_endpoints = merge(
    {
      blob     = { resource = azurerm_storage_account.main.id, part = "blob" }
      vault    = { resource = azurerm_key_vault.main.id, part = "vault" }
      registry = { resource = azurerm_container_registry.main.id, part = "registry" }
      redis    = { resource = azapi_resource.redis.id, part = "redisEnterprise" }
    },
    local.self_hosted_media ? { file = { resource = azurerm_storage_account.egress[0].id, part = "file" } } : {}
  )
}

resource "azurerm_private_endpoint" "main" {
  for_each            = local.private_endpoints
  name                = "${local.name}-${each.key}"
  location            = azurerm_resource_group.main.location
  resource_group_name = azurerm_resource_group.main.name
  subnet_id           = azurerm_subnet.main["private"].id
  tags                = local.tags

  private_service_connection {
    name                           = each.key
    private_connection_resource_id = each.value.resource
    subresource_names              = [each.value.part]
    is_manual_connection           = false
  }

  private_dns_zone_group {
    name                 = each.key
    private_dns_zone_ids = [azurerm_private_dns_zone.main[each.key].id]
  }
}

# TURN over TLS comes through a load balancer that keeps the caller's address, so the packets
# still say port 443 when they reach this network.
resource "azurerm_network_security_rule" "turn" {
  count                       = local.self_hosted_media ? 1 : 0
  name                        = "media-turn-443"
  resource_group_name         = azurerm_resource_group.main.name
  network_security_group_name = azurerm_network_security_group.main["media"].name
  priority                    = 150
  direction                   = "Inbound"
  access                      = "Allow"
  protocol                    = "Tcp"
  source_address_prefix       = "Internet"
  source_port_range           = "*"
  destination_address_prefix  = azurerm_public_ip.turn[0].ip_address
  destination_port_range      = "443"
}
