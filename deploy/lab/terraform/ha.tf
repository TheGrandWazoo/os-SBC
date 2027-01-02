# Second lab firewall for the HA tests (#108, DES-SBC-0005 section 7).
#
# A full clone of sbc-lab-opnsense (9200) as sbc-lab-opnsense-b (9203), so
# the two form a CARP pair. Off unless ha_lab = true. The clone carries
# 9200's addresses until they are changed on its console, so its network
# cards start unplugged and are plugged in one at a time through
# opnsense_b_connected (DES-SBC-0005 section 7, steps 2 and 3).
#
# Shut 9200 down before the first apply: a clone of a running VM is only
# crash-consistent.

variable "ha_lab" {
  description = "Create the second lab firewall for the HA tests (#108)."
  type        = bool
  default     = false
}

variable "opnsense_b_addresses" {
  description = "The second firewall's own addresses, in CIDR form. They set its MAC addresses and notes; the addresses themselves are set on its console."
  type = object({
    mgmt   = string
    wan    = string
    lablan = string
  })
  default = {
    mgmt   = "192.168.70.43/24"
    wan    = "198.51.100.3/24"
    lablan = "192.168.202.4/24"
  }

  validation {
    condition     = alltrue([for ip in values(var.opnsense_b_addresses) : can(cidrhost(ip, 0))])
    error_message = "Every address must be in CIDR form, e.g. 192.168.70.43/24."
  }
}

variable "opnsense_b_connected" {
  description = "Which of the second firewall's network cards are plugged in. All start unplugged: the clone holds 9200's addresses until they are changed."
  type = object({
    mgmt   = bool
    wan    = bool
    lablan = bool
  })
  default = {
    mgmt   = false
    wan    = false
    lablan = false
  }
}

locals {
  ip_b = { for k, v in var.opnsense_b_addresses : k => split("/", v)[0] }

  mac_b = { for k, v in local.ip_b : k => upper(format("%s:%02x:%02x:%02x", var.mac_prefix,
    tonumber(split(".", v)[1]), tonumber(split(".", v)[2]), tonumber(split(".", v)[3])))
  }
}

resource "proxmox_virtual_environment_vm" "opnsense_b" {
  count = var.ha_lab ? 1 : 0

  name      = "sbc-lab-opnsense-b"
  node_name = var.node_name
  vm_id     = var.vm_id_start + 3

  description = <<-EOT

    | | |
    |---|---|
    | Role | Second lab firewall: CARP backup of sbc-lab-opnsense (HA tests, os-SBC #108) |
    | Cloned from | VM ${proxmox_virtual_environment_vm.opnsense.vm_id} |
    | WAN (lab-WAN, `${var.lab_wan_bridge}`) | `${local.ip_b.wan}` (CARP 198.51.100.1 shared) |
    | LABLAN (lab-LAN, `${var.lab_lan_bridge}`) | `${local.ip_b.lablan}` (CARP 192.168.202.1 and .2 shared) |
    | MGMT (OPNsense LAN, `${var.mgmt_bridge}`${var.mgmt_vlan != null ? " VLAN ${var.mgmt_vlan}" : ""}) | `${local.ip_b.mgmt}` |

    Addresses are set on its console after the clone: DES-SBC-0005 section 7 in os-SBC.
    ${local.notes_footer}
  EOT

  tags = ["os-sbc", "lab", "opnsense", "ha", "terraform"]

  on_boot         = true
  stop_on_destroy = true

  clone {
    vm_id        = proxmox_virtual_environment_vm.opnsense.vm_id
    full         = true
    datastore_id = var.vm_datastore
  }

  bios    = "seabios"
  machine = "q35"

  cpu {
    cores = 2
    type  = "host"
  }

  memory {
    dedicated = 4096
  }

  # Same order as 9200, so vtnet0/1/2 stay WAN, LABLAN and LAN.
  network_device {
    bridge       = var.lab_wan_bridge
    mac_address  = local.mac_b.wan
    disconnected = !var.opnsense_b_connected.wan
  }
  network_device {
    bridge       = var.lab_lan_bridge
    mac_address  = local.mac_b.lablan
    disconnected = !var.opnsense_b_connected.lablan
  }
  network_device {
    bridge       = var.mgmt_bridge
    vlan_id      = var.mgmt_vlan
    mac_address  = local.mac_b.mgmt
    disconnected = !var.opnsense_b_connected.mgmt
  }

  operating_system {
    type = "other"
  }

  serial_device {}
  vga {
    type = "serial0"
  }
}

output "opnsense_b" {
  description = "The second lab firewall (HA tests), when ha_lab is on."
  value = var.ha_lab ? {
    vm_id     = proxmox_virtual_environment_vm.opnsense_b[0].vm_id
    mgmt      = local.ip_b.mgmt
    macs      = local.mac_b
    connected = var.opnsense_b_connected
  } : null
}
