---
id: RES-SBC-0003
title: "Free and paid editions: how others do it, and what limits us"
kind: research
status: concluded
date: 2026-12-21
owners: [Kevin Adams]
issue: 60
informs: [ADR-SBC-0014]
environment:
  opnsense: "26.7"
  kamailio: "6.1 (GPLv2)"
artifacts: ""
related: [ADR-SBC-0006, ADR-SBC-0009, ADR-SBC-0010, ADR-SBC-0011]
---

# RES-SBC-0003: Free and paid editions: how others do it, and what limits us

> **In short:** A paid edition of os-sbc is possible, the way Deciso,
> Zenarmor and others do it on OPNsense: the paid part is gated by who can
> download it, not by licence checks in open code. Kamailio's GPL means paid
> value must live outside Kamailio C modules, and the Kamailio source must be
> published whatever we charge for. Projects that moved free features behind
> a paywall drew lasting backlash; open code with a paid service or data
> feed did not.

## Question

Kevin asked whether os-sbc can have a free and a paid version. Before an ADR
can choose, we need to know:
- how the paid part can be gated on OPNsense;
- how other OPNsense plugins and VoIP projects split free from paid;
- what the GPL (Kamailio) and upstream policy allow;
- what has caused community backlash.

## Method

Desk research on 2026-12-21 by a research agent, from these sources:
- FreeBSD man pages and mailing lists;
- opnsense/core source;
- OPNsense and vendor docs;
- Kamailio's licence and mailing lists;
- the opnsense/plugins repo and the OPNsense forum.

The GNU site timed out, so the GPL points rest on the licence text as
commonly read, plus Kamailio developers' statements. **This is not legal
advice.** Sources are listed under each finding.

## Findings

**Gating a pkg repository** (F-1, F-2):
- `pkg` has no login options of its own. Each repository's `.conf` can pass
  environment variables to its fetcher (an `ENV {}` block). Those support:
  - basic or digest authentication (`HTTP_AUTH`, `user:pwd@` in the URL,
    `NETRC`);
  - TLS client certificates (`SSL_CLIENT_CERT_FILE`, `SSL_CLIENT_KEY_FILE`).
- **Known bugs:**
  - pkg fetches as `nobody`, so a root-only key file breaks client-cert
    auth;
  - one pkg release ignored the variables while pkg was moving to libcurl.
- Which fetcher OPNsense 26.7's pkg uses is not documented. **Test it in the
  lab before relying on it.**
- **How Deciso's Business Edition does it.** The key from System > Firmware
  becomes a secret path on the commercial mirror; OPNsense's core code
  appends it to the mirror URL. That field only drives OPNsense's own
  repository, so a third-party repository needs its own `.conf`.
- **GitHub Pages can't authenticate,** so a paid repository needs another
  host, or a secret-path scheme.
- Sources:
  - [pkg.conf(5)](https://man.freebsd.org/cgi/man.cgi?query=pkg.conf&sektion=5)
  - [fetch(3)](https://man.freebsd.org/cgi/man.cgi?query=fetch&sektion=3)
  - [nobody bug 214358](https://bugs.freebsd.org/bugzilla/show_bug.cgi?id=214358)
  - [OPNsense.php repo script](https://github.com/opnsense/core/blob/master/src/opnsense/scripts/firmware/repos/OPNsense.php)
  - [OPNsense firmware docs](https://docs.opnsense.org/manual/firmware.html)
  - [Business Edition shop page](https://shop.opnsense.com/product/opnsense-business-edition/)

**Models in use** (F-3, F-4):
- **Zenarmor:** the web UI is open source and the packet engine is closed.
  There is a forever-free tier; paid features need a licence key. It is
  delivered through a vendor plugin that adds Sunny Valley's own repository.
- **CrowdSec:** a free plugin, with paid blocklist tiers.
- **ET Pro:** a paid ruleset, plus a free edition you pay for with
  telemetry.
- **dSIPRouter** (Kamailio-based): high availability needs a subscription.
- Sources:
  - [Zenarmor FAQ](https://www.zenarmor.com/docs/support/faq)
  - [CrowdSec on OPNsense](https://www.crowdsec.net/integrations/opnsense)
  - [ET Pro telemetry](https://docs.opnsense.org/manual/etpro_telemetry.html)
  - [dSIPRouter](https://github.com/sccvn/dsiprouter)

**Backlash** (F-5):
- **Netgate (2023)** ended pfSense Plus's free Home+Lab licence.
- **Sangoma** kept FreePBX's commercial modules closed, and later released
  some as AGPLv3.
- Both drew lasting criticism. Models where the code stays open and the paid
  part is data or a service (ET Pro, CrowdSec) did not, as far as we found.
- Sources:
  - [Netgate TAC Lite announcement](https://www.netgate.com/blog/netgate-pfsense-plus-tac-lite-available-for-129-per-year)
  - [FreePBX community thread](https://community.freepbx.org/t/is-it-me-or-does-freepbx-now-seem-considerably-less-free/81888?page=2)
  - [Sangoma's open-source statement](https://www.freepbx.org/sangomas-commitment-to-open-source)

**The GPL and Kamailio** (F-6, F-7, F-8):
- **Plug-ins must be GPL.** Kamailio's `COPYING` says plug-ins are to be
  released under the GPL or a compatible free licence, and the project lead
  says a commercially licensed module isn't possible. **So a closed paid
  Kamailio C module is not an option.**
- **Separate programs are fine.** Kamailio developers say commercial
  software that talks to Kamailio over RPC or HTTP is fine, which matches
  the usual GPL reading that separate programs talking over sockets are not
  derivative works.
- **Routing scripts:** no project statement on plain `kamailio.cfg` files;
  they are probably our own work.
- **Source offer.** Distributing Kamailio binaries means providing the
  matching source, to free and paid users alike. That applies **today** to
  the packages we already publish (#61).
- Sources:
  - [Kamailio COPYING](https://raw.githubusercontent.com/kamailio/kamailio/master/COPYING)
  - [sr-users: commercial modules](https://kamailio.org/mailman3/hyperkitty/list/sr-users@lists.kamailio.org/message/72K5CDAH6HL4JEVV7MN42JU7NNAD67WC)
  - [sr-users: RPC and HTTP use](https://lists.kamailio.org/mailman3/hyperkitty/list/sr-users@lists.kamailio.org/message/X4I6VZVEXOSL27VQZBHNT56LDEWVOWMV)

**Upstream** (F-9):
- opnsense/plugins accepts only BSD-2-clause code.
- Vendor repositories reachable from a plugin are business partnerships with
  a very high bar; Sunny Valley is the only one.
- Plugins that use a paid service (ET Pro, Tailscale) are accepted.
- Source: [OPNsense forum, Feb 2026](https://forum.opnsense.org/index.php?topic=50914.0)

## What changes

- **ADR-SBC-0014 (Draft):** the edition options and a recommendation, for
  Kevin to decide.
- **#61:** publish the Kamailio source next to our packages. Needed
  regardless of editions.

## Machine-readable

```yaml
findings:
  - id: F-1
    claim: "A FreeBSD pkg repository can be limited to paying users with basic auth or TLS client certificates through the repo's ENV block"
    result: partial
    affects: [ADR-SBC-0014]
  - id: F-2
    claim: "OPNsense Business Edition gates its repository with a subscription key used as a secret URL path"
    result: confirmed
    affects: [ADR-SBC-0014]
  - id: F-3
    claim: "OPNsense plugins with a paid tier keep the plugin code open and gate the paid part by download, key or service"
    result: confirmed
    affects: [ADR-SBC-0014]
  - id: F-4
    claim: "Kamailio-based products charge for HA and enterprise features (dSIPRouter: HA needs a subscription)"
    result: confirmed
    affects: [ADR-SBC-0014]
  - id: F-5
    claim: "Moving free features behind a paywall (pfSense Plus Home+Lab, closed FreePBX modules) drew lasting backlash; open code with a paid service or data feed did not"
    result: confirmed
    affects: [ADR-SBC-0014]
  - id: F-6
    claim: "A closed-source paid Kamailio C module is allowed"
    result: refuted
    affects: [ADR-SBC-0014]
  - id: F-7
    claim: "Separate management code talking to Kamailio over RPC or HTTP may be closed source"
    result: confirmed
    affects: [ADR-SBC-0014]
  - id: F-8
    claim: "Distributing Kamailio binaries obliges us to provide the matching source, paid or not"
    result: confirmed
    affects: [ADR-SBC-0014, ADR-SBC-0010]
  - id: F-9
    claim: "opnsense/plugins upstream would carry a paid tier or a vendor repository for os-sbc"
    result: refuted
    affects: [ADR-SBC-0014]
  - id: F-10
    claim: "OPNsense 26.7's pkg honours HTTP_AUTH and SSL_CLIENT_* in a repo ENV block"
    result: untested
    reason: "Not documented; needs a lab test on the OPNsense VM if a paid repository is chosen"
    affects: [ADR-SBC-0014]
```
