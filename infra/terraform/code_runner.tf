# Machines that run candidates' code (ADR-0141), and nothing else. The runner starts each answer in
# a container without a network, a file system of its own or any rights, under gVisor; these
# machines are the wall behind that wall. They hold no data, one password (the queue's) and no key
# of any vendor, and network.tf says what they can reach.

resource "azurerm_linux_virtual_machine_scale_set" "code_runner" {
  name                = "${local.name}-code-runner"
  location            = azurerm_resource_group.main.location
  resource_group_name = azurerm_resource_group.main.name
  sku                 = var.size.code_runners.vm
  instances           = var.size.code_runners.count
  zones               = var.size.zones
  zone_balance        = length(var.size.zones) > 1
  upgrade_mode        = "Manual" # infra/scripts/release.sh replaces them one by one

  # Nobody signs in: a machine that misbehaves is thrown away. Azure asks for a key all the same.
  admin_username                  = "nobody-signs-in"
  disable_password_authentication = true
  admin_ssh_key {
    username   = "nobody-signs-in"
    public_key = tls_private_key.code_runner.public_key_openssh
  }

  secure_boot_enabled        = true
  vtpm_enabled               = true
  encryption_at_host_enabled = true

  source_image_reference {
    publisher = "Canonical"
    offer     = "ubuntu-24_04-lts"
    sku       = "server"
    version   = "latest"
  }

  os_disk {
    caching              = "ReadOnly"
    storage_account_type = "StandardSSD_LRS"
    disk_size_gb         = 64
  }

  network_interface {
    name    = "main"
    primary = true
    ip_configuration {
      name      = "main"
      primary   = true
      subnet_id = azurerm_subnet.main["runner"].id
    }
  }

  identity {
    type         = "UserAssigned"
    identity_ids = [azurerm_user_assigned_identity.service["code-runner"].id]
  }

  custom_data = base64encode(templatefile("${path.module}/templates/code-runner.yaml.tftpl", {
    registry    = azurerm_container_registry.main.login_server
    client_id   = azurerm_user_assigned_identity.service["code-runner"].client_id
    vault       = azurerm_key_vault.main.vault_uri
    valkey_host = azapi_resource.redis.output.properties.hostName
    at_once     = 4
    gvisor_key  = trimspace(file("${path.module}/templates/gvisor.asc"))
  }))

  boot_diagnostics {}
  tags = local.tags

  depends_on = [azurerm_role_assignment.runner_pulls, azurerm_role_assignment.reads_secret, azurerm_private_endpoint.main]
}

# Its private half is in the state, and opens nothing: port 22 is closed from everywhere.
resource "tls_private_key" "code_runner" {
  algorithm = "RSA"
  rsa_bits  = 4096
}
