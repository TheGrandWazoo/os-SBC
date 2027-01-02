# os-sbc: SIP Session Border Controller for OPNsense

> **In short:** os-sbc turns an OPNsense firewall into a SIP Session Border
> Controller, so a PBX on the LAN can take carrier calls and serve remote
> phones without being exposed to the internet. It uses Kamailio for SIP and
> rtpproxy for audio, opening media ports only while a call is up. It is in
> early development: the 1.0 plan is in the
> [PRD](docs/prd/PRD-SBC-0001-os-sbc-1.0.md).

## Status

| | |
|---|---|
| Version | 1.0.0 in development (devel track only). Latest milestone: [1.0.0-alpha.2](https://github.com/TheGrandWazoo/os-SBC/releases/tag/v1.0.0-alpha.2), a pre-release; no stable release yet |
| OPNsense | 26.7 |
| Engine | Kamailio 6.1, rtpproxy 3.1 ([ADR-SBC-0002](docs/adr/ADR-SBC-0002-kamailio-and-rtpproxy-replace-asterisk.md)) |
| Plan | [ROADMAP.md](ROADMAP.md), epic #12 |

The development package has a settings page and starts Kamailio and
rtpproxy. Trunk calls pass through in both directions with media relayed:
carrier calls reach the PBX from the SBC's carrier LAN address, so the PBX
identifies its carrier trunk by IP ([ADR-SBC-0022](docs/adr/ADR-SBC-0022-carrier-lan-address.md)),
and the PBX dials out through the matching (or first) trunk. Only the PBX may send on the LAN side. Remote
phones register through the SBC and can call and be called; the PBX needs a
few settings for that, in
[RB-SBC-0004](docs/runbooks/RB-SBC-0004-set-up-the-pbx-behind-os-sbc.md). While the SBC is enabled it adds
firewall rules on the external interface for SIP and the media range (can be
turned off). Internet addresses that keep failing the PBX's logins, or that
flood the SBC with requests, are banned for a while. Known SIP scanners get
no answer at all, and an optional list of remote-phone networks keeps
everyone else but your carriers out (settings on the Security tab,
[DES-SBC-0001](docs/design/DES-SBC-0001-kamailio-routing.md) 4.1). From
1.0.0-beta.1, one internet address other than a carrier may hold at most 10
calls at once (**Calls at once from one address**). One more gets 503 and
an alert, but no ban
([DES-SBC-0004](docs/design/DES-SBC-0004-toll-fraud.md) section 11). A carrier
whose audio comes from servers its SDP doesn't name can be given **Media
networks** (advanced): its calls then use a second relay on its own port
range, open only to those networks
([ADR-SBC-0020](docs/adr/ADR-SBC-0020-second-relay-range-for-carrier-media-networks.md)). **Services > SBC >
Live calls** shows the calls in progress, the load and the banned addresses,
and the dashboard has an SBC widget. **Services > SBC > Log File** has
Kamailio's and rtpproxy's messages. A read-only access level, "Services:
SBC: Live calls (read-only)", lets staff watch calls without reaching any
setting ([DES-SBC-0003](docs/design/DES-SBC-0003-monitoring.md)).

Carriers and remote phones see only the SBC
([ADR-SBC-0018](docs/adr/ADR-SBC-0018-hide-the-lan-from-the-wan-with-topos.md)):
the PBX's addresses and the SBC's LAN address are stripped from Via,
Contact and Record-Route, private From and To hosts become the SBC's
external address, and the PBX's product name and version become `os-sbc`,
in SIP headers and in the SDP session name. The PBX's login realm is a PBX
setting (RB-SBC-0004 step 6).

Calls the PBX sends to a carrier are checked for toll fraud
([DES-SBC-0004](docs/design/DES-SBC-0004-toll-fraud.md)):
- each trunk has a limit on concurrent outbound calls (default 10) and on
  new calls an hour (default 60);
- international and premium-rate numbers are refused unless the trunk
  allows them, with allowed and denied prefixes per trunk;
- emergency numbers (911, 933) always pass, also with 1 or +1 in front
  (1911, +1911), and each emergency call raises an alert, so someone on site
  knows help was called (from 1.0.0-beta.1; **Alert on every emergency
  call**, on by default). The SBC passes the PBX's location data unchanged;
  sending it is the PBX's job;
- the carrier can't be made to dial for the PBX by a transfer (REFER) or a
  redirect;
- a kill switch, **Block outbound calls** on the settings and live calls
  pages, refuses every outbound call except emergency numbers at once,
  without a restart, until you press **Allow outbound calls** (from
  1.0.0-beta.1);
- business hours per trunk: outside them, outbound calls raise an alert or
  are refused, except emergency numbers (off by default; from
  1.0.0-beta.1). The hours are in the firewall's time zone. After you
  change the time zone, restart the SBC: the settings page says so.

Refusals and warnings are logged as `os-sbc ALERT` lines, which OPNsense's
Monit can email and remote syslog can forward
([RB-SBC-0005](docs/runbooks/RB-SBC-0005-send-sbc-alerts-by-email-or-syslog.md)).
The live calls page shows each trunk's calls against its limits, and the
busiest remote-phone addresses against theirs.

**Trunk health** (from 1.0.0, #188): the SBC pings each UDP and TCP trunk
with OPTIONS, every 30 seconds by default, and logs `os-sbc ALERT
trunk-down` when one stops answering and `trunk-up` when it answers again.
The live calls page shows each trunk as Up, Down or Not probed. Calls still
go to a trunk that is down. A carrier that ignores OPTIONS shows Down: turn
**Probe** off for that trunk. TLS trunks are not pinged. As an option, the
PBX's qualify of its trunk can follow trunk health, so the PBX sees when
every carrier is down; that also stops its emergency calls while they are,
so it is off by default
([ADR-SBC-0024](docs/adr/ADR-SBC-0024-trunk-health-with-dispatcher-pings.md)).

**Upgrading:** from 1.0.0-beta.1 on, the SBC restarts itself after an
upgrade as soon as no calls are up, so the new version takes effect
without dropping a call. Until then, Services > SBC shows "restart
pending", with **Restart now**. On a site that is never idle it waits; after
24 hours it logs `os-sbc ALERT restart-pending`, and again every 24 hours.
When the release notes say a release fixes a security issue, press
**Restart now** rather than wait
([ADR-SBC-0016](docs/adr/ADR-SBC-0016-restart-after-an-upgrade-once-no-calls-are-up.md)).
Any restart or stop ends the calls that are up cleanly: both sides hang
up, and a phone that is still ringing stops. Before 1.0.0-beta.1 they were
left up with no audio until someone hung up.

**Upgrading from 1.0.0-alpha.1:** every trunk gets the default limits. A
site with more than 10 outbound calls at once on a trunk, or more than 60
an hour, must raise them under Services > SBC > Trunks, or calls over the
limit get 503.

**Upgrading to 1.0.0-beta.1:** remote phones get a limit of 10 calls at once
per internet address. Phones behind one office NAT share an address. If
such an office has more than 10 calls up or ringing at once, raise **Calls
at once from one address** on the Security tab, or its extra calls get 503.

Kamailio and
rtpproxy are not in OPNsense's own repository, so the KSA repository carries
our builds of them, made against OPNsense's own packages
([ADR-SBC-0010](docs/adr/ADR-SBC-0010-build-dependencies-on-hosted-freebsd-vms.md)).

## Install

1. Add the KSA package repository (once per firewall), from a shell:

   ```sh
   pkg add https://thegrandwazoo.github.io/opnsense-repo/os-ksa-repo.pkg
   ```

   **System > Firmware > Plugins** now lists `os-ksa-repo` as
   *misconfigured*, because `pkg add` does not tell OPNsense it was chosen.
   On **System > Firmware > Status**, click **Resolve plugin conflicts**
   (next to Audit; it shows only while there is a conflict) and choose
   **Reset all local conflicts**. That registers every installed plugin
   with OPNsense. (Reinstall on the Packages tab also clears it, but it
   can't reinstall KSA packages; see Troubleshooting.)

2. Until 1.0 ships, os-sbc exists only on the **devel** track, which is off
   by default so production firewalls only ever see releases
   ([ADR-SBC-0011](docs/adr/ADR-SBC-0011-plain-os-sbc-on-an-opt-in-devel-track.md)).
   To test development builds, opt in, then apply the change by running the
   bootstrap's script (the same one OPNsense runs when it rewrites repository
   settings):

   ```sh
   touch /usr/local/etc/pkg/KSA-devel.enable
   /usr/local/opnsense/scripts/firmware/repos/KSA.php
   ```

   To leave the devel track, delete the file and run the script again.

3. **System > Firmware > Plugins**, **Check for updates**, install **os-sbc**.

Details, tracks and the manual method:
[TheGrandWazoo/opnsense-repo](https://github.com/TheGrandWazoo/opnsense-repo).

### Switching from os-sbc-devel

Early builds were named `os-sbc-devel`, which OPNsense hides in
the plugin list. To move to `os-sbc`: opt in to the devel track (step 2),
remove `os-sbc-devel` from the plugin page (or `pkg delete os-sbc-devel`), and
install `os-sbc`.

## Troubleshooting

- **After an OPNsense update, SSH closes every connection and
  `opnsense-update` is "not found".** os-sbc builds made against OPNsense
  26.7.10 or earlier conflict with 26.7.11's OpenSSL package, and the update
  removes OPNsense's own tools (#34). Before updating OPNsense, update os-sbc
  and its dependencies from the KSA repository (**System > Firmware >
  Updates** lists them), or remove os-sbc, kamailio, rtpproxy and openssl35
  first. A firewall already broken this way needs a reinstall or a restore.
- **Reinstall in System > Firmware does nothing for os-sbc** (or for
  kamailio, rtpproxy, or any other package from the KSA repository). The
  progress log shows `Fetching os-sbc.pkg: ... Not Found] failed`, then
  `Nothing to do` and done. OPNsense's Reinstall runs `opnsense-revert`,
  which only fetches packages from OPNsense's own mirror, so it can't find
  third-party packages. The failure is not reported (#121). Reinstall from
  a shell instead, naming the repository (`KSA` for releases, `KSA-devel`
  for the devel track):

  ```sh
  pkg install -f -r KSA-devel os-sbc
  ```

  That runs the package's install scripts. If the reinstall changed what
  the SBC runs, it restarts itself once no calls are up, as after an upgrade.
- **The PBX shows its carrier trunk as down and every outbound call fails**
  (Asterisk: `Could not create dialog to invalid URI`, the trunk's contact
  `Unavail`). Builds before #187 pass the PBX's qualify OPTIONS on to the
  carrier, and some carriers never answer them. Update os-sbc, or set the
  trunk's Qualify Frequency to 0 (RB-SBC-0004, *If something goes wrong*).
- **No audio, or SIP from the internet never reaches the SBC.** Check that
  **Firewall > Rules** on the external interface shows the automatic rules
  "os-sbc: SIP" and "os-sbc: media relay", and "os-sbc: carrier media
  relay" when a trunk lists media networks. They exist only while the SBC is
  enabled and **Automatic firewall rules** is ticked. Applying the SBC
  settings reloads the firewall. If you turned the automatic rules off, your
  own rules must let in UDP to the SIP port and the whole media range. A
  block rule above them, or a floating rule, takes precedence: the
  automatic rules come after your interface rules.
- **Most calls work, but some fail with 408 Request Timeout after about
  20 seconds, or a phone with several Contacts can't register.** The SBC sends a request bigger than 1300 bytes
  to the PBX over TCP, so it is not sent as fragmented UDP (#152). The PBX
  needs a TCP listener on its SIP port; the SBC's log
  shows `connect ... failed` when it has none. See RB-SBC-0004 step 1.
- **Carrier calls reach the PBX as if from a phone and get challenged.**
  Calls only count as trunk calls when the source matches an enabled
  trunk's inbound networks (or its IP address when no networks are given).
  Carriers often send from addresses other than the one you dial; add their
  published signalling ranges as inbound networks. The SBC sends carrier
  calls from its **carrier LAN address**, and the PBX must identify its
  carrier trunk by that IP address alone, never by the SBC's LAN address
  (in FreePBX, a PJSIP trunk with Match (Permit) set to it). See
  RB-SBC-0004 step 1.
- **Carrier calls fail with 503 and the log says "no carrier LAN address
  is set".** Trunks need a carrier LAN address, and an install upgraded
  from the trunk port has none: add an IP alias (or, on an HA pair, a CARP
  VIP) on the internal interface and choose it under Services > SBC >
  Settings, PBX. Phones keep working meanwhile (ADR-SBC-0022).
- **A remote phone registers but never rings, or calls to it go to the
  SBC itself.** The PBX must store the phone's Contact exactly as the SBC
  wrote it (`...;alias=...;sbco=...`): turn off "rewrite contact" for that
  extension (`rewrite_contact=no` on Asterisk) and keep qualify on. See
  [RB-SBC-0004](docs/runbooks/RB-SBC-0004-set-up-the-pbx-behind-os-sbc.md).
- **The PBX's outbound calls get 404 "No trunk for this destination".**
  Point the PBX's trunk at the SBC's LAN address (the first enabled trunk is
  used), or at a configured trunk's own address. Requests on the LAN side
  from any address but the PBX's are dropped without a reply; **Services >
  SBC > Log File** shows "os-sbc: dropped ... not the PBX".
- **Services > SBC > Live calls says "kamailio not responding"** while
  calls work, often right after an upgrade. The running Kamailio was started
  with a config from before the live view. Press **Apply** on Services >
  SBC > Settings, which restarts it. If it still says so, check
  **Services > SBC > Log File** for Kamailio's start-up errors.
- **"Restart pending" stays on the page for hours after an upgrade.** The
  SBC waits for a moment with no calls up and no ringing calls, checked
  once a minute. The notice says how many calls are up. A call that never
  ends, such as a stuck relay session, keeps it waiting: press **Restart
  now** at a quiet time. If the log shows `os-sbc ALERT restart-pending:
  the upgraded configuration fails Kamailio's check`, the SBC kept the old
  configuration running on purpose: report it as a bug, with that line.
- **"The SBC is running an older configuration"** with no upgrade: a
  change the running SBC hasn't loaded, such as a new time zone, or an
  update of Kamailio or rtpproxy alone. Press **Restart now**.
- **`os-sbc: in-dialog ACK ... refused` at the start of calls from a phone
  with an outbound proxy set** (MicroSIP's Proxy, a desk phone's outbound
  proxy), before 1.0.0-beta.1: the SBC refused the phone's ACK for the PBX's
  401 and kept resending the 401. Calls still worked. Fixed in #122; a
  `... dropped` line now means an ACK that matched no call.
- **A phone or the PBX still shows a call, with no audio, after the SBC
  restarted.** The SBC ends every call before it stops, and logs
  `os-sbc: ended N calls before stopping the SBC`. If the line says
  `M still up`, those calls didn't answer within 2 seconds; they end when
  either side hangs up. If there's no such line, Kamailio didn't answer
  before the stop. Report it with the SBC log around the restart.
- **Services > SBC > Log File is empty, and SBC messages are still in
  System > Log Files > General.** syslog-ng hasn't picked up the SBC's
  filter. Installing or upgrading os-sbc restarts it; to do it by hand,
  apply **System > Settings > Logging**, or run `configctl syslog restart`.
- **Outbound calls get 403 "Outside business hours".** The trunk refuses
  calls outside its business hours. Check the trunk's days and times. If
  the hours look right but are off by some hours, the time zone changed
  after the SBC started: restart the SBC.
- **Every outbound call gets 403 "Outbound calls blocked".** The kill switch
  is on: a red banner says so on Services > SBC > Live calls. If nobody on
  your team turned it on, check System > Log Files > Audit before turning
  it off.
- **Outbound calls get 403 "Destination not allowed" or 503 "Outbound call
  limit reached".** The toll-fraud checks refused them. **Services > SBC >
  Log File**, searched for `ALERT`, says why: the number as os-sbc read it
  and its class, or the limit. Allow the class or prefix on the trunk, or
  raise the limit. If the calls aren't yours, look for a stolen phone or PBX
  password first. The full list of causes is in
  [RB-SBC-0004](docs/runbooks/RB-SBC-0004-set-up-the-pbx-behind-os-sbc.md),
  *If something goes wrong*.
- **After an upgrade, the system log shows `Model OPNsense\SBC\SBC can't be
  saved, skip` with "Enabled trunks need a carrier LAN address".** Builds
  before #186 refused the settings migration on an install with trunks and
  no carrier LAN address, so the settings stayed on the old version.
  Nothing else breaks: phones work and carrier calls get 503. Update
  os-sbc, or set the carrier LAN address in Services > SBC and save
  (RB-SBC-0004 step 1).
- **The SBC doesn't start after Apply, and nothing says why.** Look in
  **Services > SBC > Log** for an `os-sbc:` line ending `not starting`: it
  names the cause (a missing or invalid address, a carrier LAN address that
  isn't on the internal interface, a failed `kamailio -c` with its error
  lines). Builds before #185 printed these lines where configd dropped them,
  so the log showed nothing; on those, run
  `/usr/local/opnsense/scripts/OPNsense/SBC/sbc.sh restart` from a shell
  to see them.
- **Kamailio doesn't start after Apply, and the log mentions `mtree` or
  `db_text`.** A destination-policy file in
  `/usr/local/etc/kamailio/sbc-policy/` is missing or unreadable: Kamailio
  refuses to start rather than run without the policy. Apply again, which
  rewrites the files. If it keeps failing, open an issue with the log
  lines.
- **A packet capture shows Contacts like `sip:atpsh-...@` instead of the
  PBX's or the carrier's.** That's topology hiding: the SBC replaces every
  Contact with a key of its own, on both sides (ADR-SBC-0018). The PBX
  sees the SBC as the far end, and the carrier and phones see the SBC as
  the PBX. Kamailio's log and **Live calls** still show both ends. To find
  one call in two captures, match its Call-ID, which is the same on both
  sides.
- **A remote phone shows the caller differently, or a capture shows no
  P-Asserted-Identity toward a phone.** The SBC removes
  P-Asserted-Identity and P-Preferred-Identity on everything it sends to
  remote phones, and toward carriers it replaces an internal host in them
  with its external address (ADR-SBC-0019). Phones show the caller from
  From, which the PBX sets to the same caller ID. More in RB-SBC-0004,
  *If something goes wrong*.
- **A call that has been up for more than 7 hours can't be hung up through
  the SBC** (the BYE gets 404 "Not here"). The SBC forgets a call's routing
  after 7 hours (DES-SBC-0001 4.7). Hang it up on the PBX, which ends its
  own leg. The carrier's leg ends when the carrier's session timer or
  media timeout runs out.
- **A staff member with the read-only access level sees no SBC widget.**
  The dashboard shows only widgets whose data the user can reach. The user
  needs both "Lobby: Dashboard" and "Services: SBC: Live calls (read-only)";
  give them to the user's group under **System > Access > Groups**, then
  sign in again. The dashboard privilege alone isn't enough (seen in the lab,
  2026-12-22).
- **On an HA pair, the SBC is stopped on the backup, and Services shows
  Kamailio and rtpproxy as stopped there.** That is by design from
  1.0.0-beta.1: the SBC runs only on the firewall that is CARP master for
  all its VIPs, and the log says `os-sbc: CARP backup here (...)`. If it
  runs on neither firewall, one VIP is master on the other node (a CARP
  split). Setup and checks:
  [RB-SBC-0006](docs/runbooks/RB-SBC-0006-configure-os-sbc.md) section 6
  ([ADR-SBC-0023](docs/adr/ADR-SBC-0023-ha-run-on-the-carp-master-only.md)).

## Documentation

Start at [docs/README.md](docs/README.md). Contributing:
[CONTRIBUTING.md](CONTRIBUTING.md).

## Licence

os-sbc is released under the BSD 2-Clause licence: see [LICENSE](LICENSE).
Kamailio (GPLv2), rtpproxy and the other packages the KSA repository hosts
for it keep their own licences. Where to find their source is explained in
[SOURCE.md](SOURCE.md).
