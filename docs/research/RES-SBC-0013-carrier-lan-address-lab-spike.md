---
id: RES-SBC-0013
title: "Lab spike: a carrier LAN address instead of a trunk port (ADR-SBC-0022, #172)"
kind: research
status: concluded
date: 2026-12-29
owners: [Kevin Adams]
issue: 172
informs: [ADR-SBC-0022]
environment: {os-sbc: "1.0.0_262", kamailio: "6.1.3", opnsense: "26.7", freebsd: "15.1", freepbx: "Asterisk PJSIP"}
artifacts: "deploy/lab/spikes/172/carrier-address/"
related: [RES-SBC-0012, RES-SBC-0001, RES-SBC-0010, DES-SBC-0001, RB-SBC-0004]
---

# RES-SBC-0013: Lab spike: a carrier LAN address instead of a trunk port (ADR-SBC-0022, #172)

> **In short:** With a second LAN address for carrier traffic and
> `tcp_reuse_port` off, every call in the spike worked, including right
> after a Kamailio restart, which is when #172 gives 477. The PBX told
> carrier calls from phone calls by IP address alone. Topology hiding puts
> the carrier address in the Contact it gives the PBX, so the PBX's
> in-dialog requests go back to it. Two things were not tested: refusing a
> phone call that arrives on the carrier address (it needs code), and HA.

## Question

ADR-SBC-0022 (Draft) proposes to send carrier traffic to the PBX from a
second LAN address, not from a trunk port, and to turn `tcp_reuse_port` off.
Before it is proposed: does that keep carrier and phone calls apart at the
PBX, does it end the 477s after a restart on both legs (RES-SBC-0012 F-8),
and where do the PBX's in-dialog requests go (ADR open question 2)?

## Method

On the lab firewall (os-sbc 1.0.0_262), by hand, as spike #140 did:

- a runtime alias 192.168.202.2/32 on the LAN interface;
- the rendered `kamailio.cfg` changed by
  `deploy/lab/spikes/172/carrier-address/kamailio-carrier-address.patch`:
  `tcp_reuse_port=no`, listeners on 192.168.202.2:5060 in place of the trunk
  port 5062, carrier calls sent from that socket to the PBX's 5060;
- FreePBX's carrier trunk matched on 192.168.202.2 by IP only, sending to
  192.168.202.2:5060;
- a test TCP trunk, "spike 172 TCP" (198.51.100.13), added and later removed
  through the model.

Calls used `carrier_sim.py` on the SIP host and Asterisk `channel
originate`; the LAN side was captured with tcpdump. Steps and restore are in
the artifacts README. The lab was restored afterwards and a carrier call
passed (226/226 RTP).

## Findings

All tests ran on 2026-12-29.

| # | Test | Result |
|---|---|---|
| T1 | Carrier call in, small (UDP) | Answered as a carrier call, no challenge, 176/176 RTP |
| T2 | Carrier call in, padded to 1400 bytes (TCP) | Answered; TCP to the PBX from 192.168.202.2 (ephemeral port) |
| T3 | Padded carrier call right after `kamailio restart`, old connections in TIME_WAIT | Answered; new connection from a new port, no 477 |
| T4 | Outbound call: PBX to the carrier address | 200 answer, 175/176 RTP; the carrier stand-in got it from the WAN socket 198.51.100.1:5060 |
| T5 | Padded phone call 1001 to *43 right after a restart | 401 challenge then 200, 125/176 RTP; TCP from 192.168.202.1, ephemeral port |
| T6 | TCP trunk call, `kamailio restart`, call again at once (the I-TRK-7 case) | 486 from the carrier both times; the second from a new port while the first was in TIME_WAIT |

With `tcp_reuse_port` off, Kamailio opens each new TCP connection from an
ephemeral port, so a connection in TIME_WAIT never blocks the next one. That
holds on both legs: to the PBX (RES-SBC-0012 F-8) and to the carrier
(#172). The PBX matched the carrier trunk by source address only, so it no
longer needs a fixed source port, which is what made `tcp_reuse_port`
necessary (#152).

The capture answers open question 2. Topology hiding removes Record-Route,
but the Contact it gives the PBX on an inbound carrier call is
`sip:btpsh-…@192.168.202.2`, and on an outbound call the PBX's ACK went to
`sip:atpsh-…@192.168.202.2`. So the PBX sends its in-dialog requests to the
carrier address. Requests the carrier sends in-dialog (ACK, BYE) reached the
PBX from the main LAN address 192.168.202.1, and the PBX accepted them: it
matches them by dialog, not by identify. A BYE from the PBX on an inbound
call was not captured; the Contact says where it goes.

Not tested:

- refusing and logging a phone call that arrives on the carrier address
  (ADR point 5): it needs a check in the template;
- a re-INVITE in each direction;
- HA, a CARP VIP for the carrier address (open question 5).

Seen by the way, and not caused by the change: after a restart, the PBX's
qualify OPTIONS to a TLS phone behind NAT got 477, because the SBC cannot
open a new TLS connection to a NATed phone. The phone's next registration
fixes it. This is a known limit of connection reuse, not part of #172.

## What changes

- ADR-SBC-0022: open question 2 is answered, and the lab spike section
  records these results. The ADR can move to Proposed once open questions 1,
  3, 4 and 5 are decided.
- The Kamailio core patch in RES-SBC-0012 is not needed for #172 if this
  design is accepted.

## Machine-readable

```yaml
findings:
  - id: F-1
    claim: "With tcp_reuse_port off and a carrier LAN address, the PBX identifies carrier calls by IP only, over UDP and TCP, in and out"
    result: confirmed
    affects: [ADR-SBC-0022, FR-SBC-PBX-0001, FR-SBC-PBX-0002]
  - id: F-2
    claim: "Right after a restart, a padded carrier call and a padded phone call reach the PBX with no 477"
    result: confirmed
    affects: [ADR-SBC-0022, RES-SBC-0012]
  - id: F-3
    claim: "Right after a restart, a call to a TCP trunk connects from a new port with no 477 (I-TRK-7 case)"
    result: confirmed
    affects: [ADR-SBC-0022]
  - id: F-4
    claim: "Topology hiding gives the PBX a Contact on the carrier LAN address, so its in-dialog requests go there"
    result: confirmed
    affects: [ADR-SBC-0022]
  - id: F-5
    claim: "The carrier's in-dialog requests reach the PBX from the main LAN address, and the PBX accepts them"
    result: new
    affects: [ADR-SBC-0022]
  - id: F-6
    claim: "A phone call that arrives on the carrier LAN address is refused and logged"
    result: untested
    reason: "needs a template check that does not exist yet; part of the implementation"
    affects: [ADR-SBC-0022]
  - id: F-7
    claim: "Re-INVITEs in both directions reach the right side"
    result: untested
    reason: "not run in this spike; covered by the existing I-TRK re-INVITE tests once built"
    affects: [ADR-SBC-0022]
  - id: F-8
    claim: "The carrier LAN address works as a CARP VIP under HA failover"
    result: untested
    reason: "the lab has no HA pair; open question 5"
    affects: [ADR-SBC-0022, RB-SBC-0002]
```
