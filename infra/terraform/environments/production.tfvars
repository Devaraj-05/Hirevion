# Production, "small": up to 20 interviews at the same time (docs/runbooks/cloud-deployment.md,
# Sizes, has the numbers for more). Everything a candidate waits for exists twice, in two zones.
environment    = "production"
domain         = "hirevion.example"
name_suffix    = "in01"
monthly_budget = 260000 # rupees
budget_start   = "2027-01-01"

size = {
  zones           = ["1", "2", "3"]
  kubernetes_tier = "Standard"
  system_nodes    = { vm = "Standard_D2as_v5", min = 2, max = 3 }
  general_nodes   = { vm = "Standard_D4as_v5", min = 2, max = 6 }
  agent_nodes     = { vm = "Standard_D8as_v5", min = 2, max = 6 }
  media_nodes     = { vm = "Standard_D4as_v5", min = 2, max = 5 }
  code_runners    = { vm = "Standard_D4as_v5", count = 2 }

  postgres_sku        = "GP_Standard_D4ds_v5"
  postgres_storage_mb = 131072
  postgres_standby    = true
  backup_days         = 35

  redis_sku      = "Balanced_B3"
  redis_standby  = true
  storage_copies = "ZRS"
}
