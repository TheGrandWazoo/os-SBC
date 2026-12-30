---
id: ADR-SBC-0022
title: "Tell carrier calls from phone calls by a second LAN address, not a source port"
kind: adr
status: accepted
date: 2026-12-29
deciders: [Kevin Adams]
supersedes: []
related: [ADR-SBC-0008, ADR-SBC-0021, FR-SBC-PBX-0001, FR-SBC-PBX-0002, RES-SBC-0001, RES-SBC-0011, RES-SBC-0012, RES-SBC-0013, DES-SBC-0001, RB-SBC-0004]
---

# ADR-SBC-0022: Tell carrier calls from phone calls by a second LAN address, not a source port

> **In short:** Today the PBX tells a carrier call from a phone call by the
> SBC's source **port** (the trunk port). Over TCP that needs Kamailio's
> global `tcp_reuse_port`, and that is why, for 60 seconds after the SBC
> closes a connection, large requests to the PBX and calls to TCP or TLS
> carriers fail with 477 (#172). This ADR decides to send carrier traffic
> from a second LAN **address**, the carrier LAN address, and to turn
> `tcp_reuse_port` off. That fixes both cases without patching Kamailio,
> and works with any PBX that can identify a trunk by IP address. A lab
> spike by hand (RES-SBC-0013) passed: no 477 after a restart on either
> leg, and FreePBX told the calls apart by IP alone. Kevin settled the open
> questions on 2026-12-30: the carrier LAN address is required whenever
> trunks are enabled (no trunk-port fallback), media stays on the LAN
> address, and on an HA pair it is a CARP VIP. Accepted 2026-12-30;
> built in #181.

## Context

**How it works today.** Carrier calls and phone calls both reach the PBX
from the SBC's LAN address. To tell them apart, carrier calls come from a
second socket on the same address, the trunk port (`SBC_LAN:TRUNK_PORT`).
The PBX matches that address and port, for example Asterisk's
`identify` with `match=SBC_LAN:TRUNK_PORT` (DES-SBC-0001 section 4.4,
RB-SBC-0004 step 1). The lab showed that a different destination port
alone doesn't work: Asterisk identifies by source (ADR-SBC-0008 update
2026-12-21, RES-SBC-0001 F-5).

**What #152 added.** Requests to the PBX over 1300 bytes go over TCP
(FR-SBC-PBX-0002, DES-SBC-0001 4.6.1). A TCP client normally connects from
a random port, which would make carrier calls look like phone calls, so
`tcp_reuse_port=yes` makes every connection the SBC opens leave from its
listener's port.

**What that costs (#172, RES-SBC-0012).** A connection with fixed ports at
both ends that the SBC closes stays in TIME_WAIT on the firewall for 60
seconds (`net.inet.tcp.msl` 30000). Until then, a new connection with the
same addresses and ports fails with `EADDRINUSE`, and the request gets 477.
The SBC closes connections when it restarts (an upgrade, an Apply that
restarts, `sbc restart`) and when one has been idle for an hour
(`tcp_connection_lifetime`). Seen in the lab and in CI, 2026-12-29:

- **Toward the PBX** (RES-SBC-0012 F-8): after a restart, a carrier call
  padded to 1400 bytes got 477. Small requests (UDP) were not affected.
- **Toward TCP and TLS carriers** (F-1, CI case I-TRK-7): the next call
  after a restart got 477.

`tcp_reuse_port` is one global setting. Kamailio has no per-destination
version (kamailio/kamailio#5112, still open). A draft Kamailio patch that
lets one send use a random port (RES-SBC-0012 F-4, F-9) could fix the
carrier side, but not the PBX side, because there the fixed source port is
the point.

**Practice elsewhere** (RES-SBC-0012 F-9). SIP clients normally connect
from random ports (RFC 5923 section 1), and RFC 3261 doesn't rely on the
client's port: replies go back on the same connection (18.2.2).
AudioCodes documents its outgoing TCP and TLS source ports as dynamic and
not configurable. FreeSWITCH separates traffic by the profile (address and
port) a request arrives on. Identifying a trunk by IP address is what every
PBX that supports IP trunks can do.

## Decision

**Accepted 2026-12-30** (Kevin; open questions settled the same day, implementation #181): carrier traffic reaches the PBX from a
second address on the SBC's internal interface, the **carrier LAN
address**, and the SBC turns `tcp_reuse_port` off.

```mermaid
flowchart LR
    C["carrier<br/>(UDP, TCP, TLS)"] --> W["SBC WAN<br/>SBC_EXT:5060 / 5061"]
    P0["remote phone"] --> W
    W -- "carrier calls" --> CL["carrier LAN address<br/>SBC_CARRIER:5060"]
    W -- "phone calls,<br/>registrations" --> PL["LAN address<br/>SBC_LAN:5060"]
    CL -- "any source port" --> PBX["PBX<br/>trunk identified by<br/>IP = SBC_CARRIER"]
    PL -- "any source port" --> PBX
    PBX -- "outbound calls to<br/>SBC_CARRIER:5060" --> CL
```

1. **A new setting, Carrier LAN address** (Services > SBC > Settings,
   General, the PBX block). An IPv4 address that is configured on the
   internal interface: an IP alias on a single firewall, or on an HA pair a
   CARP VIP on both nodes with the same VHID group and failover as the LAN
   VIP (Interfaces > Virtual IPs, RB-SBC-0002; open question 5). The page
   offers the interface's virtual IPs to choose from. It is required
   whenever a trunk is enabled (open question 1). `setup.sh` refuses to
   start, with one log line, if the address isn't on the interface.
2. **Listeners.** Kamailio listens on UDP and TCP at the carrier LAN
   address on the SIP port, like the LAN address. The trunk-port sockets
   go.
3. **Toward the PBX.** `route[PBX_SOCKET]` forces the carrier LAN address
   for requests from a trunk, and the LAN address for everything else.
   With `tcp_reuse_port` off, a TCP connection keeps the forced address and
   takes a random port (`msg_send_buffer()` in Kamailio's `forward.h`),
   so a closed connection's TIME_WAIT never blocks the next one.
4. **The PBX** identifies the carrier trunk by IP address only (for
   Asterisk, `match=SBC_CARRIER`) and sends outbound calls to
   `SBC_CARRIER:5060`. Phone endpoints must not be identified by the LAN
   address. RB-SBC-0004 step 1 changes to match. In FreePBX the whole
   carrier trunk becomes a GUI trunk (open question 4); only TCP on the
   PBX's SIP port stays outside the trunk page.
5. **From the PBX.** Requests that arrive on the carrier LAN address are
   carrier-bound. The SBC refuses a request from the PBX to a remote phone
   that arrives there (a misconfigured PBX), with one log line.
6. **Toward carriers.** `route[WAN_SOCKET]` still forces the external
   socket (#104), and with `tcp_reuse_port` off new TCP and TLS connections
   to carriers also take a random port. That fixes the carrier side of #172
   without a Kamailio patch, and the draft patch (RES-SBC-0012) is dropped.
7. **Migration.** The trunk port setting and its sockets are removed; there
   is no trunk-port fallback (open question 1). The project is still before
   1.0, and a fallback would keep the #172 477s for every install that
   uses it. The settings page won't save an enabled trunk without a
   carrier LAN address. An install upgraded with trunks enabled and no
   carrier LAN address keeps serving phones, sets up no trunk, and logs
   one line saying to set the address. Carrier calls fail until it is set,
   and none goes through unauthenticated.
8. **Media.** Carrier calls' LAN-side relay ports stay on the LAN address
   (open question 3). rtpproxy binds one address per side, the PBX doesn't
   check where RTP comes from, and the carrier is identified by signalling
   only, so a second media address would add an rtpproxy instance for no
   gain.

### Open questions (settled 2026-12-30)

1. ~~Keep the trunk port as a fallback for 1.0, or require a carrier LAN
   address whenever trunks are enabled?~~ **Decided (Kevin):** require it.
   No fallback (point 7).
2. ~~The PBX's in-dialog requests to a carrier call: does topos give the PBX
   a Record-Route with the carrier LAN address, so they arrive there? If
   not, does that matter for the PBX or for point 5?~~ **Answered
   (RES-SBC-0013 F-4, F-5):** topos gives no Record-Route, but the Contact
   it gives the PBX is on the carrier LAN address, so the PBX's in-dialog
   requests go there. The carrier's in-dialog requests reach the PBX from
   the main LAN address, and the PBX accepts them by dialog. Point 5 must
   therefore check only initial requests, not in-dialog ones.
3. ~~Media: should carrier calls' LAN-side relay ports also use the carrier
   LAN address, or stay on the LAN address (rtpproxy binds one address per
   side)?~~ **Decided (Kevin):** stay on the LAN address (point 8).
4. ~~Does the FreePBX GUI accept an IP-only identify for a PJSIP trunk with
   no registration?~~ **Answered from the code** (lab FreePBX 17, core
   17.0.19, `functions.inc/drivers/PJSip.class.php`): yes. With
   registration and authentication both "None", the trunk gets an
   `identify` whose `match` is the GUI's Match (Permit) field, a bare IP
   allowed, and an AOR contact of SIP server and port. Transport, context,
   direct media and RTP symmetric are GUI fields, and GUI trunks get
   `send_pai=yes`. Not yet saved through the GUI; the implementation's lab
   run does that.
5. ~~HA: does an IP alias need to be a CARP VIP on both nodes, with the same
   failover as the LAN address (RB-SBC-0002)?~~ **Decided (Kevin):** yes, a
   CARP VIP on both nodes, failing over with the LAN VIP (point 1).

### Lab spike (before the decision)

On the lab firewall, with an IP alias on the lab LAN and FreePBX's carrier
trunk matched by IP only, using the patched config by hand (as spike #140
did):

- carrier calls in and out, small (UDP) and padded to 1400 bytes (TCP),
  are identified as carrier calls and answered without a challenge;
- after `sbc restart`, a padded carrier call and a padded phone call
  succeed at once (no 477, no TIME_WAIT match);
- a TCP trunk call right after a restart succeeds (the I-TRK-7 case);
- the ACK, BYE and re-INVITE of each call reach the right side;
- a phone call from the PBX that arrives on the carrier LAN address is
  refused and logged.

The results go in a research note, and this ADR then moves to Proposed.

**Result (2026-12-29, RES-SBC-0013):** the first three passed, in and out,
over UDP and TCP, right after a restart; ACK and BYE reached the right
side. Not tested: re-INVITEs, the refusal in point 5 (it needs code), and
HA. With the open questions settled on 2026-12-30, the ADR is Proposed,
and Kevin accepted it the same day.
Re-INVITEs, the refusal and a CARP failover are tested when it is built.

## Alternatives considered

- **Keep the trunk port and patch Kamailio for the carrier side**
  (`set_forward_any_port()`, RES-SBC-0012). Fixes calls to TCP and TLS
  carriers, but not the PBX side (F-8), because the PBX side needs the
  fixed port. It also needs upstream to merge first (the #63 rule), and the
  draft had two bugs (F-9).
- **Keep the trunk port and live with the window.** Document the 60
  seconds after a restart (RB-SBC-0004 already does). Every upgrade and
  restart fails some large and TCP/TLS calls for a minute.
- **Identify the carrier by a header or the Request-URI** (Asterisk
  `match_header`, `match_request_uri`). No extra address, but
  Asterisk-specific. Asterisk ORs those matches with `match`, so it can't
  require "this header and from the SBC", and the SBC would have to strip
  the header from everything it forwards. Rejected: weaker than an
  address the PBX can trust.
- **Send carrier calls to a different PBX destination port or transport.**
  Asterisk can't identify by the transport a request arrived on (ADR-SBC-0008
  update; an upstream attempt was reverted for security reasons).
- **`tcp_close_rst`.** Kamailio closes idle connections with a reset, so no
  TIME_WAIT. It doesn't cover restarts (`tcpconn_destroy_all()` ignores
  it), and it is global, phones included.
- **A shorter `net.inet.tcp.msl`.** Shortens TIME_WAIT for the whole
  firewall. Rejected: not the SBC's setting to change.
- **No TCP toward the PBX** (undo #152). Brings back fragmented UDP for
  large requests (RES-SBC-0011 F-6).

## Consequences

**Easier:**
- No more 477 window after a restart or an idle close, toward the PBX or
  toward TCP and TLS carriers.
- No Kamailio patch to carry or upstream.
- The PBX trusts an address, which is how most PBXs set up IP trunks, so
  "any PBX" (the project's goal) gets closer. The FreePBX setup may move
  from a custom file to the GUI.
- The SBC uses Kamailio's default TCP behaviour.

**Harder:**
- The admin has to add a second address on the internal interface, and on
  an HA pair a CARP VIP for it. Another setting, more to explain in
  RB-SBC-0004 and RB-SBC-0006.
- A migration for installs that use the trunk port, and a model version.
  An upgraded install with trunks and no carrier LAN address loses carrier
  calls until the admin sets one (point 7).
- `setup.sh`, the template, the firewall-rule tests and CI change: CI's
  stand-in PBX must match by address, and CI needs a third loopback address.
- A misconfigured PBX (a phone endpoint identified by the carrier address)
  could treat phone calls as trusted carrier calls. Point 5 and the
  runbook guard against it, and the threat model needs an entry.

**Follow-on work if accepted:** the lab spike's research note; DES-SBC-0001
sections 3, 4.4, 4.5 and 4.6.1; RB-SBC-0004 step 1; RB-SBC-0006; the model,
form and migration; `setup.sh`; the template; CI (I-PBX-1, I-TRK-7 changes to
expect the call to connect); the threat model; ADR-SBC-0008's trunk note
gets a pointer here; RES-SBC-0012 concluded.

## References

- os-SBC #172 and the lab comment of 2026-12-29; #152; #104; #63.
- RES-SBC-0012 (F-1, F-8, F-9), RES-SBC-0001 F-5, RES-SBC-0011 F-6.
- DES-SBC-0001 sections 3, 4.4, 4.6.1; RB-SBC-0004 step 1.
- Kamailio: `src/core/forward.h` `msg_send_buffer()`; kamailio/kamailio#5112, #5111.
- RFC 3261 sections 18.1.1, 18.2.2; RFC 5923 section 1.
- Asterisk `res_pjsip_endpoint_identifier_ip` (`match`, `match_header`, `match_request_uri`).
