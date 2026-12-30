# Where a release is tried before production: the same parts in the same places, one of each where
# production has two or three.
environment    = "staging"
domain         = "staging.hirevion.example"
name_suffix    = "in01"
monthly_budget = 120000 # rupees
budget_start   = "2027-01-01"

size = {
  zones           = ["1", "2"]
  kubernetes_tier = "Standard"
  system_nodes    = { vm = "Standard_D2as_v5", min = 1, max = 2 }
  general_nodes   = { vm = "Standard_D4as_v5", min = 1, max = 3 }
  agent_nodes     = { vm = "Standard_D8as_v5", min = 1, max = 2 }
  media_nodes     = { vm = "Standard_D4as_v5", min = 1, max = 2 }
  code_runners    = { vm = "Standard_D2as_v5", count = 1 }

  postgres_sku        = "GP_Standard_D2ds_v5"
  postgres_storage_mb = 65536
  postgres_standby    = false
  backup_days         = 14

  redis_sku      = "Balanced_B1"
  redis_standby  = false
  storage_copies = "ZRS"
}
