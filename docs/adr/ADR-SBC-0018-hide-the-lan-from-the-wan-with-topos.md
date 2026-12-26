---
id: ADR-SBC-0018
title: "Hide the LAN from the WAN with topos, uac and a fixed product header"
kind: adr
status: proposed
date: 2026-12-26
deciders: [Kevin Adams]
supersedes: []
related: [FR-SBC-SEC-0004, NFR-SBC-0009, DES-SBC-0001, ADR-SBC-0008, ADR-SBC-0002, THR-SBC-0006, DES-SBC-0003]
---

# ADR-SBC-0018: Hide the LAN from the WAN with topos, uac and a fixed product header

> **In short:** Messages the SBC sends to carriers and remote phones carry
> the PBX's address, the SBC's own LAN address and the PBX's exact version
> (lab capture, #104). The SBC will strip the routing headers with Kamailio's
> `topos`, keeping its state in memory with `topos_htable`. It will rewrite
> private hosts in From and To with `uac`, and send `os-sbc` as the
> Server and User-Agent. All of this applies toward the WAN only. The
> status is Proposed until a lab spike confirms the `[verify]` items in
> DES-SBC-0001 section 4.7.

## Context

FR-SBC-SEC-0004 asks that nothing from inside the network reach the
carrier or remote phones. A capture on the lab's WAN side (2026-12-26,
os-sbc 1.0.0_193, FreePBX 17 on Asterisk 22.12, results on #104) found:

- the PBX's address in **Via** and **Contact**, in requests and in 200 OKs.
  The carrier even sent its ACK and BYE to the PBX's Contact, and they got
  through only because the Record-Route set keeps the SBC in the path
  (DES-SBC-0001 open item 9);
- the SBC's own LAN address in the internal half of the double
  **Record-Route**;
- private addresses as the host in **From** and **To**. That includes
  FreePBX's management address in the From of its qualify OPTIONS;
- `Server` and `User-Agent: FPBX-17.0.35(22.12.0)`: the PBX's exact version,
  which is all a scanner needs to pick a known bug;
- `realm="asterisk"` in the PBX's challenge, which only the PBX can change.

The forces:

- **Any PBX and any carrier** (NFR-SBC-0009). The fix can't depend on
  Asterisk settings, and it must not break carriers that read
  P-Asserted-Identity, Diversion or History-Info.
- **Remote phones** register through the SBC with a Contact alias
  (ADR-SBC-0008), so the PBX reaches them through the SBC, and calls to
  them must keep working.
- **The live view and clean stops** rely on Kamailio's dialog module
  (DES-SBC-0003, RES-SBC-0009). The SBC sends its own BYEs from that
  module.
- **No new services on the firewall.** os-sbc adds no database or Redis.

## Decision

The SBC hides the LAN toward the WAN with `topos` (`topos_htable`
storage), `uac` and a fixed product header, and changes nothing toward the
PBX:

1. **Routing headers: `topos` with `topos_htable`.** Toward the WAN, the
   PBX's Via headers and the internal Record-Route entry are removed, and
   the PBX's Contact is replaced by one that points at the SBC's external
   address. The state lives in two htables in shared memory. The module's
   event routes skip stripping for anything sent to or received from the
   LAN. topos skips REGISTER, so the Contact alias of ADR-SBC-0008 is left
   as it is.
2. **From and To hosts: `uac`.** On an initial request from the PBX
   towards the WAN, a host that is a private, loopback or link-local IPv4
   address, or an internal name (no dot, or ending in `.local`, `.lan`,
   `.internal` or `.home.arpa`), becomes the SBC's advertised external
   address. Only the host changes, and `uac` restores it on the way back
   (`restore_mode` `auto`, through the Record-Route `ftag`). The user part,
   display name and tags are never touched, and neither are
   P-Asserted-Identity, P-Preferred-Identity, Diversion or History-Info.
3. **Product headers.** Toward the WAN, `User-Agent` in requests and
   `Server` in replies are replaced by `os-sbc`, which Kamailio already uses
   in its own replies.
4. **The PBX's realm** stays a PBX setting. Changing it at the SBC would
   break digest authentication, so RB-SBC-0004 tells admins how to set a
   neutral one.

`topos`, `topos_htable` and `uac` are already in OPNsense's net/kamailio
6.1.3 package. Only `deps/build.conf`'s list of required modules changes.

## Alternatives considered

- **`topoh` (stateless masking).** It needs no state, but it encodes the
  real addresses into the headers with a key and puts a fixed mask address
  in their place. The headers get long, which some carriers reject. Its
  event routes cover outgoing messages only, and a captured message still
  holds the encoded addresses. It lost because removing beats encoding.
- **Our own script.** Set Contact to the SBC and remove the extra Via and
  Record-Route entries ourselves. That rebuilds what `topos` already does,
  with more room for in-dialog routing bugs.
- **`topos` with `db_text`, a SQL database or Redis.** `db_text` writes
  files for every transaction. SQL and Redis are new services on a
  firewall. `topos_htable` keeps the same data in memory, and `dmq` can
  replicate it later for HA (FR-SBC-HA-0002).
- **PBX settings only** (Asterisk `from_domain` and friends). A PBX left at
  its defaults would keep leaking, and every PBX names these settings
  differently. RB-SBC-0004 still documents the realm.
- **Leave Server/User-Agent as they are, or remove them.** Leaving them
  shows the exact PBX version. Removing them works too, but `os-sbc` gives
  carriers' support desks one consistent name and matches Kamailio's own
  replies.

## Consequences

- Carriers and phones see only the SBC: its external address in Via,
  Contact and Record-Route, and private From/To hosts replaced.
- **Calls carry state in memory.** A restart loses it. In-dialog requests
  for a call that was up before the restart can't be restored. A restart
  already ends calls (RES-SBC-0009 sends their BYEs first, and rtpproxy
  loses their audio), so nothing new is lost. The tables need sizing, and
  their expiry must be longer than the longest call (the dialog timeout,
  6 hours).
- **Captures are harder to read** on the WAN side: Contacts carry a topos
  key instead of the PBX's address. The LAN side keeps the full picture.
- **More to test:** locally generated BYEs, CANCEL, re-INVITE, transfer
  (REFER is already refused toward trunks, DES-SBC-0004), and calls to
  registered phones. A lab spike checks these before the code lands.
- HA call-state replication (`dmq`) can later cover the topos tables too.

## References

- #104 (lab capture and decisions, 2026-12-26)
- Kamailio 6.1 module docs: topos, topos_htable, topoh, uac
- DES-SBC-0001 section 4.7 (design and `[verify]` items), open item 9
- TM-SBC-0001 THR-SBC-0006
