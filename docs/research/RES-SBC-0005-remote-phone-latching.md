---
id: RES-SBC-0005
title: "Remote phones behind port-changing NATs: how the relay can follow them safely"
kind: research
status: concluded
date: 2026-12-22
owners: [Kevin Adams]
issue: 67
informs: [DES-SBC-0001]
environment: {opnsense: 26.7.11, os-sbc: 1.0.0_117, kamailio: 6.1.3, rtpproxy: 3.1.1, freepbx: 17}
artifacts: "deploy/lab/carriers/remote-phone-nat/"
related: [RES-SBC-0004, DES-SBC-0001, DES-SBC-0002, THR-SBC-0010, FR-SBC-REG-0002, FR-SBC-MEDIA-0003]
---

# RES-SBC-0005: Remote phones behind port-changing NATs: how the relay can follow them safely

> **In short:** A remote phone behind a NAT that changes its RTP port gets
> no audio today, because the relay answers the port in its SDP
> (RES-SBC-0004 F-11, F-12). rtpproxy can't follow the real port safely:
> its symmetric mode fixes the phone but lets an attacker who reaches the
> port first take the whole call, and no rtpproxy release has a mode that
> learns only from the phone's own address. rtpengine's documented
> `heuristic` learning does what we need, but it runs on Linux, so on
> OPNsense it can only be the remote engine. The choice is Kevin's, on #67.

## Question

#67 showed with MicroSIP and a real NAT that a phone whose NAT changes its
RTP port hears nothing. Carrier-grade NAT on mobile networks does that, so
remote phones need a fix. What can the relay do to follow a phone's real
RTP port without bringing back the RTP bleed RES-SBC-0004 found with
symmetric latching?

## Method

- **rtpproxy source.** Read `rtpp_stream_rx()` in `src/rtpp_stream.c` of
  rtpproxy 3.1.1, the version the lab runs, from the source archive we
  publish (`os-sbc-deps-source.tar`, #61). Compared with upstream `master`
  (2026-12-19) and noted the newest release, 3.2.0 (2026-03-16).
- **rtpengine documentation.** The rtpengine(8) manual and the NG protocol
  page on rtpengine.readthedocs.io: `--endpoint-learning`, `strict source`,
  `media handover`, and anything on operating systems. The fetch tool
  truncated both pages, so the points below come from its summary of them,
  not quoted text, and need confirming before we rely on them.
- **Lab.** On the lab SBC, phone media was switched for a moment from
  `rtpproxy_manage("ei")` to `"eiw"` (symmetric) by editing the rendered
  `kamailio.cfg`, then restored. With the simulator as a phone at
  198.51.100.17 calling `*43` as 1001, through a simulated port-changing NAT
  (`--rtp-from 198.51.100.17:31002`, SDP port 30000):
  - the `remote-phone-nat` profile;
  - the S-5 attack: `--attacker 198.51.100.19`, with the phone's first RTP
    packet 2 seconds after answer (two runs), and with both starting at
    answer (one run).

## Findings

**rtpproxy has two modes and nothing in between.** In asymmetric mode,
which phones use today, a packet is accepted only from the expected host
(`cmphost`: same IP, any port), and audio always goes to the address set
from signalling: the phone's SIP source IP and its SDP port. In symmetric
mode, a stream that hasn't latched yet latches to the first packet from
**any** address, then ignores other sources unless a packet continues the
same SSRC and sequence. No mode learns the port only from the expected IP.
Upstream `master` has the same logic.

**Symmetric latching fixes the phone and brings back the hijack.**

| Lab run (phone media `eiw`) | Result |
|---|---|
| `remote-phone-nat`, NAT keeps the port | pass |
| `remote-phone-nat`, NAT changes the port | **pass**: 175 of 226 packets came back (with `ei`, 0) |
| Attacker 2 s before the phone's first packet, twice | **bleed both times**: the attacker got 275 packets of the call's audio, the phone got none |
| Attacker and phone start together | the phone's packet won and nothing leaked: a race, not a defence |

**rtpengine's documented learning fits, on Linux.** The documentation
summary describes `--endpoint-learning heuristic`, also settable per call.
It waits 3 seconds and ranks the sources it sees: the exact SDP address and
port first, then **the same IP with another port**, then the same port from
another IP, then anything. `strict source` then drops packets from any
other source. The second rule is the NAT case, and an attacker on another IP
loses to the phone. The documentation names Linux netfilter for in-kernel
forwarding and doesn't mention FreeBSD, so on OPNsense rtpengine can only
be the remote engine (FR-SBC-MEDIA-0003, a separate Linux machine).

## What changes

**Decided with Kevin, 2026-12-22: options 1 and 4.** Remote-phone media
stays asymmetric (`ei`), and the limit is documented in DES-SBC-0001
section 6 and RB-SBC-0004. We filed sippy/rtpproxy#216 asking for latching
restricted to the signalled host, and os-SBC #84 adopts it when it ships.
THR-SBC-0010 is unchanged, because nothing is latched.

The options considered:

1. **Ask rtpproxy upstream for host-restricted latching:** symmetric, but
   latch only to packets from the host the signalling named. In
   `rtpp_stream_rx()` that is one more `cmphost` check before latching.
   Then phones use it: the NAT case works, and an attacker must share the
   phone's public IP. It depends on upstream's timing, and we don't fork.
2. **rtpengine with `heuristic` learning and `strict source` for phone
   media,** through the remote-engine option. It works with what exists, but
   needs a Linux machine beside the firewall.
3. **Symmetric latching for phones now.** It works today but brings back
   THR-SBC-0010 for every remote-phone call. This note measured the
   hijack.
4. **Keep asymmetric and document the limit** (chosen, with 1): remote phones need a NAT that
   keeps ports. Phones on mobile data break.

## Review

Two research reviews checked the decision on 2026-12-22. Both agreed
with it.

- rtpproxy master has no host-restricted latching flag. An unlatched
  symmetric stream latches to any sender, which matches F-4.
- The Kamailio rtpproxy module has no flag that adds one.
- rtpengine supports only GNU/Linux, and FreeBSD has no port, so option 2
  still needs a Linux machine. F-5's `strict source` details are still
  from a summary.
- Asterisk `strictrtp` waits for a few packets with consecutive sequence
  numbers, then locks to that sender. It does not restrict the learning
  to the signalled host, so it has the same race.
- STUN, keepalives and the phones' "symmetric RTP" settings do not help a
  NAT that changes ports. ICE would, but it needs rtpengine and phones
  that support it.

Kevin added three items to the plan from the review:

- **A VPN runbook for phones on mobile data (#85).** OPNsense already has
  WireGuard and OpenVPN, and the tunnel removes the port-changing NAT.
- **A spike on symmetric latching restricted by a pf table of registered
  addresses (#86).** If pf drops RTP from addresses that never
  registered, an attacker's packet can't win the latch. The risk left is
  an attacker who shares the phone's public address. The spike also
  tests a NAT port change mid-call.
- **A review date for #84: 2027-03-22.** If upstream hasn't moved by
  then, choose between #86 and a remote rtpengine.


## Machine-readable

```yaml
findings:
  - id: F-1
    claim: "rtpproxy 3.1.1 asymmetric streams accept packets only from the signalled host (any port) and send to the signalled address and port"
    result: confirmed
    affects: [FR-SBC-REG-0002]
  - id: F-2
    claim: "rtpproxy (3.1.1 and master) has a mode that latches only to packets from the signalled host"
    result: refuted
    affects: [THR-SBC-0010]
  - id: F-3
    claim: "Symmetric latching (eiw) for phone media gives a phone behind a port-changing NAT two-way audio"
    result: confirmed
    affects: [FR-SBC-REG-0002]
  - id: F-4
    claim: "With symmetric latching for phone media, an attacker reaching the relay port before the phone's first packet gets no audio"
    result: refuted
    affects: [THR-SBC-0010]
  - id: F-5
    claim: "rtpengine's heuristic endpoint learning prefers the SDP IP with a different port over other addresses, and strict source then drops other sources"
    result: untested
    reason: "From a summary of truncated documentation pages; not run in the lab. Needs a remote rtpengine on Linux (FR-SBC-MEDIA-0003)"
    affects: [FR-SBC-MEDIA-0003]
  - id: F-6
    claim: "rtpengine runs on FreeBSD (so on OPNsense itself)"
    result: untested
    reason: "The documentation doesn't mention FreeBSD; its in-kernel forwarding uses Linux netfilter. No port found"
    affects: [FR-SBC-MEDIA-0003]
```
