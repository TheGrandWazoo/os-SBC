---
id: RES-SBC-0014
title: "The PBX's qualify OPTIONS: answer at the SBC or forward to the carrier (#187)"
kind: research
status: concluded
date: 2026-12-31
owners: [Kevin Adams]
issue: 187
informs: [DES-SBC-0001, RB-SBC-0004]
environment: {os-sbc: "1.0.0_279", kamailio: "6.1.3", opnsense: "26.7", freepbx: "17, Asterisk PJSIP"}
artifacts: ""
related: [RES-SBC-0001, RES-SBC-0011, RES-SBC-0013, ADR-SBC-0022]
---

# RES-SBC-0014: The PBX's qualify OPTIONS: answer at the SBC or forward to the carrier (#187)

> **In short:** A FreePBX trunk saved through the GUI sends OPTIONS to the
> SBC every 60 seconds. The SBC forwarded them to the first carrier, so a
> carrier that ignores OPTIONS made the PBX mark the trunk down and refuse
> every outbound call. Three researchers compared answering at the SBC,
> forwarding, and answering based on the SBC's own carrier pings. The SBC
> now answers these OPTIONS itself. Carrier health becomes the SBC's job,
> with pings and alerts in #188. The research also confirmed the carrier
> LAN address (ADR-SBC-0022).

## Question

Since #55 (DES-SBC-0001 open item 10), the PBX's OPTIONS to the SBC went on
to the default trunk, so the PBX's qualify reflected the carrier.
RES-SBC-0001 had found that answering them locally made a dead carrier look
available ("False trunk status"). The #181 lab run found the opposite
problem. Which behaviour serves "any PBX, any carrier" (NFR-SBC-0009)?

Kevin also asked whether the carrier LAN address itself (ADR-SBC-0022) is
the right way to tell carrier traffic from phone traffic.

## Method

- **Lab** (#181 run, 2026-12-31): FreePBX 17 carrier trunk saved through
  the GUI. SIP Server is the carrier LAN address 192.168.202.2, the defaults
  are kept (Qualify Frequency 60), and the lab carrier simulator ignores
  OPTIONS. Outbound calls were made from a call file through `9` + number.
  Captures were taken on the firewall's LAN side.
- **Research:** three researchers (Sonnet, Haiku and Opus models), each
  working on its own, got the same two questions: vendor practice
  (AudioCodes, Oracle/Acme Packet, Cisco CUBE, Ribbon, Metaswitch), Asterisk
  behaviour and Kamailio effort.

## Findings

**The lab failure (F-1).** FreePBX's OPTIONS to `sip:192.168.202.2:5060`
went to the first trunk. The simulator didn't answer, and the SBC returned
`408 Request Timeout` after about 2.5 seconds. Asterisk then marked the
contact `Unavail` and refused to dial it: `Endpoint 'carrier': Could not
create dialog to invalid URI 'carrier'`. The call never left the PBX, and
nothing in the SBC log said why. The lab's earlier hand-written trunk never
qualified, so this first showed with the GUI trunk.

**What counts as "up" to Asterisk (F-2).** The lab AOR shows
`qualify_2xx_only: false`. Any reply, a 503 included, keeps the contact
reachable, and only silence marks it down. So answering 503 is no way to
tell Asterisk that the carriers are down.

**Forwarding only ever checked one carrier (F-3).** A request the PBX
addresses to the SBC itself goes to `trunks[0]`. With several trunks, the
PBX's qualify reflected the first one only.

**Vendor practice (F-4).** No researcher found a vendor that ties its
answer to the PBX's OPTIONS to carrier health by default:

- AudioCodes can answer OPTIONS itself through an IP-to-IP routing rule
  with destination "Internal".
- Cisco CUBE answers OPTIONS while it is reachable (forum reports; the
  Cisco docs cover its own pings).
- Oracle and AudioCodes ping each far end with OPTIONS and keep their own
  state for it.
- Ribbon can relay out-of-dialog non-INVITE requests, but that is a flag,
  not the default.

The common pattern is to answer locally and monitor each carrier
separately.

**The researchers' recommendations (F-5).**

| Researcher | Recommends | Main reason |
|---|---|---|
| Sonnet | Answer locally now; carrier monitoring for alerts later | Forwarding lets one missed reply stop every outbound call, 911 included. A failed INVITE lets the PBX try another route; a refused dial doesn't. |
| Haiku | Answer from the SBC's own carrier pings; silent while all are down | The PBX sees real carrier state |
| Opus | Same as Haiku, with a per-trunk "probe" switch and a down-mode setting (drop or 503) | Carriers that ignore OPTIONS must not bring back the lab failure one hop further out |

All three put forwarding last for a carrier that doesn't answer OPTIONS.
Haiku and Opus pointed out that tying the answer to carrier pings needs the
SBC to ping carriers itself, which it doesn't do yet (RES-SBC-0011 F-16).

**The carrier LAN address (F-6).** All three said keep it:

- A separate source port, the old design, fails over TCP and TLS. Their
  source ports are random unless `tcp_reuse_port` is on, which caused #172.
- Identifying the carrier by a header works only in Asterisk. Asterisk
  ORs the header match with the IP match, so the header is spoofable
  unless the SBC strips it.
- One IP per carrier works but costs a virtual IP each. It is only worth
  doing if a PBX must tell carriers apart by IP.

Every carrier sharing the one address is a limit, not a flaw: PBXs route
inbound carrier calls by the number dialled.

**A FreePBX GUI trunk doesn't send P-Asserted-Identity by default (F-7).**
FreePBX writes `send_pai=yes` only when the trunk's "Send RPID/PAI" option
is PAI or both (core `PJSip.class.php`). RB-SBC-0004 said a GUI trunk gets
it on its own.

## What changes

- **Decision (Kevin, 2026-12-31):** the SBC answers the PBX's out-of-dialog
  OPTIONS addressed to itself (its LAN address or carrier LAN address) with
  200. This reverses DES-SBC-0001 open item 10. OPTIONS to a phone's
  Contact (`alias`) and to a trunk's own address are still forwarded.
- **#188 (1.0.0):** the SBC pings each carrier (`dispatcher`), with a
  per-trunk probe switch and an alert when a carrier goes down or comes
  back. It also adds an opt-in setting to answer the PBX's OPTIONS from that
  state. That covers RES-SBC-0001's "false trunk status" concern without
  depending on the carrier answering OPTIONS.
- **DES-SBC-0001** sections 4.1, 4.5 and open item 10 describe the local
  answer.
- **RB-SBC-0004** step 1: the PBX's qualify reflects the SBC, not the
  carrier; Send RPID/PAI has to be set on a FreePBX GUI trunk; and a
  troubleshooting entry for "invalid URI" on builds before #187.
- **ROADMAP parking lot:** an optional per-trunk carrier LAN address, so a
  PBX can tell carriers apart by IP.

## Machine-readable

```yaml
findings:
  - id: F-1
    claim: "Forwarding the PBX's qualify OPTIONS to a carrier that ignores OPTIONS makes the PBX refuse every outbound call"
    result: confirmed
    affects: [DES-SBC-0001, RB-SBC-0004, NFR-SBC-0009]
  - id: F-2
    claim: "Asterisk with qualify_2xx_only=false treats any reply, 503 included, as reachable; only silence marks the contact down"
    result: confirmed
    affects: [DES-SBC-0001]
  - id: F-3
    claim: "The forwarded qualify reflected only trunks[0]"
    result: confirmed
    affects: [DES-SBC-0001]
  - id: F-4
    claim: "Commercial SBCs answer PBX-side OPTIONS locally and monitor carriers separately; none ties the answer to carrier health by default"
    result: partial
    reason: "vendor docs found for AudioCodes, Oracle, Ribbon; Cisco from forum posts; Metaswitch not verified"
    affects: [DES-SBC-0001]
  - id: F-5
    claim: "Answering locally plus SBC-side carrier monitoring (#188) serves any carrier better than forwarding"
    result: confirmed
    affects: [DES-SBC-0001]
  - id: F-6
    claim: "A dedicated source IP for carrier traffic is a sound, PBX-neutral way to tell carriers from phones"
    result: confirmed
    affects: [ADR-SBC-0022]
  - id: F-7
    claim: "A FreePBX 17 GUI trunk gets send_pai=yes only with Send RPID/PAI set to PAI or both"
    result: confirmed
    affects: [RB-SBC-0004]
```
