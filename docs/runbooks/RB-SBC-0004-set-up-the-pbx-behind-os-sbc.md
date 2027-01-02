---
id: RB-SBC-0004
title: "Set up the PBX behind os-sbc"
kind: runbook
status: draft
date: 2026-12-21
owners: [Kevin Adams]
related: [DES-SBC-0001, ADR-SBC-0008, RES-SBC-0001, RES-SBC-0002, RES-SBC-0004, ADR-SBC-0018, ADR-SBC-0021, ADR-SBC-0022, RES-SBC-0013, RB-SBC-0006, RES-SBC-0014]
---

# RB-SBC-0004: Set up the PBX behind os-sbc

> **In short:** What the PBX on the LAN needs so carrier calls and remote
> phones work through os-sbc. The carrier trunk points at the SBC instead of
> the carrier, and remote phone extensions store the Contact the SBC gives
> them as it is. The settings are shown for Asterisk / FreePBX, which the lab
> uses (`deploy/lab/freepbx/`), and described generally for other PBXes.

## Before you start

- os-sbc is enabled, with the PBX address, a **carrier LAN address** and
  at least one enabled trunk (Services > SBC > Settings; every setting is
  explained in [RB-SBC-0006](RB-SBC-0006-configure-os-sbc.md)). The
  carrier LAN address is a second address on the internal interface,
  added first under Interfaces > Virtual IPs: an IP alias, or on an HA
  pair a CARP VIP (ADR-SBC-0022).
- Note three values; this runbook calls them:
  - `SBC_LAN`: the SBC's address on the PBX side (the internal interface);
  - `SBC_CARRIER`: the carrier LAN address (the lab uses 192.168.202.2);
  - `SIP_PORT`: the SBC's SIP port (default 5060).
- The PBX talks UDP to the SBC. Remote phones may use UDP or TCP towards
  the SBC; the SBC handles that leg.
- The SBC sends a request bigger than 1300 bytes to the PBX over TCP, so it
  is not sent as fragmented UDP (DES-SBC-0001 4.6.1, #152). **The PBX needs
  a TCP listener on its SIP port** (step 1). Without
  one, small requests still work but large ones fail: on the firewall the
  caller gets 408 Request Timeout after about 20 seconds (lab, #152).
- The firewall lets the PBX reach the SBC. os-sbc's automatic rules cover
  only the external interface (DES-SBC-0001 section 8). OPNsense's original
  LAN interface allows this by default. **An extra interface (OPT1, a VLAN,
  the lab's LABLAN) has no pass rules until you add them.** If the PBX is on
  one, add a pass rule on that interface:
  - **source:** the PBX address;
  - **destination:** `SBC_LAN` and `SBC_CARRIER`, protocol UDP and TCP;
  - **ports:** `SIP_PORT` and the media relay range
    (Services > SBC > Settings, General, advanced mode; default 10000:20000).

  A rule that already passes everything from that network covers this. Keep
  any rule the PBX needs for its own internet access.

## Steps

### 1. The carrier trunk

The SBC sends carrier calls to the PBX's SIP port **from** `SBC_CARRIER`,
and everything else (phones, registrations) from `SBC_LAN`, each from any
source port. The PBX tells them apart by source **address** alone
(ADR-SBC-0022). Any PBX that can identify an IP trunk can do this.

1. Make one carrier trunk that points at `SBC_CARRIER`, port `SIP_PORT`,
   with no registration and no authentication. The PBX sends its outbound
   calls there. Calls addressed to the SBC itself go to the first enabled
   trunk in os-sbc; to pick a trunk, address the call to that trunk's own
   address instead.
2. Identify incoming carrier calls by source IP `SBC_CARRIER` only, with no
   port. **Never identify anything by `SBC_LAN`, and never let a phone
   extension match `SBC_CARRIER`**: a PBX that treats phone traffic as the
   trusted carrier would let it call out unauthenticated (THR-SBC-0033).
   The SBC refuses a call to a remote phone that the PBX sends to
   `SBC_CARRIER`, and logs it.
3. Turn on TCP on the PBX's SIP port, next to UDP: large requests, carrier
   and phone, come over TCP (#152). In FreePBX, Settings > Asterisk SIP
   Settings > SIP Settings [chan_pjsip], the `tcp` transport on the PBX's
   address.
4. Turn off direct media (re-INVITEs that try to bridge media around the
   PBX). Media goes through the SBC's relay either way.

FreePBX: Connectivity > Trunks > Add SIP (chan_pjsip) Trunk, with
Registration and Authentication both **None**, SIP Server `SBC_CARRIER`,
SIP Server Port `SIP_PORT`, and on the Advanced tab **Match (Permit)**
`SBC_CARRIER` (a bare IP), Direct Media **No**, **Send RPID/PAI** set to
**Send P-Asserted-Identity header**, and the inbound context you use.
FreePBX gives such a trunk an `identify` that matches that address. It
writes `send_pai=yes` only with Send RPID/PAI set to PAI or both; the
default sends none (lab, #181, RES-SBC-0014 F-7).

The trunk's qualify (Qualify Frequency, 60 seconds by default) can stay
on. The SBC answers the PBX's OPTIONS itself, so the trunk shows as
reachable while the SBC is up, whether or not the carrier answers OPTIONS
(#187, RES-SBC-0014). It does not show whether the carrier is up: the
SBC checks that itself and alerts when a carrier goes down (**Probe** on
each trunk, #188). To have the PBX's trunk follow the carriers instead,
turn on **PBX qualify follows trunk health** under General > Trunk health:
while no trunk answers the SBC's pings, the SBC then doesn't answer the
PBX's OPTIONS, and Asterisk marks the contact `Unavail`. That stops every
outbound call, emergency calls included, until a carrier answers again,
so leave it off unless the PBX has another route to fail over to.

Asterisk (PJSIP) by hand, as in the lab's `pjsip_custom.conf`:

```ini
[transport-lan-tcp]            ; large requests from the SBC (#152)
type=transport
protocol=tcp
bind=<PBX address>:5060

[carrier]
type=endpoint
transport=0.0.0.0-udp          ; FreePBX's UDP transport on 5060
context=from-pstn              ; your inbound context
direct_media=no
rtp_symmetric=yes
aors=carrier

[carrier]
type=aor
contact=sip:SBC_CARRIER:SIP_PORT

[carrier]
type=identify
endpoint=carrier
match=SBC_CARRIER
```

After changing an `identify` by hand, Asterisk needs
`module reload res_pjsip.so` and
`module reload res_pjsip_endpoint_identifier_ip.so`; `pjsip reload` alone
did not apply it in the lab (RES-SBC-0013).

**Upgrading from the trunk port.** Before ADR-SBC-0022 the PBX identified
the carrier by `SBC_LAN:TRUNK_PORT`. That setting is gone: after the
upgrade the SBC keeps serving phones but refuses carrier calls (503, one
log line) until a carrier LAN address is set. Add the virtual IP, choose
it in os-sbc, then change the PBX's trunk as above and remove the old
trunk-port transports.

### 2. Remote phone extensions

A remote phone registers to the SBC's **external** address with its PBX
extension's username and password. The PBX does the authentication. The SBC
rewrites the phone's Contact so it points at the SBC
(`sip:USER@SBC_LAN:SIP_PORT;alias=...;sbco=...`), and gives the phone its own
Contact back in the 200 OK (ADR-SBC-0008 option C). For every remote phone
extension:

| What | Why | Asterisk / FreePBX |
|---|---|---|
| Store the Contact as given | Calls to the phone must go back through the SBC | `rewrite_contact=no` |
| No direct media | Media goes through the SBC relay | `direct_media=no` |
| Replace old contacts | A new NAT port is a new contact; without this the PBX refuses it with 403 once the limit is reached | `remove_existing=yes` (FreePBX default) |
| Enough contacts for the user's devices | Each device registers its own contact | `max_contacts=` the number of devices |
| Ring every contact | Several devices on one extension | `PJSIP_DIAL_CONTACTS()`; FreePBX's own dialplan does this |
| Qualify on | The PBX's OPTIONS go through the SBC and keep the phone's NAT open | `qualify_frequency=60` or less |
| No Path | Not used, and not every PBX supports it | `support_path=no` (default) |

Asterisk / FreePBX, as in the lab's `pjsip.endpoint_custom_post.conf` and
`pjsip.aor_custom_post.conf` (FreePBX also offers most of these on the
extension's Advanced tab):

```ini
[1001](+type=endpoint)
rewrite_contact=no
direct_media=no

[1001](+type=aor)
max_contacts=2
remove_existing=yes
qualify_frequency=60
```

**Other PBXes:** turn off any "rewrite contact to the source address" or
"NAT" option for these extensions, so the stored Contact stays as the SBC
wrote it. Keep the PBX's own NAT handling off for traffic from the SBC: the
SBC is on the LAN and does the NAT work.

**Phones over TLS** need nothing more on the PBX: the SBC takes TLS on
its external address (when **Enable TLS** is on, RB-SBC-0006) and talks
plain SIP to the PBX, as for any other phone. On the phone, set the
transport to TLS, the port to the SBC's TLS port (5061), and the server
to the name on the SBC's certificate. Turn on its keepalives: the SBC can
only reach it over the connection the phone keeps open. Set media
encryption (SRTP) to off or optional. An SRTP-only call gets 488.

**If your remote phones only work from known places** (offices, staff with
fixed home addresses), list those public addresses or networks under
Services > SBC > Settings > Security > **Remote-phone networks**. Anything
else that is not one of your carriers then gets no answer at all, which
keeps password guessers away from the PBX. Listed networks are also never
flood-banned, so a whole office re-registering after a power cut is safe.
Wrong passwords still ban them. Leave the list empty if phones roam (mobile
data, hotels).

### 3. Let the SBC through the PBX's own bans

Every request from the internet reaches the PBX from `SBC_LAN`. If the PBX
bans sources that fail to log in (fail2ban, an intrusion-detection module,
Asterisk ACLs), one password guesser on the internet gets **the SBC
itself** banned, and every trunk call and remote phone stops until the ban
ends. Exempt `SBC_LAN` from those bans. The SBC bans the real source address
instead (Services > SBC > Settings > Security; DES-SBC-0001 4.1.1). Phones on
the LAN that register to the PBX directly stay covered by the PBX's bans.

FreePBX runs fail2ban, and its `asterisk-iptables` jail blocks a source on
all ports after 5 failures. FreePBX regenerates `/etc/fail2ban/jail.local`
("DO NOT HAND EDIT"), so add a file of your own, which fail2ban reads after
it. Create `/etc/fail2ban/jail.d/os-sbc.local` containing:

```ini
[asterisk-iptables]
ignoreip = 127.0.0.1/8 ::1 SBC_LAN
```

Then run `fail2ban-client reload`. Check it with
`fail2ban-client get asterisk-iptables ignoreip`. If the jail has another name
on your system, `fail2ban-client status` lists them. FreePBX's commercial
Intrusion Detection module has a whitelist in its GUI that does the same.
Other PBXes: exempt `SBC_LAN` wherever the PBX blocks failed logins.

### 4. Check it

1. Register a remote phone. On Asterisk, `pjsip show contacts` lists it as
   `sip:USER@SBC_LAN:SIP_PORT;alias=...`, and after a qualify it shows
   `Avail`.
2. The phone's own status shows its own address, not the SBC's.
3. Call the phone from another extension, and from the carrier. Then call
   out from the phone.

### 5. Outbound calls and the toll-fraud checks

From 1.0.0-alpha.2, every call the PBX sends to a carrier is checked before
it leaves (DES-SBC-0004). The PBX's own controls still come first: os-sbc
is the last check before the carrier, not the only one.

- **Number format.** Send the number in the Request-URI as the carrier
  wants it. os-sbc reads 10 digits, `1` + 10 digits, `011` + number, `+` +
  number, and country code + number with no prefix (Flowroute's form), and
  passes the Request-URI on unchanged.
- **Caller-ID privacy.** Don't prefix numbers with `*67` or `#31#`: os-sbc
  refuses anything that isn't a plain number. Send privacy as a header
  instead. On FreePBX, set the outbound route's or trunk's CallerID
  privacy, which sends `Privacy: id`.
- **Transfers to outside numbers.** Let the PBX place the second call
  itself. os-sbc refuses a REFER towards a carrier with 403, so the carrier
  never dials for you (FR-SBC-SEC-0016). Asterisk and FreePBX carry out a
  phone's transfer themselves, so this normally changes nothing. A
  dialplan `Transfer()` on the carrier's channel sends a REFER, and it fails.
- **Call forwarding.** Forward by placing a new outbound call (FreePBX's
  normal Follow Me and Call Forward do this), not with a 302 to the
  carrier. os-sbc turns a 302 on a carrier call into 480.
- **Limits.** Each trunk allows 10 concurrent outbound calls and 60 new
  ones an hour by default. A busy site raises them per trunk (**Services >
  SBC > Trunks**) after an upgrade from alpha.1. With a second outbound
  route on the PBX, a call refused with 503 by one trunk can try the other.
- **Alerts.** To get an email when calls are refused, follow
  [RB-SBC-0005](RB-SBC-0005-send-sbc-alerts-by-email-or-syslog.md).

### 6. What the carrier and phones still learn from the PBX

From 1.0.0-beta.1 the SBC hides the LAN from the carrier and from remote
phones (ADR-SBC-0018). It removes the PBX's address from Via, Contact and
Record-Route, replaces a private or internal host in From and To with its
own external address, and sends `os-sbc` instead of the PBX's product and
version, in SIP headers and in the SDP session name. You don't need to set
anything on the PBX for that. Two things remain the PBX's:

- **Its login realm.** When a remote phone registers, the PBX's challenge
  names its realm, and Asterisk's is `asterisk`. The SBC can't change it
  without breaking the phone's password check. On Asterisk, set
  `default_realm` in pjsip's `[global]` section. On FreePBX, put it in
  `/etc/asterisk/pjsip_custom_post.conf`, then reload. Use a neutral name,
  such as your SIP domain:

  ```ini
  [global](+)
  default_realm=sip.example.com
  ```

  Phones read the realm from each challenge, so they need no change. An
  `auth` object with its own `realm` set keeps that one. A phone with a
  realm typed into its account settings (some Poly configurations) must be
  changed to match, or left blank, or it stops registering. The realm needn't
  exist in DNS, but scanners see it in every 401, so use a name you don't
  mind being public. Tried in the lab on 2026-12-27 (#146): FreePBX 17 with
  `default_realm` set, an authenticated call and MicroSIP's next
  re-registration both used the new realm with no change on the phone.
- **What the PBX writes on purpose.** Diversion and History-Info are
  passed on as they are, because carriers need them for forwarding, and so
  is a public domain the PBX was told to put in From. If any of these hold
  a private address, fix it on the PBX. P-Asserted-Identity and
  P-Preferred-Identity are the SBC's job (ADR-SBC-0019): it removes them
  on calls to remote phones, and on calls to carriers it replaces an
  internal host in them with its external address and keeps the number.
  Set the caller ID on the PBX as usual; nothing else is needed.

## If something goes wrong

- **A remote phone shows a different caller name or number than before
  os-sbc 1.0.0-beta.1:** the phone used to show P-Asserted-Identity, which
  the SBC now removes toward phones (ADR-SBC-0019). The phone shows From
  instead. On FreePBX, From and P-Asserted-Identity carry the same caller
  ID, so set the name and number there (the extension's or the inbound
  route's CID settings).
- **The carrier shows the wrong caller ID, or rejects outbound calls, after
  the same upgrade:** check what reaches the carrier with Diagnostics >
  Packet Capture on the WAN side. P-Asserted-Identity should carry your
  number at the SBC's external address. A warning `os-sbc: ... has N
  P-Asserted-Identity headers, removed` or `... can't take apart, removed`
  in the SBC's log means the PBX sent more than ten of them, or more than
  ten URIs in one, and the SBC dropped the header rather than let a LAN
  host through.

- **Every trunk call and remote phone stops at once, after failed logins
  from the internet:** the PBX banned the SBC (step 3). On FreePBX,
  `fail2ban-client status asterisk-iptables` lists `SBC_LAN` as banned. Lift
  it with `fail2ban-client set asterisk-iptables unbanip SBC_LAN`, then add the
  exemption.
- **The PBX gets no answer from the SBC at all (trunk unreachable, no
  phones registered, nothing in the SBC's log):** if the PBX is on an
  interface other than the original LAN, check that interface's firewall
  rules (*Before you start*). Firewall > Log Files > Live View shows the
  PBX's packets to `SBC_LAN` being blocked. A call that sets up but has no
  audio in either direction may be the relay range missing from that rule.
- **The PBX shows the phone at the SBC's address without `alias=`:** the PBX
  rewrote the Contact. Set `rewrite_contact=no` (or the equivalent).
- **The phone registers, but calls to it fail with 403 or it never rings:**
  look at `pjsip show contacts`. A contact marked `Unreachable` is skipped
  when the extension is dialled. Check qualify answers reach the phone
  (os-sbc's firewall rule, the phone's own firewall).
- **A second registration from a new NAT port gets 403:** the extension has
  reached `max_contacts` and `remove_existing` is off.
- **Carrier calls are challenged for a password:** the PBX did not match the
  carrier by `SBC_CARRIER`. Check the trunk's identify (Match (Permit) in
  FreePBX) names the carrier LAN address, with no port, and that an
  edited identify was reloaded (step 1). If only some carriers' calls are
  challenged, their source is not in the trunk's inbound networks in
  os-sbc, so the SBC treated them as phone calls.
- **Carrier calls get 503 and the log says `no carrier LAN address is
  set`:** trunks are enabled in os-sbc but the carrier LAN address isn't
  (an install upgraded from the trunk port). Set it (*Before you start*).
  Phones are not affected.
- **The SBC doesn't start, and the log says `carrier LAN address ... is
  not on`:** the virtual IP was deleted or moved to another interface.
  Add it back under Interfaces > Virtual IPs, on the internal interface,
  or choose another.
- **A call from the PBX to a remote phone gets 403 "Not a carrier
  destination":** the PBX sent it to `SBC_CARRIER`. Phone extensions must
  reach the SBC at `SBC_LAN`; check no phone endpoint uses the carrier
  trunk's address or transport.
- **Most calls and registrations work, but some fail with 408 Request
  Timeout after about 20 seconds** (477 at once on some systems; often the
  ones with long SDP, video, or a phone with several Contacts): they were
  over 1300 bytes, so the SBC sent them over TCP, and the PBX has no TCP
  listener. **Services > SBC > Log File** shows `connect PBX_ADDRESS:PORT
  failed`. Add the TCP transports in step 1, and on an extra interface let
  TCP through as well (*Before you start*). If only large carrier calls are
  challenged for a password, the PBX's identify includes a port: match
  `SBC_CARRIER` alone, since TCP connections come from any port.
- **A remote phone stops getting any answer at all, not even an error:**
  its address may be banned for failed logins (Services > SBC > Settings >
  Security; DES-SBC-0001 4.1.1). Every phone behind the same NAT is banned
  with it. **Services > SBC > Live calls** lists banned addresses and when
  each ban ends. In **Services > SBC > Log File** look for
  `os-sbc: banned ADDRESS` and the `authentication failure` lines before
  it, which name the user. On the firewall's shell:
  - `kamcmd htable.dump ipban` lists the banned addresses;
  - `kamcmd htable.delete ipban ADDRESS` lifts a ban at once;
  - restarting the SBC (or Apply) lifts all bans.

  Fix the phone's password first, or it is banned again after the next
  few tries. A phone's first login challenge and a stale nonce never count.
  `os-sbc: banned ADDRESS ... after a flood` means the address sent more
  requests a second than the **Flood limit**. That happens with many phones
  behind one NAT starting at once: add that network to **Remote-phone
  networks**, or raise the limit.
- **A remote phone gets no answer at all, and its address is not banned:**
  look in **Services > SBC > Log File** for `os-sbc: dropped ... from
  ADDRESS` (logged once every 10 minutes per address):
  - `not on the remote-phone allow-list`: add the phone's public address or
    network to **Remote-phone networks**, or empty the list;
  - `a scanner's User-Agent`: the phone's User-Agent contains one of the
    **Scanner User-Agents** entries. Remove that entry, or change the
    phone's User-Agent.

  These lines are at level informational: if the log viewer is filtered by
  level, include it.
- **A remote phone registers and calls connect, but it hears nothing
  (often on mobile data, or behind a particular firewall):** its NAT changes
  the RTP port, and os-sbc sends audio to the port in the phone's SDP
  (DES-SBC-0001 section 6). This is a known limit in 1.0, tracked in #84.
  Workarounds: put the phone on a network whose NAT keeps ports, such as
  most home and office routers, or turn off any port randomisation on the
  phone's own firewall. For phones on mobile data, a VPN to the firewall
  (WireGuard or OpenVPN) avoids the NAT altogether (#85).
- **Every outbound call gets 403 "Outbound calls blocked", but 911
  works:** the outbound kill switch is on. Services > SBC > Live calls
  shows a red banner. If you didn't turn it on, find out who did (System >
  Log Files > Audit) before you press **Allow outbound calls**.
- **Outbound calls get 403 "Outside business hours":** the trunk refuses
  calls outside its business hours (Trunks > edit > Business hours). The
  hours are in the firewall's time zone, as it was when the SBC last
  started. If you changed the time zone since, restart the SBC.
- **Outbound calls get 403 "Destination not allowed":** the trunk's
  destination policy refused the number. **Services > SBC > Log File**,
  searched for `destination-denied`, shows the number as os-sbc read it and
  its class:
  - `international` or `premium`: tick **Allow international** or **Allow
    premium rate** on the trunk, or add the prefix (such as `+44`) to
    **Allowed prefixes**;
  - `not-a-number`: the PBX sent letters, `*`, `#` or `%`, often a `*67`
    privacy prefix (step 5);
  - `unknown`: a North American number with a bad area code or too few
    digits; check the PBX's dial pattern;
  - `service`: a short number such as `411`, refused unless allowed by
    prefix;
  - `none`: the numbering plan is **Other**, and only allowed prefixes pass.
- **Outbound calls get 503 "Outbound call limit reached":** the trunk's
  concurrent or hourly limit is used up (`limit-concurrent` or
  `limit-hourly` in the log). **Services > SBC > Live calls** shows each
  trunk's calls against its limits. If this is real traffic, raise the
  limit on the trunk. If it isn't, find the extension in the log's `from`
  field: a stolen phone password is the usual cause.
- **Blind transfers to outside numbers fail:** the PBX sent the carrier a
  REFER, which os-sbc refuses (`refer-refused` in the log). See step 5.
- **A carrier rejects calls because of the From domain:** the SBC
  replaced a private or internal From host (no dot, or ending `.local`,
  `.lan`, `.internal` or `.home.arpa`) with its own external address. If
  the carrier wants its own domain there, set that domain as the trunk's
  From domain on the PBX. The SBC leaves public domains alone.
- **A REGISTER gets 400 "Only sip: Contacts, or sips: over TLS, are
  supported":** the phone sends a `sips:` Contact over UDP or TCP. Set the
  phone's transport to TLS and its port to the SBC's TLS port (5061), or
  use a `sip:` account.
- **A remote phone registers, but its calls get 401 or 403 "Unauthorized",
  and after a few tries it can't register at all:** the phone hides its
  caller ID. It then sends `From: "Anonymous" <sip:anonymous@anonymous.invalid>`
  with `Privacy: id`. FreePBX finds the extension by the From user, so it
  refuses the call ("No matching endpoint"), and the SBC counts each refusal
  as a wrong password and bans the address. Turn off the phone's
  hide-caller-ID option, and lift the ban by restarting the SBC (or wait for
  it to end). To allow anonymous calls from registered phones, set
  `identify_by=username,auth_username` on the extension's endpoint.
- **A call gets 416 "sips: needs TLS":** a `sips:` address was called over
  UDP or TCP. `sips:` means the whole path is TLS, so the SBC accepts it
  only over TLS.
- **A TLS phone registers, but calls to it fail, or it stops
  ringing after a while:** the SBC can reach a TLS phone only over the
  connection the phone opened, and NAT routers close idle connections.
  Turn on the phone's keepalives (often called *TCP keep-alive* or *SIP
  keep-alive*, every 30 to 60 seconds), or shorten its registration
  interval. The SBC keeps a connection for an hour after the last message.
- **A TLS phone can't connect at all:** the phone doesn't trust the SBC's
  certificate, or the name it uses doesn't match it. Use the name on the
  certificate as the phone's server address, or load the certificate's CA
  onto the phone (RB-SBC-0006, *Certificates for TLS*). If the SBC's log
  has a line starting `os-sbc: TLS` saying the listener is off, the SBC's
  certificate was refused; fix it in System > Trust.
- **Calls on a TLS trunk fail with 503 "TLS certificate check
  unavailable":** the trunk's **Check certificate** is on, and the SBC's
  Kamailio can't check certificate names (an os-sbc build without the name
  check). Update os-sbc. Turning the check off works too, but then anyone
  in the path can pose as the carrier.
- **Calls on a TLS trunk fail with 503 "TLS unavailable":** TLS is off,
  either in General or because the SBC's certificate was refused (see the
  `os-sbc: TLS` log line).
- **Calls on a TLS trunk time out with 408 and the SBC's log shows
  `certificate verify failed`:** the carrier's certificate isn't trusted
  or doesn't match the trunk's address. Give the trunk the hostname the
  carrier's certificate names. For a carrier with a private CA, or one
  that doesn't send its intermediate, see RB-SBC-0006, *Certificates for
  TLS*.
- **Some calls fail with 477 for about a minute after a restart or an
  Apply:** the SBC's log shows `connect ... failed Address already in use`.
  Two kinds of call are affected: calls on a TCP or TLS trunk, and calls or
  registrations whose request to the PBX is over 1300 bytes (sent over
  TCP). The SBC closed its connection, and the firewall holds the old one
  for 60 seconds before the same ports can be used again. The same can
  happen when the SBC closes a connection that has been idle for an hour.
  Calls work again after that minute; the PBX's retry, or the caller
  dialling again, gets through. Fixed by the carrier LAN address
  (ADR-SBC-0022, #181): the SBC's new connections take a random source
  port, so an old one in TIME_WAIT no longer blocks them. Update os-sbc
  and set the carrier LAN address. Ordinary-size calls on UDP trunks were
  never affected.
- **Every outbound call fails before it leaves the PBX:** Asterisk logs
  `Endpoint 'carrier': Could not create dialog to invalid URI`, and
  `pjsip show aor <trunk>` shows the contact `Unavail`. Before #187, the
  SBC passed the PBX's qualify OPTIONS on to the carrier, so a carrier
  that ignores OPTIONS made the PBX mark the trunk down (RES-SBC-0014).
  Update os-sbc. On an older build, set the trunk's Qualify Frequency to
  0.
- **Audio stops both ways after hold, resume or a codec change, but the
  call stays up:** on os-sbc builds before the fix for #178, a re-INVITE
  the other side refused (most often 491, when both sides put the call on
  hold at once) deleted the call's media session. Update os-sbc. Until
  then, hanging up and calling again is the only way back.
- **A call gets 488 "SRTP not supported":** the phone, carrier or PBX
  offered encrypted media (SRTP) only, which the SBC doesn't relay yet.
  Set media encryption to *optional* or *off* on that device (on FreePBX,
  the extension's or trunk's *Media Encryption* to none). TLS still
  protects the signalling.
- **Carrier calls connect but have no audio, or audio stops after answer:**
  check that the carrier's signalling source is in the trunk's inbound
  networks (or is the trunk address). Media from a trunk follows the
  carrier's SDP only when the SBC knows the message came from that trunk;
  otherwise it's treated like a phone's, and RTP from the carrier's media
  servers is dropped. A carrier whose RTP comes from a different host than
  its own SDP names needs the trunk's **Media networks** (RB-SBC-0006,
  ADR-SBC-0020); its calls then use the carrier media relay.
  To see what the relay did, run rtpproxy in the foreground with `-d DBUG`
  as in RES-SBC-0004's method: the address after `pre-filling callee's RTP
  address` must be the carrier's SDP address, and `ignored` counts the
  packets it dropped.

## Afterwards

Note the PBX settings in your change log. When you add an extension for a
remote phone, apply step 2 to it.
