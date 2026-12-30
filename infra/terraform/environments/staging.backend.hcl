# The state of "staging": made once by infra/scripts/bootstrap.sh, before anything else exists.
resource_group_name  = "hirevion-state"
storage_account_name = "hirevionstatein01"
container_name       = "staging"
key                  = "hirevion.tfstate"
