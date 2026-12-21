---
id: ADR-SBC-0014
title: "Free and paid editions"
kind: adr
status: draft
date: 2026-12-21
deciders: [Kevin Adams]
supersedes: []
related: [RES-SBC-0003, ADR-SBC-0006, ADR-SBC-0009, ADR-SBC-0011, PRD-SBC-0001]
---

# ADR-SBC-0014: Free and paid editions

> **In short:** A draft for Kevin to decide. The recommendation is to keep
> os-sbc fully free and open source, everything that protects users
> included, and earn from support, services and later paid add-ons. Paid
> add-ons are separate code, downloaded from a private repository. Free
> features are never moved behind a paywall. The evidence is in
> RES-SBC-0003.

## Context

Kevin asked whether os-sbc can have a free and a paid version
(2026-12-21, #60). RES-SBC-0003 found the following.

**What limits us:**
- On OPNsense, the paid part is gated by who can download it: a private
  `pkg` repository, or Deciso-style secret paths. A licence check in open
  PHP is easily removed.
- Kamailio is GPLv2. A closed paid Kamailio C module isn't possible, and we
  must publish the Kamailio source for every binary we distribute (#61).
  Separate code that talks to Kamailio over RPC or HTTP may be closed.
- opnsense/plugins upstream takes only BSD-2-clause code, and won't carry a
  vendor repository for us.

**What others learned:**
- Netgate (pfSense Plus) and Sangoma (FreePBX modules) moved or kept
  features behind a paywall and drew lasting backlash.
- ET Pro and CrowdSec keep the code open and sell a service or data. They
  didn't draw that backlash.

KSA's own governance stance is the same: follow the original developers,
avoid Bitnami- and F5-style splits.

## Options

**A. One free edition; paid support and services.**
- The code is identical for everyone.
- KSA sells setup, carrier and PBX interop work, managed SBCs, and a
  support subscription. The subscription could include priority security
  fixes and help on the stable track (ADR-SBC-0011).
- No second repository and no gating.

**B. Open core: free `os-sbc`, plus paid add-on packages from a private
repository.**
- Add-ons are separate code that talks to Kamailio and rtpproxy over RPC or
  HTTP, never Kamailio C modules.
- They're delivered from a second repository gated by basic auth, a client
  certificate or a secret path (RES-SBC-0003 F-1, F-2). A small bootstrap
  package adds it, using a customer key.
- Candidates: live-call replication across HA (dSIPRouter charges for HA),
  multi-PBX or multi-tenant, CDR reporting and dashboards, a WebRTC/SRTP
  gateway with remote rtpengine.

**C. Paid data and service feeds, ET Pro / CrowdSec style.**
- The code stays the same for everyone.
- Customers pay for curated content:
  - carrier interop profiles (from the carrier simulation work, #58);
  - toll-fraud destination lists (high-risk and premium prefixes, kept up
    to date);
  - known-bad SIP source blocklists.

## Decision

*Draft, not decided.* **Recommendation: A now, and keep B and C open for
later.** The rules hold whichever is chosen:

1. **Everything that protects users stays free:**
   - toll-fraud limits, destination policy, alerts, kill switch;
   - bans and flood protection;
   - topology hiding;
   - firewall rules;
   - security fixes.
2. **No feature is ever moved from free to paid.** Paid means new and
   separate.
3. **Kamailio and rtpproxy packages stay in the public repository,** with
   their source published (#61).
4. **The free plugin stays BSD-2-clause,** so it could still go upstream.
   Paid code never lives in this repository.
5. **The free/paid line is public:** a table in the README, kept current.

## Consequences

- With A, nothing in the code or the repository changes. A support page and
  terms are the only work.
- Choosing B later needs:
  - a second repository on a host that can authenticate (GitHub Pages
    can't);
  - a bootstrap package for it;
  - a lab test that OPNsense 26.7's `pkg` honours `HTTP_AUTH` or
    `SSL_CLIENT_*` (RES-SBC-0003 F-10);
  - an add-on API boundary in the plugin.
- Choosing C later needs a feed format and an update job. The free edition
  keeps working with no feed, or with a basic free one.
- The PRD tags requirements by edition only once B or C is chosen.

## References

- RES-SBC-0003 (research and sources)
- #60 (this decision), #61 (GPL source publication), #58 (carrier profiles)
