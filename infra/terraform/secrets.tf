# The key vault. Secrets that only programs need are made here and go straight into the vault:
# "ephemeral" values and "_wo" arguments are never written to the state or to a plan. The keys of
# the AI, speech and email vendors are put in by a person (infra/scripts/release.sh checks that
# they are there).

resource "azurerm_key_vault" "main" {
  name                = "${local.short_name}-vault"
  location            = azurerm_resource_group.main.location
  resource_group_name = azurerm_resource_group.main.name
  tenant_id           = data.azurerm_client_config.current.tenant_id
  sku_name            = "standard"

  rbac_authorization_enabled = true
  soft_delete_retention_days = 90
  # Losing the keys means losing what they sealed (ADR-0086, ADR-0087): nobody can purge them early.
  purge_protection_enabled = true

  # The cluster comes through the private endpoint; people only from the named addresses.
  network_acls {
    bypass         = "None"
    default_action = "Deny"
    ip_rules       = var.operator_ip_ranges
  }
  tags = local.tags

  lifecycle {
    prevent_destroy = true
  }
}

# Whoever applies this writes the secrets, and the administrators may add the vendors' keys.
resource "azurerm_role_assignment" "vault_officers" {
  for_each             = { applying = data.azurerm_client_config.current.object_id, administrators = var.admin_group_id }
  scope                = azurerm_key_vault.main.id
  role_definition_name = "Key Vault Secrets Officer"
  principal_id         = each.value
}

locals {
  # Passwords of the database's roles: only letters, digits, _ and - (hirevion_core/db/roles.py).
  # These can be replaced with secrets_version.
  passwords = toset(["postgres-admin-password", "postgres-app-password", "postgres-relay-password"])

  # Keys that seal what is stored. Replacing one would make what it sealed unreadable, so they are
  # made once; secrets_version doesn't touch them.
  sealing_keys = toset([
    "mfa-key", "sso-key", "mail-key", "protected-details-key", "integrations-key",
    "identity-photos-key", "backup-key",
  ])
  tokens = toset(concat(["mail-events-secret"], local.self_hosted_media ? ["livekit-api-secret"] : []))
}

ephemeral "random_password" "database" {
  for_each         = local.passwords
  length           = 40
  special          = false
  override_special = ""
}

ephemeral "random_password" "sealing" {
  for_each = local.sealing_keys
  # 32 letters and digits are the 32 bytes of an AES-256 key, with 190 bits of chance in them.
  length  = 32
  special = false
}

ephemeral "random_password" "token" {
  for_each = local.tokens
  length   = 48
  special  = false
}

# ES256 is P-256 by definition (hirevion_core/candidate_access/tokens.py).
ephemeral "tls_private_key" "candidate_tokens" {
  algorithm   = "ECDSA"
  ecdsa_curve = "P256"
}

resource "azurerm_key_vault_secret" "password" {
  for_each         = local.passwords
  name             = each.key
  key_vault_id     = azurerm_key_vault.main.id
  value_wo         = ephemeral.random_password.database[each.key].result
  value_wo_version = var.secrets_version
  content_type     = "password"
  depends_on       = [azurerm_role_assignment.vault_officers]
}

resource "azurerm_key_vault_secret" "sealing" {
  for_each         = local.sealing_keys
  name             = each.key
  key_vault_id     = azurerm_key_vault.main.id
  value_wo         = base64encode(ephemeral.random_password.sealing[each.key].result)
  value_wo_version = 1
  content_type     = "32 bytes, base64"
  depends_on       = [azurerm_role_assignment.vault_officers]

  lifecycle {
    prevent_destroy = true
  }
}

resource "azurerm_key_vault_secret" "token" {
  for_each         = local.tokens
  name             = each.key
  key_vault_id     = azurerm_key_vault.main.id
  value_wo         = ephemeral.random_password.token[each.key].result
  value_wo_version = var.secrets_version
  content_type     = "token"
  depends_on       = [azurerm_role_assignment.vault_officers]
}

resource "azurerm_key_vault_secret" "livekit_api_key" {
  count            = local.self_hosted_media ? 1 : 0
  name             = "livekit-api-key"
  key_vault_id     = azurerm_key_vault.main.id
  value_wo         = "hirevion"
  value_wo_version = 1
  content_type     = "the name that goes with livekit-api-secret"
  depends_on       = [azurerm_role_assignment.vault_officers]
}

resource "azurerm_key_vault_secret" "candidate_token_key" {
  name         = "candidate-token-key"
  key_vault_id = azurerm_key_vault.main.id
  # What stands between the two lines of the PEM file is the base64 of the key itself.
  value_wo = replace(
    replace(ephemeral.tls_private_key.candidate_tokens.private_key_pem_pkcs8, "/-----[A-Z ]+-----/", ""),
    "/\\s/", ""
  )
  value_wo_version = 1
  content_type     = "P-256 private key, PKCS#8, base64"
  depends_on       = [azurerm_role_assignment.vault_officers]
}

resource "azurerm_key_vault_secret" "valkey_password" {
  name             = "valkey-password"
  key_vault_id     = azurerm_key_vault.main.id
  value_wo         = ephemeral.azapi_resource_action.redis_keys.output.primaryKey
  value_wo_version = 1
  content_type     = "access key of ${azapi_resource.redis.name}"
  depends_on       = [azurerm_role_assignment.vault_officers]
}
