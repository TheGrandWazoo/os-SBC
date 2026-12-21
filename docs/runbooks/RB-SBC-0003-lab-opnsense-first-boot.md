---
id: RB-SBC-0003
title: "First boot of the lab OPNsense VM"
kind: runbook
status: draft
date: 2026-12-06
owners: [Kevin Adams]
related: [DES-SBC-0002, ADR-SBC-0012]
---

# RB-SBC-0003: First boot of the lab OPNsense VM

> **In short:** OPNsense has no cloud-init, so after `terraform apply`
> creates `sbc-lab-opnsense` its first setup is done once on the Proxmox
> console: assign the three interfaces (management becomes OPNsense's LAN,
> for its anti-lockout rule), give them addresses, allow
> SSH with your key, and install the KSA repository and os-sbc. About ten
> minutes; after that everything is automated.

Status is Draft until it has been run once; correct the steps as you go.

## Before you start

- `terraform apply` has finished and `sbc-lab-opnsense` (VM 9200) is
  running on `pve01-hq`.
- Your SSH public key at hand (`cat ~/.ssh/id_ed25519.pub` in WSL; it is
  the one in `terraform.tfvars`).
- The voice VLAN can reach the internet from the lab addresses: a pass rule
  and **outbound NAT** for 192.168.70.40–.42 on the firewall that routes
  VLAN 200. Step 6 and the Ansible playbooks download packages. (2026-12-20:
  DNS answered but nothing got out until outbound NAT covered the VLAN.)

## Steps

1. **Console login.** Proxmox UI → VM 9200 → Console. Log in as `root`,
   password `opnsense` (the image default; changed in step 5).
2. **Assign interfaces** (menu option 1). The NICs are, in order:
   `vtnet0` lab-WAN, `vtnet1` lab-LAN, `vtnet2` management. No VLANs.
   - WAN = `vtnet0`, **LAN = `vtnet2` (management)**, OPT1 = `vtnet1` (lab-LAN).
   - The three virtio NICs look alike. Tell them apart by MAC (shown during
     assignment): `02:4b:53:33:64:01` lab-WAN, `02:4b:53:a8:ca:01` lab-LAN,
     `02:4b:53:a8:46:28` management. The last two bytes encode the IP.
   - Check: the console banner must read `LAN (vtnet2) -> v4:
     192.168.70.40/24`. If the web UI doesn't answer, compare the VM's
     per-NIC traffic in Proxmox: a NIC that sends nothing is not assigned.
   - Management is OPNsense's LAN so its built-in anti-lockout rule lets you
     reach the web UI straight away; a fresh OPT interface has no rules.
3. **Addresses** (menu option 2, once per interface):
   - LAN (management): static `192.168.70.40/24`, upstream gateway
     `192.168.70.1`, no DHCP server, keep HTTPS.
   - WAN: static `198.51.100.1/24`, no gateway, no DHCP.
   - OPT1 (lab-LAN): static `192.168.202.1/24`, no DHCP server.
4. **Web UI** at `https://192.168.70.40` from your workstation:
   - Interfaces > LAN: rename to **MGMT**. Interfaces > OPT1: rename to
     **LABLAN**, enable.
   - System > Settings > General: DNS server `192.168.70.1`.
   - Interfaces > WAN: untick **Block private networks** and **Block bogon
     networks** (lab-WAN uses 198.51.100.0/24).
   - Ping to the management address from another network (such as your
     workstation's) is dropped: the default LAN rules only pass traffic
     from LAN net. The web UI and SSH work through the anti-lockout rule.
5. **Accounts and SSH:** System > Access > Users: set a new root password,
   add your SSH public key to root. System > Settings > Administration:
   enable Secure Shell, root login, key authentication only; listen on MGMT.
6. **os-sbc**, from an SSH session (root's shell is tcsh: paste the lines
   as they are, with no `#` comments; or run them through `sh -s`):
   ```sh
   pkg add https://thegrandwazoo.github.io/opnsense-repo/os-ksa-repo.pkg
   touch /usr/local/etc/pkg/KSA-devel.enable
   /usr/local/opnsense/scripts/firmware/repos/KSA.php
   pkg update -f
   pkg install -y os-sbc
   /usr/local/opnsense/scripts/firmware/register.php install os-ksa-repo
   /usr/local/opnsense/scripts/firmware/register.php install os-sbc
   ```
7. **os-sbc settings:** Services > SBC: external interface **WAN**, internal
   interface **LABLAN**, PBX address `192.168.202.20`. Leave Enable off until
   the FreePBX playbook has run.

   If SSH closes straight after connecting (`kex_exchange_identification:
   Connection closed`), run `which ssh-keygen opnsense-update` at the
   console. OPNsense 26.7 ships both as packages under `/usr/local`
   (OpenSSH is `openssh-portable`; there is no `/usr/bin/ssh-keygen`). If
   either is missing, the package set is damaged (see "Updating the lab
   firewall" below): roll back to a snapshot or rebuild.

## Updating the lab firewall

OPNsense updates are fine on VM 9200, but take a snapshot first. On
2026-12-21 two updates to 26.7.11 broke it: they removed `openssh-portable`
(SSH closed every connection) and `opnsense-update`. The cause was os-sbc's
own dependencies, not the VM. Our Kamailio and rtpproxy needed `openssl35`,
and 26.7.11 had moved to `openssl` (#34, fixed in #35). After the fix, the
same update from `sbc-configured` went through cleanly; that state is the
`updated-26-7-11` snapshot.

If an update ever removes OPNsense's own packages again, compare the
OpenSSL package os-sbc's dependencies need with the one OPNsense uses
(`pkg info -d kamailio`, `pkg info -d opnsense-update`), and roll back
rather than repair.

## Afterwards

- Take a Proxmox snapshot of VM 9200 named `first-boot` straight away
  (Claude can do it through the API), so the lab can be reset without
  repeating this. Snapshots on 2026-12-21: `first-boot`, `sbc-configured`
  (Services > SBC filled in, Enable off), `updated-26-7-11`.
- Record anything that differed from these steps in this runbook.
