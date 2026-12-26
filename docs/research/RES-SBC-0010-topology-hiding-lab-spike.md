---
id: RES-SBC-0010
title: "Topology hiding with topos, topos_htable and uac: lab spike"
kind: research
status: concluded
date: 2026-12-26
owners: [Kevin Adams]
issue: 140
informs: [DES-SBC-0001, ADR-SBC-0018]
environment: {opnsense: 26.7.11p3, os-sbc: 1.0.0_193, kamailio: 6.1.3, rtpproxy: "3.1.1", pbx: "FreePBX 17 (Asterisk 22.12)", phone: "MicroSIP 3.23.11 behind the lab phone NAT (ports kept)"}
artifacts: "deploy/lab/spikes/140/"
related: [FR-SBC-SEC-0004, ADR-SBC-0008, RES-SBC-0009, DES-SBC-0003, RES-SBC-0004]
---

# RES-SBC-0010: Topology hiding with topos, topos_htable and uac

> **In short:** Spike #140 tried the topology-hiding design of
> DES-SBC-0001 section 4.7 on the lab firewall. With the changes below, no
> internal address and no PBX product name reached the WAN in any test,
> and every call worked: trunk calls both ways, remote-phone calls both
> ways, hold, the SBC's own BYEs, and the PBX's qualify OPTIONS.
> - topos can't strip toward the WAN only. Skipping the PBX side left the
>   replies to WAN-started calls unstripped. It strips **both sides**
>   (Kevin, 2026-12-26), so the PBX sees the SBC's Contacts too.
> - `topos_htable` never deletes a record. Three expiry settings decide
>   memory use, how long a call may ring and how long it may last. A call
>   whose record expires can't be ended through the SBC.
> - `uac`'s automatic restore needs `append_fromtag`, which isn't on. The
>   product headers must be replaced on every message, not just in two
>   reply routes. SDP still says `s=Asterisk`.

## Question

ADR-SBC-0018 (Proposed) and DES-SBC-0001 section 4.7 chose `topos` with
`topos_htable` storage toward the WAN only, `uac` host rewrites in From and
To, and `os-sbc` as Server and User-Agent. The module docs left open the
seven `[verify]` items of #140:
1. Do drops in `event_route[topos:msg-outgoing]`/`msg-incoming` on the
   PBX's address leave the LAN untouched while the WAN is stripped?
2. Which host goes in the WAN-side Contact with double Record-Route?
3. How do `dialog_expire` and the htable's `autoexpire` interact for a long
   call?
4. Does the PBX's qualify OPTIONS to a phone lose the PBX's Via and Contact?
5. Do these still work: the SBC's own BYEs (`dlg.end_dlg`), CANCEL,
   re-INVITE and hold, the ACK for a negative reply (#122), calls to
   registered phones, the trunk socket, and the live view's dialog
   variables?
6. Does `uac` restore From/To both ways, within its one-replace limit?
7. Do the phones accept a To without our `alias`/`sbco` parameters?

## Method

- **Lab:** the lab firewall on os-sbc 1.0.0_193 (Kamailio 6.1.3, which
  already has `topos.so`, `topos_htable.so` and `uac.so`), the lab FreePBX
  and SIP host (DES-SBC-0002), and MicroSIP on Kevin's PC behind the SIP
  host's phone NAT.
- **Config:** the rendered `kamailio.cfg` with
  `deploy/lab/spikes/140/kamailio-spike140.patch`. Kamailio was restarted
  with its rc script, as in RES-SBC-0009. Run 1 dropped topos on the PBX
  side as designed. Run 2 and later strip both sides. Runs 3 to 6 changed
  only the expiry settings.
- **Runs:**
  - trunk calls with `carrier_sim.py`: an outbound call placed by Asterisk
    and an inbound call to 7000, each with a re-INVITE (runs 1 and 2);
  - one call ended with `dlg.end_dlg` while the topos tables, `dlg.list`
    and the live view were read;
  - expiry: calls of 140 s with a re-INVITE at 70 s, and an outbound call
    that rang for 70 s before the answer, under short timers (runs 3 to 6);
  - with Kevin at MicroSIP: `*43` with hold and resume, the PBX calling the
    phone, `*43` hung up by Asterisk, and `*43` ended with `dlg.end_dlg`.
- **Evidence:** tcpdump on the SIP host's WAN interface and on the
  firewall's WAN and LAN interfaces; the patch's `spike140` log lines;
  `htable.dump topos_dialog`; `dlg.list`; Asterisk's channel count; the
  live view's relay session count; the Kamailio 6.1 source of
  `topos_htable` and `topos` (read through a research agent).
- **Restore:** `configctl template reload OPNsense/SBC`, then
  `configctl sbc restart`. The config was checked against the backup with
  `diff` (no output), on 1.0.0_193.

## Findings

**Direction (F-2, F-9).** With `drop` for messages to and from the PBX,
the inbound call's 200 OK reached the carrier unchanged. It still carried
`Record-Route: <sip:192.168.202.1:5062;...>` and
`Contact: <sip:192.168.202.20:5062>`. The log shows that topos ran its
strip step for that reply but had no record to strip with. topos makes its
record when a request is sent, and the INVITE to the PBX had been skipped.
So "toward the WAN only" works only for requests the PBX starts. With topos
on both sides, every trunk and phone call passed and the WAN captures held
no internal address. The PBX now sees Contacts such as
`sip:atpsh-...@192.168.202.1` instead of the carrier's or the phone's.
Carrier calls still reached the PBX's carrier context through port 5062,
and all in-dialog requests came back through those Contacts. Kevin chose
both sides (F-9).

**Contact host (F-14).** With double Record-Route, topos used each side's
own half. WAN side: `sip:btpsh-...@198.51.100.1:5060`. LAN side:
`sip:atpsh-...@192.168.202.1`. `contact_host` isn't needed in the lab.
The lab has no double NAT, though: its advertised address equals its WAN
address. The double-NAT case (`SBC_EXT_ADV` differing from `SBC_EXT_IP`)
is untested. CI's stand-in can cover it with `listen ... advertise`.

**From/To (F-1, F-10, F-11).** `uac`'s `restore_mode` `auto` needs
`modparam("rr", "append_fromtag", 1)`. It isn't set in the rendered
config, although DES-SBC-0001 4.7 said it was (F-1). With it on:
- The qualify OPTIONS's From `sip:1001@192.168.70.41`, which is FreePBX's
  management address, left as `sip:1001@198.51.100.1`.
- Its To `sip:1001@192.168.202.1;alias=...;sbco=...;ob` left as
  `sip:1001@198.51.100.1;ob`. MicroSIP answered 200, and it also took an
  INVITE with that To (F-10).
- On the phone's BYE, the PBX got its original From and To hosts back, the
  account domain (F-11).
- No request called `uac_replace_from`/`_to` twice: the spike's route
  runs once per initial request from the PBX, and retransmissions stop at
  `t_check_trans()`.

The Poly phone wasn't available, so only MicroSIP was tried.

**Qualify OPTIONS (F-4, F-10).** The PBX's OPTIONS and NOTIFY to MicroSIP
carried only the SBC's Via and a topos Contact. topos needs
`record_route()` for them, so the spike calls it for every initial request
except REGISTER.

**Calls (F-11, F-12, F-13).**
- **#122:** `*43` got one 401 and one ACK, and the 401 was not
  retransmitted.
- **Hold:** the hold and resume re-INVITEs (`sendonly`, then `sendrecv`)
  and MicroSIP's UPDATEs passed, and the echo came back after hold.
- **PBX to phone:** the PBX's call to the phone was answered, and the
  phone's BYE went to the topos Contact and reached the PBX.
- **PBX hangs up:** when Asterisk hung up a `*43` call, its BYE went to
  MicroSIP's NAT address, and MicroSIP hung up.
- **`dlg.end_dlg`:** it ended a `*43` call on both sides, because the
  stored Contact still held the phone's alias (`...;alias=198.51.100.16~62640~1`,
  F-12). It also ended a carrier call on both sides.
- **Live view:** it showed the calls with their direction and trunk while
  they were up. No relay session was left after any call that ended
  normally.
- **CANCEL:** Asterisk's CANCEL of a ringing outbound call reached the
  carrier (F-13). The simulator doesn't answer CANCEL, so the 487 path
  wasn't seen.

**Product headers (F-3, F-4).** The SDP session line `s=Asterisk` reached
the WAN. rtpproxy rewrites `o=` and `c=` but not `s=` (F-3). The PBX's
Server and User-Agent appear on replies to every method and on its
in-dialog requests. Replacing them only in `MANAGE_REPLY` (INVITE, UPDATE)
and `REG_REPLY` would miss BYE, OPTIONS, NOTIFY and others. The spike
replaces them in `reply_route` and for every request from the LAN, and no
`FPBX` string reached the WAN (F-4).

**Expiry (F-5 to F-8).** The source confirms what the tables showed:
- `topos_htable` never deletes a record, and its clean functions do
  nothing. Records leave only by expiry.
- A record gets `dialog_expire` when it is made. When a call is answered,
  topos saves the record again without an expiry, so the table's
  `autoexpire` applies from then on.

That leads to the four findings:
- **F-5, qualify records pile up:** each relayed out-of-dialog request gets
  a full dialog record. topos skips only the SBC's own OPTIONS. With
  `dialog_expire` at 25200 the table held 18 qualify records after 18
  minutes, each kept for 7 hours, about one per phone per qualify. With
  `dialog_expire` at 60 or 180 it held about one.
- **F-6, the SBC's own BYEs keep records:** a BYE that topos relays cuts the
  call's record to `branch_expire`. A BYE the SBC sends itself
  (`dlg.end_dlg`) doesn't, so the record stays until `autoexpire`. That
  only happens before a stop, which empties the tables anyway.
- **F-7, call length follows the table:** an answered call lasts as long as
  the dialog table's `autoexpire`, not `dialog_expire`. With
  `dialog_expire` at 60 a call's re-INVITE at 70 s and BYE at 140 s passed.
  With `autoexpire` at 60 the re-INVITE at 70 s got
  `404 Not here`: `loose_route()` fails without the record. The PBX's leg
  then stayed up with its relay session until it was hung up by hand.
  Kevin spotted the session in the live view.
- **F-8, ringing needs both expiries:** `branch_expire` and `dialog_expire`
  must both outlast ringing. With `branch_expire` at 30, the 200 OK after
  70 s of ringing was dropped with
  `tps_prepare_msg(): mandatory headers missing - via1`, and Asterisk never
  ACKed it. tm cancels an unanswered INVITE after `fr_inv_timeout`, 120 s.
  With both at 180, the call rang 70 s, was answered, re-INVITEd and ended
  cleanly.

## What changes

- **ADR-SBC-0018:**
  - decision 1 becomes topos on both sides (F-2, F-9);
  - decision 2 names `append_fromtag` (F-1);
  - decision 3 covers every request from the PBX and every reply from it
    (F-4);
  - the consequences add what the PBX now sees and the expiry rules
    (F-5 to F-8).
- **DES-SBC-0001 section 4.7:** the same changes, plus:
  - `record_route()` for every initial request but REGISTER;
  - the expiry settings: `branch_expire` 180, `dialog_expire` 180, and
    the dialog table's `autoexpire` 25200, more than dialog's
    `default_timeout` of 21600;
  - the resolved `[verify]` items, with the double-NAT Contact left for CI
    (F-14).
- **Still open, for Kevin:** `s=Asterisk` in SDP (F-3). Rewriting it
  needs an SDP change in the script (`textops` `subst_body` on the `s=`
  line). Until then it is listed in the roadmap's parking lot.
  Kevin decided on 2026-12-26 to rewrite it to `s=-` in #104
  (ADR-SBC-0018 decision 4).
- **Tests:** CI's I-SEC-2 gets a stand-in PBX qualify OPTIONS, a call
  ended by the PBX, and a double-NAT advertise address. The lab repeat of
  the #104 capture runs on the built package.

## Machine-readable

```yaml
findings:
  - id: F-1
    claim: "rr's From tag (append_fromtag) is already on, as uac restore_mode auto needs"
    result: refuted
    note: "not set in the rendered config; DES-SBC-0001 4.7 said it was"
    affects: [DES-SBC-0001, ADR-SBC-0018]
  - id: F-2
    claim: "Dropping topos events for messages to and from the PBX strips the WAN side and leaves the LAN untouched"
    result: refuted
    note: "replies to WAN-started requests are not stripped: topos records on the request sent, which the drop skipped; RR 192.168.202.1:5062 and Contact 192.168.202.20:5062 reached the carrier"
    affects: [DES-SBC-0001, ADR-SBC-0018]
  - id: F-3
    claim: "Nothing in the SDP names the PBX"
    result: refuted
    note: "s=Asterisk reaches the WAN; rtpproxy rewrites o= and c= only"
    affects: [DES-SBC-0001]
  - id: F-4
    claim: "Replacing Server in MANAGE_REPLY and REG_REPLY hides the PBX product"
    result: refuted
    note: "replies to BYE, OPTIONS, NOTIFY and the PBX's in-dialog requests carry it too; reply_route plus every LAN request works"
    affects: [DES-SBC-0001, ADR-SBC-0018]
  - id: F-5
    claim: "Records of out-of-dialog requests leave topos_htable after branch_expire"
    result: refuted
    note: "a relayed OPTIONS/NOTIFY gets a dialog record with dialog_expire; topos_htable never deletes; 18 records after 18 min at 25200, about 1 at 60 or 180"
    affects: [DES-SBC-0001]
  - id: F-6
    claim: "A BYE the SBC sends itself shortens the call's topos record"
    result: refuted
    note: "only relayed BYEs do; harmless, dlg.end_dlg runs before a stop, which empties the tables"
    affects: []
  - id: F-7
    claim: "dialog_expire bounds how long an answered call can last"
    result: refuted
    note: "the dialog table's autoexpire does; with it at 60 a re-INVITE at 70 s got 404 and the PBX leg and its relay session stayed up"
    affects: [DES-SBC-0001, ADR-SBC-0018]
  - id: F-8
    claim: "A call may ring longer than branch_expire"
    result: refuted
    note: "with branch_expire 30 the 200 OK after 70 s was dropped (tps_prepare_msg: via1 missing); both expiries must outlast fr_inv_timeout (120 s); 180 passed"
    affects: [DES-SBC-0001]
  - id: F-9
    claim: "topos on both sides keeps trunk and phone calls working with a clean WAN"
    result: confirmed
    note: "inbound and outbound trunk calls with re-INVITE, phone calls both ways; PBX sees atpsh/btpsh Contacts at 192.168.202.1; trunk port 5062 still matched. Kevin chose this 2026-12-26"
    affects: [DES-SBC-0001, ADR-SBC-0018]
  - id: F-10
    claim: "The PBX's qualify OPTIONS and NOTIFY to a phone lose the PBX's Via, Contact and private From/To hosts, and the phone accepts a To without alias/sbco"
    result: confirmed
    note: "MicroSIP 3.23.11 only; the Poly was not available"
    affects: [DES-SBC-0001]
  - id: F-11
    claim: "uac restores the original From/To hosts toward the PBX, and #122, hold and PBX-to-phone calls keep working"
    result: confirmed
    note: "one 401 and one ACK on *43; sendonly/sendrecv re-INVITEs and UPDATEs passed; the phone's BYE reached the PBX with the account domain restored"
    affects: [DES-SBC-0001]
  - id: F-12
    claim: "BYEs from the PBX and from dlg.end_dlg reach a phone behind NAT with topos on"
    result: confirmed
    note: "the stored Contact keeps ;alias=; MicroSIP hung up both times; 0 dialogs, 0 relay sessions"
    affects: [DES-SBC-0001]
  - id: F-13
    claim: "A CANCEL from the PBX reaches the carrier with topos on"
    result: confirmed
    note: "the simulator does not answer CANCEL, so the 487 path was not seen"
    affects: []
  - id: F-14
    claim: "topos puts the SBC's own address of each side in the Contact with double Record-Route"
    result: confirmed
    note: "WAN btpsh@198.51.100.1:5060, LAN atpsh@192.168.202.1; untested with an advertised address that differs from the WAN address (no double NAT in the lab)"
    affects: [DES-SBC-0001]
```
