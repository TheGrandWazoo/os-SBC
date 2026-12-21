---
id: RES-SBC-0002
title: "Contact rewriting instead of Path, verified in the lab (spike #44)"
kind: research
status: concluded
date: 2026-12-21
owners: [Kevin Adams]
issue: 44
informs: [ADR-SBC-0008, DES-SBC-0001]
environment:
  opnsense: 26.7.11p3
  os-sbc: 1.0.0_54
  kamailio: 6.1.3_1
  freepbx: "17.0.35"
  asterisk: "22.12.0"
  sipp: "3.6.1"
artifacts: deploy/lab/spikes/44/
related: [RES-SBC-0001, DES-SBC-0002, FR-SBC-REG-0001, FR-SBC-REG-0002]
---

# RES-SBC-0002: Contact rewriting instead of Path, verified in the lab (spike #44)

> **In short:** We tested option C from ADR-SBC-0008. The SBC rewrites a
> phone's Contact so the PBX stores an address on the SBC, and Path is not
> used at all. Everything the PBX sends to the phone now goes through the
> SBC: qualify OPTIONS, calls, and requests inside a call. The phone gets its
> own Contact back in the 200 OK, and two phones on one extension stay
> distinct. The PBX needs no Path support. It must still store the Contact as
> given (`rewrite_contact=no` on Asterisk).

## Question

RES-SBC-0001 (F-9) showed that Asterisk sends qualify OPTIONS straight to
the stored Contact and ignores the Path. Kevin chose option C:
- rewrite the Contact to point at the SBC;
- carry the phone's real address in an `alias` parameter;
- drop Path.

The ADR listed four things the lab had to confirm first:
1. The PBX stores the rewritten Contact and sends qualify OPTIONS to the SBC.
2. Calls and in-dialog requests reach the phone through `handle_ruri_alias()`.
3. The phone gets its original Contact back in the 200 OK.
4. Two contacts for the same extension both work.

The aim behind option C is that the SBC works with any PBX and carrier,
without relying on optional SIP extensions such as Path.

## Method

**Lab and phones.** The lab is the same as for RES-SBC-0001. The
spike-#9 trunk and dialplan files stayed on FreePBX.

The remote phones registered with private Contacts, the way phones behind NAT
do:
- `sip:1001@10.0.0.5:5070;line=spk44`, from 198.51.100.11;
- `sip:1001@10.0.0.6:5070;line=spk44`, from 198.51.100.12.

They also carried `;expires=600`, so the test shows whether URI and header
parameters survive the rewrite.

**What the spike config does to a REGISTER.** It rewrites each Contact to
`<sip:1001@SBC_LAN:5060;alias=SRC_IP~SRC_PORT~1;sbco=HOST~PORT;line=spk44>;expires=600`:
- `alias` is the source of the REGISTER, in nathelper's format;
- `sbco` is the host and port the phone put in its own Contact.

**What it does on the way back.**
- In the 200 OK, it turns every Contact back into the phone's original.
- For requests from the PBX that carry an `alias`:
  1. `handle_ruri_alias()` sends them to the alias address;
  2. the request URI is set back to the phone's own Contact, using `sbco`.
- Replies from remote phones get `set_contact_alias()`, so requests inside a
  call come back through the SBC as well.

**FreePBX for 1001:**
- `support_path=no`;
- `qualify_frequency=15`, later 0 for the call test;
- `max_contacts=2`, `remove_existing=no`;
- the endpoint keeps `rewrite_contact=no` from spike #9.

**Test phones:**
- SIPp answered calls on .11.
- A small Python stub on .12 answered OPTIONS with 200 and INVITE with 486.
  SIPp's `-aa` does not send its automatic 200 for OPTIONS before a call is
  up.

Packet captures ran on the PBX's LAN side and the SIP host's WAN side, and
the Kamailio log was kept. The config, scenarios and steps to rerun are in
`deploy/lab/spikes/44/README.md`.

## Findings

**All four checks passed.**
- **Check 1 (qualify).** Asterisk stored two distinct contacts, both
  pointing at the SBC, `sip:1001@192.168.202.1:5060;alias=198.51.100.1x~5070~1;...`.
  Its qualify OPTIONS went to the SBC. The SBC delivered them to the phone's
  real address, with the phone's own Contact as the request URI
  (`OPTIONS sip:1001@10.0.0.6:5070;line=spk44`). The reply came back the
  same way, and Asterisk marked the contact **Avail, RTT 1.8 ms**.
- **Check 2 (calls).** A carrier call to 1001 reached the phone with
  `INVITE sip:1001@10.0.0.5:5070;line=spk44`. 180 and 200 came back, and
  the ACK and BYE inside the call reached the phone through the SBC
  (`TO_PHONE BYE ... du=sip:198.51.100.11:5070`). The carrier leg completed
  normally.
- **Check 3 (200 OK).** The 200 OK to the phone listed
  `<sip:1001@10.0.0.5:5070;line=spk44>;expires=595` and
  `<sip:1001@10.0.0.6:5070;line=spk44>;expires=599`: the phone's own
  Contacts, with all parameters kept. SIPp doesn't check this, so whether
  real phones accept it is still to be tested on real hardware.
- **Check 4 (two contacts).** The two contacts stayed distinct, each with its
  own alias. Both rang when the dialplan used `PJSIP_DIAL_CONTACTS(1001)`.
  The stub answered 486, SIPp answered 200, and Asterisk kept the 200.

**PBX requirements, and what to tell PBX admins:**
- **No Path support is needed.** `support_path=no` throughout. So no
  `Supported: path` header and no 420 problem.
- **The PBX must store the Contact as given.** On Asterisk that is
  `rewrite_contact=no` for phones behind the SBC. Any PBX with a "NAT:
  rewrite contact to source" option needs it off for these phones, because
  NAT handling is now the SBC's job.
- **`Dial(PJSIP/1001)` rings only one contact.** Ringing them all needs
  `PJSIP_DIAL_CONTACTS()`. FreePBX's own extension dialplan already uses
  it.
- **A NAT port change counts as a new contact.** The alias holds the source
  port, so a new port gives a new contact URI. A re-REGISTER from the same
  address and port updated the existing contact. One from a new port, with
  `max_contacts=2` already used and `remove_existing=no`, was refused with
  **403**. FreePBX's defaults (`max_contacts=1`, `remove_existing=yes`)
  replace the old contact instead. Extensions with several devices need
  `remove_existing=yes`.

**Kamailio details:**
- `reparse_on_dns_failover` is a `tm` module parameter
  (`modparam("tm", "reparse_on_dns_failover", 0)`), not a core one. Setting
  it removes the multihomed warning.
- Handled `$(ct{tobody.uri}{uri.params})` without the leading `;` and
  `{tobody.params}` likewise (seen in the log).

**Topology still leaks** (DES-SBC-0001 open item 9):
- The qualify OPTIONS reaching the phone show the SBC's LAN address and the
  `alias`/`sbco` parameters in the To header, and the PBX's management
  address in From.
- The carrier saw the PBX's own address in the request URI of the ACK and
  BYE (`sip:192.168.202.20:5062`).

**Not covered by the spike:**
- REGISTERs with several Contacts in one message;
- Contacts without a port;
- IPv6;
- TCP/TLS (the alias proto is fixed at 1).

The production code has to handle all of these.

## What changes

- **ADR-SBC-0008:**
  - the Decision changes to Contact rewriting with no Path (option C);
  - accepted 2026-12-21.
- **DES-SBC-0001:**
  - sections 4.2, 4.3, 4.5, 6 and 9 describe the rewrite and alias handling
    in place of Path;
  - open item 8 decided;
  - item 11 corrected to the `tm` parameter.
- **PRD:** FR-SBC-REG-0001 no longer says "using Path".

## Machine-readable

```yaml
findings:
  - id: F-1
    claim: "The PBX stores a Contact rewritten to the SBC, and its qualify OPTIONS reach the phone through the SBC"
    result: confirmed
    affects: [ADR-SBC-0008, DES-SBC-0001, FR-SBC-REG-0002]
  - id: F-2
    claim: "Calls and in-dialog ACK/BYE from the PBX reach the phone through handle_ruri_alias(), with the phone's own Contact as R-URI"
    result: confirmed
    affects: [ADR-SBC-0008, DES-SBC-0001, FR-SBC-REG-0002]
  - id: F-3
    claim: "The 200 OK to the phone carries its original Contacts, parameters included"
    result: confirmed
    affects: [ADR-SBC-0008, DES-SBC-0001]
  - id: F-4
    claim: "Real phones accept the restored Contact and do not re-register"
    result: untested
    reason: "SIPp does not check the 200 OK Contact; needs real phones (integration tests with hardware)"
    affects: [FR-SBC-REG-0001]
  - id: F-5
    claim: "Two contacts on one extension stay distinct and both ring"
    result: confirmed
    affects: [ADR-SBC-0008, FR-SBC-REG-0001]
  - id: F-6
    claim: "The PBX needs no Path support (support_path=no)"
    result: confirmed
    affects: [ADR-SBC-0008, FR-SBC-REG-0001]
  - id: F-7
    claim: "Dial(PJSIP/ext) rings every contact of the AoR"
    result: refuted
    affects: [DES-SBC-0001]
  - id: F-8
    claim: "A NAT port change is a new contact; with max_contacts reached and remove_existing=no the PBX refuses it with 403"
    result: new
    affects: [ADR-SBC-0008, DES-SBC-0001]
  - id: F-9
    claim: "reparse_on_dns_failover is a core parameter"
    result: refuted
    affects: [DES-SBC-0001]
  - id: F-10
    claim: "Topology still leaks to the WAN side without topology hiding (SBC LAN address, alias params, PBX addresses)"
    result: confirmed
    affects: [DES-SBC-0001, FR-SBC-SEC-0004]
  - id: F-11
    claim: "SIPp -aa answers OPTIONS before a call, and a UAS with -m 1 ignores INVITEs after an OPTIONS"
    result: refuted
    affects: [DES-SBC-0002]
  - id: F-12
    claim: "The rewrite handles several Contacts in one REGISTER, Contacts without a port, IPv6 and TCP/TLS"
    result: untested
    reason: "Out of the spike's scope; the production code must handle them and tests must cover them"
    affects: [DES-SBC-0001]
```
