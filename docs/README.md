# os-SBC documentation map

> **In short:** Start with the PRD (what we're building) and the
> architecture page (how it fits together). ADRs explain why each choice was
> made. Every document opens with a plain-English "In short"; lists that tools
> track live in a "Machine-readable" section at the bottom.

## Where to find things

| Document | Answers | ID | Status |
|---|---|---|---|
| [PRD](prd/PRD-SBC-0001-os-sbc-1.0.md) | What 1.0 must do, for whom, and how we know it worked | PRD-SBC-0001 | Draft |
| [Architecture overview](architecture.md) | How the pieces fit, ports, data flows | ARC-SBC-0001 | Draft |
| [ADRs](adr/README.md) | Why we chose each approach | ADR-SBC-0001 to 0016 | 0001, 0002, 0004–0013, 0015, 0016 Accepted; 0003 Proposed; 0014 Draft |
| [Kamailio routing design](design/DES-SBC-0001-kamailio-routing.md) | How each SIP message is routed and media relayed | DES-SBC-0001 | Draft |
| [Test lab design](design/DES-SBC-0002-test-lab.md) | The Proxmox lab: VMs, networks, addresses | DES-SBC-0002 | Draft |
| [Monitoring design](design/DES-SBC-0003-monitoring.md) | Live calls, load, dashboard widget, logs, read-only view | DES-SBC-0003 | Draft |
| [Toll-fraud design](design/DES-SBC-0004-toll-fraud.md) | Outbound limits, destination policy, alerts, kill switch | DES-SBC-0004 | Draft |
| [HA design](design/DES-SBC-0005-ha.md) | Settings sync and running on the CARP master of an HA pair | DES-SBC-0005 | Draft |
| [Test plan](testing/test-plan.md) | What is tested, where, and which requirement each test proves | TST-SBC-0001 | Draft |
| [Threat model](security/threat-model.md) | What could go wrong and what stops it | TM-SBC-0001 | Draft |
| [Release runbook](runbooks/RB-SBC-0001-cut-a-release.md) | How to cut and ship a release | RB-SBC-0001 | Active |
| [HA backup test runbook](runbooks/RB-SBC-0002-prepare-ha-backup-for-testing.md) | How to use the HA backup firewall for testing safely | RB-SBC-0002 | Draft |
| [Lab OPNsense first boot](runbooks/RB-SBC-0003-lab-opnsense-first-boot.md) | Setting up the lab firewall by hand, once | RB-SBC-0003 | Draft |
| [PBX setup behind os-sbc](runbooks/RB-SBC-0004-set-up-the-pbx-behind-os-sbc.md) | Carrier trunk and remote phone settings on the PBX (Asterisk / FreePBX and others) | RB-SBC-0004 | Draft |
| [SBC alerts by email or syslog](runbooks/RB-SBC-0005-send-sbc-alerts-by-email-or-syslog.md) | Monit email and remote syslog for the toll-fraud and attack alerts | RB-SBC-0005 | Draft |
| [Configure os-sbc](runbooks/RB-SBC-0006-configure-os-sbc.md) | Every setting: which tab, what it does, which are in advanced mode | RB-SBC-0006 | Draft |
| [Routing lab spike](research/RES-SBC-0001-kamailio-routing-lab-spike.md) | What the lab proved about the routing design, and what it changed | RES-SBC-0001 | Concluded |
| [Contact rewrite spike](research/RES-SBC-0002-contact-rewrite-lab-spike.md) | How the PBX reaches remote phones without Path | RES-SBC-0002 | Concluded |
| [Editions research](research/RES-SBC-0003-free-and-paid-editions.md) | Free and paid editions: how others do it, what limits us | RES-SBC-0003 | Concluded |
| [Carrier media and latching](research/RES-SBC-0004-carrier-media-and-latching.md) | Carriers with separate media servers, and whether an attacker can take a call's audio | RES-SBC-0004 | Concluded |
| [Remote phone latching](research/RES-SBC-0005-remote-phone-latching.md) | How the relay can follow a remote phone behind a port-changing NAT without RTP bleed | RES-SBC-0005 | Concluded |
| [Monitoring lab spike](research/RES-SBC-0006-monitoring-lab-spike.md) | The monitoring design checked on the lab firewall: JSON-RPC, dialog list, rtpproxy, widgets, syslog | RES-SBC-0006 | Concluded |
| [Toll-fraud lab spike](research/RES-SBC-0007-toll-fraud-lab-spike.md) | The toll-fraud design checked on the lab firewall: mtree policy, dialog profiles, REFER, 3xx, Monit, remote syslog, Flowroute | RES-SBC-0007 | Concluded |
| [Time-of-day lab spike](research/RES-SBC-0008-time-of-day-lab-spike.md) | Business hours with tmrec: rules, time zones, bad input, cost | RES-SBC-0008 | Concluded |
| [Ending calls before a stop](research/RES-SBC-0009-ending-calls-before-a-stop.md) | How the SBC ends answered and ringing calls before it stops, phones behind NAT included | RES-SBC-0009 | Concluded |
| [Topology hiding lab spike](research/RES-SBC-0010-topology-hiding-lab-spike.md) | topos on both sides, uac host rewrites and product headers in the lab: what reaches the WAN, and the expiry rules of topos_htable | RES-SBC-0010 | Concluded |
| [Design review 2026-12-27](research/RES-SBC-0011-design-review-2026-12-27.md) | RFC conformance, SBC and Kamailio best practice, and opinions on past ADRs: findings, candidate UI settings and decisions to make | RES-SBC-0011 | In progress |
| [Carrier connections from any port](research/RES-SBC-0012-carrier-connections-from-any-port.md) | Why TCP and TLS carrier calls fail with 477 for 60 s after the SBC closes the connection, and a Kamailio change drafted, then dropped for ADR-SBC-0022 (#172) | RES-SBC-0012 | Concluded |
| [Carrier LAN address lab spike](research/RES-SBC-0013-carrier-lan-address-lab-spike.md) | A second LAN address for carrier traffic, with `tcp_reuse_port` off, ends the 477s after a restart on both legs (ADR-SBC-0022, #172) | RES-SBC-0013 | Concluded |
| [Roadmap](../ROADMAP.md) | Milestones, ideas parking lot, resolved items | — | Living |
| [Contributing](../CONTRIBUTING.md) | How to work in the repo | — | Living |

## How every document is laid out

1. **Front matter**: a small YAML header (ID, status, date, related IDs).
   GitHub shows it as a table at the top. It's for tools; you can skip it.
2. **In short**: two to four plain sentences. Read this first.
3. **Body**: written for people.
4. **Machine-readable** (PRD, test plan, threat model, research notes): the full list
   of requirements, tests, threats or findings as YAML. This is the authoritative copy;
   the body summarises it in words.

IDs carry the project slug (`ADR-SBC-0004`, `FR-SBC-MEDIA-0001`) so they never
clash with other KSA projects. The full scheme is in
[ADR-SBC-0001](adr/ADR-SBC-0001-record-architecture-decisions.md).

A design doc moves from Draft to Approved when its **[verify]** items are
resolved in the lab, and is updated (not replaced) as the code changes.

A research note (`docs/research/`, ADR-SBC-0013) records what a spike or a
piece of research found, and on which versions. Each doc it changes cites it.
Once concluded it isn't rewritten: later results go in a dated update or a
new note.

## Checking the docs

```bash
uv run tools/check_docs.py            # structure, IDs, references, coverage
uv run tools/check_docs.py --matrix   # which tests prove which requirement
```

It will run in CI on every pull request once the `lint` job exists. New
documents start from the `template.md` in each folder.
