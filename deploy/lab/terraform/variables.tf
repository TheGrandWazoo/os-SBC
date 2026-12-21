# Inputs. Copy terraform.tfvars.example to terraform.tfvars (git-ignored).
# Defaults describe the lab in DES-SBC-0002.

# --- Proxmox -----------------------------------------------------------------

variable "proxmox_endpoint" {
  description = "Proxmox API URL, e.g. https://pve01-hq.ksatechnologies.com:8006/"
  type        = string
}

variable "proxmox_insecure" {
  description = "Skip TLS verification. Only for a self-signed Proxmox certificate."
  type        = bool
  default     = false
}

variable "proxmox_ssh_user" {
  description = "SSH user on the Proxmox node, used for image import."
  type        = string
  default     = "root"
}

variable "node_name" {
  description = "Proxmox node for the whole lab. The lab networks are bridges on this node, so every lab VM must run here."
  type        = string
  default     = "pve01-hq"
}

variable "image_datastore" {
  description = "Datastore for downloaded images. Needs the 'import' content type."
  type        = string
  default     = "local"
}

variable "vm_datastore" {
  description = "Datastore for VM disks. TrueNAS storages need truenas-proxmox 4.0.3 or later (disk resize, cloud-init volumes)."
  type        = string
  default     = "TrueNAS-Scale2504-Tank01"
}

variable "vm_id_start" {
  description = "First Proxmox VM ID; the lab uses this and the next two."
  type        = number
  default     = 9200
}

# --- Networks ----------------------------------------------------------------

variable "mgmt_bridge" {
  description = "Bridge for the management NICs."
  type        = string
  default     = "vmbr0"
}

variable "mgmt_vlan" {
  description = "VLAN tag for the management NICs (the voice VLAN), or null when mgmt_bridge already carries that VLAN untagged (pve01-hq: vmbr200 on bond0.200). Do not tag 200 on vmbr0 while bond0.200 exists: the VLAN interface takes those frames first."
  type        = number
  default     = 200
}

variable "mgmt_gateway" {
  description = "Default gateway on the management network."
  type        = string
  default     = "192.168.70.1"
}

variable "dns_servers" {
  description = "DNS servers for the VMs."
  type        = list(string)
  default     = ["192.168.70.1"]
}

variable "dns_domain" {
  description = "Search domain for the VMs."
  type        = string
  default     = "lab.ksatechnologies.com"
}

variable "lab_wan_bridge" {
  description = "Isolated bridge for the lab's pretend internet. Created by this configuration, with no physical port."
  type        = string
  default     = "vmbr201"
}

variable "lab_lan_bridge" {
  description = "Isolated bridge for the lab's LAN behind the firewall. Created by this configuration, with no physical port."
  type        = string
  default     = "vmbr202"
}

variable "addresses" {
  description = "Addresses in CIDR form (DES-SBC-0002). mgmt_* sit on the management VLAN, the rest on the isolated lab networks."
  type = object({
    opnsense_mgmt   = string
    opnsense_wan    = string
    opnsense_lablan = string
    freepbx_mgmt    = string
    freepbx_lab     = string
    siptools_mgmt   = string
    siptools_lab    = string
  })
  default = {
    opnsense_mgmt   = "192.168.70.40/24"
    opnsense_wan    = "198.51.100.1/24"
    opnsense_lablan = "192.168.202.1/24"
    freepbx_mgmt    = "192.168.70.41/24"
    freepbx_lab     = "192.168.202.20/24"
    siptools_mgmt   = "192.168.70.42/24"
    siptools_lab    = "198.51.100.10/24"
  }

  validation {
    condition     = alltrue([for ip in values(var.addresses) : can(cidrhost(ip, 0))])
    error_message = "Every address must be in CIDR form, e.g. 192.168.70.40/24."
  }
}

variable "mac_prefix" {
  description = "First three bytes of the VMs' MAC addresses; the last three come from each NIC's IP, as in slm-saas-poc. 02 marks a locally administered address; 4B:53 is \"KS\"."
  type        = string
  default     = "02:4B:53"
}

# --- Images and access ---------------------------------------------------------

variable "ssh_public_key" {
  description = "Public key for the 'debian' user on the Debian VMs (one line from ~/.ssh/id_ed25519.pub)."
  type        = string
}

variable "debian_image_url" {
  description = "Debian cloud image for FreePBX and the SIP host. FreePBX 17 supports Debian 12 only."
  type        = string
  default     = "https://cloud.debian.org/images/cloud/bookworm/latest/debian-12-genericcloud-amd64.qcow2"
}

variable "opnsense_image_url" {
  description = "OPNsense nano image: preinstalled, serial console, bzip2-compressed."
  type        = string
  default     = "https://pkg.opnsense.org/releases/26.7/OPNsense-26.7-nano-amd64.img.bz2"
}

variable "secure_boot" {
  description = "Enrol Secure Boot keys in the Debian VMs. Off by default: Proxmox VE 9 enrols Microsoft's 2023 certificates, and Debian 12's shim is signed with the 2011 one, so the VMs never boot (first apply 2026-12-08: no network traffic at all). slm-saas-poc's Debian 13 boots with it on."
  type        = bool
  default     = false
}

variable "image_cache_dir" {
  description = "Where the machine running Terraform keeps the unpacked OPNsense image (3+ GiB). Keep it outside synced folders such as OneDrive."
  type        = string
  default     = "~/.cache/os-sbc-lab"
}

variable "opnsense_image_sha256" {
  description = "SHA-256 of the compressed OPNsense image, from OPNsense-<version>-checksums-amd64.sha256."
  type        = string
  default     = "28d5e2f37e40d87468a924e3006ef10e2ddc6de485b85333d9e3958c84d0cb9d"
}
