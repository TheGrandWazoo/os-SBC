---
id: ADR-SBC-0024
title: "Ping each carrier trunk with dispatcher, alert on a state change, and gate the PBX's qualify only when asked"
kind: adr
status: accepted
date: 2027-01-02
deciders: [Kevin Adams]
supersedes: []
related: [FR-SBC-TRK-0001, FR-SBC-TRK-0002, FR-SBC-TRK-0003, FR-SBC-TRK-0004, RES-SBC-0001, RES-SBC-0011, RES-SBC-0014, ADR-SBC-0018, ADR-SBC-0021, ADR-SBC-0022, ADR-SBC-0023, DES-SBC-0001, DES-SBC-0003, DES-SBC-0004, RB-SBC-0004, RB-SBC-0005]
---

# ADR-SBC-0024: Ping each carrier trunk with dispatcher, alert on a state change, and gate the PBX's qualify only when asked

> **In short:** Kamailio's `dispatcher` module sends OPTIONS to each enabled
> trunk on a timer. A trunk is up while the carrier sends any real reply,
> and down after a timeout, a send failure or a 5xx. The SBC logs an ALERT
> when a trunk goes down or comes back, and the live view shows each
> trunk's state. A per-trunk **Probe** switch turns pinging off for carriers
> that ignore OPTIONS. An opt-in setting ties the SBC's answer to the PBX's
> qualify to trunk health; it is off by default. Calls are never refused
> because a trunk looks down.

## Context

Since #187 the SBC answers the PBX's qualify OPTIONS itself
(RES-SBC-0014). Forwarding them let a carrier that ignores OPTIONS stop
every outbound call, but the PBX now has no way to learn that a carrier is
down. The SBC has no carrier health check of its own (RES-SBC-0011 F-16),
so a dead carrier shows up only as failed calls, reported by users.

Forces on the decision:

- **Any carrier** (NFR-SBC-0009). Some carriers ignore OPTIONS or
  rate-limit them, and so does the lab's carrier simulator. Many answer an
  OPTIONS from an address they don't know with 403, 404 or 405.
- **What counts as a reply.** Kamailio's transaction layer makes its own
  408 when a ping times out, and its own failure reply (500, "Sending
  keepalive failed") when the ping can't be sent. `dispatcher` doesn't tell
  these from a carrier's reply: listing `class=4` or `code=408` in
  `ds_ping_reply_codes` would keep a dead carrier up forever, and the
  module's own documentation warns about exactly that.
- **Asterisk counts any reply as reachable** (`qualify_2xx_only=false`,
  RES-SBC-0014 F-2). Only silence marks its contact down, so a 503 from the
  SBC tells it nothing.
- **Emergency calls.** If a carrier only looks down, refusing calls to it
  would block 911 for no reason. RES-SBC-0014 F-5 makes the same point
  about the PBX refusing to dial.
- **Topology hiding** (ADR-SBC-0018). The pings go to the internet, so they
  must carry only the SBC's public identity. `dispatcher`'s default From,
  `sip:dispatcher@localhost`, is not acceptable.

## Decision

**Use Kamailio's `dispatcher` to ping every probed trunk with OPTIONS and
keep its state. Alert when the state changes, show it in the live view, and
let the PBX's qualify follow it only when the admin turns that on.** Kevin
chose points 2, 7 and 8 on 2027-01-02. The rest follows #188 as he decided
it with #187 on 2026-12-31. He accepted the whole ADR on 2027-01-02.

1. **The list.** The template renders a `dispatcher` list file, with no
   database. Each enabled trunk whose Probe switch is on is one destination
   in set 1: its address, port and transport, as `TO_TRUNK` sends calls.
   `ds_probing_mode=1` pings every destination all the time, not only the
   ones already down. A hostname is resolved the way `dispatcher` does by
   default, at start and on a reload.
2. **Up means any reply from the carrier.** A 2xx, 3xx, 4xx or 6xx keeps
   or makes the trunk up, except 408 and 477, which Kamailio can produce
   itself. A 408, 477, any 5xx, or no reply at all counts as a miss. A
   carrier's 503 is a miss as well: the carrier says it can't take calls.
   The module setting lists the accepted codes one by one, with no `class=4`
   (DES-SBC-0001 gives the exact list). CI proves that a trunk that doesn't
   answer goes down over UDP, TCP and TLS.
3. **The pings carry the SBC's public identity.** They leave from the
   external socket of their transport, with From `sip:os-sbc@` plus the
   advertised external address. `setup.sh`'s `#!substdef` fills both in at
   start, like every other use of the SBC's addresses. The User-Agent is
   the fixed `os-sbc`, as on every request. Nothing from the LAN goes out.
4. **TLS trunks use their own TLS profile.** The ping must present the same
   SNI and certificate check as the trunk's calls (ADR-SBC-0021 D-3).
   `dispatcher`'s documentation doesn't say whether a script can set them
   for a ping. If CI shows that it can't, a TLS trunk isn't probed, shows
   "not probed" and logs one line at start saying why. A ping with a weaker
   check than the calls is never sent. **Result (2027-01-02, Kamailio
   6.0.1, local run):** it can't. `event_route[tm:local-request]` runs for
   the pings, but `$xavp(tls)` set there changed nothing: no SNI was sent,
   while the same settings on a relayed request sent it. So TLS trunks are
   never probed (DES-SBC-0001 section 4.8). Probing them is in the ROADMAP
   parking lot.
5. **A Probe switch on each trunk, on by default.** A trunk that isn't
   probed isn't in the list, always counts as up, and shows "not probed".
   This is for carriers that ignore or rate-limit OPTIONS.
6. **Alerts.** `event_route[dispatcher:dst-down]` and `[dispatcher:dst-up]`
   go through the existing `route[ALERT]`, as kinds `trunk-down` and
   `trunk-up`, keyed by trunk, with the trunk's address and the reply or
   timeout in the line. Because of the existing five-minute limit per kind
   and trunk, a trunk that flaps alerts once and logs every other change
   without the word ALERT. The alert reaches email or a syslog server the
   way every other alert does (RB-SBC-0005). Each trunk starts up, as
   `dispatcher` starts its destinations, so a trunk that is down at start
   alerts once the misses add up.
7. **Timing is a setting.** Three General settings with validated ranges:
   ping interval (default 30 s), misses before down (default 3, so about
   90 s to notice), and replies before up (default 1).
8. **Only pings change a trunk's state.** A failed call doesn't mark its
   trunk down (`ds_mark_dst`). That waits for trunk failover, which needs
   calls routed through `dispatcher` anyway, and until then one refused or
   busy call can't flip a trunk's state. Parking lot.
9. **Calls aren't affected.** A call is sent to its trunk whatever that
   trunk's state. Choosing another trunk is the failover feature, out of
   scope here; this ADR only provides the state it will need.
10. **Live view.** `live.py` adds `dispatcher.list` to its fixed list of
    RPCs (DES-SBC-0003 section 2). The trunks view shows each trunk as up,
    down, not probed, or unknown while Kamailio isn't answering.
11. **Opt-in qualify gating.** A setting, off by default, makes the SBC
    answer the PBX's qualify OPTIONS from trunk state. It answers 200 while
    any trunk is up or any trunk isn't probed. While every trunk is down it
    drops the OPTIONS by default, because only silence marks an Asterisk
    contact down, or it replies 503 for a PBX that honours it. With the
    setting off, the SBC always answers 200, as #187 made it.
12. **HA.** The SBC runs on the CARP master only (ADR-SBC-0023). After a
    failover the new master starts with every trunk up and pings from
    there. Trunk state isn't synced.

## Alternatives considered

- **Forward the PBX's OPTIONS to the carrier again.** That is what #187
  removed (RES-SBC-0014 F-1, F-3). It checked one carrier only, and a
  carrier that ignores OPTIONS stopped every outbound call.
- **Kamailio's `keepalive` module.** It is lighter and also pings with
  OPTIONS. `dispatcher` was chosen because the failover feature will route
  calls through it, so the trunk list and its state are built once. It also
  offers the reply-code filter and an RPC that lists each destination's
  state.
- **An outside pinger** (a cron or Monit script with a SIP tool). It would
  be another moving part with its own source address and From, it couldn't
  use the trunk's TLS profile, and Kamailio couldn't use its state for
  qualify gating.
- **Count any reply as up, as Asterisk does.** A timeout would count as a
  reply, so a dead carrier would never go down.
- **Count only 2xx as up.** Strict, but many carriers answer an unknown
  OPTIONS with 403 or 405. They would show down, and admins would have to
  turn Probe off for carriers that are actually working.
- **Refuse calls to a trunk that is down.** It would block emergency calls
  whenever a carrier only looks down, and it is failover's job to choose
  another trunk.
- **Gate the PBX's qualify by default.** While every trunk is down, the PBX
  would refuse to dial anything, 911 included, even though a call attempt
  might still have worked. It stays opt-in, with that warning in the
  runbook.

## Consequences

- Admins learn that a carrier is down from an alert, within about 90 s by
  default, instead of from users.
- Every probed trunk gets one OPTIONS per interval from the SBC's public
  address. That is tiny, but a carrier that rate-limits OPTIONS needs Probe
  turned off.
- The lab's carrier simulator ignores OPTIONS, so its trunk runs with Probe
  off, or the simulator learns to answer for the CI tests.
- With gating on and every trunk down, the PBX refuses every outbound call,
  emergency calls included. That is why gating is off by default, and the
  setting's help text and RB-SBC-0004 say so.
- New settings: a Probe switch per trunk, the three timing settings, and
  the gating switch and its mode. A migration adds them with their
  defaults, Probe on.
- New work: the template (module, list file, event routes, the reply
  codes, the gated qualify), `live.py` and the trunks view, model, form and
  migration, and unit and CI tests. Docs: DES-SBC-0001, DES-SBC-0003,
  RB-SBC-0004, troubleshooting, the test plan, the threat model (outbound
  pings) and the ROADMAP. Also a new requirement, FR-SBC-TRK-0004, in
  PRD-SBC-0001.
- Later work: failover (`ds_select_dst`), marking a trunk down from
  failed calls (`ds_mark_dst`), and probing TLS trunks.

## References

- #188 (this), #187 (the SBC answers the PBX's qualify), #108 (HA).
- RES-SBC-0014, RES-SBC-0011 F-16, RES-SBC-0001 ("False trunk status").
- Kamailio 6.1 `dispatcher` module: `ds_ping_reply_codes` (and the note on
  the 408 Kamailio makes itself), `ds_probing_mode`,
  `ds_probing_threshold`, `ds_inactive_threshold`, `ds_ping_from`, list
  file attributes (`socket`, `ping_from`), the
  `dispatcher:dst-down`/`dst-up` event routes, and the `dispatcher.list`
  RPC. Source: `src/modules/dispatcher/dispatch.c`,
  `ds_options_callback`.
