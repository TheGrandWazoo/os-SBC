---
id: ADR-SBC-0019
title: "Record the SBC's deliberate RFC deviations and its identity-header policy"
kind: adr
status: accepted
date: 2026-12-27
deciders: [Kevin Adams]
supersedes: []
related: [ADR-SBC-0018, ADR-SBC-0008, DES-SBC-0001, DES-SBC-0004, THR-SBC-0006, RES-SBC-0011, RES-SBC-0010, RES-SBC-0002, FR-SBC-SEC-0004, FR-SBC-SEC-0005, NFR-SBC-0009]
---

# ADR-SBC-0019: Record the SBC's deliberate RFC deviations and its identity-header policy

> **In short:** os-SBC breaks a few SIP rules on purpose. It does so to
> hide the LAN, to stop toll fraud, or because a feature isn't built yet.
> Until now these were spread over several documents. This ADR lists each
> one, with the reason and what would change it. It also amends
> ADR-SBC-0018 on identity headers. Toward remote phones, the SBC removes
> P-Asserted-Identity and P-Preferred-Identity (RFC 3325). Toward
> carriers, it keeps them and rewrites only a private host. #146 builds
> that.

## Context

The 2026-12-27 design review (RES-SBC-0011, #148) checked the SBC against
the SIP RFCs. It found that the deviations were deliberate but recorded in
different places: ADR-SBC-0008, ADR-SBC-0018, DES-SBC-0001 and
DES-SBC-0004 (F-12). Someone checking conformance, or a carrier's support
desk, had to piece them together.

The review also found that P-Asserted-Identity (PAI) goes to remote phones
(F-2). The #145 lab capture saw `"Lab test" <sip:7999@192.168.70.41>`,
FreePBX's management address, on a PBX call to a phone. ADR-SBC-0018 left
identity headers alone on purpose, because carriers need them. But
RFC 3325 §5 says an identity assertion isn't sent outside the trust
domain, and a remote phone is outside it. Carriers are different: they
take PAI as the caller ID and use it for STIR/SHAKEN attestation, so it
must reach them, but without a LAN host.

ADR-SBC-0018 is Accepted, so its Decision isn't edited. This ADR amends it.

## Decision

The SBC keeps the deviations below on purpose, and handles identity
headers as described in Identity headers below.

### Deliberate deviations

| # | Deviation | Rule | Why | What would change it |
|---|---|---|---|---|
| D-1 | The host of From and To becomes the SBC's address on an initial request from the PBX to the WAN, when it's a private address or an internal name (ADR-SBC-0018 decision 2) | RFC 3261 §16.6: a proxy MUST NOT change From or To | It hides the LAN (FR-SBC-SEC-0004). `uac` restores the original in replies and in-dialog requests, and the tags and user part never change, so dialogs still match. STIR/SHAKEN signs numbers, not hosts (RFC 8224), so attestation is unaffected. | A carrier that rejects the rewritten host. Then the per-trunk "From host" setting (RES-SBC-0011 candidate UI settings, 1.0) would allow "unchanged". |
| D-2 | A REGISTER's Contact is rewritten to point at the SBC, with an `alias`; Path isn't used (ADR-SBC-0008) | RFC 3327: an edge proxy that needs to stay in the path adds Path | It works with any PBX that stores the Contact it's given. Path needs the registrar to support it, and many PBXs don't (NFR-SBC-0009). Proven in RES-SBC-0002. | Path support in every PBX we target, which isn't in sight. |
| D-3 | A REFER from the PBX in a carrier call, or toward a trunk, is refused with 403 (DES-SBC-0004 section 5) | RFC 3515: REFER is a normal request a proxy forwards | The carrier would place the transferred call and bill us: a toll-fraud path. The PBX transfers the call itself, through the toll-fraud policy. | A carrier-side transfer that the policy can check first. Nothing is planned. |
| D-4 | A 3xx from the PBX to a carrier's INVITE is replaced with 480, without its Contact (DES-SBC-0004 section 5) | RFC 3261 §16.7: a proxy forwards the best response, 3xx included | Some carriers follow a redirect and place the call, which is a toll-fraud path. | As for D-3. |
| D-5 | A request without Max-Forwards gets one set to 10, not 70 | RFC 3261 §16.6 step 3: the value SHOULD be 70 | There's one next hop each way (the PBX or the WAN), so 10 is plenty and ends loops sooner. A value already present is decremented, and Kamailio caps it at 70 (`max_limit`); at 0 the SBC answers 483. | A deployment with more hops behind the SBC. A setting isn't planned. |
| D-6 | Only `sip:` Contacts are accepted in REGISTER; `sips:` gets 400 (DES-SBC-0001 4.3) | RFC 3261 §19.1: `sips:` is a valid scheme | The SBC has no TLS listener yet. Accepting `sips:` would promise security the SBC can't give. | TLS (FR-SBC-SEC-0005, 1.0). |
| D-7 | No SIP Outbound: no flow tokens, `reg-id` or keep-alive | RFC 5626 (optional) | Phones' NAT bindings stay open through the PBX's qualify OPTIONS and the phone's re-registration (RES-SBC-0011 F-18). | Phones that rely on RFC 5626, or bindings that close between qualifies. |
| D-8 | No SRTP: RTP/SAVP offers are relayed as they are and most likely fail | RFC 3711 (optional); RFC 3261 §26 recommends it | rtpproxy doesn't do SRTP. | TLS and SRTP (FR-SBC-SEC-0005, RES-SBC-0011 F-11), and the rtpengine option (F-19). Until then, F-11 suggests refusing SAVP offers with 488; it's a 1.0 item. |

RES-SBC-0011 F-12 says "Max-Forwards capped at 10". That's not what the
config does: D-5 is the accurate version, checked against the template and
Kamailio's maxfwd module docs.

### Identity headers (amends ADR-SBC-0018 decision 2)

ADR-SBC-0018 said P-Asserted-Identity and P-Preferred-Identity are never
touched. From now on:

1. **Toward remote phones: remove them.** A request or reply from the PBX
   that goes to a remote phone loses every `P-Asserted-Identity` and
   `P-Preferred-Identity` header (RFC 3325 §5). That covers initial and
   in-dialog requests, and the PBX's replies to a phone's requests (a 200
   OK can carry the answering party). The phone still shows the caller
   from the From header, which the PBX sets to the same caller ID.
2. **Toward carriers: rewrite a private host only.** In the same messages
   toward a trunk, a host in either header that is private, loopback,
   CGNAT, link-local or an internal name (the `route[INTERNAL_HOST]` rule
   of ADR-SBC-0018 decision 2) becomes the SBC's advertised address. The
   user part (the number), display name, URI parameters and any `tel:`
   entry stay as they are, so caller ID and attestation are unaffected.
   No restore is needed: these headers take no part in dialog matching.
3. **From the WAN: no change.** PAI or PPI from a carrier or phone reaches
   the PBX as it is. Whether the PBX trusts it is a PBX setting.
4. **Unchanged:** Remote-Party-ID, Diversion and History-Info, and the
   `Privacy` header. Rewriting them (F-4) and a per-trunk "trusted for
   identity" setting that acts on `Privacy: id` (F-3) are 1.0 items,
   still to decide.

```mermaid
flowchart TD
    A["Request or reply from the PBX<br/>with P-Asserted-Identity or<br/>P-Preferred-Identity"] --> B{Where does it go?}
    B -->|remote phone| C["Remove both headers<br/>(RFC 3325 §5)"]
    B -->|trunk| D{"Host private, loopback,<br/>CGNAT, link-local or<br/>internal name?"}
    D -->|yes| E["Host becomes SBC_EXT_ADV<br/>number and display name kept"]
    D -->|no| F[Pass unchanged]
    G["PAI or PPI from the WAN"] --> H["Pass to the PBX unchanged"]
```

## Alternatives considered

- **Leave the deviations where they are.** Each is explained in its own
  document, but no one can see the whole list, and the review found it
  hard to tell deliberate deviations from mistakes. One table is cheap to
  keep up to date.
- **Remove PAI toward carriers too.** That's simpler, but carriers use PAI
  for caller ID and for STIR/SHAKEN attestation. Calls would show the wrong
  number or lose attestation.
- **Rewrite PAI toward phones instead of removing it.** The phone would get
  the SBC's address, which hides the LAN. But RFC 3325 still says the
  header doesn't go outside the trust domain, and the phone needs nothing
  in it that From doesn't already carry.
- **Leave PAI as a PBX setting**, as ADR-SBC-0018 did. A PBX at its
  defaults leaks its management address (#145), and every PBX names the
  setting differently (NFR-SBC-0009).

## Consequences

- Anyone checking conformance, a carrier's support desk included, has one
  list of what the SBC does differently and why. A new deviation needs a
  row here, or a new ADR that supersedes this one.
- **Phones lose PAI and PPI.** A phone that shows PAI over From now shows
  From. FreePBX sets both to the same caller ID, so nothing visible should
  change. The #146 lab run checks it on MicroSIP.
- **Carriers get PAI with the SBC's address.** The number they sign and
  show is unchanged.
- #146 builds the identity rules, with CI I-SEC-2 cases for both
  directions. DES-SBC-0001 4.7 and THR-SBC-0006 describe them as planned
  until it ships.
- The 1.0 items in the "What would change it" column (TLS, SRTP, trunk
  settings) each update this table when they ship.

## References

- RES-SBC-0011 F-1, F-2, F-3, F-4, F-11, F-12, F-18; decisions on #148
  (2026-12-27)
- #145 (lab capture with PAI to a phone), #146 (implementation)
- RFC 3261 §16.6, §16.7, §19.1, §26; RFC 3325 §5; RFC 3327; RFC 3515;
  RFC 3711; RFC 5626; RFC 8224
- Kamailio 6.1 maxfwd module docs (`maxfwd_process`, `max_limit`)
- ADR-SBC-0008, ADR-SBC-0018, DES-SBC-0001 sections 4.3 and 4.7,
  DES-SBC-0004 section 5
