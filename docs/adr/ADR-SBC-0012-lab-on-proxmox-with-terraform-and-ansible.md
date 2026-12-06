---
id: ADR-SBC-0012
title: "Build the test lab on Proxmox with Terraform and Ansible, on isolated bridges"
kind: adr
status: accepted
date: 2026-12-06
decided: 2026-12-06
deciders: [Kevin Adams]
supersedes: []
related: [ADR-SBC-0007, ADR-SBC-0010, DES-SBC-0002, TST-SBC-0001, RB-SBC-0003]
---

# ADR-SBC-0012: Build the test lab on Proxmox with Terraform and Ansible, on isolated bridges

> **In short:** The integration lab (an OPNsense firewall running os-sbc, a
> FreePBX and a SIP test host) is built on the KSA Proxmox cluster with
> Terraform and Ansible, the same way slm-saas-poc builds its lab (its
> ADR-0012). The lab's pretend internet and pretend LAN are two bridges with
> no physical port on one node, so test traffic such as SIP floods and scans
> never leaves that node.

## Context

The spikes (#9, #10) and the integration tests in TST-SBC-0001 need a
firewall under test with a WAN and a LAN of its own, a PBX behind it, and a
host that plays carrier, remote phones and attacker. That traffic must not
reach the real network: some tests deliberately flood and scan.

slm-saas-poc already builds lab VMs on the same cluster with Terraform
(`bpg/proxmox` provider, cloud images, cloud-init, API token from the
environment, an Ansible inventory written by Terraform). Kevin asked to reuse
that rather than introduce another tool.

Facts checked on 2026-12-06: `pve01-hq` runs Proxmox VE 9.2 and
truenas-proxmox 4.0.3, whose disk resize (#294, 4.0.2) and WebSocket fixes
(#303, 4.0.3) are what Terraform cloud-image provisioning needs. `vmbr0` is
not VLAN-aware; the voice network (192.168.70.0/24) is VLAN 200.

## Decision

- **Terraform with `bpg/proxmox`** creates the VMs and the lab networks
  (`deploy/lab/terraform`), **Ansible** configures FreePBX and the SIP host
  (`deploy/lab/ansible`). Same layout, variable names and conventions as
  slm-saas-poc's `deploy/proxmox`.
- **One node, `pve01-hq`**, for now; VM IDs from 9200; disks on the `truenas`
  storage; VMs created one at a time (`-parallelism=1`, as slm-saas-poc
  learned).
- **Isolated networks:** two Linux bridges without ports on `pve01-hq`,
  `vmbr201` (lab-WAN) and `vmbr202` (lab-LAN), created and removed by
  Terraform. Every VM also has a **management** NIC on `vmbr0` tagged
  VLAN 200 (Proxmox builds `vmbr0v200` itself on a non-VLAN-aware bridge),
  at 192.168.70.40–.49.
- **OPNsense** comes from OPNsense's own nano image. It has no cloud-init, so
  its first boot is a short console procedure (RB-SBC-0003); everything
  after that is automated.

## Alternatives considered

- **Packer.** A HashiCorp tool under the Business Source License since 2023,
  with no widely adopted fork, and another tool to learn; Terraform plus
  Ansible already covers the lab.
- **Tagged VLANs for lab-WAN and lab-LAN.** Test floods would cross the
  physical switch and depend on its trunk config. Port-less bridges keep them
  inside the node.
- **Building the VMs by hand.** Faster once, but not repeatable, and CI could
  never rebuild it.

## Consequences

- The lab can be rebuilt with `terraform apply` and torn down with
  `terraform destroy`, which also removes the two bridges.
- All lab VMs must stay on `pve01-hq` while the lab networks are node-local
  bridges. Spreading them across nodes later needs Proxmox SDN (a VXLAN
  zone), which would be a new ADR.
- Terraform changes `pve01-hq`'s network configuration (adds two bridges,
  reloads networking). It touches no existing interface.
- `terraform` itself is HashiCorp's, under the Business Source License, as in
  slm-saas-poc. The configuration also runs unchanged under OpenTofu if that
  is ever preferred.

## References

- slm-saas-poc ADR-0012 and `deploy/proxmox/` (the pattern reused here)
- truenas-proxmox CHANGELOG 4.0.2, 4.0.3
- [bpg/proxmox provider](https://registry.terraform.io/providers/bpg/proxmox/latest/docs)
