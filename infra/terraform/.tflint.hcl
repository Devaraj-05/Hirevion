config {
  call_module_type = "none"
}

plugin "terraform" {
  enabled = true
  preset  = "all"
}

# main.tf says what is in which file; "outputs.tf" and "variables.tf" are where the rule wants them.
rule "terraform_standard_module_structure" {
  enabled = true
}

# What can't be made again has it: the vault, the sealing keys, the database, the files
# (tests/test_policies.py checks them). The rule wants it on every secret and rule beside them too.
rule "azurerm_resources_missing_prevent_destroy" {
  enabled = false
}

plugin "azurerm" {
  enabled = true
  version = "0.33.0"
  source  = "github.com/terraform-linters/tflint-ruleset-azurerm"
}
