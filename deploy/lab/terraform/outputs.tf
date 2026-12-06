output "vms" {
  description = "Lab VMs: ID and management address."
  value = merge(
    { "sbc-lab-opnsense" = { vm_id = proxmox_virtual_environment_vm.opnsense.vm_id, mgmt = local.ip.opnsense_mgmt } },
    { for k, v in proxmox_virtual_environment_vm.debian : k => { vm_id = v.vm_id, mgmt = local.ip[local.debian_vms[k].nics[0].key] } },
  )
}

output "next_steps" {
  description = "What to do after apply."
  value       = "OPNsense first boot: runbook RB-SBC-0003. Then: cd ../ansible && ansible-playbook site.yml"
}
