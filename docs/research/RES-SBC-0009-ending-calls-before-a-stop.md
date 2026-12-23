---
id: RES-SBC-0009
title: "Ending calls before the SBC stops: BYEs Kamailio sends itself, phones behind NAT, ringing calls"
kind: research
status: concluded
date: 2026-12-23
owners: [Kevin Adams]
issue: 125
informs: [DES-SBC-0001]
environment: {opnsense: 26.7.11p3, os-sbc: 1.0.0_168, kamailio: 6.1.3, rtpproxy: "3.1.1", pbx: "FreePBX 17", phone: "MicroSIP behind the lab phone NAT (ports kept)"}
artifacts: "deploy/lab/spikes/125/"
related: [DES-SBC-0001, ADR-SBC-0016, FR-SBC-SVC-0003, RES-SBC-0002, RES-SBC-0004]
---

# RES-SBC-0009: Ending calls before the SBC stops

> **In short:** #120 decided that `sbc.sh stop` ends every call cleanly
> before Kamailio stops, so a restart no longer leaves phones and the PBX
> in a silent call. Spike #125 checked how, on the lab firewall:
> - `dlg.end_dlg` ends an answered call with a BYE to both sides, but it
>   only reaches a phone behind NAT if the call record stored the phone's
>   Contact with our `alias=` parameter. Today the SBC adds the alias just
>   after the record is made, so the phone's BYE is lost. Adding it just
>   before fixes it.
> - Calls from the PBX to a phone, and carrier calls, already work.
> - A ringing call can't be ended with `dlg.end_dlg`; `tm.cancel` with the
>   Call-ID and the CSeq number cancels it, and the phone's 487 reaches the
>   PBX.

## Question

#120 found that **Restart now** silences a call instead of ending it: the
restart throws away Kamailio's calls and rtpproxy's relay sessions and
tells neither side. Kevin chose option 2 on 2026-12-23: `sbc.sh stop`
ends every call cleanly first, so every stop and restart path behaves the
same. A first lab try with `dlg.end_dlg` reached the PBX but not the phone.
Spike #125 asked:
1. What can `event_route[tm:local-request]` see and change for a BYE the
   dialog module sends itself?
2. How can that BYE reach a phone behind NAT?
3. Do carrier calls need anything?
4. What happens to the relay session?
5. What ends a ringing call?
6. How long do the replies take?

## Method

- **Lab:** the lab firewall on os-sbc 1.0.0_168 (Kamailio 6.1.3), the lab
  FreePBX and SIP host (DES-SBC-0002), and MicroSIP on Kevin's PC behind
  the SIP host's phone NAT, which keeps ports.
- **Config:** the rendered `kamailio.cfg` was hand-edited with
  `kamailio-spike125.patch` and Kamailio restarted with its rc script. The
  patch logs, per call, the phone's real address and, in a new
  `event_route[tm:local-request]`, every request Kamailio sends itself. Run
  2 also moves `set_contact_alias()` before `route(DLG_START)`.
- **Runs:**
  - 1 and 2: MicroSIP dials `*43`, `end_call.sh` ends the answered call
    with `dlg.end_dlg`.
  - 3: the PBX rings MicroSIP (`asterisk -rx "channel originate PJSIP/1001
    application Echo"`), Kevin answers, `end_call.sh` ends it.
  - 4: `carrier_sim.py carrier-call` calls 7000 through the trunk,
    `end_call.sh` ends it.
  - 5 and 6: the PBX rings MicroSIP, nobody answers, `end_call.sh 2` and
    then `cancel_call.sh` try to end the ringing call.
  - 7: `carrier_sim.py` calls 5551000, which the PBX sends to MicroSIP;
    Kevin answers, and `end_all.sh` ends every call the SBC holds, as the
    stop helper would.
- **Evidence:** `tcpdump` on the WAN, LAN and management interfaces, the
  `spike125` log lines, `dlg.list`, rtpproxy's session count, and
  Asterisk's channel count. The LAN capture never showed packets to the
  PBX's trunk port 5062, even with a `udp` filter; Asterisk's
  `pjsip set logger on` shows that leg instead.
- **Restore:** `configctl template reload OPNsense/SBC`, then
  `configctl sbc restart`. A restart alone doesn't render the template, so
  the spike config ran on for a minute after the first restore attempt.

## Findings

**Answered calls.** `dlg.end_dlg <h_entry> <h_id>` sends a BYE to each
side and removes the call. The dialog module picks the BYE's destination
before `tm:local-request` runs: setting `$du` there is accepted and
ignored (F-1), as tm's `uac.c` shows. What it does honour is our `alias=`
parameter: when a leg has no route set, it restores the address in the
stored Contact's alias (`uri_restore_rcv_alias` in `dlg_req_within.c`,
F-2). For calls from a phone, `route[FROM_WAN]` calls `set_contact_alias()`
after `route(DLG_START)`, so the record holds the phone's bare private
Contact and the BYE goes nowhere useful (F-3). With the call moved before
`route(DLG_START)`, the record holds `...;alias=198.51.100.16~52859~1`,
the BYE leaves on the WAN to the NAT address, the phone answers 200 OK and
MicroSIP hangs up by itself (F-4). Calls from the PBX to a phone already
store the alias, because `onreply_route[MANAGE_REPLY]` adds it before the
dialog module stores the answer's Contact (F-5). Carrier calls need
nothing: the carrier and the PBX's trunk port both got a BYE and answered
it (F-6). A carrier call the PBX passes to a phone is two calls through
the SBC, and ending both at once sent four BYEs, all answered within 5 ms;
MicroSIP hung up (F-13).

**Relay sessions.** A BYE Kamailio sends itself doesn't pass through
`route[MEDIA]`, so the relay session stays until rtpproxy's idle timeout,
and longer while a phone that missed its BYE keeps sending audio.
`unforce_rtp_proxy()` in `tm:local-request` removes it: 1 session before,
0 after, in every run (F-7). `$dlg_var` values can be read there (F-8).

**Ringing calls.** `dlg.end_dlg` on a ringing call sends nothing and logs
`send_bye(): terminating non-confirmed dialog not possible, transaction
not longer available.` (F-9). `tm.cancel` finds the proxied INVITE by its
Call-ID and CSeq number and cancels its branches: CANCEL to the phone at
its NAT address, the phone's 200 and 487, and the 487 passed on to the PBX,
all within 13 ms (F-10). The CSeq must be the number alone, and a string:
with `kamcmd`, `s:<number>`; `"<number> INVITE"` matches nothing. Over
JSON-RPC, strings stay strings.

**Other observations.** Every BYE was answered within 2 ms (F-11). An
INVITE the PBX challenges leaves a call record in state 5 for a few
seconds, so a helper must act only on states 1 to 4 (F-12).

## What changes

- **DES-SBC-0001 section 2.2** (new, #120) describes ending calls before a
  stop:
  - `route[FROM_WAN]`: `set_contact_alias()` before `route(DLG_START)` for
    phones (F-3, F-4).
  - `event_route[tm:local-request]`: `unforce_rtp_proxy()` for a BYE
    Kamailio sends itself (F-7).
  - A helper run by `sbc.sh stop` while Kamailio runs: `dlg.end_dlg` for
    answered calls, `tm.cancel` for ringing ones (F-9, F-10), then a short
    wait for the calls to clear (F-11).
- **Tests:** a unit test of the helper against recorded `dlg.list`
  replies, and a lab test (I-SVC-6) that repeats runs 2 to 6 on the built
  package.

## Machine-readable

```yaml
findings:
  - id: F-1
    claim: "Setting $du in event_route[tm:local-request] changes where a BYE the dialog module sends goes"
    result: refuted
    note: "accepted and ignored; tm fixes the next hop before running the route (tm uac.c)"
    affects: [DES-SBC-0001]
  - id: F-2
    claim: "A BYE the dialog module sends follows the alias= parameter of the stored Contact when the leg has no route set"
    result: confirmed
    note: "uri_restore_rcv_alias in dlg_req_within.c"
    affects: [DES-SBC-0001]
  - id: F-3
    claim: "For calls from a phone, os-sbc 1.0.0_168 stores the phone's Contact without the alias"
    result: confirmed
    note: "set_contact_alias() runs after route(DLG_START); the BYE to the phone is lost"
    affects: [DES-SBC-0001, FR-SBC-SVC-0003]
  - id: F-4
    claim: "With set_contact_alias() before route(DLG_START), dlg.end_dlg reaches a phone behind NAT and it hangs up"
    result: confirmed
    note: "BYE on the WAN to 198.51.100.16:52859, 200 OK, MicroSIP hung up"
    affects: [DES-SBC-0001, FR-SBC-SVC-0003]
  - id: F-5
    claim: "Calls from the PBX to a phone already store the phone's Contact with the alias"
    result: confirmed
    note: "onreply_route[MANAGE_REPLY] adds it before the dialog module stores the answer's Contact"
    affects: [DES-SBC-0001]
  - id: F-6
    claim: "dlg.end_dlg ends a carrier call on both sides without changes"
    result: confirmed
    note: "carrier_sim answered 200 OK; Asterisk's SIP logger shows the BYE received from 192.168.202.1:5062; 0 channels"
    affects: [DES-SBC-0001]
  - id: F-7
    claim: "unforce_rtp_proxy() in event_route[tm:local-request] removes the relay session of a call Kamailio ends itself"
    result: confirmed
    note: "without it the session stays until rtpproxy's idle timeout"
    affects: [DES-SBC-0001]
  - id: F-8
    claim: "$dlg_var values can be read in event_route[tm:local-request] for a BYE the dialog module sends"
    result: confirmed
    affects: []
  - id: F-9
    claim: "dlg.end_dlg ends a ringing call"
    result: refuted
    note: "nothing sent; logs 'terminating non-confirmed dialog not possible, transaction not longer available'"
    affects: [DES-SBC-0001]
  - id: F-10
    claim: "tm.cancel with the Call-ID and the CSeq number as a string cancels a proxied ringing INVITE"
    result: confirmed
    note: "CANCEL to the phone's NAT address, 200 and 487 from the phone, 487 to the PBX, within 13 ms; '<n> INVITE' matches nothing; kamcmd needs s:<n>"
    affects: [DES-SBC-0001]
  - id: F-11
    claim: "BYE replies arrive quickly enough for a short wait in sbc.sh stop"
    result: confirmed
    note: "every BYE answered within 2 ms in the lab"
    affects: [DES-SBC-0001]
  - id: F-12
    claim: "dlg.list holds only live calls"
    result: refuted
    note: "a challenged INVITE leaves a state-5 record for a few seconds; act on states 1 to 4 only"
    affects: [DES-SBC-0001]
  - id: F-13
    claim: "A carrier call the PBX passes to a phone ends cleanly when the SBC ends both of its calls"
    result: confirmed
    note: "4 BYEs (carrier, PBX twice, phone), all 200 OK within 5 ms; MicroSIP hung up; done with the packaged 1.0.0_168 config, which needs no change for these two directions"
    affects: [DES-SBC-0001, FR-SBC-SVC-0003]
```
