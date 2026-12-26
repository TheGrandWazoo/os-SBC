---
id: DES-SBC-0002
title: "Integration test lab on Proxmox"
kind: design
status: draft
date: 2026-12-06
owners: [Kevin Adams]
delivers: []
related: [ADR-SBC-0012, TST-SBC-0001, RB-SBC-0003, DES-SBC-0001, RES-SBC-0004]
---

# DES-SBC-0002: Integration test lab on Proxmox

> **In short:** Three VMs on `pve01-hq`: an OPNsense firewall running
> os-sbc, a FreePBX behind it, and a SIP test host in front of it. The
> firewall's WAN and LAN are two isolated bridges, so all test traffic stays
> inside the node. Each VM also has a management address on the voice VLAN
> so Terraform, Ansible and you can reach it. Items marked **[verify]** are
> confirmed on the first `terraform apply`.

## Topology

```mermaid
flowchart LR
    subgraph node["pve01-hq"]
        subgraph wan["vmbr201 lab-WAN 198.51.100.0/24 (no uplink)"]
        end
        subgraph lan["vmbr202 lab-LAN 192.168.202.0/24 (no uplink)"]
        end
        SIP["sbc-lab-siptools<br/>SIPp, nmap, tcpdump<br/>.10 carrier, .11-.19 phones"]
        DUT["sbc-lab-opnsense<br/>OPNsense 26.7 + os-sbc<br/>WAN .1 / LABLAN .1"]
        PBX["sbc-lab-freepbx<br/>FreePBX 17<br/>.20"]
        SIP --- wan --- DUT --- lan --- PBX
    end
    MGMT["vmbr200 (bond0.200)<br/>voice VLAN 192.168.70.0/24"]
    SIP -. mgmt .42 .- MGMT
    DUT -. mgmt .40 .- MGMT
    PBX -. mgmt .41 .- MGMT
```

## VMs

| VM | ID | Image | vCPU / RAM / disk | NICs (in order) |
|---|---|---|---|---|
| `sbc-lab-opnsense` | 9200 | OPNsense 26.7 nano | 2 / 4 GiB / 20 GiB | net0 lab-WAN, net1 lab-LAN, net2 mgmt |
| `sbc-lab-freepbx` | 9201 | Debian 12 genericcloud | 2 / 4 GiB / 40 GiB | net0 mgmt, net1 lab-LAN |
| `sbc-lab-siptools` | 9202 | Debian 12 genericcloud | 2 / 2 GiB / 20 GiB | net0 mgmt, net1 lab-WAN |

FreePBX 17 supports Debian 12 only, so both Debian VMs use 12. Disks on
`truenas`; images downloaded to `local` (needs the `import` content type).

## Addresses

| Network | Bridge | Subnet | Members |
|---|---|---|---|
| Management | `vmbr200` (on `bond0.200`) | 192.168.70.0/24, gw and DNS .1 | OPNsense .40, FreePBX .41, SIP tools .42; .43–.49 spare |
| Lab-WAN ("internet") | `vmbr201` | 198.51.100.0/24 (TEST-NET-2) | OPNsense WAN .1, carrier .10, remote phones .11–.19 |
| Lab-LAN | `vmbr202` | 192.168.202.0/24 | OPNsense LABLAN (OPT1) .1, FreePBX .20 |

- On the OPNsense VM, management is OPNsense's **LAN** interface (its
  anti-lockout rule keeps the web UI reachable), lab-WAN is **WAN** and
  lab-LAN is **OPT1**, renamed LABLAN; os-sbc uses WAN and LABLAN.
- Every VM's default route is its management interface, for package
  installs. The lab networks have no gateway and no route out.
- Lab-WAN uses a documentation range, which OPNsense treats as a bogon: the
  WAN's "Block bogon networks" and "Block private networks" are turned off
  in the lab (RB-SBC-0003).
- MAC addresses are derived from each VM's management IP (prefix
  `02:4B:53`), as in slm-saas-poc, so DHCP reservations are never needed.

## Safety

- Lab-WAN and lab-LAN are bridges with no physical port: floods, scans and
  fake carrier traffic cannot leave `pve01-hq`.
- FreePBX binds SIP to its lab-LAN address only, so it can never answer the
  real phones on the voice VLAN.
- os-sbc on the lab OPNsense uses lab-WAN and lab-LAN as its external and
  internal interfaces, never the management one.

## How it is built

1. `terraform apply -parallelism=1` in `deploy/lab/terraform`: two bridges,
   three VMs, `deploy/lab/ansible/inventory.yml`.
2. OPNsense first boot by hand on the Proxmox console (RB-SBC-0003, about
   ten minutes): assign interfaces, addresses, SSH key, KSA repository,
   os-sbc.
3. `ansible-playbook site.yml` in `deploy/lab/ansible`: FreePBX 17 (pinned
   Sangoma installer, open-source modules only; SIP and RTP dropped on the
   management interface) and the SIP test host (SIPp, sngrep, SIPVicious,
   nmap, tcpdump; phone addresses .11–.19).

Settings a test needs (a short ban time, an allow-list) are changed through
the SBC model with `deploy/lab/opnsense/sbc-set.php`, never by editing
`config.xml`, and put back afterwards (#137, deploy/lab/README.md).

## Carrier simulation

Carrier profiles imitate a carrier's SIP habits, so a reported carrier
problem can be reproduced in the lab and kept as a regression test (#58).
They live in `deploy/lab/carriers/<name>/`, without credentials or real
numbers. The shared tool is `deploy/lab/carriers/carrier_sim.py` (Python
standard library), copied to the SIP host and to FreePBX:

- `carrier-answer` and `carrier-call` run on the SIP host and play the
  carrier, with media legs on the spare lab-WAN addresses (.13 to .15 in
  the split-media profile);
- `pbx-call` runs on FreePBX as a PBX stub for outbound calls, on port 5090;
- `--attacker` sprays the relay port from another address (.19), for S-5.

Every RTP packet a carrier leg sends must come back to it through the
relay. FreePBX extension 7000 echoes inbound calls, and the stub echoes
outbound ones. The first profile is `split-media` (AT&T style, #48,
RES-SBC-0004). The phone addresses .11 to .19 are shared with these legs;
don't run phone tests at the same time.

**Shape (#58).** Carriers are addresses on the one SIP host, not a VM
each. The host already has .10 to .19 on lab-WAN, which is enough for
several carriers at once, and the simulator needs nothing but Python. A
carrier gets its own small VM (Terraform `for_each`, 1 vCPU, 512 MB, Debian)
only when a profile needs what a shared host can't give it: its own TLS
certificate and name, its own OS or SIP stack, or more addresses than are
spare.

**Profiles.** Each profile is a folder with a `README.md` (what it imitates,
and where that came from: a capture with private details removed, or the
carrier's interop guide) and a `profile.toml` that lists its cases. A case
names the test it serves, the simulator arguments for the carrier side, the
PBX stub's arguments when the call is outbound, and what to expect:

- `expect = "pass"`: every phase passes;
- `expect = "fail"` with `fail = [phases]`: exactly those phases fail, for
  a gap the plan already knows about (I-TRK-6 until beta.1);
- `no_bleed = true`: the attacker leg received nothing (S-5).

**Runner.** `deploy/lab/carriers/run_profile.py` runs on the machine that
runs Ansible. It copies the simulator to the SIP host and FreePBX over SSH,
runs each case (carrier side first, then the PBX stub), and prints one line
per case: whether the result matched what the profile expects. It exits 0
only when every case matched, so a profile is a regression test. It is
Python rather than an Ansible tag because each case has to start one side,
wait, start the other, and compare output. Its logic is tested in CI with
a fake SSH layer; the calls themselves only run in the lab.

**Profiles so far:** `split-media` (AT&T style, #48) and `ip-auth-basic`,
the baseline: an IP-authenticated trunk whose signalling and media come
from the same address, as on a simple Flowroute-style trunk. Further
carriers are added as problems are reported. Carrier habits the simulator
can't play yet (DTMF by SIP INFO, session timers, PAI and Diversion, TCP
and TLS, digest authentication towards the carrier) are added to it with
the first profile that needs them.

## Real phones behind a real NAT (#67)

The simulator already shows what a port-changing NAT does to a remote phone
(profile `remote-phone-nat`, RES-SBC-0004 F-11). #67 still needs real phones
(MicroSIP on Kevin's computer, a Poly desk phone) to show how often it
happens. The lab-WAN is a sealed bridge, so they need a way in. Built
2026-12-22 for MicroSIP (the Poly is to follow):

- **The SIP host is the phones' NAT.** It already sits on management and on
  lab-WAN. It forwards only from the listed phone addresses into lab-WAN,
  plus replies, and translates them to 198.51.100.16, never to .10 (the
  trunk, which is never banned and whose media is trusted). Nothing on
  lab-WAN can open a connection out, so the lab stays sealed.
- **One setting picks the NAT's behaviour:** `phone_nat_ports: keep` keeps
  each phone's source port when it is free, like most home routers, and
  `random` gives every flow a new port (nftables `fully-random`), like
  carrier-grade NAT and some firewalls. The same phone can then be tested
  both ways.
- **The phones need a route** to 198.51.100.0/24 through the SIP host's
  management address (192.168.70.42). Phones on another subnet, such as
  Kevin's PC, need it on the router between that subnet and the management
  network. Only a device on the management network itself can hold it.
- **Ansible** (`siptools.yml`, template `siptools-nftables.conf.j2`) carries
  it. Sources may be on any subnet that reaches the SIP host. It is off
  unless `phone_nat_sources` lists addresses, which are passed
  at run time so they stay out of the repo. Forwarding is then on, and the
  forward chain drops everything else. Checked with a SIP OPTIONS from a
  management address: the SBC answered and saw it from 198.51.100.16 with
  the same port. How to use it: `deploy/lab/README.md`.

## Open items

1. ~~Proxmox decompresses bz2 for the `import` content type~~ **answered: no**
   (first apply, 2026-12-08: "decompression not supported for import").
   Terraform now downloads, checks and unpacks the image on the machine
   running it (`fetch-opnsense-image.sh`), converts it to compressed qcow2
   (3 GiB raw to about 640 MiB; the raw upload broke off) and uploads that.
   Needs `qemu-img` (package `qemu-utils`). Terraform reads the file while
   planning, so on a fresh machine run the script once by hand first, or
   apply `-target=terraform_data.opnsense_image` before the full apply.
2. ~~The nano image boots with SeaBIOS on q35 and grows its file system~~
   **confirmed** 2026-12-20: VM 9200 booted, and `/` is 19 GiB on the
   20 GiB disk.
3. ~~VLAN 200 reaches `pve01-hq` on `bond0`~~ **confirmed** 2026-12-06
   (Kevin): the switch ports behind `bond0`/`vmbr0` carry VLAN 200 tagged,
   with LLDP-MED and CoS/QoS for voice. **Changed 2026-12-20:** Kevin added
   `vmbr200` on `bond0.200` (host address .10), and the management NICs use
   it untagged (`mgmt_bridge = "vmbr200"`, `mgmt_vlan = null`). Do not also
   tag 200 on `vmbr0`: while `bond0.200` exists it takes those frames first.
4. ~~`local` on `pve01-hq` has the `import` content type~~ **confirmed**
   2026-12-08 (Proxmox API; the Debian image imported from it).
5. **Resolved 2026-12-20:** the cloud-init drive must not be on `ide2`. On
   q35 that is a SATA CD-ROM, which Debian's cloud kernel does not see, so
   cloud-init found no datasource: the VMs booted to a login prompt with no
   address and no SSH key, and sent almost nothing on the network. Terraform
   puts it on `scsi1`.
6. **[open]** Debian 12 genericcloud has no `qemu-guest-agent`, and the VMs
   enable the agent, so Terraform waits about five minutes per VM for it on
   create and refresh. Install it (Ansible or cloud-init), or stop waiting.

## Troubleshooting

- **A lab VM boots to a login prompt but doesn't answer ping, and there is
  no password to log in with.** Check the VM's network counters in
  Proxmox: a guest that has sent only a few hundred bytes has no IPv4
  address, so cloud-init didn't run. Check that the cloud-init drive is on
  `scsi1`, not `ide2` (item 5). The Debian cloud images have no console
  password by design; log in over SSH as `debian` with the key from
  `terraform.tfvars`.
- **The host's own address on the voice VLAN answers but the VMs don't.**
  The path is fine; look inside the VM (above) before changing firewall
  rules.
