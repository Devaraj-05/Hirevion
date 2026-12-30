# Hirevion on Azure. One directory, one state per environment; what differs between environments
# is in environments/*.tfvars and nowhere else.
#
# network.tf      who may talk to whom
# identity.tf     what each service may do, and which secrets it may read
# secrets.tf      the key vault and the secrets nobody has to know
# database.tf     PostgreSQL with pgvector        cache.tf        Redis
# storage.tf      files, and how long they live   backup.tf       the copies
# kubernetes.tf   where the services run          code_runner.tf  where candidates' code runs
# edge.tf         domain, certificates, firewall  monitoring.tf   logs, alerts, spending
#
# What runs in the cluster is in ../k8s.

data "azurerm_client_config" "current" {}

locals {
  name       = "hirevion-${var.environment}"
  short_name = "hv${substr(var.environment, 0, 4)}${var.name_suffix}" # where Azure allows no dashes
  production = var.environment == "production"

  hosts = {
    app       = "app.${var.domain}"
    candidate = "candidate.${var.domain}"
    api       = "api.${var.domain}"
    eye       = "eye.${var.domain}"
    livekit   = "livekit.${var.domain}"
    storage   = "storage.${var.domain}"
  }
  # LiveKit Cloud has an address of its own.
  self_hosted_media = var.livekit_mode == "self_hosted"
  public_hosts      = { for name, host in local.hosts : name => host if name != "livekit" || local.self_hosted_media }

  tags = {
    product     = "hirevion"
    environment = var.environment
    managed_by  = "infra/terraform"
  }
}

resource "azurerm_resource_group" "main" {
  name     = local.name
  location = var.location
  tags     = local.tags
}

# Nobody deletes production by accident: the lock has to be removed first, on purpose.
resource "azurerm_management_lock" "main" {
  count      = local.production ? 1 : 0
  name       = "production"
  scope      = azurerm_resource_group.main.id
  lock_level = "CanNotDelete"
  notes      = "Remove it only to take production down for good."
}
