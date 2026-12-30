---
id: ADR-SBC-0008
title: "Registration pass-through: the PBX stays the registrar"
kind: adr
status: accepted
date: 2026-11-25
decided: 2026-12-21
deciders: [Kevin Adams]
supersedes: []
related: [ADR-SBC-0002, PRD-SBC-0001, FR-SBC-REG-0001, FR-SBC-REG-0002, RES-SBC-0001, RES-SBC-0002]
---

# ADR-SBC-0008: Registration pass-through: the PBX stays the registrar

> **In short:** Phones register through the SBC, but the PBX still checks passwords and remembers where each phone is. The SBC rewrites the address the phone registers with, so that everything the PBX sends to the phone comes through the SBC, and the SBC knows where to send it on. This works with any PBX that stores the address it is given, without needing support for the Path header.

## Context

Remote phones on the internet need to register to the PBX behind OPNsense.
The SBC could either be a registrar itself (store locations, authenticate) or
forward registrations to the PBX.

## Decision

Forward registrations. The PBX stays the only registrar and the only place
users and passwords live.

- Phones register to the SBC's WAN address.
- **Contact rewrite (option C, decided 2026-12-21):**
  - Kamailio rewrites each Contact to an address on the SBC's LAN side.
  - It carries the phone's real address (the REGISTER's source) in an
    `alias` parameter, and the phone's own host and port in `sbco`.
  - It forwards the REGISTER to the PBX. No Path header is added.
- The PBX authenticates and stores the rewritten Contact. Everything it sends
  to that Contact arrives at the SBC: calls, qualify OPTIONS, NOTIFY.
  `handle_ruri_alias()` then sends it to the phone, with the phone's own
  Contact as the request URI.
- In the 200 OK, the SBC turns each Contact back into the phone's original.
- The PBX's qualify reaches the phone through the SBC, so it keeps the NAT
  binding open. Phones may also send their own keepalives.

Lab evidence: RES-SBC-0002 (spike #44). Path was tried first and dropped:
see RES-SBC-0001 and the sections below.

## Alternatives considered

- **SBC as registrar.** Duplicates users onto the firewall. Rejected for 1.0.
- **Path (RFC 3327)**, the original decision. Asterisk ignored it for qualify
  OPTIONS (RES-SBC-0001 F-9). It also needs `support_path` on each AoR and a
  `Supported: path` header, and not every PBX supports it. Rejected
  2026-12-21; see the options below.
- The earlier objection to rewriting contacts, that it "breaks when a phone
  has several contacts", did not hold: each contact carries its own alias
  (RES-SBC-0002 F-5).

## Consequences

- **Any PBX that stores the Contact it is given works.** Its "rewrite contact
  to source address" NAT option must be off for phones behind the SBC
  (Asterisk: `rewrite_contact=no`). Phones with several devices need
  `remove_existing=yes`, because a NAT port change gives a new contact. The
  PBX also needs to ring every contact (`PJSIP_DIAL_CONTACTS()`; FreePBX
  already does). FreeSWITCH and 3CX still need checking and a line each in
  the docs.
- The SBC carries the rewrite code: several Contacts in one REGISTER,
  `Contact: *`, Contacts without a port, IPv6, TCP and TLS. Each of these
  needs a test.
- Before this was decided, the consequence was that the PBX must support
  Path. That no longer applies.
- Registration flood protection on the SBC is still needed (pike, bans), even
  though authentication happens on the PBX.
- The PBX needs a way to tell trunk traffic from phone traffic, since both now
  arrive from the SBC's LAN address. 1.0 sends trunk traffic to a separate PBX
  port (setting), and documents that.

### Update 2026-12-21: lab results (spike #9)

Tested with FreePBX 17 / Asterisk 22 in the lab; evidence in RES-SBC-0001
(findings F-5 to F-9). This ADR stays **Proposed** until the
points below are decided.

- Path registration works: the PBX stores the Path and sends INVITE and BYE
  to the phone through the SBC.
- `support_path` exists on the PJSIP AoR only. Phone endpoints also need
  `rewrite_contact=no`.
- The SBC must add `Supported: path` to forwarded REGISTERs, or Asterisk
  answers `420 Bad Extension`.
- **Path alone is not enough.** Asterisk sends qualify OPTIONS, and an ACK
  whose 200 had no Record-Route, straight to the stored Contact and ignores the
  Path. The "rewrite contacts" alternative above is therefore needed *as well
  as* Path, not as a later fallback: the stored Contact must point at the SBC
  (Contact alias or `topos`). The choice, and how it handles phones with
  several contacts, should be made before this ADR is accepted.
- Trunk traffic must reach the PBX from a separate SBC **source** socket;
  Asterisk identifies by source address and port, so a different destination
  port alone does not tell trunk and phone traffic apart. *Since #181:* a
  separate source **address**, the carrier LAN address, matched by IP alone
  (ADR-SBC-0022); the trunk port and its socket are gone.

### Options for reaching the phone (2026-12-21, #44)

The update above showed that the PBX must reach remote phones through the
SBC for every request, not only the ones that follow Path. The four options
are below. The forwarding of registrations, with the PBX as registrar, stays
the same in all of them.

**A. Path only, with PBX qualify turned off for remote phones.**
- Set `qualify_frequency=0` on their AoRs. Phones keep their own NAT
  bindings alive.
- **Pros:** no new Kamailio code.
- **Cons:**
  - the PBX shows no reachability for remote phones;
  - every PBX needs a per-phone setting;
  - we still rely on Asterisk honouring Path for every other request.
    Others report gaps in PJSIP's Path handling too (ASTERISK-28211).

**B. Rewrite the Contact to point at the SBC, keeping Path as well.**
- On a forwarded REGISTER, the SBC replaces the Contact's host and port with
  its own LAN socket. It carries the phone's real address in an `alias`
  parameter (the same format nathelper's `add_contact_alias()` writes).
- Anything the PBX sends to that Contact (INVITE, OPTIONS, NOTIFY, a stray
  ACK) arrives at the SBC. `handle_ruri_alias()` then sets the destination
  from the alias and removes it.
- In the 200 OK, the SBC turns the Contact back into the phone's original,
  so the phone recognises its own binding.
- Each contact carries its own alias, so phones with several contacts stay
  distinct.
- **Pros:** works whether or not the PBX honours Path.
- **Cons:**
  - Kamailio code on REGISTER and its replies;
  - the 200 OK rewrite must be exact, or phones re-register in a loop.

**C. Rewrite the Contact as in B, and drop Path.**
- If the Contact already points at the SBC, Path adds nothing for routing.
  Dropping it removes the `Supported: path` / `420 Bad Extension` problem.
  PBXes without Path support (3CX, older PBXes) then work too.
- **Pros:**
  - one mechanism instead of two;
  - no per-PBX Path settings (`support_path` on the AoR).
- **Cons:**
  - the same Kamailio code as B;
  - loses the standards-based record of the route (RFC 3327), which a
    future multi-SBC setup might want. `rewrite_contact=no` is still
    needed on the PBX.

**D. Topology hiding (`topos`) for REGISTER.** Rejected.
- `topos` works per dialog. Its REGISTER support (`enable_register_publish`)
  leaves the Contact as it is and still relies on Path, so it fixes nothing
  here.
- `topos` is still wanted for hiding the PBX in calls (DES-SBC-0001 open
  item 9).

**SBC as registrar** stays rejected for 1.0 (Alternatives above).

**Recommendation: C.**
- One mechanism that doesn't depend on how well each PBX handles Path.
- It removes two PBX-side requirements: `support_path`, and the 420 that
  `Supported: path` works around.
- The earlier objection to rewriting contacts (several contacts per phone)
  doesn't hold once each contact carries its own alias.
- Before this ADR is accepted, a lab spike, recorded as the next research note, should confirm:
  1. FreePBX stores the rewritten Contact and sends qualify OPTIONS to the
     SBC;
  2. calls and in-dialog requests reach the phone through
     `handle_ruri_alias()`;
  3. the phone accepts the restored Contact in the 200 OK and doesn't
     re-register;
  4. two contacts for the same extension both work.

If C is chosen, the Decision above changes from Path to Contact rewriting
and the title changes with it.

