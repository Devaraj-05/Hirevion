# To try out changes to infra/ itself. One of everything, in one zone: it may be gone for an hour.
environment        = "dev"
domain             = "dev.hirevion.example"
name_suffix        = "in01"
monthly_budget     = 60000 # rupees
budget_start       = "2027-01-01"
log_retention_days = 30

size = {
  zones           = ["1"]
  kubernetes_tier = "Free"
  system_nodes    = { vm = "Standard_D2as_v5", min = 1, max = 2 }
  general_nodes   = { vm = "Standard_D4as_v5", min = 1, max = 2 }
  agent_nodes     = { vm = "Standard_D4as_v5", min = 1, max = 2 }
  media_nodes     = { vm = "Standard_D2as_v5", min = 1, max = 2 }
  code_runners    = { vm = "Standard_D2as_v5", count = 1 }

  postgres_sku        = "B_Standard_B2s"
  postgres_storage_mb = 32768
  postgres_standby    = false
  backup_days         = 7

  redis_sku      = "Balanced_B0"
  redis_standby  = false
  storage_copies = "LRS"
}
