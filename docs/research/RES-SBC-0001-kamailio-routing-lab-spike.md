---
id: RES-SBC-0001
title: "Kamailio routing and media verified in the lab (spike #9)"
kind: research
status: concluded
date: 2026-12-21
owners: [Kevin Adams]
issue: 9
informs: [DES-SBC-0001, ADR-SBC-0008]
environment:
  opnsense: 26.7.11p3
  os-sbc: 1.0.0_54
  kamailio: 6.1.3_1
  rtpproxy: 3.1.1_1
  freepbx: "17"
  asterisk: "22"
artifacts: deploy/lab/spikes/9/
related: [DES-SBC-0002, RB-SBC-0003, ADR-SBC-0003, ADR-SBC-0013, THR-SBC-0025]
---

# RES-SBC-0001: Kamailio routing and media verified in the lab (spike #9)

> **In short:** A throwaway Kamailio config ran the routing from DES-SBC-0001
> in the Proxmox lab. It checked the design's **[verify]** items against a
> real FreePBX, with SIPp as the carrier and a remote phone. All of the items
> held. A full carrier → PBX → remote phone call worked, with audio relayed
> both ways. One finding changes ADR-SBC-0008: Asterisk does not send
> everything for a phone through the stored Path, so the Contact it stores
> must point at the SBC too.

## Question

DES-SBC-0001 listed items to confirm in the lab before any routing code is
written:
- whether `#!substdef` values work inside quoted comparisons;
- what rtpproxy's bridge flags mean in replies;
- which `registerFilterRule()` fields OPNsense 26.7 accepts;
- which socket `add_path_received()` uses with `mhomed=1`;
- whether a separate PBX port tells trunk traffic apart;
- which Asterisk settings Path needs.

ADR-SBC-0008 (Path registration) also depended on how Asterisk actually uses
Path.

## Method

The lab is in DES-SBC-0002 and RB-SBC-0003:
- **Carrier:** the SIP test host as 198.51.100.10.
- **Remote phone:** the SIP test host as 198.51.100.11:5070, extension 1001.
- **PBX:** FreePBX at 192.168.202.20.
- **SBC:** the lab OPNsense, WAN 198.51.100.1 and LAN 192.168.202.1.

The plugin's Kamailio was stopped and replaced by a spike config, which
covers only enough of the design to answer the questions. A test firewall
hook added the relay-range rule. FreePBX got a carrier trunk on a second
port and Path settings for 1001. SIPp scenarios registered the phone,
answered for it, and placed a carrier call with 8 s of G.711 audio.

tcpdump ran on every hop. rtpproxy's counters came from its control socket.
The config, scenarios, FreePBX files and steps to rerun it are in
`deploy/lab/spikes/9/README.md`.

## Findings

**The design held.**
- `#!substdef` works inside `$Ri == "SBC_INT_IP"`.
- rtpproxy's `ie`/`ei` flags follow the interface the message being handled
  arrived on, in replies as well as requests. The carrier and the phone only
  ever saw the SBC's WAN address in SDP, and the PBX only its LAN address.
- The `registerFilterRule()` fields in DES-SBC-0001 section 8 produced
  `pass in quick on vtnet0 inet proto udp from any to (self) port 10000:20000 keep state`.
  Without that rule no RTP passed.
- With `mhomed=1`, a REGISTER leaves from the LAN socket with no forcing:
  `Path: <sip:192.168.202.1;lr;received=sip:198.51.100.11:5070>`.

**End-to-end call.** Both legs completed. 236 RTP packets went each way on
all four hops (carrier↔SBC, SBC↔PBX, PBX↔SBC, SBC↔phone). rtpproxy received
2838 packets and sent 2838, and was back to 0 sessions after the BYE.

**Corrections and requirements found along the way:**
- **`Supported: path`.** Asterisk answers `420 Bad Extension` to a REGISTER
  with Path unless the REGISTER carries `Supported: path`. Phones rarely add
  it, so the SBC must.
- **PJSIP settings.** `support_path` exists on the AoR only, not the
  endpoint (set through `[1001](+type=aor)`; `[1001](+)` hit the endpoint
  section and removed 1001). Phone endpoints also need `rewrite_contact=no`.
  With it on, Asterisk replaces the stored Contact with the SBC's address and
  loses the phone's.
- **Trunk identification.** It needs a separate *source* socket on the SBC
  (192.168.202.1:5062). Asterisk's `identify` matches on source address and
  port, so a different destination port alone doesn't help.
- **`loose_route()` return value.** It returns -3 when the only Route is our
  own, even though the `path` module has set `$du` from `received=`. Test
  `$du` instead.

**Path is not honoured everywhere.**
- INVITE and BYE to the phone follow the Path and Record-Route.
- Qualify OPTIONS carry the Route header but are sent straight to the
  Contact address, out of the PBX's own default route.
- An ACK goes straight to the Contact when the 200 had no Record-Route.

So Path alone does not keep every request to the phone on the SBC.

**Gaps to close:**
- **Topology leak.** The PBX's Contact (`asterisk@192.168.202.20`) and its
  management address in From and P-Asserted-Identity reach the WAN side.
- **False trunk status.** Answering every OPTIONS for `myself` made the
  carrier look "Avail" to the PBX's qualify, because the SBC answered
  instead of the carrier.
- **Kamailio warning.** Kamailio warns that `reparse_on_dns_failover`
  should be 0 with `mhomed=1`.

**Media safety.**
- rtpproxy's media timeout cleared sessions left by aborted calls on its
  own, so the ADR-SBC-0003 safety net works.
- A finished call's 8 sockets stay bound for 2+ minutes after the BYE.
  Sending 10 UDP packets from the carrier's address to two of those ports
  relayed nothing: rtpproxy's counters didn't change, and 0 packets reached
  the PBX side. pf created 2 states, which expire after about 30 s.
  THR-SBC-0025 holds.

**Not tested:** trunks given as hostnames. That is a design decision, not a
lab question.

## What changes

- **DES-SBC-0001:**
  - section 10 items 1–4, 6 and 7 marked confirmed;
  - sections 4.1, 4.3, 4.4, 4.5, 5, 6 and 8 updated;
  - new open items 8–11: storing a Contact that points at the SBC, `topos`,
    answering OPTIONS only on the WAN side, and `reparse_on_dns_failover`.
- **ADR-SBC-0008:**
  - a dated update. Contact rewriting is needed alongside Path, not as a
    later fallback;
  - `support_path` belongs on the AoR only;
  - `Supported: path` and `rewrite_contact=no` are required;
  - trunk traffic needs a separate source socket.

  The ADR stays Proposed until the Contact mechanism is chosen.

## Machine-readable

```yaml
findings:
  - id: F-1
    claim: "#!substdef values work inside quoted comparisons ($Ri == \"SBC_INT_IP\")"
    result: confirmed
    affects: [DES-SBC-0001]
  - id: F-2
    claim: "rtpproxy bridge flags follow the direction of the message being handled, in replies as well as requests"
    result: confirmed
    affects: [DES-SBC-0001, FR-SBC-MEDIA-0001]
  - id: F-3
    claim: "The registerFilterRule() fields in DES-SBC-0001 section 8 produce a working relay-range rule on OPNsense 26.7"
    result: confirmed
    affects: [DES-SBC-0001, FR-SBC-MEDIA-0002]
  - id: F-4
    claim: "With mhomed=1, add_path_received() forwards the REGISTER from the LAN socket without forcing"
    result: confirmed
    affects: [DES-SBC-0001, FR-SBC-REG-0001]
  - id: F-5
    claim: "Sending trunk traffic to a separate PBX port lets the PBX tell it from phone traffic"
    result: partial
    affects: [DES-SBC-0001, ADR-SBC-0008]
  - id: F-6
    claim: "Asterisk needs support_path=yes on the AoR and the endpoint"
    result: refuted
    affects: [DES-SBC-0001, ADR-SBC-0008]
  - id: F-7
    claim: "Asterisk rejects a REGISTER with Path (420) unless it carries Supported: path"
    result: new
    affects: [DES-SBC-0001, ADR-SBC-0008]
  - id: F-8
    claim: "Phone endpoints behind the SBC need rewrite_contact=no"
    result: new
    affects: [DES-SBC-0001, ADR-SBC-0008]
  - id: F-9
    claim: "Asterisk sends every request for a registered phone through the stored Path"
    result: refuted
    affects: [ADR-SBC-0008, DES-SBC-0001, FR-SBC-REG-0002]
  - id: F-10
    claim: "loose_route() returns -3 when only our own Route is present, even though $du is set from Path"
    result: new
    affects: [DES-SBC-0001]
  - id: F-11
    claim: "The PBX's Contact and management address leak to the WAN side without topology hiding"
    result: new
    affects: [DES-SBC-0001]
  - id: F-12
    claim: "Answering every OPTIONS for myself makes an unreachable trunk look available to the PBX"
    result: new
    affects: [DES-SBC-0001]
  - id: F-13
    claim: "Kamailio wants reparse_on_dns_failover=0 with mhomed=1"
    result: new
    affects: [DES-SBC-0001]
  - id: F-14
    claim: "rtpproxy's media timeout frees sessions left by aborted calls"
    result: confirmed
    affects: [ADR-SBC-0003]
  - id: F-15
    claim: "rtpproxy relays nothing on a finished call's sockets, even while they stay bound"
    result: confirmed
    affects: [THR-SBC-0025]
  - id: F-16
    claim: "A full carrier -> PBX -> remote phone call works through the SBC with media relayed both ways"
    result: confirmed
    affects: [DES-SBC-0001, FR-SBC-MEDIA-0001]
  - id: F-17
    claim: "Trunks given as hostnames can be resolved at template time"
    result: untested
    reason: "A design decision (DES-SBC-0001 open item 5), not a lab question"
    affects: [DES-SBC-0001]
```
