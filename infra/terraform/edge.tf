# The way in. Azure Front Door ends TLS near the caller, runs the firewall, and hands the request
# over Azure's own network to the edge in the cluster (infra/images/edge), which has no public
# address. Sound and pictures of interviews don't pass here: they go to the media nodes.

resource "azurerm_dns_zone" "main" {
  name                = var.domain
  resource_group_name = azurerm_resource_group.main.name
  tags                = local.tags
}

resource "azurerm_cdn_frontdoor_profile" "main" {
  name                     = local.name
  resource_group_name      = azurerm_resource_group.main.name
  sku_name                 = "Premium_AzureFrontDoor" # the private link and the managed rules need it
  response_timeout_seconds = 240
  tags                     = local.tags

  # Links to recordings and to one-time pages carry their permission in the query string. It must
  # not end up in the access log.
  log_scrubbing_rule {
    match_variable = "QueryStringArgNames"
  }
}

resource "azurerm_cdn_frontdoor_endpoint" "main" {
  name                     = "${local.name}-${var.name_suffix}"
  cdn_frontdoor_profile_id = azurerm_cdn_frontdoor_profile.main.id
  tags                     = local.tags
}

resource "azurerm_cdn_frontdoor_custom_domain" "main" {
  for_each                 = local.public_hosts
  name                     = each.key
  cdn_frontdoor_profile_id = azurerm_cdn_frontdoor_profile.main.id
  dns_zone_id              = azurerm_dns_zone.main.id
  host_name                = each.value

  tls {
    certificate_type = "ManagedCertificate"
    minimum_version  = "TLS12"
  }
}

resource "azurerm_dns_txt_record" "proof" {
  for_each            = local.public_hosts
  name                = "_dnsauth.${each.key}"
  zone_name           = azurerm_dns_zone.main.name
  resource_group_name = azurerm_resource_group.main.name
  ttl                 = 3600
  record {
    value = azurerm_cdn_frontdoor_custom_domain.main[each.key].validation_token
  }
}

resource "azurerm_dns_cname_record" "main" {
  for_each            = local.public_hosts
  name                = each.key
  zone_name           = azurerm_dns_zone.main.name
  resource_group_name = azurerm_resource_group.main.name
  ttl                 = 300
  record              = azurerm_cdn_frontdoor_endpoint.main.host_name
}

# Which authority may issue certificates for the domain: Front Door's and cert-manager's.
resource "azurerm_dns_caa_record" "main" {
  name                = "@"
  zone_name           = azurerm_dns_zone.main.name
  resource_group_name = azurerm_resource_group.main.name
  ttl                 = 3600
  dynamic "record" {
    for_each = toset(["digicert.com", "letsencrypt.org"])
    content {
      flags = 0
      tag   = "issue"
      value = record.value
    }
  }
}

resource "azurerm_cdn_frontdoor_origin_group" "edge" {
  name                     = "edge"
  cdn_frontdoor_profile_id = azurerm_cdn_frontdoor_profile.main.id
  session_affinity_enabled = false

  health_probe {
    path                = "/api/v1/health/live"
    protocol            = "Https"
    request_type        = "GET"
    interval_in_seconds = 30
  }
  load_balancing {
    sample_size                        = 4
    successful_samples_required        = 2
    additional_latency_in_milliseconds = 0
  }
}

# The cluster makes the private link of the edge's load balancer in the first release
# (infra/k8s/base/edge.yaml); from then on edge_ready is true. Someone then approves the
# connection once (docs/runbooks/cloud-deployment.md).
resource "azurerm_cdn_frontdoor_origin" "edge" {
  count                         = var.edge_ready ? 1 : 0
  name                          = "edge"
  cdn_frontdoor_origin_group_id = azurerm_cdn_frontdoor_origin_group.edge.id
  # The certificate on the edge names our hosts, and Front Door checks it against this one.
  host_name                      = local.hosts.api
  certificate_name_check_enabled = true
  https_port                     = 443
  enabled                        = true

  private_link {
    location               = var.location
    private_link_target_id = "${azurerm_kubernetes_cluster.main.node_resource_group_id}/providers/Microsoft.Network/privateLinkServices/hirevion-edge"
    request_message        = "Front Door of ${local.name}"
  }
}

resource "azurerm_cdn_frontdoor_route" "main" {
  count                           = var.edge_ready ? 1 : 0
  name                            = "everything"
  cdn_frontdoor_endpoint_id       = azurerm_cdn_frontdoor_endpoint.main.id
  cdn_frontdoor_origin_group_id   = azurerm_cdn_frontdoor_origin_group.edge.id
  cdn_frontdoor_origin_ids        = [azurerm_cdn_frontdoor_origin.edge[0].id]
  cdn_frontdoor_custom_domain_ids = [for domain in azurerm_cdn_frontdoor_custom_domain.main : domain.id]
  patterns_to_match               = ["/*"]
  supported_protocols             = ["Http", "Https"]
  forwarding_protocol             = "HttpsOnly"
  https_redirect_enabled          = true
  link_to_default_domain          = false
  # Nothing is cached here: pages and answers belong to one person.
}

# --- The firewall ---

locals {
  firewalls = {
    # Pages and the API: Microsoft's rules against known attacks and known bad programs.
    app = {
      hosts      = [for name in keys(local.public_hosts) : name if !contains(["storage", "livekit"], name)]
      rules      = { Microsoft_DefaultRuleSet = "2.1", Microsoft_BotManagerRuleSet = "1.1" }
      per_minute = 1200
    }
    # Files and signalling. Recordings are bytes that look like anything, so rules that read the
    # content would refuse some of them; the storage account checks each link's signature.
    media = {
      hosts      = [for name in keys(local.public_hosts) : name if contains(["storage", "livekit"], name)]
      rules      = {}
      per_minute = 3000
    }
  }
}

resource "azurerm_cdn_frontdoor_firewall_policy" "main" {
  for_each                   = local.firewalls
  name                       = "${replace(local.name, "-", "")}${each.key}"
  resource_group_name        = azurerm_resource_group.main.name
  sku_name                   = azurerm_cdn_frontdoor_profile.main.sku_name
  mode                       = "Prevention"
  request_body_check_enabled = each.key == "app"
  tags                       = local.tags

  # The API has limits of its own, per person and per route; this one is for floods.
  custom_rule {
    name                           = "TooManyRequests"
    type                           = "RateLimitRule"
    action                         = "Block"
    priority                       = 10
    rate_limit_duration_in_minutes = 1
    rate_limit_threshold           = each.value.per_minute
    match_condition {
      match_variable     = "SocketAddr"
      operator           = "IPMatch"
      negation_condition = true
      match_values       = ["127.0.0.1/32"] # everyone: a rate limit needs a condition
    }
  }

  dynamic "custom_rule" {
    for_each = each.key == "app" ? [1] : []
    content {
      name                           = "TooManySignIns"
      type                           = "RateLimitRule"
      action                         = "Block"
      priority                       = 5
      rate_limit_duration_in_minutes = 1
      rate_limit_threshold           = 60
      match_condition {
        match_variable = "RequestUri"
        operator       = "RegEx"
        match_values   = ["/api/v1/(auth|portal/auth)/"]
      }
    }
  }

  dynamic "managed_rule" {
    for_each = each.value.rules
    content {
      type    = managed_rule.key
      version = managed_rule.value
      action  = "Block"
    }
  }

  log_scrubbing {
    enabled = true
    scrubbing_rule {
      match_variable = "QueryStringArgNames"
      operator       = "EqualsAny"
    }
    scrubbing_rule {
      match_variable = "RequestBodyPostArgNames"
      operator       = "EqualsAny"
    }
    scrubbing_rule {
      match_variable = "RequestBodyJsonArgNames"
      operator       = "EqualsAny"
    }
  }
}

resource "azurerm_cdn_frontdoor_security_policy" "main" {
  for_each                 = local.firewalls
  name                     = each.key
  cdn_frontdoor_profile_id = azurerm_cdn_frontdoor_profile.main.id

  security_policies {
    firewall {
      cdn_frontdoor_firewall_policy_id = azurerm_cdn_frontdoor_firewall_policy.main[each.key].id
      association {
        patterns_to_match = ["/*"]
        dynamic "domain" {
          for_each = toset(each.value.hosts)
          content {
            cdn_frontdoor_domain_id = azurerm_cdn_frontdoor_custom_domain.main[domain.value].id
          }
        }
      }
    }
  }
}

# --- TURN: for candidates whose network lets nothing out but port 443 ---

resource "azurerm_public_ip" "turn" {
  count               = local.self_hosted_media ? 1 : 0
  name                = "${local.name}-turn"
  location            = azurerm_resource_group.main.location
  resource_group_name = azurerm_resource_group.main.name
  allocation_method   = "Static"
  sku                 = "Standard"
  zones               = var.size.zones
  tags                = local.tags
}

# The cluster ties it to LiveKit's load balancer (infra/k8s/components/self-hosted-media).
resource "azurerm_role_assignment" "cluster_turn" {
  count                = local.self_hosted_media ? 1 : 0
  scope                = azurerm_public_ip.turn[0].id
  role_definition_name = "Network Contributor"
  principal_id         = azurerm_user_assigned_identity.cluster.principal_id
  principal_type       = "ServicePrincipal"
}

resource "azurerm_dns_a_record" "turn" {
  count               = local.self_hosted_media ? 1 : 0
  name                = "turn"
  zone_name           = azurerm_dns_zone.main.name
  resource_group_name = azurerm_resource_group.main.name
  ttl                 = 300
  target_resource_id  = azurerm_public_ip.turn[0].id
}
