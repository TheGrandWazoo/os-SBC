---
id: ADR-SBC-0023
title: "On an HA pair, run the SBC on the CARP master only, on addresses the admin chooses"
kind: adr
status: accepted
date: 2027-01-01
deciders: [Kevin Adams]
supersedes: []
related: [FR-SBC-HA-0001, FR-SBC-HA-0002, ADR-SBC-0016, ADR-SBC-0022, DES-SBC-0005, DES-SBC-0001, DES-SBC-0004, RB-SBC-0006]
---

# ADR-SBC-0023: On an HA pair, run the SBC on the CARP master only, on addresses the admin chooses

> **In short:** On an OPNsense HA pair, Kamailio and rtpproxy run only on
> the node that is CARP master for every address the SBC uses. A CARP hook
> starts them when the node becomes master and stops them when it becomes
> backup. The SBC's external and LAN addresses become settings that offer
> the interface's virtual IPs, so on a pair they are the shared CARP VIPs.
> The settings sync to the backup through OPNsense's XMLRPC sync. Calls that
> are up when the pair fails over drop, as before.

## Context

FR-SBC-HA-0001 and FR-SBC-HA-0002 ask for the SBC to follow the CARP
master: the settings reach the backup, and after a failover the backup
answers carriers, phones and the PBX on the same addresses.

Three things stand in the way today:

- **Addresses.** `setup.sh` takes each interface's own first address
  (DES-SBC-0001 section 3). On a pair that is the node's own address, not
  the shared CARP VIP, so after a failover carriers, phones and the PBX
  would be talking to an address that moved nowhere. The carrier LAN
  address is already a virtual IP (ADR-SBC-0022), but the external and LAN
  addresses are not.
- **Two live SBCs.** A backup node holds its CARP addresses in BACKUP state:
  they are configured on the interface but the node doesn't answer for
  them. A Kamailio bound to them receives nothing, but it can still send:
  the BYEs of `hangup.py`, and from #188 the OPTIONS pings to each carrier.
  Those packets would carry addresses the master holds, and their replies
  go to the master.
- **Sync.** os-sbc has no XMLRPC sync entry, so each node has to be set up
  by hand (DES-SBC-0004 notes this for the kill switch).

CARP state arrives per VIP: devd runs `configctl interface carp
<vhid>@<if> MASTER|BACKUP|INIT`, and OPNsense's `rc.syshook carp` runs every
script in `/usr/local/etc/rc.syshook.d/carp/` with those two arguments.
That is how OPNsense's OpenVPN and WireGuard follow the master.

No call state is replicated (Kamailio `dmq` is in the parking lot), so
calls that are up drop on a failover whatever is chosen here.

## Decision

**Run Kamailio and rtpproxy only on the node that is CARP master for every
CARP VIP the SBC uses, on addresses the admin chooses.** Kevin decided
points 1, 2 and 6 on 2026-12-31 (#108) and accepted the whole ADR on
2027-01-01.

1. **Master only.** A CARP syshook, `rc.syshook.d/carp/50-sbc`, acts only
   on events for the SBC's own VIPs. When this node becomes master of all
   of them, it starts the SBC; when it becomes backup (or INIT) for any of
   them, it stops it. On a pair, rc no longer starts the SBC at boot (rc
   starts a service even when its setup hook refuses); the hooks do,
   including one at the end of boot (DES-SBC-0005 section 2).
2. **Chosen addresses.** Two new optional settings, **External address**
   (External interface) and **LAN address** (Internal interface), offer
   that interface's virtual IPs (IP alias or CARP), like the carrier LAN
   address. Empty keeps today's behaviour: the interface's own address. A
   single firewall changes nothing.
3. **Master means master for all of them.** The SBC uses up to three CARP
   VIPs: external, LAN and carrier LAN. It runs only while this node is
   MASTER for every one of them. A split (master on WAN, backup on LAN)
   leaves it stopped, with one log line: half an SBC would route calls to a
   side it can't reach.
4. **`setup.sh` refuses to start on a backup**, with one `warning` line in
   the SBC log ("CARP backup here (...); the SBC runs on the CARP master
   only and stays stopped on this firewall"). It exits without an error and leaves the services disabled, so
   a boot, a sync from the master or a click on Start on the backup does
   nothing harmful. A single firewall, or one whose SBC addresses are not
   CARP VIPs, is never "backup".
5. **Stopping on backup skips the hangup.** `sbc.sh stop` normally ends
   every call with BYE or CANCEL (ADR-SBC-0016, #120). On a node that has
   just become backup it no longer holds the addresses those would come
   from, and the master has taken the calls' addresses anyway, so the hook
   stops Kamailio without `hangup.py`.
6. **XMLRPC sync.** `sbc_xmlrpc_sync()` registers the `OPNsense.SBC`
   section, with the services `kamailio`, `rtpproxy` and
   `rtpproxy_carrier`. After a sync the backup re-renders its templates
   (policy files included) and restarts them, which point 4 turns into
   "stay stopped". Virtual IPs sync through OPNsense's own section.
7. **Upgrades (from #111).** Update the backup first: its SBC isn't
   running, so nothing restarts. Then the master, which restarts once no
   calls are up (ADR-SBC-0016). An admin who can't wait puts the master in
   CARP maintenance mode first, so the backup takes over with fresh code.
   A runbook section says so; no code orders the two nodes.

## Alternatives considered

- **Run on both nodes, bound to the VIPs.** No start time on failover
  (about a second), but the backup's own packets (hangups, #188 pings)
  would carry addresses the master holds. Rejected by Kevin.
- **Detect the CARP VIPs automatically.** No new settings, but an
  interface with two VIPs, or an IP alias next to a CARP VIP, makes
  `setup.sh` guess. Rejected by Kevin for explicit settings.
- **Master for any one VIP.** Simpler, but a split pair would run two SBCs
  or an SBC that can reach one side only.
- **Demote CARP when Kamailio dies on the master.** It would fail over on
  an SBC fault, not only a firewall fault. It changes the firewall's own
  failover for a plugin's sake, so it is left for later (parking lot).
- **Replicate call state (`dmq`, dialog sync).** Calls would survive a
  failover. Much larger, and rtpproxy sessions don't replicate; out of
  scope for 1.0 (parking lot, as before).

## Consequences

- A pair fails over the SBC with the firewall: new calls and registrations
  work through the new master within a few seconds of CARP moving, plus
  Kamailio's start time.
- **What doesn't fail over:** calls that are up (they drop), rtpproxy
  sessions, bans, the per-source and toll-fraud counters, the live view's
  history. Phones registered over TCP or TLS reconnect; their registrations
  are kept by the PBX. The kill switch's setting syncs, and the new master
  reads it at start.
- On the backup, Services and the dashboard show the SBC stopped, and Monit
  checks would alert; the runbook says to expect that.
- Two more settings, with validation that each chosen VIP is on its
  interface. A migration adds them empty.
- CI can't run CARP; the hook's logic gets unit tests with a stand-in
  `ifconfig`, and failover is a lab test on a cloned second lab firewall
  (DES-SBC-0005).

## References

- #108 (this), #111 (restart order note), #188 (carrier pings).
- OPNsense core: `src/etc/devd/carp.conf`, `rc.syshook`, the
  `rc.syshook.d/carp/` scripts of OpenVPN and WireGuard, and the
  `*_xmlrpc_sync()` functions in `plugins.inc.d`.
- DES-SBC-0005 (how it is built), ADR-SBC-0016, ADR-SBC-0022,
  DES-SBC-0004 (counters and bans per node).
