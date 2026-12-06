# os-sbc test lab

> **In short:** Terraform builds the lab on `pve01-hq` (two isolated
> bridges and three VMs: an OPNsense firewall running os-sbc, a FreePBX and
> a SIP test host). OPNsense's first boot is a short manual step; Ansible
> then configures the rest. Design: [DES-SBC-0002](../../docs/design/DES-SBC-0002-test-lab.md),
> decision: [ADR-SBC-0012](../../docs/adr/ADR-SBC-0012-lab-on-proxmox-with-terraform-and-ansible.md).

## What you need

- Terraform 1.6 or later, and SSH agent access to `root@pve01-hq`.
- A Proxmox API token, exported, never written to a file:
  ```sh
  export PROXMOX_VE_API_TOKEN='terraform@pve!sbc-lab=<secret>'
  ```
  Besides creating VMs on `pve01-hq`, `truenas` and `local`, the token's
  role needs **Sys.Modify** on `/nodes/pve01-hq`: Terraform creates and
  removes the two lab bridges, which changes that node's network
  configuration.
- `truenas-proxmox` 4.0.3 or later on the node (disk resize, cloud-init).

## Build

```sh
cd deploy/lab/terraform
cp terraform.tfvars.example terraform.tfvars
terraform init
terraform plan
terraform apply -parallelism=1
```

`-parallelism=1` creates the VMs one at a time; several at once on shared
storage can time out on Proxmox's storage lock (seen in slm-saas-poc).

Then:

1. OPNsense first boot on the Proxmox console:
   [RB-SBC-0003](../../docs/runbooks/RB-SBC-0003-lab-opnsense-first-boot.md).
2. FreePBX and the SIP test host, see [ansible/README.md](ansible/README.md):
   ```sh
   cd ../ansible
   export ANSIBLE_CONFIG="$PWD/ansible.cfg"
   ansible-playbook site.yml
   ```

## Tear down

```sh
terraform destroy -parallelism=1
```

Removes the VMs and the two lab bridges. The downloaded images stay on
`local` (`overwrite = false`), so the next build is faster.
