# The os-sbc integration lab (DES-SBC-0002, ADR-SBC-0012): two isolated
# bridges and three VMs on one Proxmox node.

locals {
  ip = { for k, v in var.addresses : k => split("/", v)[0] }

  # Stable MAC per NIC, from that NIC's address (as in slm-saas-poc): unique,
  # and known before the VM exists.
  mac = { for k, v in local.ip : k => upper(format("%s:%02x:%02x:%02x", var.mac_prefix,
    tonumber(split(".", v)[1]), tonumber(split(".", v)[2]), tonumber(split(".", v)[3])))
  }

  # The two Debian VMs share one definition; NICs and cloud-init addresses
  # are listed in the same order.
  debian_vms = {
    "sbc-lab-freepbx" = {
      vm_id   = var.vm_id_start + 1
      role    = "freepbx"
      size    = { cores = 2, memory = 4096, disk = 40 }
      purpose = "FreePBX 17, the PBX behind the firewall under test"
      nics = [
        { bridge = var.mgmt_bridge, vlan = var.mgmt_vlan, key = "freepbx_mgmt", gateway = var.mgmt_gateway },
        { bridge = var.lab_lan_bridge, vlan = null, key = "freepbx_lab", gateway = null },
      ]
    }
    "sbc-lab-siptools" = {
      vm_id   = var.vm_id_start + 2
      role    = "siptools"
      size    = { cores = 2, memory = 2048, disk = 20 }
      purpose = "SIP test host on the pretend internet: carrier, remote phones, scanner (SIPp, nmap, tcpdump)"
      nics = [
        { bridge = var.mgmt_bridge, vlan = var.mgmt_vlan, key = "siptools_mgmt", gateway = var.mgmt_gateway },
        { bridge = var.lab_wan_bridge, vlan = null, key = "siptools_lab", gateway = null },
      ]
    }
  }

  notes_footer = <<-EOT

    | Managed by | Terraform: `deploy/lab/terraform` in TheGrandWazoo/os-SBC |
    |---|---|

    Do not change or delete this VM by hand: Terraform will undo the change,
    and `terraform destroy` removes it.
  EOT
}

# --- Isolated lab networks -----------------------------------------------------

# Bridges with no physical port: traffic on them cannot leave this node.
resource "proxmox_network_linux_bridge" "lab_wan" {
  node_name = var.node_name
  name      = var.lab_wan_bridge
  comment   = "os-sbc lab-WAN, isolated (Terraform: os-SBC deploy/lab)"
  autostart = true
}

resource "proxmox_network_linux_bridge" "lab_lan" {
  node_name = var.node_name
  name      = var.lab_lan_bridge
  comment   = "os-sbc lab-LAN, isolated (Terraform: os-SBC deploy/lab)"
  autostart = true

  # One network reload at a time on the node.
  depends_on = [proxmox_network_linux_bridge.lab_wan]
}

# --- Images ----------------------------------------------------------------------

resource "proxmox_download_file" "debian" {
  node_name    = var.node_name
  datastore_id = var.image_datastore
  content_type = "import"
  url          = var.debian_image_url
  file_name    = basename(var.debian_image_url)
  overwrite    = false
}

# OPNsense publishes its nano image bzip2-compressed only, and Proxmox does
# not decompress downloads for the "import" content type ("decompression not
# supported for import", first apply 2026-12-08). Prepare it on the machine
# running Terraform (as compressed qcow2, a fifth of the raw size), then
# upload it through the API (no SSH needed).
locals {
  opnsense_image_file = "${pathexpand(var.image_cache_dir)}/${replace(basename(var.opnsense_image_url), ".img.bz2", ".qcow2")}"
}

resource "terraform_data" "opnsense_image" {
  input = {
    url    = var.opnsense_image_url
    sha256 = var.opnsense_image_sha256
    out    = local.opnsense_image_file
  }

  provisioner "local-exec" {
    command = "sh ${path.module}/fetch-opnsense-image.sh"
    environment = {
      URL    = var.opnsense_image_url
      SHA256 = var.opnsense_image_sha256
      OUT    = local.opnsense_image_file
    }
  }
}

resource "proxmox_virtual_environment_file" "opnsense" {
  node_name      = var.node_name
  datastore_id   = var.image_datastore
  content_type   = "import"
  overwrite      = false
  timeout_upload = 3600

  source_file {
    path = local.opnsense_image_file
  }

  depends_on = [terraform_data.opnsense_image]
}

# --- OPNsense: the firewall under test ----------------------------------------------

resource "proxmox_virtual_environment_vm" "opnsense" {
  name      = "sbc-lab-opnsense"
  node_name = var.node_name
  vm_id     = var.vm_id_start

  description = <<-EOT
    ### os-sbc lab: firewall under test

    | | |
    |---|---|
    | Image | OPNsense nano (`${basename(var.opnsense_image_url)}`) |
    | WAN (lab-WAN, `${var.lab_wan_bridge}`) | `${local.ip.opnsense_wan}` |
    | LABLAN (lab-LAN, `${var.lab_lan_bridge}`) | `${local.ip.opnsense_lablan}` |
    | MGMT (OPNsense LAN, `${var.mgmt_bridge}`${var.mgmt_vlan != null ? " VLAN ${var.mgmt_vlan}" : ""}) | `${local.ip.opnsense_mgmt}` |

    First boot is done by hand: runbook RB-SBC-0003 in os-SBC.
    ${local.notes_footer}
  EOT

  tags = ["os-sbc", "lab", "opnsense", "terraform"]

  on_boot         = true
  stop_on_destroy = true

  # The nano image boots with legacy BIOS. [verify] DES-SBC-0002 item 2.
  bios    = "seabios"
  machine = "q35"

  cpu {
    cores = 2
    type  = "host"
  }

  memory {
    dedicated = 4096
  }

  disk {
    datastore_id = var.vm_datastore
    import_from  = proxmox_virtual_environment_file.opnsense.id
    interface    = "virtio0"
    size         = 20
    discard      = "on"
    iothread     = true
  }

  # Order matters: vtnet0 lab-WAN, vtnet1 lab-LAN, vtnet2 management.
  network_device {
    bridge      = var.lab_wan_bridge
    mac_address = local.mac.opnsense_wan
  }
  network_device {
    bridge      = var.lab_lan_bridge
    mac_address = local.mac.opnsense_lablan
  }
  network_device {
    bridge      = var.mgmt_bridge
    vlan_id     = var.mgmt_vlan
    mac_address = local.mac.opnsense_mgmt
  }

  scsi_hardware = "virtio-scsi-single"

  operating_system {
    type = "other"
  }

  # The nano image uses a serial console; show it in the Proxmox console.
  serial_device {}
  vga {
    type = "serial0"
  }

  depends_on = [proxmox_network_linux_bridge.lab_wan, proxmox_network_linux_bridge.lab_lan]
}

# --- FreePBX and the SIP test host --------------------------------------------------

resource "proxmox_virtual_environment_vm" "debian" {
  for_each = local.debian_vms

  name      = each.key
  node_name = var.node_name
  vm_id     = each.value.vm_id

  description = <<-EOT
    ### os-sbc lab: ${each.value.role}

    ${each.value.purpose}

    | | |
    |---|---|
    %{for nic in each.value.nics~}
    | ${nic.bridge}${nic.vlan != null ? " VLAN ${nic.vlan}" : ""} | `${local.ip[nic.key]}` |
    %{endfor~}
    ${local.notes_footer}
  EOT

  tags = ["os-sbc", "lab", each.value.role, "terraform"]

  on_boot         = true
  stop_on_destroy = true

  bios    = "ovmf"
  machine = "q35"

  efi_disk {
    datastore_id      = var.vm_datastore
    type              = "4m"
    pre_enrolled_keys = var.secure_boot
  }

  cpu {
    cores = each.value.size.cores
    type  = "host"
  }

  memory {
    dedicated = each.value.size.memory
  }

  # Debian's cloud image ships qemu-guest-agent.
  agent {
    enabled = true
    trim    = true
    timeout = "5m"
  }

  disk {
    datastore_id = var.vm_datastore
    import_from  = proxmox_download_file.debian.id
    interface    = "virtio0"
    size         = each.value.size.disk
    discard      = "on"
    iothread     = true
  }

  dynamic "network_device" {
    for_each = each.value.nics
    content {
      bridge      = network_device.value.bridge
      vlan_id     = network_device.value.vlan
      mac_address = local.mac[network_device.value.key]
    }
  }

  scsi_hardware = "virtio-scsi-single"

  operating_system {
    type = "l26"
  }

  serial_device {}

  initialization {
    datastore_id = var.vm_datastore
    # Not the default ide2: on q35 that is a SATA CD-ROM, which Debian's
    # cloud kernel does not see, so cloud-init found no datasource and the
    # VMs came up with no address and no SSH key (2026-12-20). Virtio-SCSI
    # is in every kernel we use.
    interface = "scsi1"

    dynamic "ip_config" {
      for_each = each.value.nics
      content {
        ipv4 {
          address = var.addresses[ip_config.value.key]
          gateway = ip_config.value.gateway
        }
      }
    }

    dns {
      domain  = var.dns_domain
      servers = var.dns_servers
    }

    user_account {
      username = "debian"
      keys     = [trimspace(var.ssh_public_key)]
    }
  }

  depends_on = [proxmox_network_linux_bridge.lab_wan, proxmox_network_linux_bridge.lab_lan]
}

# Hands the addresses to Ansible (deploy/lab/ansible).
resource "local_file" "ansible_inventory" {
  filename        = "${path.module}/../ansible/inventory.yml"
  file_permission = "0644"
  content = templatefile("${path.module}/inventory.yml.tftpl", {
    ip = local.ip
  })
}
