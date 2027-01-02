---
id: TM-SBC-0001
title: "os-sbc threat model"
kind: threat-model
status: draft
date: 2026-11-26
owners: [Kevin Adams]
method: STRIDE per trust boundary
related: [PRD-SBC-0001, ADR-SBC-0003, ADR-SBC-0006, ADR-SBC-0008, ADR-SBC-0022, DES-SBC-0001, DES-SBC-0003, DES-SBC-0004, RES-SBC-0006, TST-SBC-0001, RB-SBC-0002, RES-SBC-0004]
---

# TM-SBC-0001: os-sbc threat model

> **In short:** An SBC faces the internet by design, so this lists what an
> attacker (or an accident) could do to it, what stops each one, and what
> risk is left. The four biggest: password guessing the PBX can't see,
> toll fraud through an open relay, audio hijacking at the relay, and
> settings that inject commands into the generated config.

## What we are protecting

| Asset | Why it matters |
|---|---|
| Calls through the trunk | **Toll fraud** is the classic VoIP loss, often thousands of dollars in a weekend |
| PBX extension passwords | Lead straight to toll fraud and eavesdropping |
| Call audio and metadata | Privacy; may be regulated |
| Being able to make calls at all | Phones are often a business's front door, and carry emergency calls |
| The firewall itself | os-sbc runs on the box that protects the whole network |
| The package signing key | Whoever holds it can push code to every install |
| The Flowroute test account | Toll fraud against our own account |

## Where the trust boundaries are

```mermaid
flowchart LR
    I((Internet)) -- "B1: SIP 5060/5061" --> K[Kamailio]
    I -- "B2: RTP relay range" --> R[rtpproxy]
    K -- "B3: SIP to PBX" --> P[PBX]
    A((Admin)) -- "B4: Web UI / API" --> U[OPNsense MVC]
    U -- "B5: configd, templates" --> K
    K -- "B6: control, JSON-RPC" --> R
    G((GitHub CI)) -- "B7: signed packages" --> F[Firmware / pkg]
    H((HA peer)) -- "B8: XMLRPC sync" --> U
```

| Boundary | In plain words |
|---|---|
| B1 | Anyone on the internet can send SIP to the firewall. |
| B2 | Anyone can send packets at the relay's port range. |
| B3 | The SBC hands traffic to the PBX, which may trust it too much. |
| B4, B5 | Admin settings become config files and service restarts. |
| B6 | Kamailio and rtpproxy control each other locally. |
| B7 | Packages travel from CI to every firewall. |
| B8 | The HA pair push settings to each other. |

## The biggest risks, in plain words

1. **Password guessing the PBX can't see** (THR-SBC-0003). Every guess
   reaches the PBX from the SBC's own address, so the PBX's fail2ban can't
   ban the real attacker. The SBC has to count failed logins per source and
   ban them itself. This should be done before anything faces the internet.
   **Done in alpha.1** (#57, DES-SBC-0001 4.1.1).
2. **Toll fraud through an open relay** (THR-SBC-0001). Stopped by one design
   rule: traffic from the internet only ever goes to the PBX. Its test is a
   release blocker.
3. **Audio hijacking at the relay, "RTP bleed"** (THR-SBC-0010). We don't yet
   know how rtpproxy behaves here; it needs a lab test.
4. **Settings that inject config** (THR-SBC-0015). Every field needs strict
   validation, and the tests feed it hostile input.

Testing on the production HA backup carries its own risk (THR-SBC-0022,
THR-SBC-0024); [RB-SBC-0002](../runbooks/RB-SBC-0002-prepare-ha-backup-for-testing.md)
is the procedure that keeps it safe.

The requirements this model asked for (FR-SBC-SEC-0006 to 0010, NFR-SBC-0007
and 0008) are in PRD-SBC-0001. New ones go under `proposed_requirements` in
the machine-readable section until the PRD takes them.

Revisit this document when a trust boundary changes (TLS, rtpengine, call
state replication, CDRs) and before every major release.

## Machine-readable

Authoritative threat register. STRIDE letters: S spoofing, T tampering, R
repudiation, I information disclosure, D denial of service, E elevation of
privilege. Residual risk: `low`, `medium`, `high`, `unknown`.

```yaml
threats:
  # B1: SIP from the internet
  - id: THR-SBC-0001
    boundary: B1
    stride: [E]
    title: "Toll fraud by open relay: INVITE to the SBC aimed at the carrier"
    mitigation: "Design rule: WAN traffic only ever goes to the PBX, never to a trunk (DES-SBC-0001 §1)."
    requirements: []
    tests: [I-NEG-1]
    residual: low
    note: "A regression would be severe, so I-NEG-1 blocks releases."
  - id: THR-SBC-0002
    boundary: B1
    stride: [S]
    title: "Spoofed trunk source: forged UDP from the carrier's address"
    mitigation: "Trunk traffic reaches the PBX only from the carrier LAN address (ADR-SBC-0022); the PBX trunk context routes to DIDs only. TCP/TLS trunks cannot be spoofed blind."
    requirements: [FR-SBC-PBX-0001]
    tests: [I-TRK-1]
    residual: medium
    note: "Document that the PBX trunk context must not allow outbound dialling."
  - id: THR-SBC-0003
    boundary: B1
    stride: [S, E]
    title: "Password guessing via REGISTER/INVITE, invisible to the PBX's own bans"
    mitigation: "SBC counts the PBX's 401/407 replies to requests that carried credentials (not stale nonces) and 403s to REGISTER, per WAN source, and drops a source silently for the ban time after N in M minutes; trunk sources are never banned (DES-SBC-0001 4.1.1)."
    requirements: [FR-SBC-SEC-0006]
    tests: [S-3]
    residual: low
    note: "Shipped in alpha.1 (#57); S-3 runs in CI. Left: an attacker spread over many addresses stays under N per address (THR-SBC-0004, #51); bans are lost on restart; a phone with a wrong password bans every phone behind the same NAT until the ban ends or is lifted (RB-SBC-0004)."
  - id: THR-SBC-0004
    boundary: B1
    stride: [D]
    title: "Flood of REGISTER, INVITE or OPTIONS"
    mitigation: "pike counts requests per WAN source that is neither a trunk nor on the remote-phone allow-list; over the flood limit (default 20 a second) the source joins the same temporary bans as authentication failures, and counts towards the ban-burst alert (DES-SBC-0001 4.1.2)."
    requirements: [FR-SBC-SEC-0001]
    tests: [S-1]
    residual: medium
    note: "Built in beta.1 (#103). A large distributed flood still saturates the WAN link, and an attacker spread over many addresses stays under the limit for each (#51). Forged sources: THR-SBC-0032."
  - id: THR-SBC-0005
    boundary: B1
    stride: [I]
    title: "Scanning and fingerprinting"
    mitigation: "Silent drop for an editable list of scanner user agents, matched case-insensitively on part of the header; with a remote-phone allow-list set, silent drop for every source outside it and the trunks; generic Server/User-Agent headers (DES-SBC-0001 4.1.3, 4.1.4)."
    requirements: [FR-SBC-SEC-0002, FR-SBC-SEC-0003]
    tests: [S-2, I-SEC-1]
    residual: low
    note: "Built in beta.1 (#103). A scanner that changes its User-Agent is not caught by the list; the flood limit and authentication bans still apply to it."
  - id: THR-SBC-0006
    boundary: B1
    stride: [I]
    title: "Internal addresses leak to the carrier in Via, Contact or SDP"
    mitigation: "topos (topos_htable storage) on both sides removes the PBX's Via and the internal Record-Route and points Contact at the SBC; uac replaces private or internal From/To hosts with the SBC's external address; Server/User-Agent become os-sbc in every request and reply from the PBX; rtpproxy rewrites the SDP addresses and the SDP session line becomes s=- (DES-SBC-0001 4.7, ADR-SBC-0018). P-Asserted-Identity and P-Preferred-Identity are removed toward remote phones, and an internal host in them becomes the SBC's external address toward carriers, on requests and replies (ADR-SBC-0019, #146)."
    requirements: [FR-SBC-SEC-0004]
    tests: [I-SEC-2]
    residual: low
    note: "Built in #104 for 1.0.0-beta.1 (CI I-SEC-2) after spike #140 (RES-SBC-0010); lab capture on the built package passed 2026-12-27 (#145), except P-Asserted-Identity carrying the PBX's management address, which #146 now removes toward phones and rewrites toward carriers (ADR-SBC-0019, CI I-SEC-2; lab capture passed 2026-12-27 on 1.0.0_221); the 2026-12-26 lab capture found the PBX's Via and Contact, the SBC's LAN Record-Route, private From/To hosts and the PBX's exact version on the WAN side. Left: the PBX's digest realm (a PBX setting, RB-SBC-0004 step 6, tried in the lab 2026-12-27), Call-ID (random from Asterisk), other SDP lines than s=, o= and c=, and a public host the PBX writes into P-Asserted-Identity. Remote-Party-ID, Diversion and History-Info stay untouched (RES-SBC-0011 F-4, 1.0)."
  - id: THR-SBC-0007
    boundary: B1
    stride: [T]
    title: "Malformed SIP exploiting a parser bug"
    mitigation: "sanity_check; Kamailio kept current through the deps pipeline; security fixes ship as patch releases."
    requirements: []
    tests: []
    residual: medium
  - id: THR-SBC-0008
    boundary: B1
    stride: [E]
    title: "Pre-loaded Route headers used to bounce traffic through the SBC"
    mitigation: "Route stripped on initial WAN requests (DES-SBC-0001 §4.4)."
    requirements: []
    tests: [I-NEG-3]
    residual: low
  - id: THR-SBC-0009
    boundary: B1
    stride: [I]
    title: "Eavesdropping on signalling"
    mitigation: "SIP over TLS on the WAN side (ADR-SBC-0021): TLS 1.2 or later for phones and trunks; a TLS trunk's certificate is checked for chain and host name unless turned off per trunk. Plain SIP stays available, so only sites and phones that move to TLS are covered."
    requirements: [FR-SBC-SEC-0005]
    tests: [I-SEC-3, I-SEC-12, I-SEC-13, I-SEC-14, T-TLS-3, T-CFG-7]
    residual: high
    note: "High while a site uses plain SIP, which stays the default. Built in #105, tested in CI, local runs and the lab (2026-12-29). With TLS in use, medium: media is still RTP in clear (SRTP in the parking lot), plain SIP stays open, and a trunk with its check turned off can be impersonated. A trunk with the check on is never called unchecked: without the name check in Kamailio it gets 503."

  # B2: RTP relay range
  - id: THR-SBC-0010
    boundary: B2
    stride: [I, T]
    title: "RTP injection or RTP bleed: the relay learns an attacker's address"
    mitigation: "Ports exist only during calls (ADR-SBC-0003); rtpproxy runs asymmetric with trunk SDP trusted, so it sends only to the SDP address and accepts RTP only from that host; no symmetric latching (CI-checked), except on the carrier media relay for trunks with media networks, whose port range pf opens only to those networks (ADR-SBC-0020; media networks wider than /16 are refused); a host inside a media network can still race that latch (measured in the lab: RES-SBC-0004 F-14), so the networks must be narrow; the LAN side resists bleed on both relays (F-9)."
    requirements: [FR-SBC-SEC-0009]
    tests: [S-5]
    residual: low
    note: "Lab, 2026-12-21 (RES-SBC-0004): with eir an attacker spraying the WAN relay port got nothing, before or during the call; with symmetric latching (w) one that arrived first took the call's audio. Residual would be high if w were ever turned on. Untested: the LAN side, and an attacker spoofing the carrier's media address."
  - id: THR-SBC-0011
    boundary: B2
    stride: [D]
    title: "Port exhaustion: many fake calls hold relay ports"
    mitigation: "Calls start only after the PBX accepts them; per-source dialog limit; media timeout."
    requirements: [FR-SBC-SEC-0008]
    tests: [S-4, T-FRAUD-6]
    residual: medium
    note: "Per-source limit built in #106 (DES-SBC-0004 section 11): 10 calls at once per WAN address that is not a trunk by default, checked before the call reaches the PBX or takes relay ports. Residual stays medium: many addresses together can still fill the relay range, and trunks are exempt."
  - id: THR-SBC-0012
    boundary: B2
    stride: [D]
    title: "Bandwidth abuse through the relay"
    mitigation: "Relay only forwards between the two negotiated endpoints."
    requirements: [FR-SBC-MEDIA-0001]
    tests: [I-MED-1]
    residual: low

  # B3: SBC to PBX
  - id: THR-SBC-0013
    boundary: B3
    stride: [E]
    title: "PBX trusts the SBC's address and skips authentication"
    mitigation: "Docs: the PBX authenticates phone traffic from the SBC's LAN address and allows only DID routing on the carrier trunk, which it identifies by the carrier LAN address alone (ADR-SBC-0008, ADR-SBC-0022, RB-SBC-0004 step 1)."
    requirements: [FR-SBC-REG-0001]
    tests: [I-REG-1]
    residual: medium
    note: "A PBX config mistake we can only document."
  - id: THR-SBC-0014
    boundary: B3
    stride: [S]
    title: "A LAN host pretends to be the PBX"
    mitigation: "REGISTER refused from the LAN; LAN-side requests accepted only from the configured PBX address."
    requirements: [FR-SBC-SEC-0007]
    tests: [I-NEG-2, I-SEC-4]
    residual: low
  - id: THR-SBC-0033
    boundary: B3
    stride: [E]
    title: "The PBX identifies a phone endpoint by the carrier LAN address, or the carrier trunk by the LAN address, so phone traffic is treated as the trusted, unauthenticated carrier"
    mitigation: "The SBC sends only calls from trunks from the carrier LAN address, and phone traffic only from the LAN address; it refuses a call to a remote phone that the PBX sends to the carrier LAN address, with a log line (ADR-SBC-0022 point 5). RB-SBC-0004 step 1 says to match the carrier address alone and never the LAN address. With trunks enabled and no carrier LAN address, carrier calls are refused rather than sent from the LAN address (point 7)."
    requirements: [FR-SBC-PBX-0001]
    tests: [I-PBX-2, I-PBX-3, T-CFG-4]
    residual: medium
    note: "Added with #181. Before ADR-SBC-0022 the same mistake was possible with the trunk port. The PBX's own configuration is outside the SBC's control: we document and check what we can."
  - id: THR-SBC-0034
    boundary: B1
    stride: [S, D]
    title: "Trunk health is wrong on purpose or by accident: an attacker blocks or spoofs the replies to the SBC's OPTIONS pings, or a carrier ignores OPTIONS, so a working trunk looks down (alerts, and with qualify gating on the PBX stops every outbound call, emergency calls included) or a dead one looks up"
    mitigation: "The state never changes call routing: a call goes to its trunk whatever the state (ADR-SBC-0024 point 9). Qualify gating is off by default, its help and RB-SBC-0004 warn that it stops emergency calls, and it has no effect while any trunk isn't probed. A spoofed reply has to match the ping's transaction (branch, Call-ID, From tag), which only the carrier's path sees. Kamailio's own 408 and 477 never count as replies. Probe can be turned off per trunk. The pings carry only the SBC's public identity (ADR-SBC-0018)."
    requirements: [FR-SBC-TRK-0004]
    tests: [T-TRK-1, I-TRK-8, I-TRK-9]
    residual: low
    note: "Added with #188. Someone who can drop the SBC's traffic to every carrier can stop the calls themselves anyway; gating only lets the PBX find out."

  - id: THR-SBC-0026
    boundary: B3
    stride: [E]
    title: "Outbound toll fraud through a compromised PBX, phone account or PBX misconfiguration"
    mitigation: "Per-trunk outbound limits, destination policy (international and premium blocked by default, emergency always allowed), alerts, and a kill switch at the SBC, the last point before the carrier. Checked in route TRUNK_OUT for every INVITE and MESSAGE to a trunk; unknown numbers refused (DES-SBC-0004)."
    requirements: [FR-SBC-SEC-0011, FR-SBC-SEC-0012, FR-SBC-SEC-0013, FR-SBC-SEC-0014, FR-SBC-SEC-0015]
    tests: [T-FRAUD-1, T-FRAUD-2, I-SEC-5, I-SEC-6, I-SEC-7, I-SEC-8, I-SEC-9]
    residual: medium
    note: "The PBX's own controls come first; the SBC limits the damage and raises the alarm. Raised by Kevin 2026-12-21 (#49). Limits and the hourly window live in each node's memory and restart from zero after an HA failover. Built in alpha.2 (#49) except the kill switch and the time-of-day policy (FR-SBC-SEC-0014, FR-SBC-SEC-0015), which come in beta.1. The kill switch was built in #102; its endpoint is under the full Services: SBC ACL only, and every change is audited and alerted. The time-of-day policy was built in #102 too: hostile hours fall back to the default window, never to every day (RES-SBC-0008 F-6)."

  - id: THR-SBC-0028
    boundary: B3
    stride: [E]
    title: "The carrier places a toll call on the SBC's behalf: a REFER towards the trunk, or a 3xx redirect answering a carrier's INVITE"
    mitigation: "REFER from the PBX towards a trunk refused with 403; a 3xx from the PBX on a trunk-in call replaced with 480 (DES-SBC-0004 section 5). The PBX then places the call itself, through the destination policy."
    requirements: [FR-SBC-SEC-0016]
    tests: [I-SEC-10]
    residual: low
    note: "The destination policy only sees calls the PBX sends; these two paths would skip it. Raised while designing #49."

  - id: THR-SBC-0029
    boundary: B3
    stride: [E]
    title: "A dialled number written to slip past the destination policy: *67 or other prefixes, separators, %-escapes, a tel: URI, or extra digits after an emergency number"
    mitigation: "Only sip/sips Request-URIs; separators removed; anything but +digits (at most 15) refused; emergency numbers match exactly, never by prefix; the Request-URI is never rewritten by the check (DES-SBC-0004 section 2)."
    requirements: [FR-SBC-SEC-0012]
    tests: [T-FRAUD-1, I-SEC-6]
    residual: low
    note: "Fail closed: a number the policy can't classify is refused. Raised while designing #49."

  - id: THR-SBC-0030
    boundary: B1
    stride: [D, R]
    title: "An attacker floods alerts to bury the real one, fill the log or run up mail; or a hostile From user part forges a line in the log"
    mitigation: "One ALERT per kind and trunk per 5 minutes, repeats logged at notice; alert lines carry only digits, the trunk's validated address, counts and a From user cut to 32 characters of [A-Za-z0-9+._-] (DES-SBC-0004 section 7)."
    requirements: [FR-SBC-SEC-0013]
    tests: [T-FRAUD-3, I-SEC-7]
    residual: low
    note: "Raised while designing #49."

  # B4/B5: admin UI, API, configd, templates
  - id: THR-SBC-0015
    boundary: B5
    stride: [T, E]
    title: "Config injection: a field value breaks out into kamailio.cfg or sbc.conf"
    mitigation: "Masks on every text field, typed fields for addresses and ports; the templates check every value against a strict pattern again and drop any that fail; sbc.conf values are shell-quoted and setup.sh re-checks the ones it writes out; hostile-input template tests (DES-SBC-0001 section 2)."
    requirements: [NFR-SBC-0007]
    tests: [T-CFG-6]
    residual: low
    note: "T-CFG-6 runs in CI since #57: two fixtures put a marker in every field, and none may reach a generated file. High without the tests."
  - id: THR-SBC-0016
    boundary: B4
    stride: [E]
    title: "Unprivileged OPNsense user changes SBC settings"
    mitigation: "ACL page-services-sbc; separate read-only ACL for the live-call page."
    requirements: [FR-SBC-SEC-0010]
    tests: [I-MON-4]
    residual: low
  - id: THR-SBC-0017
    boundary: B4
    stride: [I]
    title: "Live-call page shows phone numbers to users who should not see them"
    mitigation: "Read-only ACL; no call history stored in 1.0, and no per-call log lines: rtpproxy's per-call INFO lines are dropped by the SBC syslog filter (DES-SBC-0003 section 8, RES-SBC-0006 F-11)."
    requirements: [FR-SBC-SEC-0010]
    tests: [I-MON-4, T-MON-3]
    residual: low
  - id: THR-SBC-0032
    boundary: B1
    stride: [S, D]
    title: "Forged UDP sources get a third party's address flood-banned"
    mitigation: "Trunks and allow-listed networks are never flood-banned; scanner user agents are dropped, not banned, so a forged one bans nobody; bans end after the ban time and can be lifted (DES-SBC-0001 4.1.2, 4.1.3)."
    requirements: [FR-SBC-SEC-0001, FR-SBC-SEC-0003]
    tests: [S-1]
    residual: low
    note: "Added with #103. A forged flood costs only the forged address's own remote phones, for the ban time. Offices that matter belong on the allow-list."
  - id: THR-SBC-0027
    boundary: B4
    stride: [T, I]
    title: "Hostile From or To header values run script in an admin's browser on the live-call page"
    mitigation: "The helper keeps only the URI user part, cut at 64 characters, non-printable characters replaced; the page renders text, never HTML; at most 500 calls returned (DES-SBC-0003 section 3)."
    requirements: [FR-SBC-MON-0001, NFR-SBC-0007]
    tests: [T-MON-2]
    residual: low
    note: "Anyone on the internet writes these headers. Raised while designing #90."
  - id: THR-SBC-0031
    boundary: B5
    stride: [T, D]
    title: "After an upgrade the SBC keeps running the old configuration: a fix, a security fix included, never takes effect, because nobody restarts it or because an attacker keeps a call up so it is never idle"
    mitigation: "The SBC restarts itself once no calls are up; both pages show the stale configuration with Restart now; after 24 hours pending, os-sbc ALERT restart-pending, every 24 hours; release notes call out security fixes to restart at once (ADR-SBC-0016, DES-SBC-0001 section 2.1)."
    requirements: [FR-SBC-SVC-0003]
    tests: [T-SVC-2, I-SVC-3, I-SVC-5]
    residual: low
    note: "Found in the lab (#102): the kill switch was missing at runtime after an upgrade. The helper runs as root but sends only fixed read-only commands; its one action is configctl sbc restart. Raised while designing #111."

  # B6: Kamailio and rtpproxy control
  - id: THR-SBC-0018
    boundary: B6
    stride: [T]
    title: "Another local process controls rtpproxy or Kamailio"
    mitigation: "rtpproxy control on 127.0.0.1 only; Kamailio JSON-RPC FIFO mode 0600 in /var/run/kamailio (0750, kamailio:kamailio), so only Kamailio itself and root send commands; each reply goes to a FIFO the helper makes there for kamailio (0600) and removes, never world-writable (RES-SBC-0006 F-2, F-17). The live-view helper sends only a fixed list of read-only commands, and no API parameter reaches either daemon (DES-SBC-0003)."
    requirements: []
    tests: [T-MON-2]
    residual: low
    note: "rtpproxy's UDP control port accepts commands from any local process; the firewall runs no untrusted local users."

  # B7: package supply chain
  - id: THR-SBC-0019
    boundary: B7
    stride: [T, E]
    title: "Stolen signing key pushes malicious packages"
    mitigation: "Key only in a protected GitHub environment with required approval; rotation runbook."
    requirements: [NFR-SBC-0008]
    tests: [L-DOC-1]
    residual: medium
    note: "GitHub account compromise remains a single point; consider hardware-backed signing later."
  - id: THR-SBC-0020
    boundary: B7
    stride: [T]
    title: "Compromised dependency or CI action"
    mitigation: "Actions pinned to SHAs; Dependabot; deps built from opnsense/ports at pinned commits."
    requirements: []
    tests: [L-ALL]
    residual: medium
  - id: THR-SBC-0021
    boundary: B7
    stride: [E]
    title: "Our repository overrides an OPNsense package"
    mitigation: "Lower priority than the OPNsense repository; ship only packages OPNsense lacks (ADR-SBC-0006)."
    requirements: [FR-SBC-PKG-0001]
    tests: [I-PKG-1]
    residual: low

  # B8: HA sync and testing on the HA pair
  - id: THR-SBC-0022
    boundary: B8
    stride: [T]
    title: "Primary pushes its settings over the backup's test settings during a test"
    mitigation: "Turn off config sync on the primary before testing (RB-SBC-0002)."
    requirements: []
    tests: []
    residual: low
  - id: THR-SBC-0024
    boundary: B8
    stride: [D]
    title: "Testing on the production HA backup disrupts production"
    mitigation: "CARP left running so production still fails over; the test SBC binds only to the backup's own addresses, never CARP VIPs; devel packages removed and sync restored afterwards (RB-SBC-0002)."
    requirements: []
    tests: []
    residual: medium
    note: "While sync is off, a failover runs on the last synced config, so production changes are frozen for the test window."

  - id: THR-SBC-0025
    boundary: B7
    stride: [T, D]
    title: "Orphaned FreeBSD ports: rtpproxy, bcg729 and gsm have no ports maintainer"
    mitigation: "We build from opnsense/ports at a pinned release (ADR-SBC-0010) and can carry a port ourselves if FreeBSD drops it; rtpproxy itself is maintained upstream (Sippy)."
    requirements: []
    tests: []
    residual: medium
    note: "Watch the ports at each OPNsense release bump; security fixes may arrive late or not at all without a maintainer."

  # Secrets in development
  - id: THR-SBC-0023
    boundary: B7
    stride: [I]
    title: "Flowroute credentials, phone numbers or SIP traces with credentials end up in the repo, issues or logs"
    mitigation: "gitleaks in CI; fixtures use documentation addresses; bug template asks for redaction; credentials only in the PBX and protected CI environments."
    requirements: []
    tests: [L-ALL]
    residual: low

proposed_requirements: []   # all moved into PRD-SBC-0001 on 2026-11-27 (#8)
```
