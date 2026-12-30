variable "subscription_id" {
  description = "The Azure subscription everything goes into. One subscription per environment is best."
  type        = string
}

variable "environment" {
  description = "dev, staging or production. It names everything and switches the safety catches."
  type        = string
  validation {
    condition     = contains(["dev", "staging", "production"], var.environment)
    error_message = "environment is dev, staging or production."
  }
}

variable "name_suffix" {
  description = "Three to six small letters or digits, to make the names that must be unique in all of Azure unique."
  type        = string
  validation {
    condition     = can(regex("^[a-z0-9]{3,6}$", var.name_suffix))
    error_message = "name_suffix is three to six small letters or digits."
  }
}

variable "location" {
  description = "Where everything runs. The plan's decision is Central India: candidates' data stays in India (DPDP)."
  type        = string
  default     = "centralindia"
}

variable "domain" {
  description = "The domain of the environment, such as hirevion.example or staging.hirevion.example. Its hosts are app, candidate, api, eye, livekit, storage and turn."
  type        = string
}

variable "operator_ip_ranges" {
  description = "The public addresses (CIDR) that may reach the cluster's control plane, the key vault and the registry: the office and the pipeline. Nobody else can, with or without a password."
  type        = list(string)
  validation {
    condition     = length(var.operator_ip_ranges) > 0 && !contains(var.operator_ip_ranges, "0.0.0.0/0")
    error_message = "Name at least one address range, and never the whole internet."
  }
}

variable "admin_group_id" {
  description = "The Entra ID group (object id) whose members administer the cluster and read the secrets."
  type        = string
}

variable "alert_emails" {
  description = "Who is told about alerts and about spending."
  type        = list(string)
  validation {
    condition     = length(var.alert_emails) > 0
    error_message = "An alert that reaches nobody isn't one."
  }
}

variable "monthly_budget" {
  description = "What the environment may cost per month, in the currency of the subscription's bill."
  type        = number
}

variable "budget_start" {
  description = "The first day of a month from which spending counts, such as 2027-01-01."
  type        = string
  validation {
    condition     = can(regex("^20[0-9]{2}-(0[1-9]|1[0-2])-01$", var.budget_start))
    error_message = "budget_start is the first day of a month: 2027-01-01."
  }
}

variable "livekit_mode" {
  description = "self_hosted: the media servers run here, so voice and pictures stay in the region. cloud: LiveKit Cloud, cheaper to look after, but the media leaves this subscription (docs/architecture/adr/0171-the-cloud-as-code.md)."
  type        = string
  default     = "self_hosted"
  validation {
    condition     = contains(["self_hosted", "cloud"], var.livekit_mode)
    error_message = "livekit_mode is self_hosted or cloud."
  }
}

variable "edge_ready" {
  description = "False for the first apply. True once the first release has made the edge's private link, which Front Door then connects to."
  type        = bool
  default     = false
}

variable "log_retention_days" {
  description = "How long technical logs are kept. An environment for customers in the EU needs 183 or more (docs/legal/eu-ai-act/logs.md)."
  type        = number
  default     = 90
  validation {
    condition     = var.log_retention_days >= 30 && var.log_retention_days <= 730
    error_message = "Log Analytics keeps 30 to 730 days."
  }
}

variable "secrets_version" {
  description = "Add one to make new passwords for the database's roles (docs/runbooks/cloud-deployment.md, Rotating secrets)."
  type        = number
  default     = 1
}

variable "size" {
  description = "How much of everything (environments/*.tfvars; the reasoning is in docs/runbooks/cloud-deployment.md, Sizes)."
  type = object({
    zones = list(string)

    kubernetes_tier = string
    system_nodes    = object({ vm = string, min = number, max = number })
    general_nodes   = object({ vm = string, min = number, max = number })
    agent_nodes     = object({ vm = string, min = number, max = number })
    media_nodes     = object({ vm = string, min = number, max = number })
    code_runners    = object({ vm = string, count = number })

    postgres_sku        = string
    postgres_storage_mb = number
    postgres_standby    = bool
    backup_days         = number

    redis_sku      = string
    redis_standby  = bool
    storage_copies = string
  })
}
