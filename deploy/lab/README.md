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

## FreePBX test configuration

`freepbx/` holds the lab FreePBX's standing test setup: the TCP transport
for large requests, extension 1001 as a remote phone (RB-SBC-0004), echo
extension 7000 for carrier calls, and 9 + number to call out. Copy the files
to `/etc/asterisk/` (owner `asterisk`) and run `fwconsole reload`; a new
transport needs `fwconsole restart`.

The carrier trunk is made in the FreePBX GUI, the way an admin would make it
(RB-SBC-0004 step 1; lab run on #181): Connectivity > Trunks > Add SIP
(chan_pjsip) Trunk, Trunk Name **carrier** (the dialplan dials
`@carrier`), Authentication and Registration **None**, SIP Server
**192.168.202.2**, port **5060**, Context **from-sbc-carrier**, Transport
**0.0.0.0-udp**; Advanced: Match (Permit) **192.168.202.2**, Direct Media
**No**, Send RPID/PAI **Send P-Asserted-Identity header**. Qualify stays on
(60 s); the SBC answers it (#187). A changed
`identify` needs `asterisk -rx 'module reload res_pjsip.so'` and
`asterisk -rx 'module reload res_pjsip_endpoint_identifier_ip.so'` as well
(RES-SBC-0013). The lab firewall needs 192.168.202.2 as an IP alias on its
**LABLAN** interface (opt1, 192.168.202.1; not LAN, which is management) under Interfaces > Virtual IPs and chosen as the SBC's carrier LAN address. Extension 1001 and its secret are created separately;
the secret never goes in the repo. The `spikes/` folders keep each spike's
own files as they were.

`carriers/` holds carrier profiles, the carrier simulator, which plays a
carrier and the PBX side and checks the media relay end to end, and
`run_profile.py`, which runs a profile's cases from this machine and checks
each result ([carriers/README.md](carriers/README.md), DES-SBC-0002).

## Changing os-sbc settings for a test (#137)

Never edit the lab firewall's `/conf/config.xml` by hand: that skips the
model's validation and the config backup, so the test does not take the
path an admin's change takes. Use `opnsense/sbc-set.php`, which sets
settings through the SBC model and applies them like Services > SBC >
Apply. Copy it over, run it from the MVC directory, and remove it after:

```sh
scp opnsense/sbc-set.php root@192.168.70.40:/tmp/sbc-set.php
ssh root@192.168.70.40
```

On the firewall (its shell is tcsh, so no `#` comments on these lines):

```sh
cd /usr/local/opnsense/mvc
php /tmp/sbc-set.php -g security.ban_time security.phone_networks
php /tmp/sbc-set.php security.ban_time=1 security.phone_networks=198.51.100.11/32
php /tmp/sbc-set.php security.ban_time=60 security.phone_networks=
rm /tmp/sbc-set.php
```

The model refuses an invalid value, and then nothing is saved. Each save is a
config backup entry (System > Configuration > History), named after the
fields it changed. `-n` saves without applying. Put every setting back when
the test is done.

Two more helpers work the same way (#105), copied over and run from the
same directory:

- `opnsense/sbc-trunk.php` adds, changes or removes a trunk, found by its
  description, through the model, then applies:

  ```sh
  php /tmp/sbc-trunk.php "TLS ok" enabled=1 address=198.51.100.12 transport=tls tls_verify=1
  php /tmp/sbc-trunk.php -g "TLS ok"
  php /tmp/sbc-trunk.php -d "TLS ok"
  ```

- `opnsense/trust-import.php` imports a CA or a certificate into System >
  Trust the way the Trust API's import does (the key must match, the CA
  is linked, and the system trust store is rebuilt), and prints its refid.
  An entry with the same description is replaced in place, as a renewal
  would be:

  ```sh
  php /tmp/trust-import.php ca "os-sbc lab CA" /tmp/ca.crt
  php /tmp/trust-import.php cert "os-sbc lab TLS" /tmp/sbc.crt /tmp/sbc.key
  php /tmp/trust-import.php -d cert "os-sbc lab TLS"
  ```

  Make lab certificates with `openssl` on your own machine, from a lab CA,
  and never commit them. The SBC's should name `198.51.100.1` (and a lab
  name such as `sbc.lab.test`) in its subjectAltName.

## Real phones through the SIP host (#67)

The SIP host can act as a NAT for real phones on the management network,
so they reach the lab SBC like remote phones on the internet
(DES-SBC-0002). Turn it on for a phone's address, choosing whether the NAT
keeps ports (`keep`) or changes them (`random`):

```sh
ansible-playbook siptools.yml -e '{"phone_nat_sources": ["PHONE_ADDRESS"], "phone_nat_ports": "keep"}'
```

Even with `keep`, Linux changes the phone's RTP port when the SBC's audio
arrives before the phone has sent any: the tracked inbound packet would
clash with the phone's mapping. That happens on calls from the PBX to the
phone, so the phone hears nothing (#84, seen on 2026-12-29 over UDP and
TLS). Test audio from phone-originated calls, or put the phone on the
lab-WAN directly.

Running `siptools.yml` or `site.yml` again without `phone_nat_sources` turns
it off.

The phone needs a route to lab-WAN (198.51.100.0/24) through the SIP host's
management address, 192.168.70.42:

- **Phone on another subnet** (the usual case): add the route on the router
  between that subnet and 192.168.70.0/24. The phone can't hold it, because a
  next hop must be on its own subnet. If that router is a firewall, it also
  needs a rule passing the phone to 198.51.100.0/24. Replies go back through
  the SIP host's default gateway, so they cross the same router.
- **Phone on 192.168.70.0/24 itself:** a route on the phone works. On Windows,
  from an administrator prompt (drop it with `route delete 198.51.100.0`):

  ```bat
  route add 198.51.100.0 mask 255.255.255.0 192.168.70.42
  ```

Then register the phone to `198.51.100.1` (UDP 5060) as a PBX extension,
and dial `*43` for FreePBX's echo test. In MicroSIP, fill in **Proxy** as
well as **Server** (both `198.51.100.1`). With only the server set it
registers, but a call just sits there and no INVITE is ever sent. The SBC sees the phone as
198.51.100.16, so don't use .16 for simulator legs while a phone is on.

SIPp note: FreePBX sends a voicemail NOTIFY to a phone right after it
registers, and qualifies it a few seconds later. A SIPp answering scenario
started straight after registering takes the NOTIFY as its call, and a
phone that is not listening yet is marked Unreachable and not dialled. For
a call test, set `qualify_frequency=0`, wait about 35 s after registering,
then start the answering scenario.

## HA pair (#108)

For the HA tests, a second firewall, `sbc-lab-opnsense-b` (VM 9203), runs
as the CARP backup of 9200 ([DES-SBC-0005](../../docs/design/DES-SBC-0005-ha.md)
section 7, [ADR-SBC-0023](../../docs/adr/ADR-SBC-0023-ha-run-on-the-carp-master-only.md)).
[`terraform/ha.tf`](terraform/ha.tf) makes it, off unless asked:

```sh
terraform plan -var ha_lab=true -out ha.tfplan
```

It is a full clone of 9200 with its own MAC addresses and all three
network cards unplugged. `opnsense_b_connected` plugs them in one at a time,
for example `-var 'opnsense_b_connected={mgmt=true,wan=false,lablan=false}'`.
Shut 9200 down for the clone: a running VM clones only crash-consistent.

| Network | Shared (CARP) | 9200 | 9203 |
|---|---|---|---|
| Lab-WAN `vmbr201` | 198.51.100.1, VHID 201 | 198.51.100.2 | 198.51.100.3 |
| Lab-LAN `vmbr202` | 192.168.202.1, VHID 202; 192.168.202.2 (carrier), VHID 203 | 192.168.202.3 | 192.168.202.4 |
| Mgmt `vmbr200` | none | 192.168.70.40 | 192.168.70.43 |

- **VHIDs 201 to 203**, not 1 to 3: the production gateway on the mgmt VLAN
  (192.168.70.1) is itself a CARP VIP (VHID 3). The lab VIPs are on isolated
  bridges, so low numbers would not clash, but distinct ones rule it out.
- **pfsync over LABLAN** (peers .202.3 and .202.4), never the mgmt VLAN, so
  lab pfsync can't exchange state with the production pair. The settings
  sync (XMLRPC) runs over mgmt to 192.168.70.43, with **Virtual IPs** and
  **SBC (os-sbc)** ticked. The VIPs are made on 9200 only; the sync adds 100
  to their skew on 9203.

**Two surprises in the first build:**

1. **ARP for the old addresses.** After the clone's addresses were changed
   on its console with its cards unplugged, the *first* link-up of each card
   answered ARP for 9200's addresses: the gateway sent .40 to the clone (9200's
   GUI and SSH went dark) and FreePBX sent .202.1 and .202.2 to it. After one
   link down and up it announced only its own. So plug each card in,
   unplug it, plug it in again, then check from the neighbours
   (`ip neigh show dev eth1` on FreePBX and the SIP host: 9200 is
   `02:4b:53:a8:ca:01` and `…:33:64:01`, the CARP MACs `00:00:5e:00:01:c9` to
   `…:cb`). `ip neigh flush dev eth1` clears a wrong entry; on 9200,
   `arp -d 192.168.70.1` and a ping make the gateway learn .40 again.
2. **A rebooted master stuck at demotion 240.** The first reboot test left
   9200's CARP demotion at 240 (`pfsync bulk start`, never `bulk done`:
   "CARP has detected a problem with this unit and has been demoted to
   BACKUP status"), so it never took master back. Rebooting the backup
   (9203) and `sysctl net.inet.carp.demotion=-240` on 9200 cleared it, and
   the rerun passed. The cause is not known. It is not the clone's copied
   `/etc/hostid`, which was reset at the same time: pfsync identifies a node
   by pf's own hostid, random at each boot (`pfctl -si -v | grep Hostid`),
   and that already differed. A clone should still get its own FreeBSD
   hostid before it joins: `service hostid reset`, then reboot. If it
   happens again, check pfsync's counters (`netstat -s -p pfsync`) on both
   before rebooting anything.

The nano image keeps `/var/log` in memory: a firewall's logs are gone after
a reboot. After midnight `/var/log/sbc/latest.log` can still point at the
previous day's file; read `sbc_<date>.log`.

To go back to one firewall: roll 9200 back to its `pre-ha` snapshot and
`terraform destroy -target='proxmox_virtual_environment_vm.opnsense_b[0]'
-var ha_lab=true`.

## Tear down

```sh
terraform destroy -parallelism=1
```

Removes the VMs and the two lab bridges. The downloaded images stay on
`local` (`overwrite = false`), so the next build is faster.
