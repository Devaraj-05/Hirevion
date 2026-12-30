# One identity per service, and for each the shortest list of secrets it can work with. A pod
# proves who it is with a token Kubernetes gives it ("workload identity"): there is no password to
# steal, and a program that is broken into can read only its own line of this table.

locals {
  ai_keys   = ["openai-api-key", "deepgram-api-key"]
  database  = ["postgres-app-password"]
  messaging = ["valkey-password"]
  media     = ["livekit-api-key", "livekit-api-secret"]

  services = {
    api = {
      files = true
      secrets = concat(local.ai_keys, local.database, local.messaging, local.media, [
        "candidate-token-key", "mfa-key", "sso-key", "mail-key", "mail-events-secret",
        "protected-details-key", "integrations-key", "identity-photos-key",
      ])
    }
    worker = {
      files = true
      secrets = concat(local.ai_keys, local.database, local.messaging, local.media, [
        "postgres-relay-password", "smtp-password", "sso-key", "mail-key",
        "protected-details-key", "integrations-key", "identity-photos-key",
      ])
    }
    migrate         = { files = false, secrets = ["postgres-admin-password", "postgres-app-password", "postgres-relay-password"] }
    interview-agent = { files = false, secrets = concat(local.ai_keys, ["elevenlabs-api-key"], local.database, local.messaging, local.media) }
    vision-agent    = { files = false, secrets = concat(local.database, local.messaging, local.media) }
    livekit         = { files = false, secrets = concat(local.messaging, local.media) }
    egress          = { files = false, secrets = concat(local.messaging, local.media) }
    collector       = { files = false, secrets = [] }
    cert-manager    = { files = false, secrets = [] }
    # Not in the cluster: the machines that run candidates' code (code_runner.tf).
    code-runner = { files = false, secrets = local.messaging }
  }

  # The namespace of each service account; the rest live in "hirevion".
  namespaces = { cert-manager = "cert-manager", livekit = "hirevion-media", egress = "hirevion-media" }
  in_cluster = { for name, service in local.services : name => service if name != "code-runner" }

  readings = merge([
    for name, service in local.services : {
      for secret in service.secrets : "${name}/${secret}" => { service = name, secret = secret }
    }
  ]...)
}

resource "azurerm_user_assigned_identity" "service" {
  for_each            = local.services
  name                = "${local.name}-${each.key}"
  location            = azurerm_resource_group.main.location
  resource_group_name = azurerm_resource_group.main.name
  tags                = local.tags
}

resource "azurerm_federated_identity_credential" "service" {
  for_each                  = local.in_cluster
  name                      = each.key
  user_assigned_identity_id = azurerm_user_assigned_identity.service[each.key].id
  audience                  = ["api://AzureADTokenExchange"]
  issuer                    = azurerm_kubernetes_cluster.main.oidc_issuer_url
  subject                   = "system:serviceaccount:${lookup(local.namespaces, each.key, "hirevion")}:${each.key}"
}

resource "azurerm_role_assignment" "reads_secret" {
  for_each             = local.readings
  scope                = "${azurerm_key_vault.main.id}/secrets/${each.value.secret}"
  role_definition_name = "Key Vault Secrets User"
  principal_id         = azurerm_user_assigned_identity.service[each.value.service].principal_id
  principal_type       = "ServicePrincipal"
}

# Reading and writing files, and asking for the key that signs links to one of them.
resource "azurerm_role_assignment" "files" {
  for_each             = { for name, service in local.services : name => service if service.files }
  scope                = azurerm_storage_container.files.id
  role_definition_name = "Storage Blob Data Contributor"
  principal_id         = azurerm_user_assigned_identity.service[each.key].principal_id
  principal_type       = "ServicePrincipal"
}

resource "azurerm_role_assignment" "signs_links" {
  for_each             = { for name, service in local.services : name => service if service.files }
  scope                = azurerm_storage_account.main.id
  role_definition_name = "Storage Blob Delegator"
  principal_id         = azurerm_user_assigned_identity.service[each.key].principal_id
  principal_type       = "ServicePrincipal"
}

resource "azurerm_role_assignment" "sends_metrics" {
  for_each = {
    metrics = azurerm_monitor_workspace.main.default_data_collection_rule_id
    traces  = azurerm_application_insights.main.id
  }
  scope                = each.value
  role_definition_name = "Monitoring Metrics Publisher"
  principal_id         = azurerm_user_assigned_identity.service["collector"].principal_id
  principal_type       = "ServicePrincipal"
}

# cert-manager proves that the domain is ours by writing a record into its zone.
resource "azurerm_role_assignment" "proves_domain" {
  scope                = azurerm_dns_zone.main.id
  role_definition_name = "DNS Zone Contributor"
  principal_id         = azurerm_user_assigned_identity.service["cert-manager"].principal_id
  principal_type       = "ServicePrincipal"
}

resource "azurerm_role_assignment" "runner_pulls" {
  scope                = azurerm_container_registry.main.id
  role_definition_name = "AcrPull"
  principal_id         = azurerm_user_assigned_identity.service["code-runner"].principal_id
  principal_type       = "ServicePrincipal"
}
