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
> and `setup.sh` refuses to start on a backup; on a pair, rc no longer
> starts the SBC at boot. A single firewall works as before (ADR-SBC-0023).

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
addresses into `sbc.conf` as `SBC_EXT_VIP` and `SBC_INT_VIP`, and those of
the three addresses that are CARP VIPs as `SBC_CARP="<vhid>@<device> ..."`,
the form devd gives the CARP hook (`1@vtnet0 2@vtnet1 3@vtnet1` in the lab).
The model refuses a LAN address equal to the carrier LAN address.
`setup.sh` uses a chosen address instead of looking one up, and checks it
is on the interface, as it does for the carrier LAN address.

### 2. Which node runs it

`carp.sh`, which `setup.sh` and `sbc.sh` source, asks `ifconfig <device>`
for the state of each VHID in `SBC_CARP` (`carp: MASTER vhid N ...`). The
node is **master** only if every one of them is MASTER; a VHID missing
from its device counts as not master. Otherwise it is **backup**:
`setup.sh` disables the services, logs one `warning` line in the SBC log
(#185), "CARP backup here (2@vtnet1 BACKUP); the SBC runs on the CARP
master only and stays stopped on this firewall", and exits 0.

**Boot.** rc starts a service even when its `_setup` hook fails: rc.subr
only warns "failed to setup". So a node that was master at shutdown and
boots as backup would start the SBC from its old `rc.conf.d` files. On a
pair, `setup.sh` therefore writes `kamailio_enable="NO"` (and the same for
both relays) with a `kamailio_sbc="YES"` line that marks the files as set
up, and `sbc.sh` starts the daemons with `onestart`. rc leaves the SBC off
at boot and the hooks start it (section 3). A single firewall still gets
`_enable="YES"` and starts at boot as before. `live.py` and `sbc.sh` read
either line, so files written before #108 still work until the next start
rewrites them.

```mermaid
stateDiagram-v2
    [*] --> Stopped
    Stopped --> Running: MASTER for all SBC VIPs<br/>(sbc.sh carp: render, start)
    Running --> Stopped: not MASTER for one SBC VIP<br/>(sbc.sh carp: stop, no hangup)
    Stopped --> Stopped: boot, Apply, sync or Start on a backup<br/>(setup.sh: "CARP backup here ...", exit 0)
    Running --> Running: Apply or sync on the master<br/>(restart as today)
```

### 3. The CARP hook

`/usr/local/etc/rc.syshook.d/carp/50-sbc` gets `$1 = <vhid>@<device>` and
`$2 = MASTER|BACKUP|INIT`, one call per VIP. It hands `$1` to configd,
detached (`configctl -dq sbc carp "$1"`), so an SBC start never holds up
the CARP event. The `carp` action runs `sbc.sh carp <vip>`, under a lock
(`lockf /var/run/sbc-carp.lock`), one change at a time:

- SBC off, no `SBC_CARP`, or `$1` not in it: nothing.
- It does **not** use the event's state. Events come one per VIP and can
  arrive out of order, so it looks at all the SBC's VIPs now:
  - master for all, Kamailio not running: render the SBC's templates
    (`configctl template reload OPNsense/SBC`: a sync may have changed the
    settings without rendering them here), log "CARP master for ...;
    starting the SBC here", start. The last VIP to turn master starts it.
  - master for all, already running: nothing.
  - not master, something running: log "no longer CARP master (...)",
    stop without `hangup.py` (ADR-SBC-0023 point 5).

`/usr/local/etc/rc.syshook.d/start/50-sbc` runs the same action with no VIP
at the end of boot, after rc has started services. It catches a MASTER
event that came during boot, before the SBC could start.

### 4. Sync

`sbc_xmlrpc_sync()` in `plugins.inc.d/sbc.inc`:

```php
['id' => 'sbc', 'section' => 'OPNsense.SBC', 'description' => gettext('SBC (os-sbc)'),
 'services' => ['kamailio', 'rtpproxy', 'rtpproxy_carrier']]
```

It shows as **SBC (os-sbc)** in System > High Availability > Settings. With
"restart all" after a sync, the backup re-renders its templates and
restarts those services, which section 2 turns into "stay stopped". A sync
without a restart leaves the backup's rendered files stale, which is why
section 3 renders before it starts. The virtual IPs sync through
OPNsense's own section.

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
| Lab-WAN `vmbr201` | 198.51.100.1 (External address), VHID 201 | 198.51.100.2 | 198.51.100.3 |
| Lab-LAN `vmbr202` | 192.168.202.1 (LAN address), VHID 202; 192.168.202.2 (carrier, from IP alias to CARP), VHID 203 | 192.168.202.3 | 192.168.202.4 |
| Management `vmbr200` | none | 192.168.70.40 | 192.168.70.43 |

pfsync runs over lab-LAN and the XMLRPC sync over management: the
production gateway on the management VLAN is itself a CARP pair (VHID 3),
so the lab keeps its CARP and pfsync off that VLAN, with VHIDs of its own.
Built 2027-01-01 with `deploy/lab/terraform/ha.tf`; how, and the two surprises
(ARP for the old addresses, a master stuck at demotion 240), in
`deploy/lab/README.md`, *HA pair*.

## Lab results (2027-01-02, os-sbc 1.0.0_294)

1. **Start right after MASTER.** The SBC started on every new master, about
   1 to 2 s after CARP moved, and bound the VIPs at once. No race seen in
   five moves.
2. **Boot.** A rebooted master comes up INIT, then BACKUP: rc left the SBC
   off, and the CARP hooks and the end-of-boot hook each found it backup and
   did nothing. Once pfsync's bulk update was done it preempted and the SBC
   moved back; it never ran on both. (On the first try it stayed demoted at
   240 after boot, cause unknown, until the backup was rebooted; the rerun
   passed. See the lab README.)
3. **Sync.** "Synchronize and reconfigure all" put the settings and the VIPs
   (skew 100) on the backup, whose `setup.sh` logged "CARP backup here
   (201@vtnet0 BACKUP) ..." and stayed stopped.
4. **Failover time**, from a loop placing a carrier call about every 2.6 s:
   - maintenance mode on and off: the SBC ran on the other node about 2 s
     after CARP moved; on the way back no call failed and one was delayed
     about 2.6 s;
   - reboot of the master: about 7 s without new calls (3 s until CARP gives
     up on the old master, then the start); only the call up on it was lost.
     On the preempt back one call that started as CARP moved got no answer
     within 3 s.

   The start takes about 2 s after CARP moves (the lock, rendering the
   templates, `kamailio -c`); the parking lot has shortening it.
