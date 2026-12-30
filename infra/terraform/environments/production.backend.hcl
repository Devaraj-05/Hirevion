# The state of "production": made once by infra/scripts/bootstrap.sh, before anything else exists.
resource_group_name  = "hirevion-state"
storage_account_name = "hirevionstatein01"
container_name       = "production"
key                  = "hirevion.tfstate"
