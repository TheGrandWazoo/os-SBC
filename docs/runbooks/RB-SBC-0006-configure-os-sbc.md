---
id: RB-SBC-0006
title: "Configure os-sbc: every setting, where it is and what it does"
kind: runbook
status: draft
date: 2026-12-28
owners: [Kevin Adams]
related: [ARC-SBC-0001, DES-SBC-0001, DES-SBC-0004, DES-SBC-0005, RB-SBC-0004, RB-SBC-0005, RES-SBC-0011, ADR-SBC-0021, ADR-SBC-0022, ADR-SBC-0023]
---

# RB-SBC-0006: Configure os-sbc: every setting, where it is and what it does

> **In short:** Set the SBC up from **Services > SBC > Settings**, tab by
> tab: General first, then Trunks, then Security and Dialling if the
> defaults don't suit you. This page explains every setting in more detail
> than the help text on the page, and says which ones only show in
> **advanced mode**.

## Before you start

- os-sbc is installed (README, *Install*).
- You know the PBX's address on the internal network, and your carriers'
  SIP server addresses and the networks their calls come from.
- The PBX side is in [RB-SBC-0004](RB-SBC-0004-set-up-the-pbx-behind-os-sbc.md).

The settings page has four tabs. **Services > SBC > Trunks** opens the
Trunks tab directly. Fields marked *advanced* below only show after you
turn on **advanced mode** at the top of their tab or dialog. Their defaults
suit most sites.

```mermaid
flowchart LR
    M["Services > SBC"] --> S["Settings"]
    M --> T["Trunks<br/>(opens the Trunks tab)"]
    M --> L["Live calls"]
    M --> F["Log File"]
    S --> G["General<br/>Enable, Network, SIP over TLS,<br/>PBX, Media relay"]
    S --> TR["Trunks<br/>one dialog per carrier"]
    S --> SE["Security<br/>Brute-force protection, Flood and scanners,<br/>Remote phones, Alert thresholds"]
    S --> D["Dialling<br/>Numbering, Emergency"]
    T --> TR
```

**Apply** saves the General, Security and Dialling tabs together and
restarts the SBC with the new settings. If a field is wrong, nothing is
saved and the page switches to the tab with the error. A trunk is saved
when you save its dialog, and takes effect on the next Apply. Apply and
every restart clear all bans.

## Steps

### 1. General

| Setting | What it does |
|---|---|
| **Enable** | Starts Kamailio and rtpproxy now and at boot. Carrier calls and remote phones' registrations and calls then go to the PBX, and the PBX's outbound calls go to your trunks. |

**Network**

| Setting | What it does |
|---|---|
| **External interface** | Where carriers and remote phones reach the SBC, usually WAN. |
| **Internal interface** | Where the PBX sits, usually LAN. The PBX is never exposed on the external interface. |
| **Advertised external address** *(advanced)* | Only when this firewall sits behind another router (double NAT): the public IPv4 address that router uses. Kamailio and rtpproxy put it in SIP and SDP instead of the external interface's own address. Leave it empty otherwise. |
| **SIP port** *(advanced)* | The SIP port on both interfaces. 5060 is the standard. |
| **Automatic firewall rules** | Lets SIP (UDP and TCP), the TLS port while TLS is on, and the media range in on the external interface while the SBC is enabled. The rules show under Firewall > Rules as automatic rules, after your own rules, so a block rule of yours still wins. **Warning:** with this off, nothing reaches the SBC from the internet until you write rules of your own. Turn it off only to write stricter rules, for example to allow only your carriers and known phone networks. |

**SIP over TLS**

| Setting | What it does |
|---|---|
| **Enable TLS** | Adds a TLS listener on the external interface, next to plain SIP. Remote phones can then register and call over TLS, and trunks can use TLS. The PBX side stays plain SIP. Off by default. |
| **Certificate** | The SBC's certificate, from **System > Trust > Certificates**, with its private key. Phones and carriers check it, so use one for a name they reach the SBC by (for example from the ACME client), or one from a CA your phones trust. Required while TLS is on. See *Certificates for TLS* below. |
| **TLS port** *(advanced)* | The TLS port on the external interface, 5061 by default. It must differ from the SIP port, and lie outside both media ranges. |

**PBX**

| Setting | What it does |
|---|---|
| **PBX address** | The PBX's IPv4 address on the internal network. Required when the SBC is enabled. Registrations and calls from the internet go here, and only this address may use the SBC from the internal network. The PBX stays the registrar and checks every password. |
| **PBX phone port** *(advanced)* | The PBX's SIP port for phones (5060). Remote phones' registrations and calls arrive there. |
| **Carrier LAN address** | Required when a trunk is enabled. A second IPv4 address on the internal interface, chosen from the virtual IPs: add it first under **Interfaces > Virtual IPs** as an IP alias, or on an HA pair as a CARP VIP on both nodes with the same VHID group and failover as the LAN VIP (RB-SBC-0002). Carrier calls reach the PBX from it, so the PBX tells them from phone calls by address. On the PBX, identify the carrier trunk by this address alone and send outbound carrier calls to it; never identify a phone by it (RB-SBC-0004 step 1). The page won't save an enabled trunk without it, and the SBC won't start if the address is not on the internal interface. An install upgraded from the old *PBX trunk port* keeps serving phones but refuses carrier calls until it is set (ADR-SBC-0022). |

**Trunk health**

The SBC sends OPTIONS to every UDP and TCP trunk with **Probe** on, and
logs an `os-sbc ALERT trunk-down` line when one stops answering and
`trunk-up` when it answers again (RB-SBC-0005 sends them by email). Live >
Trunks shows each trunk as Up, Down or Not probed. Calls still go to a
trunk that is down: the SBC only reports the state.

| Setting | What it does |
|---|---|
| **PBX qualify follows trunk health** | Off by default: the SBC answers the PBX's qualify OPTIONS itself, so the PBX's trunk always shows available. On, the SBC answers them only while at least one trunk answers its pings, so the PBX marks its carrier trunk unavailable when every carrier is down. It has no effect while any enabled trunk isn't probed (Probe off, or TLS). **Warning:** while every trunk is down, the PBX then refuses every outbound call, emergency calls included, even ones the carrier might still have taken. |
| **Qualify answer while every trunk is down** *(advanced)* | No answer (the default) works with every PBX: Asterisk counts any reply, even 503, as reachable. 503 Service Unavailable is for a PBX that treats it as unavailable. |
| **Ping interval (seconds)** *(advanced)* | How often each trunk is pinged, 30 s by default. |
| **Missed pings before down** *(advanced)* | Pings in a row that get no answer, a timeout or a 5xx before the trunk is down, 3 by default. A UDP ping counts as missed about 32 s after it is sent, so with the defaults a dead carrier is reported after about 90 to 120 s. |
| **Replies before up** *(advanced)* | Answered pings before a trunk that is down is up again, 1 by default. |

**Media relay** *(advanced)*

| Setting | What it does |
|---|---|
| **First media port**, **Last media port** | The UDP range rtpproxy uses to relay call audio. Each call holds its ports only while it is up. Two ports per call: 10000 to 20000 allows about 5000 calls. |
| **First carrier media port**, **Last carrier media port** | A second range, used only for calls on trunks that list **Media networks**, by a second relay (the *SBC carrier media relay* service). The firewall opens it only to those networks. It must not overlap the media range or include the SIP port. 21000 to 21999 (the default) allows about 500 calls. Nothing runs on it while no trunk lists media networks. |

### 2. Trunks

One entry per carrier. **Enable** turns a trunk on; a trunk that is not
enabled is kept but takes no calls.

| Setting | What it does |
|---|---|
| **Description** | A name for the trunk, such as the carrier's name. Alerts and the live page use it. |
| **Address**, **Port** | The carrier's SIP server, an IPv4 address or a hostname, and its port. An empty port means 5060, or 5061 for TLS. The PBX's outbound calls for this trunk go here. Outbound calls the PBX addresses to the SBC itself go to the first enabled trunk. For TLS, give the hostname the carrier's certificate is issued for: the SBC checks the certificate against it. |
| **Transport** | UDP (the default), TCP or TLS: how the SBC sends this carrier the PBX's calls. TLS needs **Enable TLS** on in General. Calls from the carrier are recognised by their source address whatever transport they use. |
| **Probe** | On by default: the SBC pings the carrier with OPTIONS to see that it is up (General > Trunk health). Any reply counts, a 403 or 404 included, except a timeout and a 5xx. Turn it off for a carrier that ignores or limits OPTIONS; the trunk then shows Not probed and always counts as up. TLS trunks are never pinged: the ping couldn't check the carrier's certificate the way calls do. |
| **Check certificate** *(advanced, TLS only)* | On by default: the carrier's certificate must come from a trusted CA and match the trunk's address, or the call fails. **Warning:** turn it off only for a lab or a carrier that gives you no usable certificate; anyone in the path could then pose as the carrier. |
| **Inbound networks** | The addresses or networks the carrier's calls come from, such as 203.0.113.0/24. Calls from them are carrier calls; everything else is treated as a phone. Required when the address is a hostname (the SBC never trusts DNS for this). Otherwise the address itself is used. Carriers often send from addresses other than the one you dial: add their published signalling ranges. |
| **Media networks** *(advanced)* | Leave empty unless the carrier sends call audio from servers its SDP doesn't name, which shows as calls with no inbound audio from that carrier. List every network it sends audio from, as narrow as the carrier documents; wider than /16 is refused. This trunk's calls then use the carrier media range, which only these networks can reach, and the relay follows the first audio it gets from them. A host inside these networks could take a call's audio, so never list a cloud provider's whole block. |
| **Concurrent outbound calls** | The most calls from the PBX to this carrier at once, ringing calls included. A call over the limit gets 503, so a PBX with a second route can try it. Emergency calls are never refused. |
| **New outbound calls per hour** | The most new calls to this carrier in any 60 minutes. A stolen phone account can run up a large bill in an hour; this caps it. |
| **Warn at this share of a limit (%)** *(advanced)* | Logs an `os-sbc ALERT outbound-warning` line when either limit reaches this percentage (default 80). |
| **Allow international** | Lets calls to other countries through, including the Caribbean area codes that look like US numbers but bill as international. Off by default: most toll fraud is international. |
| **Allow premium rate** *(advanced)* | Lets calls to 900, 976 and personal (5XX, 700) numbers through. Off by default. |
| **Allowed prefixes**, **Denied prefixes** | Numbers starting with these pass or are refused, such as +44 or a single number. Write them in E.164 with a leading + (+1 for North America). With the *Other* numbering plan only allowed prefixes pass. The longest matching prefix in either list wins, so +1876 can be denied while +1 is allowed. |
| **Outside business hours** | Off, Alert (the call goes through with an `os-sbc ALERT after-hours` line) or Refuse (403 and an alert). Emergency numbers always go through, and a call already up is not ended when the hours end. |
| **Business days**, **start**, **end** | The days and hours (HH:MM) that count as business hours, in the firewall's time zone (System > Settings > General). The end must be later than the start on the same day; 24:00 is the end of the day, and hours can't run past midnight. After changing the time zone, restart the SBC: a running SBC keeps the zone it started with. |

### 3. Security

**Brute-force protection**

| Setting | What it does |
|---|---|
| **Failed logins before a ban** | Bans an internet address after this many wrong passwords, as the PBX reports them. The PBX only sees the SBC's address, so it can't ban attackers itself. Carriers are never banned, and a phone's first login challenge and stale nonces don't count. |
| **Counting window (minutes)** *(advanced)* | Failures are counted from the first one for this many minutes, then the count starts again. |
| **Ban time (minutes)** | How long a banned address gets no answer at all. **Services > SBC > Live calls** lists the bans and when each ends. |

**Flood and scanners**

| Setting | What it does |
|---|---|
| **Flood limit (requests a second)** *(advanced)* | Bans an internet address that sends more SIP requests a second than this, for the ban time. The limit is approximate: up to three times as many may pass first. One phone sends a few a second at most; scanners send hundreds. Carriers and remote-phone networks are never flood-banned. |
| **Drop SIP scanners** | Gives no answer at all to known SIP scanners, recognised by their User-Agent. Scanners learn nothing, not even that a SIP service is here. The address is not banned. |
| **Scanner User-Agents** *(advanced)* | A request whose User-Agent contains any of these, in any letter case, is dropped while **Drop SIP scanners** is on. If one of your phones matches, remove that entry. |

**Remote phones**

| Setting | What it does |
|---|---|
| **Remote-phone networks** | Optional: the only internet addresses or networks remote phones may use, such as your offices' public addresses. Anything else that is not a carrier gets no answer (logged at most once every 10 minutes per address). These networks are never flood-banned, but wrong passwords still ban them. Empty lets phones in from anywhere. |
| **Calls at once from one address** | The most calls, ringing or answered, that one internet address other than a carrier may hold (default 10). One more gets 503 "Call limit reached" and an `os-sbc ALERT limit-source` line, at most once every 5 minutes per address; the address is not banned. Phones behind one office NAT share its address, so set it to that office's busiest hour. **Services > SBC > Live calls** shows the busiest addresses against the limit and the refusals in the last hour. |

**Alert thresholds** *(advanced)*

| Setting | What it does |
|---|---|
| **Alert at this many bans in 10 minutes** | Logs an `os-sbc ALERT ban-burst` line when this many addresses are banned within 10 minutes. |
| **Alert at this many wrong passwords in 10 minutes** | Logs an `os-sbc ALERT auth-burst` line when this many wrong passwords arrive within 10 minutes from all addresses together. It catches a guessing attack spread over many addresses, each staying under its own ban limit. |

### 4. Dialling

**Numbering**

| Setting | What it does |
|---|---|
| **Numbering plan** | How dialled numbers are read. *North American* sorts them into domestic, toll-free, international, premium and service numbers, and each trunk's settings say which pass. *Other* passes only each trunk's allowed prefixes. |

**Emergency** (never hidden)

| Setting | What it does |
|---|---|
| **Emergency numbers** | Numbers that always reach the carrier, whatever the limits, the kill switch and the destination settings say. With the North American plan, 1 or +1 in front also counts, so 911, 1911 and +1911 all pass; 9115551234 does not. 933 is the US emergency address test number. |
| **Alert on every emergency call** | Logs an `os-sbc ALERT emergency-call` line for each emergency call, so the alert email or syslog tells someone on site that help was called. Kari's Law requires that notification from the phone system. On by default. |

To have alerts emailed or sent to syslog, see
[RB-SBC-0005](RB-SBC-0005-send-sbc-alerts-by-email-or-syslog.md).

### 5. Certificates for TLS

TLS works in both directions, with a different certificate for each:

- **Inbound** (phones, and carriers that connect to the SBC): the SBC
  shows the certificate chosen in General. The SBC sends its CA chain with
  it, taken from the certificate's issuer under **System > Trust >
  Authorities**. Phones must trust the CA that issued it.
- **Outbound** (the SBC calling a TLS trunk): the carrier shows its
  certificate, and the SBC checks it against the firewall's CA bundle. That
  bundle holds the usual public CAs, plus every CA added under **System >
  Trust > Authorities**.

```mermaid
flowchart LR
    phone["Remote phone"] -- "checks the SBC's certificate<br/>(needs its CA)" --> sbc["SBC TLS listener"]
    sbc -- "checks the carrier's certificate<br/>(firewall CA bundle + name)" --> carrier["TLS trunk"]
    trust["System > Trust"] -- "certificate + chain" --> sbc
    trust -- "Authorities, in the CA bundle" --> sbc
```

- **A certificate from the ACME client** (Let's Encrypt and others): in
  **Services > ACME Client > Automations**, add an automation that runs the
  system command **Reload SBC TLS certificate**, and attach it to the
  certificate. A renewal then reaches the SBC within seconds, with calls
  and open connections kept. Without the automation, an hourly job picks
  the renewal up.
- **A certificate replaced by hand** in System > Trust is picked up within
  the hour, or at once with `configctl sbc reload_tls`.
- **A privately issued SBC certificate** (your own CA, or self-signed):
  load that CA onto every TLS phone, or the phones refuse the connection.
- **A carrier with a private or self-signed CA:** add the carrier's CA
  under **System > Trust > Authorities**. The SBC trusts it within the hour,
  or at once with `configctl sbc reload_tls`. The firewall then trusts that
  CA everywhere, so add only CAs you get from the carrier itself.
- **A carrier that doesn't send its intermediate certificate:** add the
  intermediate under **System > Trust > Authorities** and turn on **Store
  intermediate certificates** in **System > Trust > Settings**. Otherwise
  OPNsense leaves intermediates out of the CA bundle.
- **An expired or broken SBC certificate** turns TLS off, with an
  `os-sbc: TLS ...` line in the log naming the certificate and the reason.
  Plain SIP and calls keep working. A certificate that expires within 14
  days logs a warning once a day.

### 6. An HA pair

On two firewalls with CARP, the SBC runs on the CARP master only, on the
pair's shared addresses, and the backup takes over when the master fails
(ADR-SBC-0023). Calls that are up when it fails over are lost; new calls
work on the new master.

1. Under **Interfaces > Virtual IPs**, add a CARP VIP on the WAN and one on
   the LAN, plus a second LAN CARP VIP for the carrier LAN address if you
   use trunks. Give all three the same settings on both firewalls; the HA
   sync copies them.
2. On the master, in advanced mode under **General**, set **External
   address** to the WAN CARP VIP and **LAN address** to the LAN one, and
   **Carrier LAN address** to the second LAN CARP VIP. Leave **Advertised
   external address** as it was.
3. Point phones, the PBX and the carrier at the VIPs, never at a
   firewall's own addresses.
4. Under **System > High Availability > Settings**, tick **SBC (os-sbc)**
   and sync. The backup's SBC stays stopped, with one line in its log:
   `os-sbc: CARP backup here (...); the SBC runs on the CARP master only and
   stays stopped on this firewall`. That is expected.

To upgrade the pair, update the backup first: its SBC isn't running, so
nothing restarts. Then update the master, which restarts its SBC once no
calls are up. To switch at once instead, put the master in CARP
maintenance mode (**Interfaces > Virtual IPs > Status**) before you update
it, and leave maintenance mode afterwards.

## If something goes wrong

- **Apply does nothing and the page jumps to another tab:** a field on
  that tab is wrong and is marked in red; fields in advanced mode show
  themselves when they have an error. Nothing was saved.
- **Services > SBC > Trunks is missing from the menu:** your account has
  only the read-only *Live calls* permission. An administrator must grant
  *Services: SBC*.
- **A setting from an older guide is not where it says:** since 1.0.0-beta.1
  the settings that were on General under *Security* and *Outbound calls*
  are on the **Security** and **Dialling** tabs, and some are in advanced
  mode (#153; the reasons are in RES-SBC-0011 F-23 to F-28).
- **A trunk with media networks has calls with no audio:** check that the
  *SBC carrier media relay* service is running (System > Diagnostics >
  Services, or the status line on Live calls), and that the firewall log
  shows no blocked UDP to the carrier media range. Audio from an address
  outside the media networks is blocked by design: add that network if the
  carrier documents it.

- **A trunk shows Down on Live > Trunks, but calls to it work:** the
  carrier doesn't answer OPTIONS, or answers them with a 5xx. Turn
  **Probe** off for that trunk; it then shows Not probed. If the PBX's
  qualify follows trunk health, do it soon: once every trunk is down, the
  PBX stops sending calls.
- **A trunk shows Not probed although Probe is on:** it is a TLS trunk
  (those are never pinged, and the log says so at start), or its hostname
  didn't resolve when the SBC started (the log has a `dispatcher` line
  `could not resolve`). Restart the SBC once DNS works.
- **The PBX marks its carrier trunk unavailable:** with **PBX qualify
  follows trunk health** on, every trunk stopped answering the SBC's pings;
  look for `os-sbc ALERT trunk-down` lines in the log. Turn the setting off
  to let the PBX try its calls anyway.
- **TLS phones or trunks fail after turning TLS on:** look in the log for
  a line starting `os-sbc: TLS`. It says whether the certificate was
  refused (TLS is then off), or a trunk was refused. A trunk with
  **Check certificate** on gets `503 TLS certificate check unavailable`
  while the SBC's Kamailio can't check certificate names. More in
  [RB-SBC-0004](RB-SBC-0004-set-up-the-pbx-behind-os-sbc.md), *If something
  goes wrong*.
- **On an HA pair, the SBC runs on neither firewall:** a node runs it only
  while it is CARP master for *every* VIP the SBC uses. Check **Interfaces >
  Virtual IPs > Status**: one node master on the WAN and the other on the
  LAN (a split, often a cabled or switch fault on one side) leaves the SBC
  stopped on both, by design. The log on each node says which VIP it is not
  master for. Fix the CARP split and the master starts the SBC itself.
- **On an HA pair, the SBC runs on the old master after a failover, or on
  both:** check that both nodes run the same os-sbc version from #108 on.
  An older backup does not know about CARP and starts the SBC at boot.
- **A certificate replaced by hand is not picked up within the hour:**
  check that the hourly job is there: `crontab -l | grep reload_tls`
  should show it at minute 17 while TLS is on. If it is missing, press
  **Apply** on the settings page, which rebuilds cron, or run
  `configctl cron restart`. Builds before the fix for #173 added the job
  only at the next reboot.

## Afterwards

- Set up the PBX side with [RB-SBC-0004](RB-SBC-0004-set-up-the-pbx-behind-os-sbc.md)
  if you haven't.
- Make a test call each way and watch **Services > SBC > Live calls**.
