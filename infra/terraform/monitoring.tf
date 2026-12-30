# What the services say about themselves, and who is told. The services send everything to the
# collector in the cluster (infra/k8s/base/collector.yaml); metrics go to Azure's Prometheus,
# traces and logs to Application Insights. The alerts are the same file as on a developer's PC.

resource "azurerm_log_analytics_workspace" "main" {
  name                = local.name
  location            = azurerm_resource_group.main.location
  resource_group_name = azurerm_resource_group.main.name
  sku                 = "PerGB2018"
  retention_in_days   = var.log_retention_days
  # A loop that logs without end stops costing money at this point, and alert "Logs" says so.
  daily_quota_gb = local.production ? 20 : 3
  # Its shared key would be in the state; without shared keys that one opens nothing.
  local_authentication_enabled = false
  tags                         = local.tags
}

resource "azurerm_application_insights" "main" {
  name                = local.name
  location            = azurerm_resource_group.main.location
  resource_group_name = azurerm_resource_group.main.name
  workspace_id        = azurerm_log_analytics_workspace.main.id
  application_type    = "other"
  retention_in_days   = var.log_retention_days <= 90 ? 90 : var.log_retention_days <= 180 ? 180 : 365
  ip_masking_enabled  = true
  tags                = local.tags
}

resource "azurerm_monitor_workspace" "main" {
  name                = local.name
  location            = azurerm_resource_group.main.location
  resource_group_name = azurerm_resource_group.main.name
  tags                = local.tags
}

resource "azurerm_monitor_data_collection_endpoint" "metrics" {
  name                = "${local.name}-metrics"
  location            = azurerm_resource_group.main.location
  resource_group_name = azurerm_resource_group.main.name
  kind                = "Linux"
  tags                = local.tags
}

resource "azurerm_monitor_data_collection_rule" "metrics" {
  name                        = "${local.name}-metrics"
  location                    = azurerm_resource_group.main.location
  resource_group_name         = azurerm_resource_group.main.name
  kind                        = "Linux"
  data_collection_endpoint_id = azurerm_monitor_data_collection_endpoint.metrics.id
  tags                        = local.tags

  data_sources {
    prometheus_forwarder {
      name    = "PrometheusDataSource"
      streams = ["Microsoft-PrometheusMetrics"]
    }
  }
  destinations {
    monitor_account {
      name               = "metrics"
      monitor_account_id = azurerm_monitor_workspace.main.id
    }
  }
  data_flow {
    streams      = ["Microsoft-PrometheusMetrics"]
    destinations = ["metrics"]
  }
}

resource "azurerm_monitor_data_collection_rule" "containers" {
  name                = "${local.name}-containers"
  location            = azurerm_resource_group.main.location
  resource_group_name = azurerm_resource_group.main.name
  kind                = "Linux"
  tags                = local.tags

  data_sources {
    extension {
      name           = "ContainerInsightsExtension"
      extension_name = "ContainerInsights"
      streams        = ["Microsoft-ContainerLogV2", "Microsoft-KubeEvents", "Microsoft-KubePodInventory"]
      extension_json = jsonencode({
        dataCollectionSettings = {
          interval               = "1m"
          namespaceFilteringMode = "Include"
          namespaces             = ["hirevion", "cert-manager"]
          enableContainerLogV2   = true
        }
      })
    }
  }
  destinations {
    log_analytics {
      name                  = "logs"
      workspace_resource_id = azurerm_log_analytics_workspace.main.id
    }
  }
  data_flow {
    streams      = ["Microsoft-ContainerLogV2", "Microsoft-KubeEvents", "Microsoft-KubePodInventory"]
    destinations = ["logs"]
  }
}

resource "azurerm_monitor_data_collection_rule_association" "cluster" {
  for_each = {
    metrics    = azurerm_monitor_data_collection_rule.metrics.id
    containers = azurerm_monitor_data_collection_rule.containers.id
  }
  name                    = each.key
  target_resource_id      = azurerm_kubernetes_cluster.main.id
  data_collection_rule_id = each.value
}

# Who did what: every administrator's action in the cluster, every reading of a secret, what the
# firewall refused, who read a file.
resource "azurerm_monitor_diagnostic_setting" "main" {
  for_each = {
    cluster  = { resource = azurerm_kubernetes_cluster.main.id, logs = ["kube-audit-admin", "guard"], group = null }
    vault    = { resource = azurerm_key_vault.main.id, logs = [], group = "audit" }
    edge     = { resource = azurerm_cdn_frontdoor_profile.main.id, logs = [], group = "allLogs" }
    postgres = { resource = azurerm_postgresql_flexible_server.main.id, logs = ["PostgreSQLLogs"], group = null }
    registry = { resource = azurerm_container_registry.main.id, logs = [], group = "audit" }
    files    = { resource = "${azurerm_storage_account.main.id}/blobServices/default", logs = ["StorageDelete"], group = null }
  }
  name                       = "to-logs"
  target_resource_id         = each.value.resource
  log_analytics_workspace_id = azurerm_log_analytics_workspace.main.id

  dynamic "enabled_log" {
    for_each = toset(each.value.logs)
    content {
      category = enabled_log.value
    }
  }
  dynamic "enabled_log" {
    for_each = each.value.group == null ? [] : [each.value.group]
    content {
      category_group = enabled_log.value
    }
  }
}

# --- Alerts ---

resource "azurerm_monitor_action_group" "main" {
  name                = local.name
  resource_group_name = azurerm_resource_group.main.name
  short_name          = "hirevion"
  tags                = local.tags

  dynamic "email_receiver" {
    for_each = toset(var.alert_emails)
    content {
      name                    = email_receiver.value
      email_address           = email_receiver.value
      use_common_alert_schema = true
    }
  }
}

locals {
  # The rules a developer sees in Grafana (ADR-0069, ADR-0139, docs/runbooks/observability.md), read
  # from the same files, so the cloud can't fall behind them. Each has a query, a reduction to the
  # last value, and a limit. Left out: the rules about the product's own backups, whose worker
  # doesn't run here, and the heartbeat, whose place the questions from outside take (below).
  alert_files = "${path.module}/../../infrastructure/local/grafana/provisioning/alerting"
  alert_groups = { for group in concat(
    jsondecode(file("${local.alert_files}/hirevion-alerts.json")).groups,
    jsondecode(file("${local.alert_files}/hirevion-operations.json")).groups,
  ) : group.name => group.rules }
  signal_rules = concat(
    local.alert_groups["hirevion-signals"],
    [for rule in local.alert_groups["hirevion-operations"] : rule if contains(["hv-workers-silent", "hv-ai-unpriced"], rule.uid)],
  )
  comparison = { gt = ">", lt = "<" }
  alerts = {
    for rule in local.signal_rules : rule.title => {
      query    = rule.data[0].model.expr
      limit    = one(rule.data[length(rule.data) - 1].model.conditions).evaluator
      lasts    = rule.for
      critical = rule.labels.severity == "critical"
      labels   = rule.labels
      summary  = rule.annotations.summary
    }
  }
}

resource "azurerm_monitor_alert_prometheus_rule_group" "signals" {
  name                = "${local.name}-signals"
  location            = azurerm_resource_group.main.location
  resource_group_name = azurerm_resource_group.main.name
  scopes              = [azurerm_monitor_workspace.main.id]
  interval            = "PT1M"
  description         = "Generated from infrastructure/local/grafana/provisioning/alerting."
  tags                = local.tags

  dynamic "rule" {
    for_each = local.alerts
    content {
      alert       = rule.key
      enabled     = true
      expression  = "(${rule.value.query}) ${local.comparison[rule.value.limit.type]} ${rule.value.limit.params[0]}"
      for         = rule.value.lasts == "0s" ? null : "PT${upper(rule.value.lasts)}"
      severity    = rule.value.critical ? 1 : 3
      labels      = rule.value.labels
      annotations = { summary = rule.value.summary, runbook = "docs/runbooks/observability.md" }
      action {
        action_group_id = azurerm_monitor_action_group.main.id
      }
      alert_resolution {
        auto_resolved   = true
        time_to_resolve = "PT10M"
      }
    }
  }
}

# What the services can't say themselves: the state of the stores and of the way in.
locals {
  store_alerts = {
    "database-disk" = {
      resource = azurerm_postgresql_flexible_server.main.id, metric = "storage_percent", kind = "Microsoft.DBforPostgreSQL/flexibleServers"
      how      = "Average", than = "GreaterThan", limit = 80, severity = 2, text = "The database's disk is over 80% full. It grows by itself, up to its size's limit."
    }
    "database-busy" = {
      resource = azurerm_postgresql_flexible_server.main.id, metric = "cpu_percent", kind = "Microsoft.DBforPostgreSQL/flexibleServers"
      how      = "Average", than = "GreaterThan", limit = 85, severity = 2, text = "The database has been over 85% busy for a quarter of an hour."
    }
    "database-down" = {
      resource = azurerm_postgresql_flexible_server.main.id, metric = "is_db_alive", kind = "Microsoft.DBforPostgreSQL/flexibleServers"
      how      = "Maximum", than = "LessThan", limit = 1, severity = 0, text = "The database doesn't answer (docs/runbooks/cloud-disaster-recovery.md)."
    }
    "edge-health" = {
      resource = azurerm_cdn_frontdoor_profile.main.id, metric = "OriginHealthPercentage", kind = "Microsoft.Cdn/profiles"
      how      = "Average", than = "LessThan", limit = 90, severity = 1, text = "Front Door can't reach the edge in the cluster every time."
    }
    "vault-health" = {
      resource = azurerm_key_vault.main.id, metric = "Availability", kind = "Microsoft.KeyVault/vaults"
      how      = "Average", than = "LessThan", limit = 90, severity = 2, text = "The key vault fails some requests. New pods can't start without it."
    }
  }
}

resource "azurerm_monitor_metric_alert" "stores" {
  for_each            = local.store_alerts
  name                = "${local.name}-${each.key}"
  resource_group_name = azurerm_resource_group.main.name
  scopes              = [each.value.resource]
  description         = each.value.text
  severity            = each.value.severity
  frequency           = "PT5M"
  window_size         = "PT15M"
  tags                = local.tags

  criteria {
    metric_namespace = each.value.kind
    metric_name      = each.value.metric
    aggregation      = each.value.how
    operator         = each.value.than
    threshold        = each.value.limit
  }
  action {
    action_group_id = azurerm_monitor_action_group.main.id
  }
}

# Is anybody there? Asked from outside, so it also speaks up when the cluster, the collector or the
# alerts above are what broke.
resource "azurerm_application_insights_standard_web_test" "alive" {
  for_each                = var.edge_ready ? { api = "https://${local.hosts.api}/api/v1/health/live", app = "https://${local.hosts.app}/robots.txt" } : {}
  name                    = "${local.name}-${each.key}"
  location                = azurerm_resource_group.main.location
  resource_group_name     = azurerm_resource_group.main.name
  application_insights_id = azurerm_application_insights.main.id
  geo_locations           = ["apac-sg-sin-azr", "emea-gb-db3-azr", "us-va-ash-azr", "apac-hk-hkn-azr", "emea-nl-ams-azr"]
  frequency               = 300
  timeout                 = 30
  retry_enabled           = true
  enabled                 = true
  tags                    = local.tags

  request {
    url = each.value
  }
  validation_rules {
    expected_status_code        = 200
    ssl_check_enabled           = true
    ssl_cert_remaining_lifetime = 14
  }
}

resource "azurerm_monitor_metric_alert" "alive" {
  for_each            = azurerm_application_insights_standard_web_test.alive
  name                = "${each.value.name}-unreachable"
  resource_group_name = azurerm_resource_group.main.name
  scopes              = [each.value.id, azurerm_application_insights.main.id]
  description         = "${each.value.request[0].url} doesn't answer from three of five places in the world, or its certificate runs out within 14 days."
  severity            = 0
  frequency           = "PT1M"
  window_size         = "PT5M"
  tags                = local.tags

  application_insights_web_test_location_availability_criteria {
    web_test_id           = each.value.id
    component_id          = azurerm_application_insights.main.id
    failed_location_count = 3
  }
  action {
    action_group_id = azurerm_monitor_action_group.main.id
  }
}

# --- Spending ---

resource "azurerm_consumption_budget_subscription" "main" {
  name            = local.name
  subscription_id = "/subscriptions/${var.subscription_id}"
  amount          = var.monthly_budget
  time_grain      = "Monthly"

  time_period {
    start_date = "${var.budget_start}T00:00:00Z"
  }
  # The cluster's machines are in a group of their own.
  filter {
    dimension {
      name   = "ResourceGroupName"
      values = [azurerm_resource_group.main.name, "${local.name}-nodes"]
    }
  }

  dynamic "notification" {
    for_each = { half = [50, "Actual"], most = [80, "Actual"], all = [100, "Actual"], soon = [110, "Forecasted"] }
    content {
      enabled        = true
      operator       = "GreaterThanOrEqualTo"
      threshold      = notification.value[0]
      threshold_type = notification.value[1]
      contact_emails = var.alert_emails
    }
  }
}
