---
id: ADR-SBC-0020
title: "Give trunks with media networks a second, pf-restricted relay range with symmetric latching"
kind: adr
status: accepted
date: 2026-12-28
deciders: [Kevin Adams]
supersedes: []
related: [FR-SBC-SEC-0009, FR-SBC-TRK-0003, FR-SBC-MEDIA-0002, THR-SBC-0010, RES-SBC-0004, RES-SBC-0005, ADR-SBC-0003, DES-SBC-0001]
---

# ADR-SBC-0020: Give trunks with media networks a second, pf-restricted relay range with symmetric latching

> **In short:** Some carriers may send RTP from a host their SDP doesn't
> name (I-TRK-6). The relay can only accept that with symmetric latching,
> and on a port anyone can reach, symmetric latching lets an attacker who
> gets there first take the call's audio (RES-SBC-0004 F-5). A trunk can
> now list its **media networks**. Calls on such a trunk use a second
> rtpproxy with its own port range. That relay latches symmetrically, and pf
> opens its range only to the media networks. Phones and all other trunks
> stay on today's asymmetric relay, unchanged.

**Accepted 2026-12-28** with the defaults (21000 to 21999, outbound calls
too), on merging the design (#167). The implementation (#107) uses Kamailio
set ids 0 and 1 rather than 1 and 2, adds a /16 limit on media networks,
and deletes a CANCEL's session on both relays; the decisions below say so.

## Context

FR-SBC-SEC-0009 asks for two things: media locked to the negotiated peer,
and support for carriers whose RTP doesn't match their SDP.

**The lock is already in place.** rtpproxy runs in bridge mode with no
`--bridge_symmetric`, so every session is asymmetric. It sends to the
address in the latest SDP and accepts RTP only from that host (any port),
and it never latches (RES-SBC-0004 F-3, RES-SBC-0005 F-1). Trunk SDP is
trusted with `r`, so media that moves at the 183, the 200 and a re-INVITE
works (F-2). An attacker who sprays the relay port gets nothing, before or
during the call (F-6). CI fails if a `w` flag appears.

**The lock is also why the second case fails.** If a carrier's SDP names
one host and its RTP comes from another, the asymmetric relay drops the RTP,
whatever pf allows. The call has no inbound audio (I-TRK-6, F-4). Only
symmetric latching (`w`) accepts it: the relay locks onto the first packet's
source, from **any** address. In the lab, an attacker who reached the port
before the carrier took the whole call's audio (F-5, again for phones in
RES-SBC-0005 F-4). rtpproxy has no mode that latches only within a set of
addresses (sippy/rtpproxy#216 asks for the signalled host only).

**pf can't protect the existing range.** pf could make symmetric latching
safe by dropping packets from anyone but the carrier. But the relay range is
shared: remote phones, from any address on the internet, use the same
ports. A pf source restriction on that range would cut off every remote
phone.

No capture has shown a real carrier doing this yet: AT&T's moves at the 183,
the 200 and a re-INVITE already work with `eir` (F-10 untested). The case is
still in FR-SBC-SEC-0009, so it gets an opt-in setting that costs nothing
when no trunk uses it.

## Decision

**Trunks that list media networks get their own relay: a second rtpproxy,
on a second port range that pf opens only to those networks, with
symmetric latching.**

1. **Trunk setting: `media_networks`.** Optional, one or more networks
   (CIDR or host). Empty, the default, means today's behaviour. The help
   text says to list every network the carrier sends RTP from, as narrow
   as the carrier documents, including the hosts its SDP names.
2. **General settings: the carrier media port range**
   (`carrier_rtp_port_min`, `carrier_rtp_port_max`, default 21000 to 21999).
   Validation refuses a range that overlaps the main relay range or the SIP
   port. A media network wider than /16 is refused too, and so is one inside
   the LAN, as for inbound networks.
3. **A second rtpproxy**, the same build and bridge layout (`-l LAN/WAN`),
   with its control socket on `udp:127.0.0.1:7723` and its own pidfile. It
   runs only when at least one enabled trunk has media networks.
   `setup.sh` writes its settings, `sbc.sh` starts and stops it with the
   others, and it appears in the services list as "SBC carrier media relay
   (rtpproxy)". rtpproxy's own rc script fixes its name and pid file, so
   the plugin ships its own, `rtpproxy_carrier`.
4. **Kamailio rtpproxy sets.** Set 0, the module's default, is the main
   relay (7722); set 1 is the carrier media relay (7723). A call's set is
   chosen once and kept in the dialog (`$dlg_var(sbc_relay)`) and in the
   transaction (`$avp(sbc_relay)`), so replies and the failure route know
   it without a dialog lookup:
   - an inbound call takes set 1 when `route[TRUNK_SOURCE]` finds a trunk
     with media networks;
   - an outbound call takes set 1 when the trunk it is routed to has media
     networks.

   Every `rtpproxy_manage()` and `rtpproxy_destroy()` for the call first
   calls `set_rtp_proxy_set()` first, with 0 or 1, never relying on the
   default: offers, answers, replies, BYE and failure. A CANCEL is its own
   transaction and doesn't carry the call's set, so it deletes on both
   relays, and so does a BYE the SBC sends itself before a stop.
5. **Flags.** SDP from such a trunk uses `eirw`. Only the carrier's stream
   latches symmetrically. SDP from the PBX keeps `ie`, so the LAN side
   stays asymmetric. This is to be confirmed in the lab: rtpproxy applies
   the flag to the stream of the party whose SDP is handled. The CI check
   changes from "no `w` anywhere" to "`w` only in the set 1 branch".
6. **Firewall.** With automatic rules on, `sbc_firewall_rules()` adds one
   pass rule on the external interface: UDP to the carrier media range,
   **from the union of all enabled trunks' media networks** only. Nothing
   else reaches that range, so an attacker outside those networks can't win
   the latch.
7. **Live view.** `live.py` asks both relays for their session counts and
   adds them up. A relay that isn't running counts as zero.

## Alternatives considered

- **One range, with pf restricted to a table of trunks, media networks and
  registered phones** (the #86 idea). This needs a pf table kept in sync
  with Kamailio's registrations, which is the open part of spike #86. Even
  then, any registered phone's address could race a carrier call, so the
  restriction is weaker. Rejected for #107. #86 stays the spike for phones.
- **Symmetric latching for those trunks on the shared range.** This brings
  back F-5 for every such call. Rejected.
- **Defer media networks** and only re-verify the lock. This is cheaper,
  and no real carrier has been seen to need it yet. Kevin chose to build it
  (#107, 2026-12-28), so that a carrier who does need it can be handled by a
  setting rather than a release.
- **Per-trunk port ranges** (one rtpproxy per trunk). This generalises the
  decision and stays in the parking lot. One shared carrier media range
  covers every trunk with media networks.
- **rtpengine `strict source` with heuristic learning.** This would need
  the remote Linux engine (#109, RES-SBC-0005 F-5, F-6). It remains the
  path for users who run that option.

## Consequences

- **Easier:** a carrier whose RTP comes from unannounced hosts is handled
  by a trunk setting. Other trunks and phones see no change, and
  THR-SBC-0010 stays low for them.
- **Residual risk:** a host *inside* a trunk's media networks can still win
  the latch on that trunk's calls, and can reach other carriers' calls on
  the same range. Wide networks, such as a cloud provider's whole block,
  make that a real risk. The help text and RB-SBC-0006 say to list the
  narrowest networks. TM-SBC-0001 records it under THR-SBC-0010.
- **A latched stream is sticky.** After the first packet, rtpproxy follows
  a new SDP address only for 10 seconds after each update
  (`UPDATE_WINDOW`). I-TRK-5 passed with `eirw` (RES-SBC-0004), but a
  carrier that moves media without new SDP stays latched to the old source.
- **More to run:** a second daemon and a second firewall rule. The services
  widget, the restart-pending check (ADR-SBC-0016) and HA (#108) must cover
  it. When no trunk uses media networks, nothing extra runs and no rule is
  added.
- **Port budget:** the default carrier range holds about 500 calls (two
  ports per call on each side of the bridge). Sites that need more widen it.
- **Follow-on:** I-TRK-6 moves from "fails by design" to a test with media
  networks set. S-5 is run on both ranges, plus the first LAN-side probe
  (RES-SBC-0004 F-9). A new check makes sure the second range is closed to
  addresses outside the media networks.

## References

- #107 (decision comment, 2026-12-28)
- RES-SBC-0004 (F-3 to F-6, F-9, F-10), RES-SBC-0005 (F-1, F-4)
- DES-SBC-0001 sections 5 and 8
- Kamailio rtpproxy module: `rtpproxy_sock` sets, `set_rtp_proxy_set()`
- rtpproxy `src/rtpp_stream.c` (`UPDATE_WINDOW`), sippy/rtpproxy#216
- ADR-SBC-0003 (media anchoring)
