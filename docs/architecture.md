---
id: ARC-SBC-0001
title: "os-SBC architecture overview"
kind: architecture
status: draft
date: 2026-11-26
owners: [Kevin Adams]
related: [ADR-SBC-0002, ADR-SBC-0003, ADR-SBC-0006, ADR-SBC-0008, PRD-SBC-0001, DES-SBC-0001, DES-SBC-0004, RB-SBC-0006, RES-SBC-0011]
---

# ARC-SBC-0001: os-SBC architecture overview

> **In short:** Kamailio and rtpproxy run on the firewall. Trunks and remote phones talk to the firewall, and the firewall talks to the PBX, so the PBX is never exposed to the internet. This page shows the pieces, the ports and how data flows.

Detail lives in [DES-SBC-0001](design/DES-SBC-0001-kamailio-routing.md) and the [ADRs](adr/README.md).

## What it is

os-SBC is an OPNsense plugin. It runs **Kamailio** (SIP signalling) and
**rtpproxy** (media relay) on the firewall, so the PBX on the LAN is never
exposed to the internet. Trunks and remote phones talk to the firewall; the
firewall talks to the PBX.

## Context

```mermaid
flowchart LR
    subgraph Internet
        TRK[SIP trunk provider<br/>e.g. Flowroute]
        RP[Remote phones]
        ATK[Scanners / attackers]
    end
    subgraph OPNsense["OPNsense firewall"]
        direction TB
        KAM[Kamailio<br/>SIP proxy]
        RTP[rtpproxy<br/>media relay]
        PF[pf]
        UI[Web UI / API<br/>configd]
    end
    subgraph LAN
        PBX[PBX<br/>FreePBX / Asterisk]
        LP[LAN phones]
    end
    TRK <-- SIP --> KAM
    RP <-- SIP --> KAM
    ATK -. dropped .-> PF
    KAM <-- SIP --> PBX
    TRK <-- RTP --> RTP
    RP <-- RTP --> RTP
    RTP <-- RTP --> PBX
    KAM -- control --> RTP
    UI -- templates, start/stop --> KAM
    UI -- templates, start/stop --> RTP
    LP <-- SIP/RTP, direct --> PBX
```

LAN phones keep talking to the PBX directly. Only traffic crossing the WAN
goes through the SBC.

## Components

| Component | Runs as | Role |
|---|---|---|
| **Kamailio 6.1** | `kamailio` user, `/usr/local/etc/rc.d/kamailio` | Stateful SIP proxy. Classifies traffic (trunk, remote phone, PBX), forwards it, adds Path for registrations, tracks dialogs, drives the media relay. Never a registrar or B2BUA (ADR-SBC-0008). |
| **rtpproxy 3.1** | `rtpproxy` user, `/usr/local/etc/rc.d/rtpproxy` | Bridge-mode media relay: one address on the LAN, one on the WAN. Allocates a port pair per call, frees it at the end. |
| **Carrier media relay** (ADR-SBC-0020) | a second rtpproxy, `rtpproxy` user, `/usr/local/etc/rc.d/rtpproxy_carrier` | Runs only when a trunk lists media networks. Same bridge layout, its own port range, symmetric latching for those trunks' calls. |
| **Remote rtpengine** (optional) | separate Linux host | Replaces rtpproxy when transcoding, SRTP termination or WebRTC is needed (later). |
| **Plugin MVC** | PHP in OPNsense's web stack | Model (`OPNsense/SBC`), settings and live-call pages, REST API under `/api/sbc/`. |
| **configd actions** | root, via configd | `sbc start/stop/restart/reload/status`, `sbc calls`, `sbc stats`. |
| **Templates** | rendered by configd | `kamailio.cfg`, `sbc.conf`, `rc.conf.d` entries. |
| **setup.sh** | root, before each start and at boot | Resolves interface addresses (or the CARP VIP), writes `sbc-local.cfg` and rtpproxy's rc settings. |
| **plugins.inc.d/sbc.inc** | OPNsense core hooks | Service registration, automatic pf rules, HA config sync. |

## Interfaces and ports (defaults)

| Where | Port | Protocol | Purpose |
|---|---|---|---|
| WAN address (or VIP) | 5060 | UDP, TCP | SIP from trunks and remote phones |
| WAN address (or VIP) | 5061 | TLS | SIP over TLS (beta.1, optional, off by default; ADR-SBC-0021) |
| WAN address (or VIP) | 10000–20000 | UDP | Media relay range. Only ports allocated to a live call answer. |
| WAN address (or VIP) | 21000–21999 | UDP | Carrier media range, only when a trunk lists media networks; pf allows those networks only (ADR-SBC-0020) |
| LAN address | 5060 | UDP, TCP | SIP to and from the PBX. Requests to the PBX over 1300 bytes go over TCP (#152). |
| Carrier LAN address (IP alias or CARP VIP) | 5060 | UDP, TCP | Carrier calls to and from the PBX: the PBX identifies the carrier trunk by this address (ADR-SBC-0022). Required when a trunk is enabled. |
| LAN address | 10000–20000 | UDP | Media relay range, PBX side |
| 127.0.0.1 | 7722 | UDP | rtpproxy control (Kamailio only) |
| 127.0.0.1 | 7723 | UDP | carrier media relay control (Kamailio only; ADR-SBC-0020) |
| `/var/run/kamailio/` | FIFO | — | Kamailio JSON-RPC for the live-call page |

The plugin adds pf rules for the WAN-side SIP ports and the relay range, to
*this firewall* only (ADR-SBC-0003). It never forwards ports to the PBX.

## Configuration flow

```mermaid
sequenceDiagram
    actor Admin
    participant UI as Web UI / API
    participant CFG as config.xml
    participant CD as configd
    participant SH as setup.sh
    participant K as Kamailio
    participant R as rtpproxy
    Admin->>UI: Save settings, Apply
    UI->>CFG: Validate model, write
    UI->>CD: template reload OPNsense/SBC
    CD-->>CD: render kamailio.cfg, sbc.conf, rc.conf.d
    UI->>CD: sbc restart
    CD->>SH: resolve addresses, write sbc-local.cfg + rtpproxy rc
    SH->>K: kamailio -c (config check)
    CD->>R: start
    CD->>K: start
    UI->>CD: filter reload (pf rules)
```

A config that fails `kamailio -c` is not started, and the UI shows the error
(FR-SBC-SVC-0002).

## Settings UI

One model (`SBC.xml`) behind four tabs and a dialog, laid out in setup
order (#153, RES-SBC-0011 F-23 to F-28). Every setting is explained in
RB-SBC-0006.

```mermaid
flowchart TB
    subgraph Menu["Services > SBC"]
        MS["Settings /ui/sbc"]
        MT["Trunks /ui/sbc#trunks"]
        ML["Live calls"]
        MF["Log File"]
    end
    MS --> G["General tab, form general.xml<br/>Enable, Network, PBX, Media relay"]
    MT --> T["Trunks tab: grid + dialogTrunk.xml"]
    MS --> S["Security tab, form security.xml<br/>Brute-force, Flood and scanners,<br/>Remote phones, Alert thresholds"]
    MS --> D["Dialling tab, form dialling.xml<br/>Numbering, Emergency"]
    G & S & D -- "Apply: one POST /api/sbc/settings/set" --> M[("SBC model<br/>general, pbx, security")]
    T -- "dialog save: *_trunk endpoints" --> M2[("SBC model<br/>trunks")]
```

- **Tabs follow the URL.** `index.volt` opens the tab named after `#`, so
  the Trunks menu entry is a link to `/ui/sbc#trunks`, as OPNsense's
  firmware page does. OPNsense drops the `#...` part before the ACL check,
  so the entry shows only to users with *Services: SBC*; the read-only
  *Live calls* ACL never sees it.
- **One save for three forms.** Apply merges the General, Security and
  Dialling forms into one request: one validation, one config change. On
  an error the page shows the first tab that has one. No setting left its
  model container, so there was no migration.
- **Advanced mode** hides the fields most sites never change (ports,
  double-NAT address, counting window, flood limit, scanner list, alert
  thresholds; in the trunk dialog warn percent and premium). The
  automatic firewall rules and every emergency setting stay visible.
- **Help text** is one or two sentences and names no ADR; the detail is
  in RB-SBC-0006.

## Live data flow

The live-call page polls `/api/sbc/live/calls`, `/stats` and `/bans` every
5 seconds. The API runs a configd action, which asks Kamailio over JSON-RPC
on a local FIFO (dialogs, statistics, bans) and rtpproxy over its control
socket (active sessions), and returns JSON. The helper sends only a
fixed list of read-only commands. Nothing is stored; it is a live view. A
separate read-only ACL covers the live page, its API and the dashboard
widget, but no settings or service control. Details:
[DES-SBC-0003](design/DES-SBC-0003-monitoring.md).

## Toll-fraud controls (alpha.2)

Every call the PBX sends to a carrier passes one Kamailio route, where the
SBC checks it before it becomes a dialog:
1. Emergency numbers always pass.
2. The kill switch blocks everything else while it is on. An admin turns it
   on or off at once, without a restart: the API saves the setting and a
   configd helper sets a flag in Kamailio (#102, DES-SBC-0004 section 6).
   Next, outside the trunk's business hours, the call raises an alert or
   is refused (`tmrec`, DES-SBC-0004 section 9, RES-SBC-0008).
3. The dialled number must be a plain number that the trunk's destination
   policy allows. The policy is two `mtree` prefix trees, rendered from the
   settings into `db_text` files in `/usr/local/etc/kamailio/sbc-policy/`:
   the numbering plan's classes, and every trunk's allowed and denied
   prefixes.
4. The trunk's concurrent and hourly limits must have room (`dialog`
   profiles, `htable` counters).

The carrier is not allowed to place calls for us through REFER or
redirects. Alerts are syslog lines in the SBC log, passed on by Monit or
remote syslog. Details: [DES-SBC-0004](design/DES-SBC-0004-toll-fraud.md).

## HA (beta.1)

Details: [DES-SBC-0005](design/DES-SBC-0005-ha.md), ADR-SBC-0023.

- Settings sync to the backup firewall through OPNsense's XMLRPC sync.
- The SBC's external, LAN and carrier LAN addresses are the pair's CARP
  VIPs, chosen in its settings. Kamailio and rtpproxy run only on the node
  that is master for all of them: a CARP hook starts them on master and
  stops them on backup, so after failover the new master answers on the
  same addresses.
- Calls in progress drop on failover in 1.0. Call-state replication (Kamailio
  `dmq`) is in the parking lot.

## Packaging

The plugin, Kamailio, rtpproxy and any libraries OPNsense lacks come from the
KSA package repository (ADR-SBC-0006). The plugin package depends on `kamailio`
and `rtpproxy`, so installing `os-sbc` from the plugin list pulls in both.

Kamailio is GPLv2, so we publish the source for everything we host. Each
`deps` build writes `os-sbc-deps-source.tar` from the same ports tree and
settings as the packages: the upstream distfiles, the FreeBSD port
directories with their patches, the ports framework and the exact
`make.conf`. It goes on the same `deps` release as the packages
(NFR-SBC-0010, #61). [SOURCE.md](../SOURCE.md) explains where to find it.
