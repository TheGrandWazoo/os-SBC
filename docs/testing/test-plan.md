---
id: TST-SBC-0001
title: "os-sbc 1.0 test plan"
kind: test-plan
status: draft
date: 2026-11-26
owners: [Kevin Adams]
related: [PRD-SBC-0001, ADR-SBC-0007, DES-SBC-0001, DES-SBC-0004, TM-SBC-0001, RB-SBC-0002, DES-SBC-0002, RES-SBC-0004]
---

# TST-SBC-0001: os-sbc 1.0 test plan

> **In short:** Every requirement in PRD-SBC-0001 is proven by at least one
> test. Quick checks run on every pull request; full call tests run in the
> lab on every release candidate; and before each final release we place real
> calls over the Flowroute test number through the HA backup firewall.

## How testing is layered

| Level | Where it runs | When | What it catches |
|---|---|---|---|
| **Static** (`L`) | GitHub, Linux | Every PR | Syntax and style errors, leaked secrets, broken doc IDs |
| **Template** (`T`) | GitHub, Linux | Every PR | Settings that render a broken or unsafe Kamailio config |
| **Build** (`B`) | GitHub, FreeBSD VM | Every PR | Packaging mistakes |
| **Integration** (`I`) | Lab Proxmox: OPNsense VM, FreePBX VM, SIPp | Nightly on `next`, every release candidate | Calls, registrations, media, teardown, HA, capacity |
| **Security** (`S`) | Lab | Each beta and release candidate | Floods, scanners, password guessing |
| **Carrier** (`C`) | HA backup firewall + Flowroute | By hand before each final tag | What only a real carrier and real NAT show |

## The lab

```mermaid
flowchart LR
    subgraph WANnet["Lab 'WAN' network"]
        SC[SIPp: fake carrier]
        SP[SIPp: fake remote phones]
        SCAN[Scanner host]
    end
    subgraph DUT["OPNsense 26.7 VM (device under test)"]
        K[os-sbc]
    end
    subgraph LANnet["Lab 'LAN' network"]
        FP[FreePBX VM]
    end
    SC --- K
    SP --- K
    SCAN --- K
    K --- FP
```

Everything lives on `pve01-hq` on bridges with no physical port, so test
traffic never leaves the node. The lab is built with Terraform and Ansible
(ADR-SBC-0012, DES-SBC-0002, `deploy/lab`).

**Routing smoke test in CI.** Until the nightly lab run exists, the build
job's service test (`.github/scripts/check-service.sh`) starts the rendered
Kamailio on the FreeBSD VM with small responders (`tests/sip_responder.py`)
standing in for the PBX and a carrier. It covers the routing half of I-TRK-1
(to the PBX, from the carrier LAN address, ADR-SBC-0022), I-TRK-3 (PBX to the default
trunk), I-NEG-2 (REGISTER from the PBX gets 403), I-SEC-4 (non-PBX LAN
sender dropped), the Contact rewrite of I-REG-1 (several Contacts,
`Contact: *`, no user or port, TCP, `sips:` refused, no parameters or
`transport=` only without a Kamailio error, #131) and the routing of
I-REG-2 (the PBX reaches a registered phone with the phone's own URI).
Since #57 it also runs S-3: wrong passwords, INVITE failures and 403s ban a
source, while first challenges, stale nonces and a trunk do not; a ban is
listed and lifted with `kamcmd`. Ban expiry is left to the lab, since the
shortest ban is a minute. Since #103 it also runs S-1, S-2 and the CI part of
I-SEC-1. The enabled fixture sets an allow-list (127.0.0.0/8 and
198.51.100.64/27, which hold the earlier tests' sources) and a flood limit
of 20 a second. `tests/sip_flood.py` sends a burst from an unlisted
address, which gets it banned, and the same burst from the trunk and from a
listed address, which bans nothing. Scanner User-Agents get no reply, and an
unlisted address is dropped without being banned. Since #106 it also runs
the CI part of S-4, after the toll-fraud checks. The enabled fixture allows
2 calls at once per address. Two INVITEs from 198.51.100.82 ring at the
stand-in PBX, and a third gets 503. One from 198.51.100.83 still rings.
`live.py sources` must list both addresses with their counts and one
refusal. Once the ringing calls end, .82 can call again. One
`limit-source` alert is logged, and the address is not banned. Media and
calls with SIPp stay in the lab.

**S-1, S-2 and I-SEC-1 in the lab** (2026-12-25, os-sbc 1.0.0_193, FreePBX 17;
results on #103). Settings were changed through the SBC model, as Save and
Apply do (the lab helper of #137), never by editing `config.xml`:
- `svmap` from an unlisted lab-WAN address found nothing. Scanner
  User-Agents got no reply, the same address with a phone's User-Agent was
  answered, and nothing was banned;
- `tests/sip_flood.py` from an unlisted address got it banned (pike's
  warning, the ALERT line, the live ban list). The same flood from the trunk
  or a listed address banned nothing, and a 1-minute ban lifted on time;
- with an allow-list set, an unlisted address got no reply, a listed one
  reached FreePBX's 401 challenge, and the trunk still passed;
- MicroSIP behind the lab NAT could not register from outside the list (one
  drop line every 10 minutes, no ban). With its address listed, it
  registered and `*43` echoed.

**S-4 in the lab** (2026-12-28, os-sbc 1.0.0_237, FreePBX 17; results on
#106). The upgrade from 1.0.0_230 gave the limit its default of 10, and it
was set to 2 through the model. `carrier_sim.py carrier-call --user 1001`
placed authenticated calls to `*43` from lab-WAN phone addresses:
- two calls from .11 were challenged, then answered with echo; the
  challenge did not count twice;
- a third call from .11 got 503 "Call limit reached" at once, without
  reaching the PBX;
- a call from .12 was answered at the same time;
- `sbc live sources` listed .11 at 2 calls, with the refusal counted;
- once the held calls ended, .11 could call again;
- one `limit-source` alert was logged, the repeat without `ALERT`, and no
  address was banned.

Apply restarts Kamailio, which resets the refused count with the other
in-memory counters. With two calls held from .11 and the limit at 10,
Live calls showed both calls as "From remote phone", 2 active calls and 2
relay sessions under Load, the limit (10) and 0 refused, and 198.51.100.11
at 2 / 10 under **Busiest remote-phone sources** (Kevin's screenshot, #166).

**S-3 in the lab** (2026-12-22, os-sbc 1.0.0_117, FreePBX 17). Digest
REGISTERs for extension 1001 went through the SBC from lab-WAN phone
addresses:
- eight REGISTERs without credentials from .12 each got a 401 and no ban;
- wrong passwords from .11 got 401s up to the fifth, then no reply, and
  `os-sbc: banned 198.51.100.11` was logged at alert level;
- .12 was still answered while .11 was banned;
- Asterisk logged exactly five failed logins, all from the SBC's address.
  Nothing after the ban reached it.

With the ban time at one minute, the ban lifted by itself after 60 to 65
seconds. The PBX's own fail2ban must exempt the SBC (RB-SBC-0004 step 3,
#79); the lab sets that with Ansible.

**TCP toward the PBX** (I-PBX-1, #152, DES-SBC-0001 4.6.1):
`check-service.sh` sends INVITEs and a REGISTER padded past 1300 bytes, from
a phone address and from the trunk. The stand-in PBX
(`tests/sip_responder.py`, which listens on UDP and TCP) must get each one
over TCP, from the LAN address `127.0.0.3` for the phone and from the
carrier LAN address `127.0.0.4` for the carrier, each from any port
(ADR-SBC-0022; before it, from the trunk port 5080 with `tcp_reuse_port`).
The same requests unpadded still arrive over UDP. An answered carrier call
padded the same way must have its ACK and BYE reach the PBX over TCP, and
the BYE get its 200. Right after a restart, a padded carrier call must
still connect (#172). In the lab:

1. Give FreePBX a TCP listener on 5060 (RB-SBC-0004 step 1,
   `deploy/lab/freepbx/pjsip_custom.conf`).
2. Call a DID from the carrier simulator with an INVITE over 1300 bytes
   (`carrier_sim.py carrier-call --pad 1400`): FreePBX answers it as a
   carrier call, not with a challenge, and the call has two-way audio.
3. Register MicroSIP or a test phone with enough Contacts or headers to go
   over 1300 bytes: the registration works.
4. A capture on the firewall's LAN shows TCP from `SBC_CARRIER` for the
   carrier call and UDP for ordinary calls.

**I-PBX-1 in the lab** (2026-12-28, os-sbc 1.0.0_226, FreePBX 17; results
on #152). FreePBX got `transport-trunk-tcp` and `transport-lan-tcp`
(`deploy/lab/freepbx/pjsip_custom.conf`), loaded with a PJSIP reload:
- before the TCP transports existed, a carrier call with a 1400-byte pad
  got 408 after about 20 seconds, and the SBC logged `connect
  192.168.202.20:5062 failed`. Its relay session and dialog records cleared
  by themselves within about a minute;
- with them, padded carrier calls to 7000 were answered in
  `from-sbc-carrier`, never challenged, with full echo. The capture shows
  their INVITEs over TCP from `192.168.202.1:5062`, and their ACK and BYE
  over TCP from 5060;
- a padded call from extension 1001 (a remote-phone address) to `*43` went
  over TCP from `192.168.202.1:5060`: 401, ACK, the INVITE with credentials
  and the call all on the one connection, with echo;
- a padded REGISTER for 1001 got FreePBX's 401 back over TCP. A full
  authenticated large REGISTER (MicroSIP) was not run;
- the same calls unpadded stayed on UDP.

Step 1 used `pjsip_custom.conf`, not the FreePBX GUI setting, which is
still untried. That run used the trunk port; with the carrier LAN address
(#181) it is repeated with the carrier trunk made in the FreePBX GUI.

**The carrier LAN address** (ADR-SBC-0022, #181; I-PBX-1, I-PBX-2,
I-PBX-3, I-TRK-7, T-CFG-4): in CI, `check-templates.sh` renders the
listeners on the carrier LAN address, `tcp_reuse_port=no`, and the
no-carrier fixture (trunks enabled, no address: carrier calls refused,
the trunk's networks still known). `check-service.sh` sends carrier calls
in and out through `127.0.0.4`, refuses a phone call the PBX sends there
(403), calls a TCP trunk and the PBX over TCP right after a restart with
TIME_WAIT on the old connections, refuses to start when the address is
not on the internal interface, and with no address serves phones while
refusing carrier calls with 503. Locally (Kamailio 6.0 on Linux, before
CI) the same calls, the refusal and the restart case passed. In the lab,
not run from WSL:

1. Add an IP alias for the carrier LAN address on the LAN, choose it in
   os-sbc, and make the carrier trunk in the FreePBX GUI as RB-SBC-0004
   step 1 says (Match (Permit) the address, no registration or
   authentication). Check `pjsip show identifies` matches the address.
2. Carrier calls in and out, unpadded (UDP) and padded to 1400 bytes
   (TCP), are answered as carrier calls; ACK, BYE and a re-INVITE (hold)
   reach the right side.
3. `sbc restart`, then at once a padded carrier call and a TCP trunk call:
   no 477.
4. Upgrade from a build with the trunk port: phones keep working, carrier
   calls get 503 with one log line at start; after setting the address
   they work.
5. On an HA pair, if one is free: a CARP VIP for the address on both
   nodes; after a failover new carrier calls work (I-HA-2).

**HA** (#108, ADR-SBC-0023, DES-SBC-0005): `tests/test_ha.py` (T-HA-1)
runs `carp.sh`, `setup.sh` and `sbc.sh carp` in a sandbox with a stand-in
`ifconfig` that prints CARP lines; the templates render the chosen VIPs
and only the SBC's CARP VIPs (T-CFG-9). CI has no CARP peer, so I-HA-3
uses a VHID that is not on `lo1`, which reads as a backup. The pair itself
is the lab: VM 9200 and its clone 9203 (DES-SBC-0005 section 7).

1. Settings sync: change a setting on the master, sync, see it on the
   backup; the backup's SBC stays stopped with one "CARP backup here" line
   (I-HA-1).
2. Failover: put the master in CARP maintenance mode. The backup logs
   "CARP master for ...", starts, and answers phones, the PBX and carrier
   calls on the same addresses; the old master logs "no longer CARP
   master" and stops without sending BYEs. Then the same back (I-HA-2).
3. Reboot the master: the other node takes over; after it is back and
   preempts, the SBC runs on it again and not on both.
4. Time the failover: CARP move to the first answered INVITE.

**Trunk health** (#188, ADR-SBC-0024, DES-SBC-0001 section 4.8; T-TRK-1,
T-MON-4, I-TRK-8, I-TRK-9): `tests/test_trunk_health.py` keeps the
template's decisions: the reply codes never count a 408, 477 or 5xx, the
pings leave from the named WAN listeners with the public From, TLS trunks
are never listed, alerts read the trunk from `$ru`, and only the PBX's
qualify reads the state. `check-templates.sh` renders the list for every
fixture (health, enabled, tls, disabled, hostile-trunks) and runs
`kamailio -c` on the health fixture. `check-service.sh` (I-TRK-8) pings a
UDP and a TCP stand-in trunk, checks what the carrier gets, stops the
carrier until both trunks are down (alerts, the PBX's qualify unanswered),
and starts it again until both are up. The 503 qualify mode is checked in
the template only. Locally (Kamailio 6.0.1 on Linux, 2027-01-02), before
CI: 403 and 604 keep a trunk up; a timeout, a refused TCP connection and
a 503 bring it down; both trunks alert down and up; the qualify goes
unanswered while both are down; TLS pings send no SNI, so TLS trunks
stay unprobed. In the lab, not run from WSL (I-TRK-9):

1. After the upgrade, Live > Trunks shows the lab carrier trunk. The
   carrier simulator ignores OPTIONS, so it goes Down after about two
   minutes with an `os-sbc ALERT trunk-down` line. Turn Probe off: it shows
   Not probed.
2. The Flowroute trunk, probed: Up, and its OPTIONS replies are seen in a
   capture on the WAN.
3. With Probe on for the simulator trunk, once it answers OPTIONS (or with
   the Flowroute trunk alone) and **PBX qualify follows trunk health** on:
   stop the carrier; the FreePBX trunk's contact goes `Unavail`
   (`pjsip show contacts`); start it; `Avail` again.

**Settings page** (T-UI-1, I-UI-1, #153): `tests/test_settings_forms.py`
checks the form layout, and `tests/test_live.py` the Trunks menu entry
against both ACLs, using a port of OPNsense core's `ACL::urlMatch()`. The
page itself only renders on OPNsense, so I-UI-1 is a lab check: every tab
loads its values, Apply saves all three forms and restarts the SBC, a wrong
value on a hidden tab brings that tab forward with the field marked,
advanced mode hides and shows the listed fields, **Services > SBC >
Trunks** opens the Trunks tab (also from the settings page itself), and a
read-only Live user doesn't see the entry. Screenshots go in the PR.

I-UI-1 passed in the lab on 2026-12-28 on os-sbc 1.0.0_230 (#153). All six
steps passed. Failed logins set to `0` on Security, followed by Apply from
General, brought Security forward with "Choose between 1 and 100 failures."
and saved nothing. Beforehand, core's form parser read all four forms as
designed from the shell, and the menu built as Settings, Trunks, Live calls,
Log File. One cosmetic point is left: the longest alert label wraps onto two
lines.

**Hostile input** (T-CFG-6): `check-templates.sh` renders
`tests/fixtures/config/hostile-*.xml`, which put the marker `PWNED` in
every field. The marker must not reach any generated file, each rendered
config must pass `kamailio -c`, and sourcing `sbc.conf` must not run
anything.

**Source for hosted packages** (B-2): after packaging, `build-deps.sh`
collects the source of every package it hosts into
`os-sbc-deps-source.tar` and fails if a package has no distfiles. The
`deps` workflow uploads the tarball with the packages. See
[SOURCE.md](../../SOURCE.md).

**Carrier media tests** (I-TRK-1, I-TRK-3 to I-TRK-6, S-5) use the carrier
simulator in `deploy/lab/carriers/` (DES-SBC-0002), through carrier
profiles that `run_profile.py` runs and judges: `ip-auth-basic` (the
baseline) and `split-media`. Its legs check that every RTP
packet comes back through the relay, so a run passes or fails without
anyone listening. CI can't run it: the service test's rtpproxy advertises a
documentation address that no RTP can reach.

**Live view** (T-MON-1 to T-MON-3, I-MON-1 to I-MON-5; DES-SBC-0003):
`tests/test_live.py` feeds the helper (`live.py`) replies that Kamailio
6.1.3 and rtpproxy 3.1.1 gave in the lab (`tests/fixtures/live/`,
RES-SBC-0006). It also feeds it hostile From and To values, more than 500
calls, and stand-in daemons on a FIFO and a UDP port, and it checks the
read-only ACL's patterns. In CI, `check-service.sh` runs the helper against
the service test's real Kamailio, after the ban tests: the bans carry their
start time, three challenged INVITEs are not counted as failed calls, and no
reply FIFO is left behind. In the lab:

1. Place an outbound call with early media and an inbound trunk call at the
   same time (the commands in `deploy/lab/spikes/92/README.md`). Services >
   SBC > Live calls shows both, ringing then answered, with the trunk's
   name, and the load table shows 2 active relay sessions (I-MON-1).
2. Add the SBC widget to the dashboard: it shows the same counts and both
   daemons running (I-MON-2).
3. Services > SBC > Log File shows Kamailio's start-up lines and the
   authentication-failure lines, and System > Log Files > General no longer
   does (I-MON-3).
4. Sign in as a user with only "Lobby: Dashboard" and "Services: SBC: Live
   calls (read-only)": the live page and the widget work (without the SBC
   privilege the dashboard hides the widget, by design), and Services > SBC > Settings and
   `/api/sbc/service/reconfigure` are refused (I-MON-4).
5. Ban a test address with wrong passwords (as in the spike): it appears in
   the ban list with when the ban ends, and leaves it after `kamcmd
   htable.delete ipban ADDRESS` (I-MON-5).

**Toll-fraud controls** (T-FRAUD-1 to T-FRAUD-6, I-SEC-5 to I-SEC-10, S-4;
DES-SBC-0004). The dialled numbers are checked on a running Kamailio, not on
a copy of its rules in Python, so the test can't drift from the config:
- **T-FRAUD-2** (`check-templates.sh`): the fixtures render the limits and
  policy files, hostile prefixes and limits don't reach them, and
  `tests/check_policy.py` parses every rendered file (its own unit tests are
  `tests/test_check_policy.py`).
- **T-FRAUD-1 and T-FRAUD-3** (`tests/check_fraud.sh`, run by
  `check-service.sh`): a stand-in PBX sends INVITEs and MESSAGEs through
  the service test's Kamailio to a stand-in carrier. The numbers cover
  domestic, the 10-digit, `011`, bare and `+` forms, allowed and denied
  prefixes, Caribbean, 900, 976 and 5XX numbers, `911`, `1911`, `+1-911`,
  `9115551234`, `19115551234`, `411`, `*6701144...`, `%2B44...`, letters and an N11 area code, under the
  fixture's NANP plan. The script then fills the concurrent and hourly
  limits, sends a REFER towards the trunk and a carrier call the PBX
  redirects, and bans two addresses. It checks each reply, one `ALERT` line
  per kind with its details, a repeat logged without `ALERT`, a hostile
  From user cleaned, and one `emergency-call` alert for each emergency call
  (#150). `live.py trunks` must then show the trunk's counts.
- **T-FRAUD-4 and the CI part of I-SEC-8** (kill switch, #102):
  `tests/test_outbound.py` checks that `outbound.py` takes only `on` or
  `off`, sends only the fixed JSON-RPC calls with the value as a number,
  reports whether Kamailio took it, and logs one alert either way.
  `check-templates.sh` checks the switch starts off, starts on when set,
  ignores a hostile value, and comes after the emergency numbers.
  `check-service.sh` then runs `outbound.py on` against the service test's
  Kamailio: INVITE and MESSAGE get 403, 911 passes, the live view shows the
  switch on, and the on, off and refusal alerts are logged; `off` lets
  calls through again.
- **T-FRAUD-6** (per-source call limit, #106, DES-SBC-0004 section 11):
  `tests/test_routing_template.py` checks the wiring:
  - only a phone's initial INVITE is checked, before the dialog starts and
    before relay ports;
  - a refusal gets 503 and an alert, is counted as `ref:sources`, and never
    bans;
  - the setting is validated.

  `tests/test_live.py` checks `live.py sources`:
  - only live `phone-in` calls count, by address;
  - at most ten addresses, busiest first;
  - hostile addresses are dropped;
  - refusals count from the last hour's buckets;
  - hostile or missing settings fall back to 10.

  `check-templates.sh` checks that the fixture's 2 renders and that a hostile
  value falls back to 10.
- **T-TLS-1 to T-TLS-6 and T-CFG-7** (SIP over TLS, #105): `tests/test_tls.py`
  makes real certificates with the openssl CLI and runs `tls.py` against
  them with a stand-in RPC. The `tls` fixture names the certificate refid
  `sbccert` but holds no certificate. `tests/tls_config.py` writes a copy with
  a `<cert>` and `<ca>` for CI and local runs, so no key is ever committed.
  `check-service.sh` then starts the SBC with TLS on: see I-SEC-3, I-SEC-12,
  I-SEC-14 and I-SEC-15.
- **T-FRAUD-5 and the CI part of I-SEC-9** (business hours, #102):
  `check-templates.sh` checks that trunk A's window renders to the minute
  (`20200106T083000|PT8H45M|weekly|||MO,WE`), that hostile hours fall
  back to the default window with the action kept, that `tmrec` is loaded,
  and that the check comes after the kill switch. `check-service.sh` then
  edits the rendered rule and restarts Kamailio for three cases:
  - a window on tomorrow, set to refuse: INVITE and MESSAGE get 403
    "Outside business hours", and 911 passes;
  - the same window set to alert: the call passes;
  - all of today, set to refuse: the call passes.

  It also checks both `after-hours` alert lines.

The same script runs by hand against any Kamailio rendered from the enabled
fixture. The "Other" plan was checked by hand that way (2026-12-22). In the
lab, against the carrier simulator, never a real carrier for refused
numbers:

1. With the defaults, dial a domestic number, `+44...`, `1876...` and
   `1900...`: the first passes, the others get 403. The first refusal logs
   an `os-sbc ALERT destination-denied` line, and the others are logged
   without `ALERT` for 5 minutes (I-SEC-6).
2. Dial 911, 1911, +1911 and 933 with the kill switch on and the concurrent
   limit used up: all pass to the simulator, and each logs an
   `os-sbc ALERT emergency-call` line (I-SEC-6, I-SEC-8, #150). Never to a real
   carrier: 933 is the only number that may reach a real one, and only by
   arrangement.
3. Set the trunk's concurrent limit to 1 and the hourly limit to 3: the
   second parallel call and the fourth call in the hour get 503, and the
   warning and limit alerts appear once each (I-SEC-5, I-SEC-7).
4. Ban five test addresses with wrong passwords in under 10 minutes: one
   `ban-burst` alert (I-SEC-7). With a Monit File check on
   `/var/log/sbc/latest.log`, one email arrives per alert kind.
5. From the PBX, blind-transfer a carrier call to an outside number: the
   REFER towards the trunk gets 403 and the PBX places the call itself
   (I-SEC-10).
6. Kill switch (I-SEC-8, #102): on Services > SBC > Live calls, press
   **Block outbound calls**. The red banner appears, an outbound call gets
   403, 911 reaches the simulator, and the SBC log has
   `os-sbc ALERT kill-switch: on` and one refusal alert. A call already up
   stays up. System > Log Files > Audit names the user. Restart the SBC:
   the switch is still on. Press **Allow outbound calls**: calls pass
   again. Log in as the read-only user: the banner shows, the button
   doesn't.
7. Business hours (I-SEC-9, #102): on the lab trunk, set business days to
   a day that isn't today and **Outside business hours** to Refuse, then
   Apply.
   - An outbound call gets 403 "Outside business hours".
   - 911 reaches the simulator.
   - One `os-sbc ALERT after-hours` line is logged.

   Set it to Alert: the call goes through and the alert is logged. Set the
   firewall's time zone to another zone and check the help text's advice:
   the hours follow the new zone only after an SBC restart.
8. Per-source call limit (S-4, #106): set **Calls at once from one
   address** to 2 and Apply. From the lab SIP host, as one remote phone
   address, start three calls to a PBX extension that rings (or
   `carrier_sim.py`-style INVITEs from that address).
   - The first two ring, and the third gets 503 "Call limit reached".
   - The SBC log has one `os-sbc ALERT limit-source` line.
   - Live calls shows that address with 2 / 2 under **Busiest remote-phone
     sources**, and 1 refused in the last hour under Load.
   - A call from another address still rings.
   - Hang up one call: the next call from the first address rings.
   - The address is never banned.

   Set the limit back to 10.

**Restart after an upgrade** (T-SVC-2, I-SVC-3 to I-SVC-5; #111,
ADR-SBC-0016, DES-SBC-0001 section 2.1): `tests/test_restart.py` checks
that any change to a rendered file, the time zone, the programs or a module
changes the fingerprint; stale and not stale; busy on a call, a ringing
call, a relay session or anything unreadable; the waiting loop with a fake
clock, including the alerts at 24, 48 and 72 hours and a configuration
Kamailio refuses; the pid-file lock; and the configd action, the ACL and
the install script. In CI, `check-service.sh` runs it after the
business-hours cases, which leave Kamailio running an edited file while
the original is back on disk. `status` says stale. A helper under
`daemon -p` shows as pending until it ends. `wait --interval 1` then
restarts the idle SBC through a stand-in `configctl`, logs why, and
`status` says up to date. After `sbc.sh stop`, nothing is stale. In the
lab:

1. With no calls up, upgrade os-sbc from System > Firmware. Within 2
   minutes the SBC log shows `os-sbc: restarting the SBC to load the
   upgraded configuration`, and `htable.get sbcctl outbound_block` answers
   (I-SVC-4). This also checks the two [verify] items in DES-SBC-0001
   section 2.1. To repeat it without a new release, reinstall the same
   package: `pkg install -f os-sbc`, edit a rendered file, then start the
   helper as `+POST_INSTALL.post` does.
2. Hold a call up, then upgrade. The call keeps two-way audio. Both pages
   show the pending notice with 1 call; the read-only user sees no
   **Restart now**. Hang up: the SBC restarts within 2 minutes. Upgrade
   again with a call up and press **Restart now**: it restarts at once and
   the call drops (I-SVC-5).
3. With calls up, restart the SBC (#120, DES-SBC-0001 section 2.2,
   RES-SBC-0009): an answered call from a phone, one from the PBX to a
   phone, a carrier call the PBX passes to a phone, and a phone left
   ringing. Every side hangs up by itself within 2 seconds, the ringing
   phone stops ringing and the PBX gets 487, the log says how many calls
   were ended, and no relay session is left (I-SVC-6).

**Carrier tests** use the HA backup firewall. Prepare it first with
[RB-SBC-0002](../runbooks/RB-SBC-0002-prepare-ha-backup-for-testing.md), and
restore it afterwards. Carrier calls cost money and touch production
hardware, so they never run automatically.

## What must pass, and when

| Gate | Must pass |
|---|---|
| Every PR to `next` | All `L`, `T`, `B` tests |
| 1.0.0-alpha.1 | Plus the integration tests for its requirements |
| 1.0.0-alpha.2 | Plus monitoring tests and the toll-fraud tests for its requirements (I-SEC-5, 6, 7, 10) |
| 1.0.0-beta.1 | Plus security, HA and capacity tests |
| Release candidate | Everything above, on the RC package from the `testing` track |
| Final tag | RC set plus all carrier tests |

A failing test blocks the gate unless the release notes list it as a known
issue with an issue number.

## Test data rules

- Fixtures live in `tests/fixtures/` (OPNsense config snippets, recorded
  Kamailio replies) and `tests/sipp/` (one scenario per test where possible).
- No real phone numbers, credentials or carrier addresses in fixtures. Use
  documentation ranges (192.0.2.0/24, 198.51.100.0/24, 203.0.113.0/24).

## Machine-readable

Authoritative test register. Test IDs are local to this plan; outside the
repo, refer to the requirement a test proves. `tools/check_docs.py` checks
that every `proves` entry exists and that every `must` requirement is covered.

```yaml
tests:
  # Static, template and build (every PR)
  - {id: L-ALL, level: static, proves: [], title: "php -l, phpcs, xmllint, shellcheck, ruff, actionlint, gitleaks, tools/check_docs.py"}
  - {id: T-SVC-1, level: template, proves: [FR-SBC-SVC-0001], title: "configd actions and rc.conf.d render for enabled and disabled"}
  - {id: T-SVC-2, level: template, proves: [FR-SBC-SVC-0003], title: "restart.py: stale when the hash differs or is missing, not when the SBC is stopped; busy on any call, ringing call, relay session or unreadable value; a call with its relay session counts once (#119); restarts only after two idle reads; restart-pending alert at 24 h and every 24 h"}
  - {id: T-SVC-4, level: template, proves: [FR-SBC-SVC-0001], title: "every setup.sh and sbc.sh message goes through say(), which writes stderr and syslog os-sbc local0 and never fails the script (#185, tests/test_setup_logging.py)"}
  - {id: T-SVC-3, level: template, proves: [FR-SBC-SVC-0003], title: "hangup.py: dlg.end_dlg for answered calls, tm.cancel with the CSeq number as a string for ringing calls, nothing for state 5; stops waiting when no call is left or after 2 s; does nothing when Kamailio doesn't answer; refuses a Call-ID or number that fails validation"}
  - {id: T-CFG-1, level: template, proves: [FR-SBC-SVC-0002], title: "every fixture renders and passes kamailio -c"}
  - {id: T-CFG-2, level: template, proves: [FR-SBC-NET-0001], title: "listen lines match the chosen interfaces"}
  - {id: T-CFG-3, level: template, proves: [FR-SBC-NET-0002], title: "advertise present only when an advertised address is set"}
  - {id: T-CFG-4, level: template, proves: [FR-SBC-PBX-0001], title: "PBX port and carrier LAN address rendered: listeners on the carrier LAN address, carrier calls sent from it, tcp_reuse_port off; with trunks and no address, carrier calls refused and no carrier listener (ADR-SBC-0022, #181)"}
  - {id: T-CFG-8, level: template, proves: [FR-SBC-PBX-0001], title: "the enabled-trunk-needs-a-carrier-LAN-address rule is in SettingsController::validate() for the settings form and the trunk dialog, not in the model, so the 1.12.0 migration can save (#186, tests/test_carrier_address_rule.py)",
     pass_when: "unit test (source); lab: an install with trunks and no address upgrades to model 1.12.0 with no 'can't be saved' line, and the settings page still refuses to save it"}
  - {id: T-CFG-9, level: template, proves: [FR-SBC-HA-0002], title: "HA in the templates (#108): the enabled fixture renders no chosen addresses and an empty SBC_CARP; the ha fixture renders the chosen VIPs and SBC_CARP '1@vtnet0 2@vtnet1 3@vtnet1', leaving out a CARP VIP and an IP alias that are not the SBC's; hostile VHIDs, interfaces and addresses render empty (check-templates.sh)"}
  - {id: T-HA-1, level: template, proves: [FR-SBC-HA-0002], title: "master only when every SBC VIP is MASTER; setup.sh refuses on a backup with a warning and exit 0, uses the chosen VIPs, leaves rc off at boot on a pair and on at boot on a single firewall, refuses a bad CARP list or an address not on its interface; sbc.sh carp renders and starts on a new master, leaves a running master alone, stops a backup without hangup.py, ignores other VIPs (tests/test_ha.py)"}
  - {id: T-CFG-5, level: template, proves: [FR-SBC-TRK-0001], title: "two trunks, one disabled: only the enabled one is routable"}
  - {id: T-CFG-6, level: template, proves: [NFR-SBC-0007], title: "hostile values in every free-text field cannot break out of the config (threat THR-SBC-0015)"}
  - {id: T-FW-1, level: template, proves: [FR-SBC-MEDIA-0002], title: "automatic pf rule fields for SIP and the relay range"}
  - {id: T-MEDIA-1, level: template, proves: [FR-SBC-SEC-0009], title: "carrier media relay (#107, ADR-SBC-0020): the pf rule for the carrier range only with media networks, from those networks only, hostile sources left out; sbc.conf and kamailio.cfg turn the relay on together; symmetric latching only in the carrier relay branch; every rtpproxy call for a call picks its relay first; without media networks the config renders as before; the live view adds the carrier relay's figures",
     pass_when: "tests/test_firewall_rules.py, tests/test_live.py and check-templates.sh (media-networks and hostile-trunks fixtures) pass"}
  - {id: I-MEDIA-1, level: integration, proves: [FR-SBC-SEC-0009], title: "carrier media relay service (#107): sbc.sh starts the second rtpproxy on its range and 7723 only when a trunk lists media networks; a trunk call's session is on it and a phone call's on the main relay; sbc.sh stop stops it; disabling leaves it off",
     pass_when: "check-service.sh carrier media relay phase passes (CI, FreeBSD); locally on Kamailio 6.0.1 with stand-in relays: inbound, outbound and refused-redirect trunk calls used only 7723 with S on the carrier side only, a phone call only 7722 (2026-12-28); lab on os-sbc 1.0.0_248: setting media networks started rtpproxy_carrier on 7723 with -m 21000 -M 21999 and added the pf rule from those networks only, clearing them stopped it and removed the rule (#107)"}
  - {id: T-MON-1, level: template, proves: [FR-SBC-MON-0001, FR-SBC-MON-0002], title: "live-view helper parses recorded dlg.list and stats replies"}
  - {id: T-MON-2, level: template, proves: [FR-SBC-MON-0001, NFR-SBC-0007], title: "live-view helper: hostile From/To values come out trimmed and printable, at most 500 calls; only allow-listed RPC methods can be sent (threats THR-SBC-0018, THR-SBC-0027)"}
  - {id: T-MON-3, level: template, proves: [FR-SBC-SEC-0010], title: "the read-only ACL in ACL.xml matches only the live page and its API"}
  - {id: T-MON-4, level: template, proves: [FR-SBC-TRK-0004, NFR-SBC-0007], title: "live-view helper: each trunk's health from a recorded dispatcher.list (up for A and T flags, down for I and D, not probed when absent or when dispatcher isn't loaded); odd replies give nothing and a hostile duid comes out trimmed; dispatcher.list is sent with no parameters and no other dispatcher command (#188)",
     pass_when: "tests/test_live.py passes"}
  - {id: T-TRK-1, level: template, proves: [FR-SBC-TRK-0004], title: "trunk health in the templates (#188, ADR-SBC-0024): the list file holds enabled UDP and TCP trunks with Probe on, checked values only, never TLS; dispatcher loads only with a listed trunk and a PBX; reply codes never count 408, 477, 478 or 5xx; pings from the named WAN listeners with From sip:os-sbc@SBC_EXT_ADV; timing from the settings; alerts per trunk from $ru; qualify gating only when asked and every trunk is probed; no call route reads the state",
     pass_when: "tests/test_trunk_health.py and the trunk health block of check-templates.sh pass; kamailio -c on the health fixture"}
  - {id: T-UI-1, level: template, proves: [FR-SBC-SVC-0001, FR-SBC-SEC-0010], title: "settings page layout (#153): every setting on exactly one of the General, Security and Dialling forms; the agreed fields advanced, emergency and firewall-rule settings never; help at most two sentences without ADR references; Enable everywhere; the Trunks menu entry passes the settings ACL and not the read-only one (core's urlMatch)"}
  - {id: T-FRAUD-1, level: template, proves: [FR-SBC-SEC-0012], title: "dialled-number table: separators removed, non-numbers and tel: refused, emergency exact match plus the NANP 1 and +1 forms (#150), NANP classes and per-trunk prefixes give the expected verdict (threat THR-SBC-0029)"}
  - {id: T-FRAUD-2, level: template, proves: [FR-SBC-SEC-0011, FR-SBC-SEC-0012], title: "limits and policy files render per trunk; hostile prefixes and limits cannot reach the config (threat THR-SBC-0015)"}
  - {id: T-FRAUD-3, level: template, proves: [FR-SBC-SEC-0013], title: "alert lines have the fixed form, are suppressed for 5 minutes per kind and trunk, and carry only digits, the trunk address and a cleaned From user (threat THR-SBC-0030)"}
  - {id: T-FRAUD-4, level: template, proves: [FR-SBC-SEC-0014], title: "kill switch: starts as set, hostile values leave it off, checked after the emergency numbers; outbound.py takes only on or off, sends the value as a number and logs an alert"}
  - {id: T-FRAUD-6, level: template, proves: [FR-SBC-SEC-0008], title: "per-source call limit (#106): only a phone's initial INVITE is checked, before the dialog and relay ports; 503, alert and refused count but no ban; hostile settings fall back to 10; live.py sources counts live phone-in calls by address, at most ten, hostile addresses dropped (threat THR-SBC-0011)"}
  - {id: T-FRAUD-5, level: template, proves: [FR-SBC-SEC-0015], title: "business-hours window renders as a tmrec rule to the minute; hostile hours fall back to the default window with the action kept; checked after the kill switch"}
  - {id: T-TLS-1, level: template, proves: [FR-SBC-SEC-0005], title: "tls.py certificate checks (#105): a good certificate passes; expired, not yet valid, a key that doesn't match, and unreadable certificate or key are each refused with a reason naming the certificate"}
  - {id: T-TLS-2, level: template, proves: [FR-SBC-SEC-0005], title: "export from System > Trust: the certificate comes with its CA chain through caref; a missing certificate, key or refid is refused; a caref loop stops"}
  - {id: T-TLS-3, level: template, proves: [FR-SBC-SEC-0005], title: "tls.cfg: TLS 1.2+ with Mozilla intermediate ciphers, a strict default client profile with ca_path, one profile per enabled TLS trunk (hostile values left out), the check off only where the trunk says so, verify_server_name only when tls.so has it"}
  - {id: T-TLS-4, level: template, proves: [FR-SBC-SEC-0005], title: "tls.py setup: files root:kamailio 0640 in a 0750 directory and the two defines; a bad certificate, TLS off or no CA bundle leaves TLS off with one log line; a warning when trunks need the name check and tls.so lacks it"}
  - {id: T-TLS-5, level: template, proves: [FR-SBC-SEC-0005], title: "tls.py reload: unchanged does nothing; a renewal runs tls.reload only; a failed reload is an alert; a good certificate after a bad one asks for an idle restart; a bad renewal keeps the one in use; an installed certificate that expired turns TLS off at the next idle restart"}
  - {id: T-TLS-6, level: template, proves: [FR-SBC-SEC-0005], title: "expiry warning within 14 days, once a day; the hashed CA directory is rebuilt only when the bundle changes"}
  - {id: T-CFG-7, level: template, proves: [FR-SBC-SEC-0005], title: "TLS in the templates (#105): off in the enabled fixture (no tls module or listener, still 488 for SRTP-only and 416 for sips: over plain transports); the tls fixture renders the WAN-only listener, the TCP and TLS trunks with their profiles and 503 guards, and passes kamailio -c; the pf rule for the TLS port only with TLS on",
     pass_when: "check-templates.sh (tls fixture), tests/test_firewall_rules.py and tests/test_settings_forms.py pass"}
  - {id: B-1, level: build, proves: [FR-SBC-PKG-0001], title: "os-sbc package builds on FreeBSD 15.1"}
  - {id: B-2, level: build, proves: [NFR-SBC-0010], title: "deps build writes a source archive with the distfiles, port directory and build settings of every hosted package, and publishes it with the packages"}

  # Integration (lab)
  - {id: I-SVC-1, level: integration, proves: [FR-SBC-SVC-0001], title: "start, stop, restart and status from the API",
     pass_when: "status follows each action; both daemons running or stopped as expected"}
  - {id: I-SVC-2, level: integration, proves: [FR-SBC-SVC-0002], title: "invalid config refused",
     pass_when: "apply reports the kamailio -c error and the previous config keeps running"}
  - {id: I-SVC-3, level: integration, proves: [FR-SBC-SVC-0003], title: "a template rendered without a restart is reported as stale; a restart clears it (CI, FreeBSD)",
     pass_when: "restart.py status says stale after configctl template reload with a changed setting, and not stale after configctl sbc restart (CI part in check-service.sh: a rendered file changed on disk, pending under daemon -p, restart.py wait restarts the idle SBC)"}
  - {id: I-SVC-4, level: integration, proves: [FR-SBC-SVC-0003, FR-SBC-PKG-0001], title: "upgrade from System > Firmware with no calls up",
     pass_when: "within 2 minutes the SBC restarts on its own, the log shows why, and new runtime state is present (htable.get sbcctl outbound_block answers) (passed in the lab 2026-12-23, os-sbc 1.0.0_155 to 1.0.0_162 through the firmware update action: restarted 72 s after the upgrade started; both DES-SBC-0001 s2.1 [verify] items hold)"}
  - {id: I-SVC-5, level: integration, proves: [FR-SBC-SVC-0003], title: "upgrade with a call up",
     pass_when: "the call keeps two-way audio; both pages show restart pending; the SBC restarts within 2 minutes of hangup; Restart now restarts at once (passed in the lab 2026-12-23 on os-sbc 1.0.0_162: restart 45 s after hangup; pages and read-only user checked by Kevin. Findings: #119 the notice counts one call as 2, #120 Restart now leaves the call up and silent instead of ending it)"}
  - {id: I-SVC-6, level: integration, proves: [FR-SBC-SVC-0003], title: "restart with answered and ringing calls up (#120)",
     pass_when: "phone-in, phone-out, carrier-to-phone and a ringing phone: every side gets BYE or CANCEL and hangs up by itself within 2 s; the PBX gets 487 for the ringing call; the log says how many calls were ended; 0 relay sessions (passed in the lab 2026-12-23 on os-sbc 1.0.0_172 with configctl sbc restart: all four cases, restart about 1 s, nothing left on the SBC or the PBX; spike runs in RES-SBC-0009)"}
  - {id: I-SVC-8, level: integration, proves: [FR-SBC-SVC-0001], title: "setup.sh's refusals and notices, and its start line, reach the SBC log, not only stderr (#185)",
     pass_when: "a carrier LAN address that is not on the internal interface logs its refusal; trunks without a carrier LAN address log the notice; one restart logs the start line once (CI, when syslog collects local0)"}
  - {id: I-SVC-7, level: integration, proves: [FR-SBC-SVC-0001], title: "setup.sh runs once per sbc.sh start or restart, not again from the rc hooks, so a TLS refusal is logged once per apply (#174)",
     pass_when: "sbc.sh restart prints setup's interface line once (it printed it three times before the fix); the SBC is running afterwards; kamailio_setup is still in /etc/rc.conf.d/kamailio for boot (CI)"}
  - {id: I-NET-1, level: integration, proves: [FR-SBC-NET-0001], title: "SIP answered on WAN and LAN addresses only"}
  - {id: I-NET-2, level: integration, proves: [FR-SBC-NET-0002], title: "SDP and Via carry the advertised address"}
  - {id: I-NET-3, level: integration, proves: [FR-SBC-NET-0003], title: "register and call over UDP and over TCP"}
  - {id: I-REG-1, level: integration, proves: [FR-SBC-REG-0001], title: "phone registers through the SBC",
     pass_when: "phone gets 401 then 200 with its own Contact; the PBX contact points at the SBC with alias=; qualify shows the phone reachable"}
  - {id: I-REG-2, level: integration, proves: [FR-SBC-REG-0002], title: "PBX calls a registered phone behind NAT",
     pass_when: "phone rings; RTP both ways; BYE from either side works"}
  - {id: I-REG-3, level: integration, proves: [FR-SBC-REG-0002], title: "remote phone calls a PBX extension"}
  - {id: I-TRK-1, level: integration, proves: [FR-SBC-TRK-0002, FR-SBC-PBX-0001], title: "carrier INVITE to a DID",
     pass_when: "arrives at the PBX from the carrier LAN address and is identified as the carrier trunk by that address (ADR-SBC-0022); SDP carries the SBC LAN address; RTP both ways"}
  - {id: I-TRK-2, level: integration, proves: [FR-SBC-TRK-0001], title: "outbound call routed to the trunk named in the R-URI host"}
  - {id: I-TRK-3, level: integration, proves: [FR-SBC-TRK-0002], title: "PBX dials out through the default trunk",
     pass_when: "reaches the default trunk; SDP to the carrier carries the SBC WAN address"}
  - {id: I-TRK-4, level: integration, proves: [FR-SBC-TRK-0003], title: "carrier signals from one address while its SDP and RTP use another",
     pass_when: "two-way audio, inbound and outbound (carrier_sim.py, split-media profile; passed 2026-12-21, RES-SBC-0004)"}
  - {id: I-TRK-5, level: integration, proves: [FR-SBC-TRK-0003], title: "outbound call whose carrier media moves: 183 early media from one server, 200 OK from another, then a re-INVITE to a third",
     pass_when: "early media heard; after answer two-way audio from the 200 OK's server; after the re-INVITE audio follows the new server; no one-way audio at any step (passed 2026-12-21, RES-SBC-0004)"}
  - {id: I-TRK-6, level: integration, proves: [FR-SBC-SEC-0009], title: "inbound call whose carrier media moves: INVITE SDP names one server, RTP arrives from another, then a carrier re-INVITE moves it to a third",
     pass_when: "two-way audio after answer; audio follows the carrier's re-INVITE; no one-way audio at any step. without media networks the relay drops RTP from another host (RES-SBC-0004 F-4) and only the re-INVITE half passes; with the trunk's media networks set (ADR-SBC-0020) the whole case passes (lab passed 2026-12-28 on os-sbc 1.0.0_248, media networks 198.51.100.12/30, RES-SBC-0004 F-13, #107)"}
  - {id: I-TRK-7, level: integration, proves: [FR-SBC-TRK-0002], title: "a call to a TCP or TLS trunk right after the SBC restarts (#172)",
     pass_when: "the SBC closed its connection to the carrier when it stopped, so the TIME_WAIT is on its side; the PBX's next call to that trunk is placed at once, without waiting the 60 s TIME_WAIT: with tcp_reuse_port off the new connection takes a random port (ADR-SBC-0022, #181). Before that fix Kamailio answered 477 for those 60 s. Relay sessions back to 0 afterwards. CI part in check-service.sh (TCP trunk, msl_local raised to 30 s), expecting the call to connect"}
  - {id: I-TRK-8, level: integration, proves: [FR-SBC-TRK-0004], title: "trunk health in CI (#188): a UDP and a TCP stand-in trunk are pinged from the WAN socket with the public From and User-Agent and no LAN address; stopping the carrier brings both down, with an ALERT each, and the PBX's qualify goes unanswered; starting it brings both up, with an ALERT each, and the qualify gets 200",
     pass_when: "the trunk health phase of check-service.sh passes (FreeBSD)"}
  - {id: I-TRK-9, level: integration, proves: [FR-SBC-TRK-0004], title: "trunk health in the lab (#188): a trunk to a carrier that ignores OPTIONS goes down with an alert and shows Not probed with Probe off; the Flowroute trunk shows Up; with qualify gating on, the FreePBX trunk's contact goes Unavail while the carriers are down and Avail after",
     pass_when: "each step of the trunk health lab list in this plan, on a build with #188"}
  - {id: I-PBX-1, level: integration, proves: [FR-SBC-PBX-0002], title: "a request to the PBX over 1300 bytes goes over TCP: a phone's from the LAN address, a carrier's from the carrier LAN address (#152, ADR-SBC-0022)",
     pass_when: "the PBX gets each padded INVITE and REGISTER over TCP from the right address, any port; unpadded ones still over UDP; an answered padded call's ACK and BYE reach the PBX over TCP and the BYE gets 200; right after a restart a padded carrier call connects, no 477 (#172). CI and lab passed 2026-12-28 with the trunk port (#152); the carrier LAN address version in CI with #181 and in the lab on 2026-12-31 (1.0.0_281, FreePBX GUI trunk, 1500-byte carrier INVITE over TCP from 192.168.202.2 within a second of `sbc restart`, re-INVITE, no 477)"}
  - {id: I-PBX-2, level: integration, proves: [FR-SBC-PBX-0001], title: "a call from the PBX to a remote phone that arrives on the carrier LAN address is refused (ADR-SBC-0022 point 5, #181)",
     pass_when: "403 Not a carrier destination, one log line, the phone never gets it; the same call on the LAN address rings the phone (CI)"}
  - {id: I-PBX-3, level: integration, proves: [FR-SBC-PBX-0001], title: "trunks enabled without a carrier LAN address, or with one that is not on the internal interface (ADR-SBC-0022 points 1 and 7, #181)",
     pass_when: "without an address: setup.sh logs one line, phones work, carrier calls in and out get 503 and never reach the PBX or a carrier; with an address missing from the interface: setup.sh refuses to start and says why (CI)"}
  - {id: I-PBX-4, level: integration, proves: [FR-SBC-PBX-0001], title: "the PBX's qualify OPTIONS to the SBC are answered by the SBC (#187, RES-SBC-0014)",
     pass_when: "OPTIONS from the PBX to the LAN address and to the carrier LAN address get 200 from the SBC and never reach a carrier; OPTIONS to a trunk's own address still reach that trunk; the PBX's qualify of a phone still reaches the phone (CI). Lab: a FreePBX GUI trunk with qualify on stays Avail while the carrier ignores OPTIONS, and outbound calls connect. Lab passed 2026-12-31 on 1.0.0_281 (#181 run)"}
  - {id: I-MED-1, level: integration, proves: [FR-SBC-MEDIA-0001], title: "two-way audio through the relay"}
  - {id: I-MED-2, level: integration, proves: [FR-SBC-MEDIA-0001], title: "teardown on BYE, CANCEL, 486 and a dropped call",
     pass_when: "rtpproxy active sessions return to 0 every time, the dropped call after the media timeout"}
  - {id: I-MED-3, level: integration, proves: [FR-SBC-MEDIA-0002], title: "automatic rule present, and gone when turned off"}
  - {id: I-MED-4, level: integration, proves: [NFR-SBC-0001, FR-SBC-MEDIA-0002], title: "idle port scan of the relay range from the WAN",
     pass_when: "nmap UDP scan shows nothing open"}
  - {id: I-MED-5, level: integration, proves: [FR-SBC-MEDIA-0003], title: "calls work with the remote rtpengine engine selected"}
  - {id: I-MED-6, level: integration, proves: [FR-SBC-MEDIA-0001], title: "a refused re-INVITE leaves the call's media up (#178)",
     pass_when: "an answered call whose re-INVITE gets 491 (glare) keeps its relay session while the call is up (relay_sessions 1) and keeps two-way audio; the call's BYE then gets 200 and deletes the session (relay_sessions 0). CI part in check-service.sh: the carrier's re-INVITE to the stand-in PBX's user glare gets 491, checked with live.py stats during the call and after the BYE. Lab part (hold and resume against FreePBX with a refused re-INVITE) not run yet"}
  - {id: I-NEG-1, level: integration, proves: [], title: "WAN to WAN attempt (threat THR-SBC-0001)",
     pass_when: "an INVITE from a non-trunk WAN source aimed at a trunk goes to the PBX, never to the trunk"}
  - {id: I-NEG-2, level: integration, proves: [], title: "REGISTER received on the LAN gets 403"}
  - {id: I-NEG-3, level: integration, proves: [], title: "pre-loaded Route headers from the WAN are stripped"}
  - {id: I-MON-1, level: integration, proves: [FR-SBC-MON-0001, FR-SBC-MON-0002], title: "API shows N calls while N are up"}
  - {id: I-MON-2, level: integration, proves: [FR-SBC-MON-0003], title: "dashboard widget shows calls and service status"}
  - {id: I-MON-3, level: integration, proves: [FR-SBC-MON-0004], title: "SIP and media log lines appear in the log viewer"}
  - {id: I-MON-5, level: integration, proves: [FR-SBC-SEC-0006], title: "a banned source appears in the live page's ban list until the ban expires"}
  - {id: I-SEC-1, level: integration, proves: [FR-SBC-SEC-0003], title: "REGISTER from outside the allow-list is dropped",
     pass_when: "with an allow-list set, REGISTER, INVITE and OPTIONS from a source outside it and the trunks get no reply and one log line per 10 minutes; a listed source registers; a trunk outside the list still reaches the PBX (CI part in check-service.sh, #103; passed in the lab 2026-12-25 on os-sbc 1.0.0_193: probes from the SIP host, then MicroSIP refused outside the list and registered with *43 echo inside it)"}
  - {id: I-SEC-2, level: integration, proves: [FR-SBC-SEC-0004], title: "no LAN addresses in messages sent to the carrier",
     pass_when: "a WAN-side capture of an inbound and an outbound trunk call, a remote phone's call and the PBX's qualify OPTIONS shows no LAN address or internal name in Via, Contact, Record-Route, From, To or SDP, the SDP session line is `s=-`, and Server/User-Agent say os-sbc; the calls, re-INVITE, hold and the SBC's own BYEs still work (DES-SBC-0001 4.7; CI part with the stand-in PBX, lab part repeating the #104 capture). CI part in check-service.sh: an outbound call the PBX hangs up, an inbound call the carrier hangs up and the PBX's qualify of a phone, with private From/To hosts, FreePBX's User-Agent and Server and s=Asterisk; the carrier and phone get none of them and see only 203.0.113.10, the PBX gets its own From back and a Contact at the SBC. Identity headers (#146, ADR-SBC-0019): the PBX's P-Asserted-Identity (quoted display name with a comma and `<`, `user=phone`, a `tel:` entry) and P-Preferred-Identity (with a port) on the outbound call reach the carrier as `\"Lab, <test>\" <sip:7999@203.0.113.10;user=phone>, <tel:+12125550199>` and `<sip:7999@203.0.113.10>`; the PBX's 200 OK to the carrier carries them rewritten too (one a bare URI); the phone gets neither header on the qualify, nor on the PBX's replies to its INVITE and MESSAGE. Lab part passed 2026-12-27 on os-sbc 1.0.0_209 (#145): outbound and inbound trunk calls with re-INVITE, the PBX's qualify of MicroSIP, *43 with hold, PBX to phone hung up from each side, and dlg.end_dlg; WAN captures clean except P-Asserted-Identity, which carried FreePBX's management address (outside this pass_when; rewritten by #146). Identity part passed in the lab 2026-12-27 on os-sbc 1.0.0_221 (#146), with the lab trunk sending PAI (`send_pai=yes`): an outbound trunk call with caller ID left FreePBX as `\"Lab test\" <sip:7999@192.168.202.20>` and reached the carrier as `\"Lab test\" <sip:7999@198.51.100.1>`; the PBX's INVITE to MicroSIP and its 200 OK to a phone's `*43` call carried PAI on the LAN side and none on the WAN side; both WAN captures held no private address, PBX product name, `alias=` or `sbco=`"}
  - {id: I-SEC-3, level: integration, proves: [FR-SBC-SEC-0005], title: "register and call over TLS",
     pass_when: "a phone registers over TLS on the TLS port (with a `transport=tls` Contact, and once with a `sips:` Contact), calls the PBX and is called by it over the same connection; a TLS trunk call each way, with the carrier's certificate checked by name; plain UDP phones and trunks still work alongside; WAN capture shows no SIP in clear on the TLS port (ADR-SBC-0021; CI part with a self-signed certificate). CI part in check-service.sh (tls fixture, a CA made in the job): the TLS listener on the WAN address only; OPTIONS over TLS with the certificate checked, and refused for another name; REGISTER over TLS with a `transport=tls` Contact (stored with alias proto 3 and `sbct=tls`) and with a `sips:` Contact (stored as `sip:` with `sbcs=1`, `sips:` back in the 200); a `sips:` Contact over UDP gets 400 and a `sips:` R-URI over UDP 416; PBX calls to the TCP trunk and the TLS trunk with its check off leave over TCP and TLS from the external address. Local run on Kamailio 6.0.1 in WSL (2026-12-28): the same. Lab on os-sbc 1.0.0_256 with Kamailio 6.1.3_101 (2026-12-29, comment on #105): MicroSIP 3.23.11 registered over TLS through a real NAT (stored with alias proto 3 and `sbct=TLS`), `*43` had two-way audio, and the PBX's qualify and INVITE reached the phone over its TLS connection; PBX-to-phone calls had no audio at the phone over TLS and UDP alike, which is the lab NAT moving the phone's RTP port (#84), not TLS. Signalling part passed; a Flowroute TLS trunk is still to do"}
  - {id: I-SEC-12, level: integration, proves: [FR-SBC-SEC-0005], title: "a renewed TLS certificate is picked up without dropping calls",
     pass_when: "with a call up over TLS, replacing the certificate in System > Trust and running `sbc reload_tls` (and, separately, waiting for the hourly job) keeps the call up; a new connection gets the new certificate; a failed reload keeps the old one and logs it. CI part in check-service.sh: `tls.py reload` says unchanged, then after a new certificate in config.xml says reloaded, a new connection is served the new serial, and restart.py does not call the SBC stale. Locally (Kamailio 6.0.1, 2026-12-28) tls.reload swapped the certificate with an open connection kept. Passed in the lab 2026-12-29 (os-sbc 1.0.0_256): replacing the certificate in System > Trust and running `configctl sbc reload_tls` said reloaded, new connections got the new serial, and the Kamailio PID and three open TLS connections stayed. The hourly job was not installed by Apply (#173, fixed: Apply now rebuilds cron). Also check: after Apply with TLS on, `crontab -l` lists `configctl sbc reload_tls` at minute 17, and after Apply with TLS off it does not (lab only: CI has no configd or cron rebuild)"}
  - {id: I-SEC-13, level: integration, proves: [FR-SBC-SEC-0005], title: "a bad or expired SBC certificate turns TLS off with a clear log line; plain SIP keeps working",
     pass_when: "an expired certificate, a key that doesn't match, and a missing key each give one os-sbc log line naming the certificate and the reason; Kamailio starts without the TLS listener; UDP and TCP calls still work; a certificate expiring within 14 days logs a daily warning (unit part: T-TLS-1, T-TLS-4, T-TLS-6). Passed in the lab 2026-12-29 (os-sbc 1.0.0_256): a certificate without a key was refused at save; an expired one logged `os-sbc: TLS certificate \"...\" expired 2026-12-01; TLS listener off, plain SIP still up` (twice, #174), the listener went away and UDP still answered; renewing it in place gave `restart pending` and TLS came back at the idle restart about 1.5 min later. A key that doesn't match can't be saved in System > Trust, so it can't reach the SBC"}
  - {id: I-SEC-14, level: integration, proves: [FR-SBC-SEC-0005], title: "a TLS trunk whose certificate doesn't match its host name, or isn't trusted, fails; with the trunk's check off it connects",
     pass_when: "wrong name and untrusted CA each fail the call with a TLS error in Kamailio's log and nothing sent in clear; the same trunk with its check off connects and the trunk dialog shows the warning; the deps build's tls.so has verify_server_name. CI part: the check-off trunk connects over TLS; with FreeBSD's stock Kamailio (no name check) the checked trunk gets `503 TLS certificate check unavailable`. Locally (Kamailio 6.0.1 with ca_path, 2026-12-28): a carrier certificate from an untrusted CA failed the handshake (`certificate verify failed`), and the PBX's INVITE timed out with 408 after about 32 s; the patched module compiled on 6.1.3 with verify_server_name. Passed in the lab 2026-12-29 (os-sbc 1.0.0_256, Kamailio 6.1.3_101 with verify_server_name): stand-in TLS carriers on the SIP host, with the carrier's private CA added under System > Trust > Authorities. The valid certificate connected (486 over TLS from 198.51.100.1:5061); wrong name and untrusted CA failed with `certificate verify failed` in Kamailio's log and 408 to the PBX after 30 s; the wrong-name trunk with its check off connected. Finding: after the SBC closes a carrier connection, new calls get 477 for 60 s (#172)"}
  - {id: I-SEC-15, level: integration, proves: [FR-SBC-SEC-0005], title: "an offer whose audio is SRTP only gets 488 from either side",
     pass_when: "RTP/SAVP and RTP/SAVPF offers from a phone, a trunk and the PBX, initial and re-INVITE, get `488 SRTP not supported` with no relay session left; an RTP/AVP offer with crypto attributes passes. CI part in check-service.sh with sip_probe: RTP/SAVP, RTP/SAVPF and UDP/TLS/RTP/SAVP offers from the WAN, and RTP/SAVPF from the PBX, get 488. Passed in the lab 2026-12-29 (os-sbc 1.0.0_256): the same offers from the WAN over UDP, RTP/SAVP over TLS, and RTP/SAVPF from FreePBX to a trunk each got `488 SRTP not supported` and a log line. RTP/AVP with crypto attributes not tried (the probe can't send them)"}
  - {id: I-SEC-4, level: integration, proves: [FR-SBC-SEC-0007], title: "requests on the LAN side from any address but the PBX's are dropped"}
  - {id: I-SEC-5, level: integration, proves: [FR-SBC-SEC-0011], title: "outbound calls over the concurrent and hourly limits are refused, logged and alerted",
     pass_when: "with limits 1 and 3, the 2nd parallel and the 4th hourly call get 503; 911 and 933 still pass; one ALERT per limit and one outbound-warning; the live Trunks table counts them (passed in the lab 2026-12-22, os-sbc 1.0.0_138 + PR #99 files)"}
  - {id: I-SEC-6, level: integration, proves: [FR-SBC-SEC-0012], title: "international and premium prefixes refused by default; an allowed prefix passes; 911 always passes",
     pass_when: "domestic, toll-free, 911 and 933 reach the simulated carrier (1911 and +1911 too, in CI, #150); +44, 011, Caribbean, 900, 976, 9115551234, 19115551234 (CI), 411, *67 and a MESSAGE to a Caribbean number get 403 and never reach it (passed in the lab 2026-12-22; allowed prefixes passed in CI)"}
  - {id: I-SEC-7, level: integration, proves: [FR-SBC-SEC-0013], title: "limit hit, denied destination, outbound spike and ban burst each raise an alert in syslog",
     pass_when: "one ALERT line per kind, repeats logged without ALERT; 5 sources x 5 wrong passwords against FreePBX give auth-burst at 20 failures and ban-burst at 5 bans (passed in the lab 2026-12-22). Monit email per RB-SBC-0005 not yet run: needs an SMTP server"}
  - {id: I-SEC-8, level: integration, proves: [FR-SBC-SEC-0014], title: "kill switch on: outbound refused except 911; off: calls pass again",
     pass_when: "on: INVITE and MESSAGE to a trunk get 403, 911 passes, banner shown, on and refusal alerts logged, audit log names the user, still on after a restart; off: calls pass; read-only user sees no button (CI part passes in check-service.sh; passed in the lab 2026-12-23 on os-sbc 1.0.0_150: CLI run, then the browser checks by Kevin)"}
  - {id: I-SEC-9, level: integration, proves: [FR-SBC-SEC-0015], title: "outbound call outside business hours alerts or is blocked, per setting",
     pass_when: "refuse: INVITE and MESSAGE outside the window get 403, 911 passes, one after-hours ALERT; alert: call passes with an ALERT; inside the window: no alert (CI part in check-service.sh; passed in the lab 2026-12-23 on os-sbc 1.0.0_155: five windows from the CLI, then the trunk dialog and its validation in the browser by Kevin)"}
  - {id: I-SEC-10, level: integration, proves: [FR-SBC-SEC-0016], title: "a REFER from the PBX towards a trunk gets 403; a 3xx from the PBX to a carrier's INVITE reaches the carrier as 480",
     pass_when: "REFER inside an answered carrier call gets 403, the call stays up and ends with BYE, the carrier never sees the REFER; a 302 from the PBX reaches the carrier as 480 (passed in the lab 2026-12-22 with the spike-97 probe; real FreePBX blind transfer not run)"}
  - {id: I-SEC-11, level: integration, proves: [FR-SBC-REG-0002], title: "a phone with an outbound proxy set: its ACK for the PBX's 401 (Route to the SBC, original R-URI) is absorbed, never answered (#122)",
     pass_when: "no reply to the ACK and no retransmitted 401; the call goes on with the authenticated INVITE; in-dialog requests from the WAN that are not ACKs and don't go to the PBX still get 403 (CI part in check-service.sh with sip_probe --ack-route)"}
  - {id: I-IOP-1, level: integration, proves: [NFR-SBC-0009], title: "registration, qualify and calls with FreeSWITCH as the PBX, using only the documented PBX settings"}
  - {id: I-MON-4, level: integration, proves: [FR-SBC-SEC-0010], title: "a user with only the read-only ACL sees live calls but cannot open or change settings"}
  - {id: I-UI-1, level: integration, proves: [FR-SBC-SVC-0001, FR-SBC-SEC-0010], title: "settings page in the lab (#153): four tabs load and save, Apply restarts, an error on a hidden tab brings it forward, advanced mode hides the listed fields, Services > SBC > Trunks opens the Trunks tab, and a read-only Live user doesn't see that entry",
     pass_when: "every step as listed, with screenshots in the PR (lab passed 2026-12-28 on os-sbc 1.0.0_230, #153)"}
  - {id: I-HA-1, level: integration, proves: [FR-SBC-HA-0001], title: "settings appear on the HA peer after sync",
     pass_when: "lab (VMs 9200 and 9203): a setting changed on the master is on the backup after a sync, under SBC (os-sbc) in System > High Availability; the backup's SBC stays stopped and logs one CARP backup line (passed 2027-01-01 on 1.0.0_294: the External and LAN address and the VIPs, skew 100, reached 9203, which logged 'CARP backup here' and stayed stopped)"}
  - {id: I-HA-2, level: integration, proves: [FR-SBC-HA-0002], title: "new calls work after a CARP failover",
     pass_when: "lab: with the master in CARP maintenance mode the other node starts the SBC and answers phones, the PBX and a carrier call on the same addresses; the old master stops without BYEs; the same back; a reboot of the master never leaves the SBC running on both (passed 2027-01-02 on 1.0.0_294: SBC up on the new master about 2 s after the CARP move; trunk and phone Avail, carrier calls in and out through 9203; failback without a failed call; a reboot of the master about 7 s without new calls, only the call up on it lost, and it took master back after pfsync's bulk update; DES-SBC-0005 lab results)"}
  - {id: I-HA-3, level: integration, proves: [FR-SBC-HA-0002], title: "a CARP backup stays stopped: sbc.sh start and sbc.sh carp on a node that is not master for the SBC's VIPs start nothing, log why and leave kamailio off (#108, CI with a VHID not on lo1)"}
  - {id: I-PKG-1, level: integration, proves: [FR-SBC-PKG-0001], title: "bootstrap os-ksa-repo, plugin appears, install, upgrade"}
  - {id: I-PKG-2, level: integration, proves: [NFR-SBC-0005], title: "a v2 package in the repo is not offered to a v1 install"}
  - {id: I-PKG-3, level: integration, proves: [NFR-SBC-0005, FR-SBC-PKG-0001], title: "fresh bootstrap leaves KSA-devel off; with the opt-in marker, os-sbc from devel appears in the plugin list and installs from the UI"}
  - {id: I-PERF-1, level: integration, proves: [NFR-SBC-0002], title: "100 concurrent G.711 calls for 10 minutes, loss under 0.5 %"}
  - {id: I-PERF-2, level: integration, proves: [NFR-SBC-0003], title: "settings apply in under 10 s"}
  - {id: I-COMPAT-1, level: integration, proves: [NFR-SBC-0004], title: "full integration suite on the current OPNsense series"}
  - {id: L-DOC-1, level: static, proves: [NFR-SBC-0008], title: "signing key rotation procedure present in opnsense-repo README (checked at each release candidate)"}
  - {id: I-COV-1, level: static, proves: [NFR-SBC-0006], title: "tools/check_docs.py coverage check: every must requirement has a test"}

  # Security (lab)
  - {id: S-1, level: security, proves: [FR-SBC-SEC-0001], title: "flood from one source is banned; other sources unaffected",
     pass_when: "a burst well over the flood limit from one unlisted source gets it banned: no reply, listed in the live ban list, one ban ALERT line; the same burst from a trunk or a listed source bans nothing; another source is still answered; the ban ends after the ban time (CI: all but expiry, check-service.sh with tests/sip_flood.py, #103; passed in the lab 2026-12-25 on os-sbc 1.0.0_193 with sip_flood.py, including a 1-minute ban's expiry)"}
  - {id: S-2, level: security, proves: [FR-SBC-SEC-0002], title: "scanner user agents get no response",
     pass_when: "OPTIONS and REGISTER with User-Agent friendly-scanner, or SIPVicious in other letter case, get no reply and the source is not banned; the same request with a phone's User-Agent is answered (CI part in check-service.sh, #103; passed in the lab 2026-12-25 on os-sbc 1.0.0_193: svmap found nothing)"}
  - {id: S-3, level: security, proves: [FR-SBC-SEC-0006], title: "repeated wrong passwords from one WAN source get it banned; the PBX sees no further attempts",
     pass_when: "after N 401/403 replies within M minutes the source gets no response; other sources unaffected; ban expires (CI: all but expiry, check-service.sh; lab: all including expiry, against FreePBX 17, passed 2026-12-22)"}
  - {id: S-4, level: security, proves: [FR-SBC-SEC-0008], title: "one WAN source cannot hold more than the configured number of concurrent calls",
     pass_when: "with the limit at N, N calls from one WAN address that is not a trunk ring and the next gets 503 with one limit-source ALERT line; another address is unaffected; the live view lists the address at N / N and the refusal; a place frees when a call ends; no ban (CI: check-service.sh with the enabled fixture's limit of 2, #106; lab: toll-fraud step 8, passed 2026-12-28 on os-sbc 1.0.0_237 with carrier_sim.py authenticated calls as 1001 to *43, limit 2)"}
  - {id: S-5, level: security, proves: [FR-SBC-SEC-0009], title: "RTP injected at a live relay port from a third host is neither forwarded nor latched (RTP bleed)",
     pass_when: "carrier_sim.py --attacker, before the carrier's first packet and during the call: the attacker receives nothing (WAN side passed 2026-12-21 with eir, RES-SBC-0004). #107: also on the carrier media range (ADR-SBC-0020), and from a second LAN address to the LAN side (RES-SBC-0004 F-9); a host outside the media networks never reaches the carrier media range (pf drops it). Lab 2026-12-28, os-sbc 1.0.0_248: no bleed from outside the media networks and none on the LAN side of either relay (F-9); an attacker inside the media networks does take the call, the residual risk ADR-SBC-0020 accepts (F-14), #107"}

  # Carrier (manual, HA backup firewall + Flowroute; prepare with RB-SBC-0002)
  - {id: C-1, level: carrier, proves: [FR-SBC-TRK-0002], title: "mobile calls the Flowroute number, answered on a LAN phone, 2 minutes two-way audio, hang up from each side"}
  - {id: C-2, level: carrier, proves: [FR-SBC-TRK-0002], title: "LAN phone dials a mobile through Flowroute, two-way audio"}
  - {id: C-3, level: carrier, proves: [FR-SBC-REG-0002], title: "remote phone on a mobile hotspot registers and calls out through Flowroute"}
  - {id: C-4, level: carrier, proves: [NFR-SBC-0001], title: "after C-1 to C-3: 0 active relay sessions and a clean WAN scan of the relay range"}
  - {id: C-5, level: carrier, proves: [], title: "DTMF (RFC 2833) into the PBX IVR works"}
  - {id: C-6, level: carrier, proves: [NFR-SBC-0009, FR-SBC-TRK-0003], title: "C-1 and C-2 with a second carrier, ideally one with separate media servers"}
```
