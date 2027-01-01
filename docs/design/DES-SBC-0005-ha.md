---
id: DES-SBC-0005
title: "HA: settings sync and running on the CARP master"
kind: design
status: draft
date: 2027-01-01
owners: [Kevin Adams]
delivers: [FR-SBC-HA-0001, FR-SBC-HA-0002]
related: [ADR-SBC-0023, ADR-SBC-0016, ADR-SBC-0022, DES-SBC-0001, DES-SBC-0002, DES-SBC-0004, RB-SBC-0006]
---

# DES-SBC-0005: HA: settings sync and running on the CARP master

> **In short:** On an OPNsense HA pair, the SBC's settings sync to the
> backup with the rest of the firewall's. The SBC uses the shared CARP
> VIPs, chosen in its settings, and runs only on the node that is master
> for all of them. A CARP hook starts it on master and stops it on backup,
> and `setup.sh` refuses to start on a backup. A single firewall works as
> before (ADR-SBC-0023).

## Principles

1. **One SBC at a time.** Only the node that is master for every CARP VIP
   the SBC uses runs Kamailio and rtpproxy. The other runs nothing, so it
   never sends from an address it doesn't hold.
2. **Same settings, same files.** The SBC section syncs; each node renders
   the same templates and policy files from it.
3. **A single firewall is not special-cased.** Without CARP VIPs in the
   SBC's addresses, nothing here applies: no node is ever "backup".

## How it works

### 1. Addresses

| Setting | Interface | Empty means | On a pair |
|---|---|---|---|
| **External address** (new) | External | the interface's own first address (today) | the WAN CARP VIP |
| **LAN address** (new) | Internal | the interface's first address other than the carrier LAN address (today) | the LAN CARP VIP |
| **Carrier LAN address** (ADR-SBC-0022) | Internal | no carrier listener; trunks refused | a second LAN CARP VIP |

Each is a `VirtualIPField` (IP alias or CARP), and the model checks a
chosen one is on its interface, as for the carrier LAN address. A
migration adds the two new settings empty. The template writes the chosen
addresses into `sbc.conf` as `SBC_EXT_VIP` and `SBC_INT_VIP`, and the CARP
ones with their VHID as `SBC_CARP="<if>:<vhid> ..."`. `setup.sh` uses a
chosen address instead of looking one up, and checks it is on the
interface, as it does for the carrier LAN address.

### 2. Which node runs it

`setup.sh` asks `ifconfig <if>` for the state of each VHID in `SBC_CARP`
(`carp: MASTER vhid N ...`). The node is **master** only if every one of
them is MASTER. Otherwise it is **backup**: `setup.sh` disables the
services, logs one `warning` line in the SBC log (#185), and exits 0.

```mermaid
stateDiagram-v2
    [*] --> Stopped
    Stopped --> Running: CARP MASTER for all SBC VIPs<br/>(hook: configctl sbc start)
    Running --> Stopped: CARP BACKUP or INIT for any SBC VIP<br/>(hook: sbc.sh carp-stop, no hangup)
    Stopped --> Stopped: boot, Apply, sync or Start on a backup<br/>(setup.sh: "CARP backup ...", exit 0)
    Running --> Running: Apply or sync on the master<br/>(restart as today)
```

### 3. The CARP hook

`/usr/local/etc/rc.syshook.d/carp/50-sbc` gets `$1 = <vhid>@<if>` and
`$2 = MASTER|BACKUP|INIT`, one call per VIP:

- `$1` not in `SBC_CARP`: exit (another VIP).
- MASTER: `configctl sbc start`. `setup.sh` checks the other VIPs, so the
  last of the SBC's VIPs to turn master starts it.
- BACKUP or INIT: `sbc.sh carp-stop`, which stops Kamailio and rtpproxy
  without `hangup.py` (ADR-SBC-0023 point 5) and logs one line.

### 4. Sync

`sbc_xmlrpc_sync()` in `plugins.inc.d/sbc.inc`:

```php
['id' => 'sbc', 'section' => 'OPNsense.SBC', 'description' => gettext('SBC (os-sbc)'),
 'services' => ['kamailio', 'rtpproxy', 'rtpproxy_carrier']]
```

It shows as **SBC (os-sbc)** in System > High Availability > Settings. After
a sync the backup re-renders and restarts those services, which section 2
turns into "stay stopped". The virtual IPs sync through OPNsense's own
section.

### 5. Upgrades

Update the backup first (nothing runs, nothing restarts), then the master
(restart once no calls are up, ADR-SBC-0016). For no wait: CARP
maintenance mode on the master first. RB-SBC-0006 gets an HA section.

### 6. What doesn't fail over

Calls up and their relay sessions, bans, per-source and toll-fraud
counters (DES-SBC-0004), and the live view's history. Registrations live
on the PBX; TCP/TLS phones reconnect to the new master.

### 7. Lab: a second lab firewall

A full clone of VM 9200 as **9203** on pve01-hq, on the same three bridges
(no change to pve01-hq networking). The addresses the carrier, phones and
PBX already use become CARP VIPs, and each node gets its own:

| Network | VIP (clients use) | 9200 | 9203 |
|---|---|---|---|
| Lab-WAN `vmbr201` | 198.51.100.1 (External address) | 198.51.100.2 | 198.51.100.3 |
| Lab-LAN `vmbr202` | 192.168.202.1 (LAN address), 192.168.202.2 (carrier, from IP alias to CARP) | 192.168.202.3 | 192.168.202.4 |
| Management `vmbr200` | none | 192.168.70.40 | 192.168.70.43 (spare) |

pfsync and XMLRPC sync run over management. The plan is shown to Kevin
before the clone is made (DES-SBC-0002).

## Open items before implementation

1. **[verify]** Kamailio and rtpproxy bind a CARP VIP in BACKUP state and
   on becoming master without a restart. Not needed with master-only, but
   it decides whether a start right after MASTER can race the address.
2. **[verify]** The order of CARP events at boot (INIT, BACKUP, MASTER) and
   whether the MASTER event can arrive before the services are registered.
3. **[verify]** XMLRPC sync runs `kamailio` / `rtpproxy` restarts through
   our `configd` actions on the backup, and `setup.sh`'s refusal shows no
   error in the sync result.
4. **[verify]** Failover time in the lab: CARP move to the first answered
   INVITE.
