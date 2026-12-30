# The images. Only named addresses may push, with their own sign-in; the cluster and the code
# runners pull through the private endpoint.
resource "azurerm_container_registry" "main" {
  name                = "${local.short_name}images"
  location            = azurerm_resource_group.main.location
  resource_group_name = azurerm_resource_group.main.name
  # Private endpoints and the clean-up of old images need Premium.
  sku                      = "Premium"
  admin_enabled            = false
  anonymous_pull_enabled   = false
  zone_redundancy_enabled  = length(var.size.zones) > 1
  data_endpoint_enabled    = true
  retention_policy_in_days = 30

  network_rule_bypass_option = "AzureServices"
  network_rule_set = [{
    default_action = "Deny"
    ip_rule        = [for range in var.operator_ip_ranges : { action = "Allow", ip_range = range }]
  }]
  tags = local.tags
}

resource "azurerm_role_assignment" "cluster_pulls" {
  scope                = azurerm_container_registry.main.id
  role_definition_name = "AcrPull"
  principal_id         = azurerm_kubernetes_cluster.main.kubelet_identity[0].object_id
  principal_type       = "ServicePrincipal"
}

resource "azurerm_role_assignment" "pushes" {
  scope                = azurerm_container_registry.main.id
  role_definition_name = "AcrPush"
  principal_id         = var.admin_group_id
}
