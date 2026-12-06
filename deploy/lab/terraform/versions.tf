# Terraform and provider versions for the os-sbc test lab (ADR-SBC-0012).
# Same providers and conventions as slm-saas-poc's deploy/proxmox.
terraform {
  required_version = ">= 1.6"

  required_providers {
    # Community provider; Proxmox has no official one.
    proxmox = {
      source  = "bpg/proxmox"
      version = ">= 0.125.0"
    }
    local = {
      source  = "hashicorp/local"
      version = ">= 2.5"
    }
  }

  # Local state: terraform.tfstate is the record of which VMs and bridges
  # this configuration owns. Keep it until after `terraform destroy`.
}

# Credentials come from the environment, never from a file in the repo:
#   export PROXMOX_VE_API_TOKEN='terraform@pve!sbc-lab=<secret>'
provider "proxmox" {
  endpoint = var.proxmox_endpoint
  insecure = var.proxmox_insecure

  # Importing disk images needs SSH to the node as well as the API.
  ssh {
    agent    = true
    username = var.proxmox_ssh_user
  }
}
