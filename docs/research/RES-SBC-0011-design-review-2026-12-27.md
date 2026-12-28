---
id: RES-SBC-0011
title: "Design review: RFCs, SBC best practice, Kamailio practice and past ADRs"
kind: research
status: in-progress
date: 2026-12-27
owners: [Kevin Adams]
issue: 148
informs: [DES-SBC-0004, ADR-SBC-0019, DES-SBC-0001, ARC-SBC-0001, RB-SBC-0006]
environment: {opnsense: 26.7.11p3, os-sbc: 1.0.0_209, kamailio: 6.1.3, rtpproxy: "3.1.1"}
artifacts: ""
related: [ADR-SBC-0002, ADR-SBC-0003, ADR-SBC-0006, ADR-SBC-0008, ADR-SBC-0014, ADR-SBC-0016, ADR-SBC-0018, DES-SBC-0001, DES-SBC-0004, RES-SBC-0004, RES-SBC-0005, RES-SBC-0010]
---

# RES-SBC-0011: Design review: RFCs, SBC best practice, Kamailio practice and past ADRs

> **In short:** Eight independent reviews checked os-SBC against the SIP
> RFCs, SBC and Kamailio best practice, and gave opinions on the past
> ADRs. No past decision needs reversing. The most important gaps are:
> - emergency calls sent as `1911` or `+1911` are refused;
> - P-Asserted-Identity is sent to remote phones;
> - messages too large for UDP have no TCP fallback;
> - there is no maximum call length and no per-extension fraud limit;
> - remote phones behind port-changing NATs get no audio.
>
> The note lists each finding, a recommendation and a priority, and the
> choices that could become UI settings. Kevin decides each one; until
> then nothing else changes.

## Question

Do os-SBC's decisions follow the SIP standards and current SBC practice?
What would an independent reviewer change in the past ADRs? Which
hard-coded choices should be settings in the UI, and which of those
weaken security when changed (gates)?

## Method

Eight research-only reviews ran on 2026-12-27 against `next` at 5a962b6
(os-sbc 1.0.0_209):

1. Topology hiding (ADR-SBC-0018) against RFC 3261, 3323, 3325, 5853,
   7092, 8866, 8224 and STIR/SHAKEN.
2. The same decisions against Kamailio 6.1 module docs and source.
3. Which topology-hiding choices should be settings. This compared
   AudioCodes, Cisco CUBE, OpenSIPS, Asterisk PJSIP and siproxd, and
   OPNsense's form conventions.
4. SBC best practice across the product: security, toll fraud, media,
   NAT, HA, operations, US 911 and interop.
5. An RFC conformance matrix for the whole SBC.
6. Opinions on the technical ADRs and designs: ADR-SBC-0002, 0003, 0008,
   0014 and 0016, DES-SBC-0001 and DES-SBC-0004.
7. Opinions on the process and infrastructure ADRs: ADR-SBC-0001, 0004,
   0005, 0006, 0007 and 0009 to 0017.
8. A web check of Kamailio's security advisories and releases.

Some reviews worked from memory of the RFCs and regulations rather than
fetching them. The main checks before this note was written:

- in the rendered config: emergency matching, UDP MTU and DNS settings,
  and Max-Forwards;
- against the FCC rules: Kari's Law, 47 CFR 9.16 (eCFR);
- against kamailio.org and GitHub: Kamailio advisories and releases;
- in the opnsense-repo workflow: where the signing key lives.

Two claims did not hold and are left out: "no Max-Forwards check" (there
is one) and "the signing key has no protected environment" (it has one,
in opnsense-repo).

## Findings

Risk order within each group. **Priority** is a recommendation:
**beta.1**, **1.0** or **later**.

### A. Topology hiding (ADR-SBC-0018, built in #104)

Most of it conforms: Via/Record-Route stripping (RFC 3261 §16.6),
Record-Route on every request, Server/User-Agent (§20.35, §20.41, both
optional), `s=-` (RFC 8866 §5.3), the PBX's realm (hashed into the
digest), and the forced WAN socket. topos keys can't be forged alone: an
in-dialog request must also match the stored Call-ID and tags (topos
source, F-5).

- **F-1. From/To host rewrite deviates from RFC 3261 §16.6** (a proxy
  MUST NOT change From or To). It works because uac restores the
  originals and tags and numbers never change. STIR/SHAKEN signs the
  telephone numbers, not the hosts (RFC 8224), so attestation is
  unaffected. *Recommendation:* keep it, and record it as a deliberate
  deviation (F-12). **beta.1** (docs).
- **F-2. P-Asserted-Identity goes to remote phones** (seen in #145). RFC
  3325 §5 and §7: identity assertions don't go to an entity outside the
  trust domain, and a remote phone is outside it. *Recommendation:*
  - remove P-Asserted-Identity and P-Preferred-Identity toward phones;
  - toward carriers, which need PAI for caller ID and attestation,
    rewrite only a private host.

  This widens #146. **beta.1**.
- **F-3. `Privacy: id` is not acted on** (RFC 3323, RFC 3325 §7). A
  privacy service at a trust boundary removes PAI when the next hop is
  untrusted. *Recommendation:* add a per-trunk "trusted for identity"
  setting:
  - trusted (the default for carriers): pass PAI and Privacy on, so the
    carrier applies the privacy;
  - untrusted: remove PAI when `Privacy: id` is present.

  Phones are always untrusted. **1.0**.
- **F-4. Other headers can carry LAN hosts or URLs:** Diversion,
  History-Info, Remote-Party-ID, Refer-To/Referred-By (phones may still
  send REFER), Alert-Info, Call-Info, Warning, P-Charging-Vector,
  P-Called-Party-ID and X- headers. An Alert-Info or Call-Info URL
  pointing into the LAN is also a request a phone will fetch.
  *Recommendation:*
  - host rewrite for the identity headers (Diversion, History-Info,
    RPID);
  - toward phones, a default strip list for Alert-Info and Call-Info
    URLs that point into the LAN, plus the P- headers;
  - an editable "remove these headers toward the WAN" list.

  **1.0**.
- **F-5. Kamailio details** (not blocking):
  - `modparam("topos", "sanity_checks", 1)` adds a cheap check;
  - uac's dialog-based restore (`restore_dlg`) would survive odd Route
    handling and replicate for HA.

  **later**.

### B. RFC conformance (whole SBC)

Core proxy behaviour conforms: Record-Route, stateful forwarding, ACK for
2xx and non-2xx (#122), rport, Max-Forwards (483 at 10), REFER and
MESSAGE policy.

- **F-6. No TCP fallback for large messages** (RFC 3261 §18.1.1).
  Verified: the config sets no `udp_mtu`/`udp_mtu_try_proto`. Our own
  Record-Route, Contact aliases and SDP rewriting make messages bigger. A
  REGISTER with several Contacts or a large INVITE can then be dropped
  silently by a network that drops IP fragments. *Recommendation:* set
  `udp_mtu=1300` and `udp_mtu_try_proto=TCP` for the PBX side, check
  that FreePBX accepts TCP from the SBC, and add a CI case. **beta.1**.
- **F-7. Trunk hostnames get no DNS SRV** (RFC 3263). Verified:
  `TO_TRUNK` always sets the port, which skips SRV. A carrier's SRV
  failover is lost. *Recommendation:* offer a per-trunk "use DNS SRV"
  setting that leaves the port out, with `dns_srv_lb` on. Document the
  limit now. **1.0**.
- **F-8. Silent drops where an error reply is expected:**
  - a CANCEL that matches no transaction should get 481 (§9.2, §16.10);
  - a request that fails `sanity_check` should get 400.

  Silent drops make carrier problems hard to diagnose. Keep them silent
  from WAN sources that aren't trunks, where silence is a defence.
  **later**.
- **F-9. Loop detection is Max-Forwards only.** It's bounded at 10 hops,
  with one PBX next hop. **later**.
- **F-10. Early media in PRACK and UPDATE is untested.** An SDP there
  must go through rtpproxy and the `s=` rewrite, or it may leak LAN
  addresses. *Recommendation:* a lab and CI case with 100rel. **1.0**.
- **F-11. TLS and SRTP are not supported** (RFC 3261 §26, RFC 3711).
  - Remote phones authenticate in clear text over the internet.
  - An SRTP offer is relayed and most likely fails.

  *Recommendation:* raise FR-SBC-SEC-0005 for 1.0. Until then, refuse
  `RTP/SAVP` offers with 488 so the failure is clear. **1.0**.
- **F-12. Deliberate deviations, to record in one ADR:**
  - From/To host rewrite (F-1);
  - Contact rewrite instead of Path (RFC 3327, ADR-SBC-0008);
  - REFER toward trunks refused with 403 (RFC 3515);
  - a PBX's 3xx turned into 480 on carrier calls;
  - Max-Forwards capped at 10 (correction, 2026-12-27: a missing
    Max-Forwards is set to 10 rather than 70; an existing one is not
    capped at 10. ADR-SBC-0019 D-5);
  - `sip:` Contacts only until TLS;
  - no RFC 5626 outbound;
  - no SRTP.

  **beta.1** (docs).

### C. SBC best practice

- **F-13. Emergency calls in other forms are refused** (regulatory).
  - **Today:** the SBC exempts only the exact numbers in "Emergency
    numbers" (default `911, 933`), after removing `-`, `.` and brackets.
    Verified in `TRUNK_OUT`. The list takes digits only, so `+1911` can't
    be added, and `1911` or `+1911` from the PBX is refused as a
    malformed number.
  - **The law:** Kari's Law (47 CFR 9.16) puts the direct-dial and
    notification duties on the phone system: users dial 911 with no
    prefix, and someone on site is notified. The SBC sits in that path
    and must never block the call.
  - *Recommendation:*
    - also treat `1` + number and `+1` + number as emergency for NANP;
    - make the alert-on-every-emergency-call setting
      (DES-SBC-0004 open item 4) default on, to help with notification;
    - confirm that topology hiding never strips a `Geolocation` header
      or a PIDF-LO body;
    - document that location (RAY BAUM'S Act) is the PBX's and the
      carrier's job.

  **beta.1**.
- **F-14. Toll fraud:**
  - no per-call duration cap, so one call to a premium number can run
    for hours;
  - no per-extension limit, so one stolen extension can use the whole
    trunk budget;
  - counters reset on restart or failover;
  - alerts depend on Monit reading the log.

  *Recommendation:*
  - per-trunk "longest outbound call", default 4 h (dialog timeout);
  - per-extension concurrent and hourly limits, keyed on the From or PAI
    user;
  - email or webhook alerts that don't depend on the log;
  - counters surviving a restart or failover can wait.

  **1.0**.
- **F-15. No call records (CDRs).** These are needed for billing
  disputes and fraud forensics. Kamailio `acc` to syslog or CSV is
  cheap. **1.0**.
- **F-16. No trunk health check or failover, and no registering trunks.**
  - One carrier down means every outbound call fails.
  - Carriers that want the SBC to register with digest credentials are
    not supported; trunks are IP-authenticated only. That is the largest
    gap against "any carrier" (NFR-SBC-0009).

  *Recommendation:* OPTIONS pings with an alert (the `dispatcher`
  module), failover to a second trunk, and state plainly in the docs
  that registering trunks are unsupported until then. **1.0**.
- **F-17. Remote phones behind port-changing NATs get no audio.** This
  was proven in RES-SBC-0004 and RES-SBC-0005. Mobile and CGNAT users
  are the common case. *Recommendation:* see F-19. Ship the VPN runbook
  as the supported answer before 1.0. **1.0**.
- **F-18. NAT keepalives for registered phones** depend on the PBX's
  qualify and the phone's re-registration. *Recommendation:* document
  the needed intervals, and optionally have the SBC send keepalives
  itself (nathelper). **1.0** (docs).

### D. Past technical decisions

- **ADR-SBC-0002 (Kamailio + rtpproxy): sound, with rtpproxy as the weak
  part.**
  - rtpproxy 3.2.0 came out on 2026-03-16, and FreeBSD's `net/rtpproxy`
    port is unmaintained at 3.1.1.
  - rtpproxy can't do SRTP, transcoding or partial latching.
  - Kamailio 6.1.3 has the fixes for every published advisory (verified
    on kamailio.org: the TCP issue was fixed in 6.1.1; the nathelper
    and MSRP issues in 6.1.3). 6.1.6 (2026-11-25) is current, though.
  - A proxy can't normalise headers per leg the way a B2BUA can. Expect
    more carrier-specific header code over time; this is the main
    long-term risk of the decision.
- **F-19. rtpengine as a supported option.** Remote rtpengine on a Linux
  host is the only route to SRTP, WebRTC, ICE and the NAT case of F-17.
  It runs on Linux only, so never on the firewall. The Kamailio build
  already includes the module. *Recommendation:* make it a supported
  option with a lab test before 1.0 claims it. Also follow the Kamailio
  and rtpproxy point releases (6.1.6, 3.2.0). **1.0**.
- **ADR-SBC-0003 (media anchoring): sound, still Proposed.**
  *Recommendation:* accept it, and add a calls-versus-CPU benchmark for
  the firewall.
- **ADR-SBC-0008 (Contact rewrite): sound with caveats.**
  - It works only with a PBX that stores the Contact as given.
  - The PBX sees every remote phone at one address, so its per-phone
    bans and ACLs don't work.

  *Recommendation:* publish a PBX compatibility matrix (FreePBX now;
  FreeSWITCH and 3CX in #50).
- **ADR-SBC-0016 (restart when idle): sound with caveats.** A busy site
  can run an old config, perhaps with a security fix waiting,
  indefinitely. *Recommendation:*
  - an optional drain mode, where new calls get 503 until the restart;
  - an optional latest restart time;
  - HA restart order (#108) before HA is called supported.
- **ADR-SBC-0014 (editions): sound as a draft.** Keep the toll-fraud
  basics free.
- **DES-SBC-0001 bans.** Phones behind one NAT share a ban, and a restart
  clears the bans. *Recommendation:* promote the pf-table ban feed from
  the parking lot (later).

### E. Past process and infrastructure decisions

All sound; none to reverse. The CI is better than most: actions pinned
to SHAs, least-privilege tokens, checksum-checked tools, and the signing
key in a protected environment in opnsense-repo.

- **F-20. Supply chain.** There is no build provenance and no SBOM.
  *Recommendation:* GitHub's `actions/attest` on the published `.pkg`
  files, plus a CycloneDX/SPDX SBOM. **1.0**.
- **F-21. Publishing.**
  - The repo's 30-minute scheduled publish can silently not run, as the
    6-hour gap on 2026-12-21 showed.
  - There is no written plan for rotating the signing key or for a
    compromise.

  *Recommendation:*
  - a freshness check that alerts when the repo is more than about 90
    minutes behind the newest release;
  - a key rotation and compromise runbook.

  **1.0**.
- **F-22. Version ordering.** Check with `pkg version -t` that the devel
  builds `1.0.0_N`, the alphas and betas, and the final `1.0.0` sort as
  intended (ADR-SBC-0005 left this unchecked). **1.0**.
- **Doc tooling (ADR-SBC-0001, ADR-SBC-0013).** Proportionate for the
  ADR, requirement and test traceability. The lighter doc kinds could
  drop some mandatory parts if they slow work down. No change needed.

## Candidate UI settings

Comparable SBCs keep topology hiding always on, and make identity and
header handling per carrier (AudioCodes IP Groups, CUBE dial peers,
Asterisk endpoints). Following that, and OPNsense's convention of
`<advanced>true</advanced>` fields:

| Setting | Scope | Default | Gate? | Finding |
|---|---|---|---|---|
| From host toward this carrier: automatic / this domain / unchanged | trunk | automatic | "unchanged" re-exposes LAN hosts | F-1 |
| P-Asserted-Identity toward this carrier: rewrite private host / pass / remove | trunk | rewrite | "pass" re-exposes LAN hosts | F-2 |
| Trusted for identity (pass PAI and Privacy on) | trunk | trusted | n/a | F-3 |
| Use DNS SRV for this trunk's hostname | trunk | off | n/a | F-7 |
| Longest outbound call | trunk | 4 h | n/a | F-14 |
| Product name sent to the WAN | global, advanced | `os-sbc` | empty = remove (no leak) | A |
| Remove these headers toward the WAN | global, advanced | Alert-Info/Call-Info URLs into the LAN, P- headers (toward phones) | removing entries | F-4 |
| Longest call the SBC can still end (hours) | global, advanced | 7 (minimum 7) | n/a | ADR-SBC-0018 |
| Alert on every emergency call | global | on | off | F-13 |
| Per-extension outbound limits | global | to decide | n/a | F-14 |

**Kept fixed:**
- topos on both sides, because off breaks call routing and leaks every
  address;
- `s=-`;
- the forced WAN socket for trunks, which is correctness, not policy;
- removing P-Asserted-Identity toward phones.

**Gate values:** a gate is any setting value that re-exposes the LAN. It
belongs under advanced, defaults to the safe value, logs
`os-sbc ALERT topology-hiding-off` at start, and says "re-exposes your
LAN" in its help text.

## UI layout review

Two more research-only reviews ran on the same day, at the user's
request:
- one audited our menu, tabs, form blocks and labels;
- the other compared OPNsense core and plugins (Unbound, WireGuard,
  HAProxy, ACME, FreeRADIUS, Nginx, CrowdSec), AudioCodes and FreePBX.
  The Ribbon, CUBE and siproxd comparisons came from memory.

The first three findings below were checked in the code.

**Today:**
- The menu is Services > SBC with three items: Settings, Live calls and
  Log File.
- The Settings page has two tabs, General and Trunks.
- General is one long form with these blocks: (enable), Network, Media
  relay, Outbound calls, Security (9 fields) and PBX.
- No field is marked advanced.

**OPNsense patterns:**
- Settings or General comes first, then object lists, then a separate
  Status page, with Log File last.
- Object lists such as trunks are a grid tab or page.
- Menu sub-entries with `#anchor` URLs link to a tab on the same page
  (WireGuard, HAProxy).
- `advanced` is used sparingly: Unbound marks 2 of 18 fields.
- Plugins with 9 to 11 menu items (Nginx, CrowdSec) are the examples
  of too many.

- **F-23. The docs send users to a menu item that doesn't exist.**
  README.md and RB-SBC-0004 say "Services > SBC > Trunks", but Trunks
  is a tab. *Recommendation:*
  - add a Trunks menu entry pointing to `/ui/sbc#trunks`, as WireGuard
    does;
  - add the few lines that open the tab named in the URL, which
    index.volt lacks today.

  **beta.1**.
- **F-24. Block order doesn't follow setup.** PBX is required but comes
  last, after Security. *Recommendation:* reorder General to Enable,
  Network, PBX, Media relay. Also move "Automatic firewall rules" from
  Media relay to Network, since it covers SIP too. Form-only change.
  **beta.1**.
- **F-25. Security is one block of four different things:**
  - ban policy;
  - flood and scanner defence;
  - the remote-phone allow-list;
  - two alert thresholds.

  The help texts also say "below", which breaks if fields are reordered.
  *Recommendation:* a **Security** tab with the blocks Brute-force
  protection, Flood and scanners, Remote phones, and Alert thresholds.
  It also holds the per-extension limits later (F-14). **beta.1**.
- **F-26. Emergency numbers sit beside the numbering plan as an ordinary
  field.** *Recommendation:* a **Dialling** tab with a Numbering block
  and an Emergency block. Emergency holds the numbers and the planned
  "alert on every emergency call" (F-13), and stays visible, never
  advanced. **beta.1**.
- **F-27. Nothing is marked advanced.**
  - *Make advanced:*
    - advertised address (double NAT only);
    - SIP port;
    - media port range;
    - PBX phone and trunk ports;
    - the counting window;
    - flood limit;
    - the scanner User-Agent list;
    - both alert thresholds;
    - in the trunk dialog: warn percent and premium.
  - *Keep visible:*
    - Enable, the interfaces and the PBX address;
    - failed logins before ban, ban time, drop scanners;
    - remote-phone networks;
    - the numbering plan and emergency numbers;
    - automatic firewall rules (turning it off is dangerous, so it
      stays visible with a warning, not hidden);
    - in the trunk dialog: the day and time fields, because hours_action
      needs them.

  The two reviews disagreed on the firewall switch. This note sides with
  keeping it visible. **beta.1**.
- **F-28. Labels and help text:**
  - "Ban-burst alert" and "Login-failure alert" don't say they are
    thresholds;
  - "Warn at (percent)" doesn't say what it warns about;
  - "Enable" and "Enabled" are used inconsistently;
  - help texts cite ADR numbers and run several sentences.

  *Recommendation:* name the thresholds ("Alert when N … in 10
  minutes"), keep help to one or two sentences, and move the detail and
  ADR references to the docs. **beta.1**.
- **F-29. Trunk dialog.**
  - *Recommendation:*
    - a "Carrier" header over description, address and port;
    - a "Trust" header over inbound networks;
    - a new advanced "Identity and routing" block for the per-trunk
      settings (F-1, F-2, F-3, F-7);
    - "Longest outbound call" goes under Outbound limits.
  - Grid columns could show the limits at a glance. Unsure: it depends
    on space.

  **1.0** with those settings.
- **F-30. Global advanced settings.** The product name, header remove
  list and longest call (from Candidate UI settings) need a home.
  *Recommendation:* an **Advanced** tab, like HAProxy's, rather than a
  separate menu item. **1.0**.

**Proposed layout:**

```text
Services > SBC
  Settings      /ui/sbc          tabs: General | Trunks | Security | Dialling | Advanced
  Trunks        /ui/sbc#trunks   (deep link, F-23)
  Live calls    /ui/sbc/live     (unchanged; kill switch and restart stay as buttons)
  Log File      log viewer
```

The menu stays at four items. An Alerts/Bans page could come later, if
an unban action or an alert history is added. The per-extension limits
can go to a Phones tab later, if remote phones become their own objects.

**Cost:**
- Reordering, headers, labels, advanced flags and moving fields between
  tabs are form and view changes. No field leaves its model container,
  so there is no migration.
- Apply saves only `frm_general` today. Each new tab needs its own form
  and save call, or one save that covers every form (open question for
  the build).
- Only the new settings (F-13, F-14, F-29, F-30) add model fields, with a
  version bump and migration.
- Read-only Live users must not see the Trunks entry. That needs a check
  in ACL.xml.

## What changes

Kevin decided the beta.1 items on 2026-12-27 (#148): F-13 is built in #150
(DES-SBC-0004). F-1, F-2 and F-12 are recorded in ADR-SBC-0019 (#151); the
F-2 code is #146. `informs` grows as each decided item lands. Each accepted item
becomes an issue in the usual order: issue, then ADR or design, then code
with tests, then docs. Suggested grouping:

- **ADR (beta.1):** the deviations of F-12, and the identity-header
  policy of F-2 to F-4, widening #146.
- **beta.1 fixes:** emergency forms (F-13), PAI toward phones and
  carriers (F-2, #146), and the TCP fallback (F-6).
- **beta.1 UI rework (one feature):** F-23 to F-28, form and view only.
  Built in #153: the settings tabs and advanced fields are in the
  architecture overview (*Settings UI*) and RB-SBC-0006. The TCP fallback
  (F-6) is #152, DES-SBC-0001 4.6.1.
- **1.0:**
  - the trunk identity and SRV settings (F-3, F-7);
  - call length and per-extension limits (F-14);
  - CDRs (F-15);
  - trunk health and failover (F-16);
  - rtpengine (F-19);
  - TLS and the SAVP 488 (F-11);
  - provenance and publishing (F-20 to F-22).
- **Later:** F-5, F-8, F-9, and the pf ban feed.

## Machine-readable

```yaml
findings:
  - id: F-1
    claim: "From/To host rewrite conforms to RFC 3261"
    result: refuted
    note: "deviates from §16.6 (proxy MUST NOT alter From/To); works via uac restore; STIR/SHAKEN signs numbers, not hosts"
    affects: [ADR-SBC-0018]
  - id: F-2
    claim: "Leaving P-Asserted-Identity untouched is acceptable at this boundary"
    result: refuted
    note: "RFC 3325: not sent outside the trust domain; lab (#145) saw the PBX management address sent to a phone"
    affects: [ADR-SBC-0018, FR-SBC-SEC-0004]
  - id: F-3
    claim: "Privacy: id is honoured toward untrusted next hops"
    result: refuted
    note: "no Privacy handling in the config (RFC 3323, RFC 3325 §7)"
    affects: [ADR-SBC-0018]
  - id: F-4
    claim: "Only Via, Contact, Record-Route, From, To, SDP, Server and User-Agent can carry LAN data"
    result: refuted
    note: "Diversion, History-Info, RPID, Refer-To/Referred-By, Alert-Info, Call-Info, Warning, P- and X- headers can too"
    affects: [ADR-SBC-0018, DES-SBC-0001]
  - id: F-5
    claim: "topos keys can be forged from the WAN to reach another dialog"
    result: refuted
    note: "an in-dialog request must also match the stored Call-ID and tags (topos source); sanity_checks param optional"
    affects: [DES-SBC-0001]
  - id: F-6
    claim: "Messages too large for UDP fall back to TCP"
    result: refuted
    note: "no udp_mtu or udp_mtu_try_proto in the rendered config (verified)"
    affects: [DES-SBC-0001]
  - id: F-7
    claim: "Trunk hostnames use DNS SRV (RFC 3263)"
    result: refuted
    note: "TO_TRUNK always sets the port, which skips SRV (verified)"
    affects: [DES-SBC-0001]
  - id: F-8
    claim: "Unmatched CANCEL and malformed requests get error replies"
    result: refuted
    note: "both dropped silently; 481 and 400 expected from trunks"
    affects: [DES-SBC-0001]
  - id: F-9
    claim: "Loops are detected beyond Max-Forwards"
    result: refuted
    note: "Max-Forwards 10 only; bounded by the single PBX next hop"
    affects: [DES-SBC-0001]
  - id: F-10
    claim: "SDP in PRACK and UPDATE goes through rtpproxy and the s= rewrite"
    result: untested
    affects: [DES-SBC-0001, FR-SBC-SEC-0004]
  - id: F-11
    claim: "TLS and SRTP are supported"
    result: refuted
    note: "planned (FR-SBC-SEC-0005); SAVP offers are relayed and likely fail"
    affects: [FR-SBC-SEC-0005]
  - id: F-12
    claim: "The SBC's deliberate RFC deviations are recorded in an ADR"
    result: refuted
    note: "spread across ADR-SBC-0008, ADR-SBC-0018 and DES-SBC-0004; no single record"
    affects: [ADR-SBC-0018, ADR-SBC-0008, DES-SBC-0004]
  - id: F-13
    claim: "Every form of an emergency call the PBX may send reaches the carrier"
    result: refuted
    note: "exact match after removing -.() only; 1911 and +1911 refused; the list takes digits only (verified); Kari's Law 47 CFR 9.16 checked on eCFR"
    affects: [DES-SBC-0004]
  - id: F-14
    claim: "Toll-fraud limits cover call length and single extensions"
    result: refuted
    note: "per-trunk concurrent/hourly only; counters reset on restart and failover"
    affects: [DES-SBC-0004]
  - id: F-15
    claim: "The SBC keeps call records"
    result: refuted
    note: "no acc/CDR; in the roadmap parking lot"
    affects: [DES-SBC-0003]
  - id: F-16
    claim: "Trunks have health checks, failover and registration support"
    result: refuted
    note: "IP-authenticated trunks only; no OPTIONS pings or failover"
    affects: [DES-SBC-0001]
  - id: F-17
    claim: "Remote phones behind port-changing NAT get audio"
    result: refuted
    note: "proven in RES-SBC-0004 and RES-SBC-0005; known limit"
    affects: [ADR-SBC-0002]
  - id: F-18
    claim: "The SBC keeps remote phones' NAT bindings open"
    result: partial
    note: "relies on the PBX's qualify and the phone's re-registration"
    affects: [DES-SBC-0001]
  - id: F-19
    claim: "rtpproxy is the right only media relay for 1.0"
    result: partial
    note: "sound on the firewall; rtpengine (remote, Linux) needed for SRTP, WebRTC, ICE and the NAT case; rtpproxy 3.2.0 and Kamailio 6.1.6 are newer than what we build"
    affects: [ADR-SBC-0002]
  - id: F-20
    claim: "Published packages carry provenance and an SBOM"
    result: refuted
    affects: [ADR-SBC-0007]
  - id: F-21
    claim: "Publishing can't silently stall, and the signing key has a rotation plan"
    result: refuted
    note: "scheduled publish missed 6 h on 2026-12-21; no rotation/compromise runbook"
    affects: [ADR-SBC-0006, ADR-SBC-0009]
  - id: F-22
    claim: "Devel, pre-release and final versions sort as intended in pkg"
    result: untested
    affects: [ADR-SBC-0005]
  - id: F-23
    claim: "The menu items the docs name exist"
    result: refuted
    note: "README and RB-SBC-0004 name Services > SBC > Trunks; Trunks is a tab (verified)"
    affects: [PRD-SBC-0001]
  - id: F-24
    claim: "The General form follows the setup order"
    result: refuted
    note: "PBX (required) comes last; firewall rules sit under Media relay"
    affects: [PRD-SBC-0001]
  - id: F-25
    claim: "Security settings are grouped by purpose"
    result: refuted
    note: "one 9-field block mixes bans, flood/scanners, the phone allow-list and alert thresholds"
    affects: [PRD-SBC-0001]
  - id: F-26
    claim: "Emergency settings have their own prominent place"
    result: refuted
    affects: [PRD-SBC-0001, DES-SBC-0004]
  - id: F-27
    claim: "Rarely used fields are marked advanced"
    result: refuted
    note: "no field in general.xml or dialogTrunk.xml uses advanced (verified)"
    affects: [PRD-SBC-0001]
  - id: F-28
    claim: "Labels and help text are short and self-explanatory"
    result: partial
    affects: [PRD-SBC-0001]
  - id: F-29
    claim: "The trunk dialog has a place for identity and routing settings"
    result: new
    affects: [PRD-SBC-0001]
  - id: F-30
    claim: "Global advanced settings have a home"
    result: new
    affects: [PRD-SBC-0001]
```
