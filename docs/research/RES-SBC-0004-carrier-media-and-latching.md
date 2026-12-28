---
id: RES-SBC-0004
title: "Carrier media from other servers, and rtpproxy latching (#48, spike #10)"
kind: research
status: concluded
date: 2026-12-21
owners: [Kevin Adams]
issue: 48
informs: [DES-SBC-0001, PRD-SBC-0001, TM-SBC-0001, TST-SBC-0001, DES-SBC-0002]
environment:
  opnsense: 26.7.11p3
  os-sbc: "1.0.0_54 plus the #48 template change"
  kamailio: 6.1.3_1
  rtpproxy: 3.1.1_1
  freepbx: "17.0.35"
  asterisk: "22.12.0"
artifacts: deploy/lab/carriers/
related: [RES-SBC-0001, ADR-SBC-0003, FR-SBC-TRK-0003, FR-SBC-SEC-0009, THR-SBC-0010, ADR-SBC-0020]
---

# RES-SBC-0004: Carrier media from other servers, and rtpproxy latching (#48, spike #10)

> **In short:** Calls from carriers whose media servers are not their
> signalling server had no audio at all. Kamailio gave rtpproxy the SIP
> source address instead of the SDP address, and rtpproxy dropped the real
> media. Trusting the SDP address for trunks (flag `r`) fixes it, including
> media that moves at 183, 200 and re-INVITE. Symmetric latching would also
> handle carriers whose RTP doesn't match their own SDP. But in the lab it let
> an attacker who reached the relay port first take the whole call's audio.
> So alpha.1 uses `eir`, and that case moves to beta.1.

## Question

#48 asked whether the SBC handles carriers that signal from one address and
send media from others. Kevin saw this on AT&T, mainly on outbound calls:
- early media in the 183 from one media server;
- the 200 OK from another;
- sometimes a re-INVITE that moves media again.

Spike #10 asked how rtpproxy latches onto a media source, and whether a third
host can take over a call's audio ("RTP bleed", THR-SBC-0010). Both questions
come down to the same rtpproxy behaviour, so one lab run answered both.

## Method

The lab from DES-SBC-0002. The SIP host plays the carrier: signalling from
198.51.100.10, and media servers on .13, .14 and .15 (addresses the host
already had). The attacker is .19.

The tool is `deploy/lab/carriers/carrier_sim.py`, written for this note and
kept for #58. Every RTP packet a carrier leg sends must come back to that leg
through the relay. The PBX side echoes:
- FreePBX extension 7000 runs `Echo()`, for inbound calls;
- for outbound calls, the simulator's `pbx-call` stub echoes from the first
  packet, so early media is measured too.

A phase passes when the active leg gets at least half of its packets back,
and the legs the media moved away from get almost nothing. Commands and the
split-media profile are in `deploy/lab/carriers/split-media/README.md`.

To see what rtpproxy did, it ran in the foreground with `-d DBUG` and the
plugin's arguments. Kevin's AT&T case was described from memory, not from a
capture.

## Findings

**Before the fix, no carrier call with separate media servers had audio.**
rtpproxy's log showed Kamailio passing the trunk's signalling address in
place of the SDP's:

```
received command "... LEIc0,8 8f75bee2f9f5f1bc@pbx 198.51.100.10 40000 ..."
pre-filling callee's RTP address with 198.51.100.10:40000
RTP stats: 0 in from callee, 0 in from caller, 0 relayed, 0 dropped, 226 ignored
```

The SDP said 198.51.100.13. Without the `r` flag, Kamailio's rtpproxy
module uses the SIP message's source address, a habit meant for NATed
phones. The #55 tests did not catch it because SIPp sent media from its
signalling address.

**rtpproxy is asymmetric by default in bridge mode.** The plugin runs it with
`-l LAN/WAN`. With no `--bridge_symmetric`, rtpproxy (`src/main.c`,
`init_config`) treats every session as asymmetric, which means:
- it sends to the address from the latest SDP;
- it accepts RTP only from that host, whatever the port;
- it never latches onto a packet's source.

Kamailio's `w` flag sends `S` (symmetric) for one session. Symmetric mode
latches onto the first packet's source. After that it ignores a new SDP
address, except during a 10-second window after each update
(`UPDATE_WINDOW`, `src/rtpp_stream.c`).

**The lab matrix** (each test also ran with an attacker, below):

| Test | Before | `eir` (asymmetric, SDP trusted) | `eirw` (symmetric) |
|---|---|---|---|
| I-TRK-4: SDP and RTP from .13, signalling from .10 | no audio | pass | pass |
| I-TRK-5: 183 from .13, 200 from .14, re-INVITE to .15 | no audio | pass, 199/201, 200/201, 226/226 | pass |
| I-TRK-6: SDP names .13, RTP from .14, then re-INVITE to .15 | no audio | first half fails (0/201); re-INVITE passes | pass |
| S-5: attacker sprays the port before the carrier's first packet | not run | no bleed (attacker got 0 of 276) | **bleed**: the attacker got all 276 and the carrier got nothing |
| S-5: attacker sprays during the call | not run | no bleed | no bleed |

**A 200 OK with a different To-tag still finds the 183's session.** rtpproxy
stores only the Call-ID and From-tag. Forked early media is therefore not
kept apart, which did not matter here.

**Remote phones are not covered by the fix.** WAN messages from a source that
is not a trunk still use `ei`, so rtpproxy sends a phone's media to its SIP
source address and the port in its SDP. A NAT that maps the phone's RTP port
to another port would give one-way audio. The #56 lab phones kept their
ports, and no test has used a real NAT yet.

## What changes

- **DES-SBC-0001** section 5: trunk SDP is trusted (`eir`) through a new
  `WAN_MEDIA` route used by requests and replies; bridge mode is asymmetric;
  no symmetric latching.
- **PRD-SBC-0001:** FR-SBC-TRK-0003 loses its "optional per-trunk media
  networks" clause and notes the asymmetric-RTP limit. FR-SBC-SEC-0009
  (beta.1) gains media networks and safe support for carriers whose RTP
  doesn't match their SDP. Decided with Kevin, 2026-12-21.
- **TM-SBC-0001:** THR-SBC-0010 residual goes from unknown to low for alpha.1
  as configured. It would be high if symmetric latching were ever turned on.
- **TST-SBC-0001:** I-TRK-4 and I-TRK-5 pass. I-TRK-6's asymmetric half moves
  to beta.1. S-5 is run with the simulator.
- **DES-SBC-0002:** the carriers folder and simulator join the lab.
- **CI:** `check-templates.sh` fails if trunk SDP isn't trusted or if any `w`
  flag appears.

## Update 2026-12-22: F-8 reproduced with a simulated NAT

`carrier_sim.py carrier-call` can now answer the PBX's digest challenge
(`--user`, `--secret-file`), so from a lab-WAN address that isn't a trunk it
acts as a remote phone calling out. `--rtp-from ADDR:PORT` sends its RTP
from another port than its SDP names, which is what a NAT that changes ports
does (#67). The phone at 198.51.100.17 called FreePBX's echo test (`*43`)
as 1001 through the lab SBC (os-sbc 1.0.0_117):

| Case | Result |
|---|---|
| NAT keeps the port: SDP and RTP on 30000 | pass: 175 of 226 packets came back (the echo test answers after a second) |
| NAT changes the port: SDP names 30000, RTP from 31002 | **fail**: nothing came back to 31002; the 175 packets went to 30000 |

So with `ei`, rtpproxy sends a phone's audio to the port in its SDP, not to
the port its RTP comes from, and a phone behind a port-changing NAT hears
nothing (F-11). Real phones and NATs decide how often that happens (F-8,
#67). The profile `deploy/lab/carriers/remote-phone-nat/` keeps both cases.

## Update 2026-12-22: F-8 with a real phone

MicroSIP on a PC registered as 1001 through the lab SBC (os-sbc 1.0.0_117),
behind a real NAT: the SIP host translating the PC to 198.51.100.16
(DES-SBC-0002, #67). It called FreePBX's echo test (`*43`) twice, captured
on both sides of the NAT:

| NAT | Result |
|---|---|
| Keeps ports | two-way audio: the prompt, then the echo |
| Changes ports (`fully-random`) | **no audio at the phone**. MicroSIP sent RTP from port 4002, the NAT made it 17909, and the relay received all 1,232 packets. The relay sent its 1,233 packets to 198.51.100.16:4002, the port in MicroSIP's SDP. The NAT had no mapping for 4002, so none reached the phone. |

So F-11 holds for a real phone and a real NAT (F-12). How common
port-changing NATs are among real customers is still open (F-8), but they
include carrier-grade NAT on mobile networks, so remote phones need a fix.
The options are for #67 to decide (DES-SBC-0001 section 6).

## Update 2026-12-28: media networks and the LAN side (#107)

ADR-SBC-0020 gives a trunk **media networks**: its calls use a second
relay, with symmetric latching on the carrier side, on a range pf opens
only to those networks. The lab ran it on os-sbc 1.0.0_248, with the lab
trunk's media networks set to 198.51.100.12/30 (media servers .13 to .15;
the attacker .19 is outside). Results on #107.

| Test | Result |
|---|---|
| I-TRK-6: SDP names .13, RTP from .14, then re-INVITE to .15 | **pass**: 201/201, then 226/226. Mid-call the carrier relay held the session and the main relay none; audio from the carrier range (:21242). |
| I-TRK-4, I-TRK-5 on the carrier relay | pass |
| S-5, attacker .19 outside the media networks, before the carrier's first packet | no bleed: pf drops it (sent 326, received 0) |
| S-5, attacker .12 **inside** the media networks, 2 s before the carrier | **bleed**: the attacker got all 326 packets and the carrier none |
| LAN side, attacker at a second LAN address (`pbx-call --attacker`), carrier relay and main relay | no bleed on either (626 sent, 0 received) |

So I-TRK-6 works once the carrier's media networks are set (F-13), and
the LAN side resists RTP bleed (F-9), because Kamailio never asks for
symmetric latching there. Inside the media networks the latch is the same
race as F-5 (F-14). ADR-SBC-0020 accepts that, and the setting's help text
asks for the narrowest networks.

## Machine-readable

```yaml
findings:
  - id: F-1
    claim: "Carrier media from an address other than the trunk's signalling address is relayed"
    result: refuted
    affects: [FR-SBC-TRK-0003, DES-SBC-0001]
    note: "Before the fix: Kamailio passed the SIP source address to rtpproxy, which ignored the real media. Fixed with flag r for trunks."
  - id: F-2
    claim: "With trunk SDP trusted (eir), media follows the carrier through 183, 200 and re-INVITE to three different servers"
    result: confirmed
    affects: [FR-SBC-TRK-0003]
  - id: F-3
    claim: "rtpproxy in bridge mode is asymmetric unless --bridge_symmetric or a per-session S flag is given"
    result: confirmed
    affects: [DES-SBC-0001]
  - id: F-4
    claim: "With eir, RTP from a host other than the SDP's is relayed"
    result: refuted
    affects: [FR-SBC-TRK-0003, FR-SBC-SEC-0009]
  - id: F-5
    claim: "With symmetric latching, an attacker reaching the port before the real peer takes the call's audio"
    result: confirmed
    affects: [THR-SBC-0010, FR-SBC-SEC-0009]
  - id: F-6
    claim: "With eir, an attacker spraying the relay port gets no audio, before or during the call"
    result: confirmed
    affects: [THR-SBC-0010, FR-SBC-SEC-0009]
  - id: F-7
    claim: "A 200 OK with a different To-tag from the 183 updates the same rtpproxy session"
    result: confirmed
    affects: [DES-SBC-0001]
  - id: F-8
    claim: "Remote phones behind a NAT that changes their RTP port get two-way audio"
    result: untested
    reason: "The lab phones kept their ports; needs a real NAT, e.g. MicroSIP or a Poly phone (#67)"
    affects: [FR-SBC-REG-0002]
  - id: F-9
    claim: "The LAN side of the relay resists RTP bleed"
    result: confirmed
    note: "2026-12-28 update: a second LAN address sprayed the relay's LAN port of an outbound call on the main relay and on the carrier media relay; it received nothing (#107)"
    affects: [THR-SBC-0010]
  - id: F-10
    claim: "AT&T's real behaviour matches the simulated split-media profile"
    result: untested
    reason: "Profile built from Kevin's description; confirm with a capture or C-6"
    affects: [FR-SBC-TRK-0003]
  - id: F-11
    claim: "A remote phone whose NAT changes its RTP port gets two-way audio (simulated NAT, 2026-12-22 update)"
    result: refuted
    affects: [FR-SBC-REG-0002]
  - id: F-12
    claim: "A real phone (MicroSIP) behind a real NAT that changes its RTP port gets two-way audio (2026-12-22 update)"
    result: refuted
    affects: [FR-SBC-REG-0002]
  - id: F-13
    claim: "With the trunk's media networks set, a call whose RTP comes from a host the SDP doesn't name has two-way audio (2026-12-28 update)"
    result: confirmed
    affects: [FR-SBC-SEC-0009]
  - id: F-14
    claim: "On the carrier media relay, an attacker outside the media networks can't take the call, and one inside them can't either"
    result: refuted
    note: "Outside: pf drops it (no bleed). Inside, before the carrier's first packet: bleed, all 326 packets. The residual risk ADR-SBC-0020 accepts"
    affects: [THR-SBC-0010, FR-SBC-SEC-0009]
```
