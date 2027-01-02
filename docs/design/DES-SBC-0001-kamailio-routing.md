---
id: DES-SBC-0001
title: "Kamailio routing and media handling"
kind: design
status: draft
date: 2026-11-26
owners: [Kevin Adams]
delivers: [FR-SBC-NET-0001, FR-SBC-NET-0002, FR-SBC-NET-0003, FR-SBC-PBX-0001, FR-SBC-PBX-0002, FR-SBC-TRK-0001, FR-SBC-TRK-0002, FR-SBC-TRK-0003, FR-SBC-TRK-0004, FR-SBC-REG-0001, FR-SBC-REG-0002, FR-SBC-MEDIA-0001, FR-SBC-MEDIA-0002, FR-SBC-MEDIA-0003, FR-SBC-SEC-0001, FR-SBC-SEC-0002, FR-SBC-SEC-0003, FR-SBC-SEC-0004, FR-SBC-SEC-0005, FR-SBC-SEC-0006, FR-SBC-SEC-0007, FR-SBC-SEC-0009, FR-SBC-SVC-0003, NFR-SBC-0007]
related: [ADR-SBC-0002, ADR-SBC-0003, ADR-SBC-0008, ARC-SBC-0001, TM-SBC-0001, RES-SBC-0001, RES-SBC-0002, RES-SBC-0004, DES-SBC-0003, RES-SBC-0006, DES-SBC-0004, ADR-SBC-0016, RES-SBC-0009, ADR-SBC-0018, RES-SBC-0010, ADR-SBC-0019, ADR-SBC-0020, ADR-SBC-0021, ADR-SBC-0022, RES-SBC-0013, RES-SBC-0014, ADR-SBC-0024]
---

# DES-SBC-0001: Kamailio routing and media handling

> **In short:** How Kamailio decides where each SIP message goes and when audio is relayed. Two rules drive everything: direction is decided by which interface a message arrived on, and anything from the internet only ever goes to the PBX. The lab confirmed the routing on 2026-12-21 (RES-SBC-0001); the open decisions left are listed in section 10. Trunk calls in both directions, with media relay, are implemented (#55), and so is remote phone registration (#56). Carrier media from servers other than the signalling server works, including media that moves during the call (#48, RES-SBC-0004). WAN sources that keep failing the PBX's authentication are banned (#57, section 4.1.1), and so are sources that flood; scanner user agents and, when a remote-phone allow-list is set, sources outside it get no reply (#103, sections 4.1.2 to 4.1.4). The PBX settings are in RB-SBC-0004. After an upgrade, the SBC restarts itself once no calls are up (section 2.1, ADR-SBC-0016, #111). Before it stops, it ends every call cleanly, ringing calls included (section 2.2, RES-SBC-0009, #120). Carrier calls reach the PBX from a second internal address, the carrier LAN address, so the PBX identifies the carrier by IP and no connection needs a fixed source port (sections 3, 4.4, ADR-SBC-0022, #181). The SBC answers the PBX's qualify OPTIONS itself, so a carrier that ignores OPTIONS can't block outbound calls (section 4.5, RES-SBC-0014, #187). The SBC pings each UDP and TCP trunk itself, alerts when one goes down or comes back, and can let the PBX's qualify follow that state when the admin asks (section 4.8, ADR-SBC-0024, #188).

Related reading: [architecture overview](../architecture.md), [threat model](../security/threat-model.md).

## 1. Principles

1. **Direction comes from the receiving socket.** A message received on the
   LAN address came from the PBX side; anything else came from the WAN. In
   Kamailio this is `$Ri` (received IP). No guessing from headers.
2. **The SBC never routes WAN to WAN.** Everything from the WAN goes to the
   PBX. Only the PBX can send to a trunk or a remote phone. This single rule
   is the main defence against toll fraud and open-relay abuse.
3. **The PBX is the only registrar and the only place that authenticates**
   (ADR-SBC-0008).
4. **Stateful, record-routed.** `tm` for transactions, `record_route()` on
   dialog-creating requests so in-dialog requests come back through the SBC,
   `dialog` for the live view and limits.
5. **Media for every call**, in both directions (ADR-SBC-0003).

## 2. Generated files

| File | Written by | Contents |
|---|---|---|
| `/usr/local/etc/kamailio/kamailio.cfg` | configd template | Modules, parameters, routes. PBX, trunks and options come from the model. |
| `/usr/local/etc/kamailio/sbc-local.cfg` | `setup.sh` at each start | `#!substdef` values for addresses only known at runtime: `SBC_EXT_IP`, `SBC_EXT_ADV`, `SBC_INT_IP`. |
| `/usr/local/etc/sbc/sbc.conf` | configd template | Shell variables for `setup.sh`: physical interface names, RTP range, media engine. |
| `/etc/rc.conf.d/kamailio` | configd template | `kamailio_enable`, `kamailio_setup` (runs `setup.sh` at boot). |
| `/etc/rc.conf.d/rtpproxy` | `setup.sh` | `rtpproxy_enable`, addresses, control socket, `rtpproxy_flags` (port range, logging). |
| | | Each file `setup.sh` sets up also has `<name>_sbc="YES"`, and `sbc.sh` starts the daemons with `onestart`. On an HA pair `<name>_enable` stays `NO`, so rc leaves the SBC off at boot and the CARP hooks start it (DES-SBC-0005 section 2). |

Addresses are resolved at start rather than templated, because WAN addresses
can come from DHCP or PPPoE. `setup.sh` takes the first IPv4 address of the
chosen interface, or the chosen CARP VIP (beta.1).

**Once per start (#174).** `sbc.sh` runs `setup.sh`, then starts rtpproxy and
Kamailio through their rc scripts, whose `_setup` hooks would run it again:
three runs per apply, each exporting and checking the TLS certificate and
logging a refusal. `sbc.sh` therefore exports `SBC_SETUP_DONE=1` once its
own run succeeds, and `setup.sh` exits at once when it sees it. At boot, and
for a service started on its own with `service`, the variable is unset and
the hooks run `setup.sh` as before, once per hook.

**Values from the model are checked again when they are written out**
(NFR-SBC-0007, THR-SBC-0015, #57). The model's field types and masks are the
first defence, but `config.xml` can also be changed by a restore, an import
or a bug, and both generated files are trusted: Kamailio runs
`kamailio.cfg`, and `setup.sh` sources `sbc.conf` as root. So:

- `kamailio.cfg` only takes values that match a strict pattern: an IPv4
  address, an IPv4 network, a port number or a hostname of letters, digits,
  dots and hyphens. Anything else is left out, as if the field were empty:
  a trunk without a valid address is skipped, and an invalid PBX address
  gives the "no PBX configured" config, which refuses every call.
- `sbc.conf` values go through the same patterns, and then through
  `shlex_quote`, so the shell never sees anything but a literal.
- `setup.sh` checks the advertised address and the media ports again before
  it puts them in `sbc-local.cfg` and `/etc/rc.conf.d/rtpproxy`.
- Free text that is never written to a generated file (the trunk
  description) is only checked by the model.

Template test T-CFG-6 renders fixtures with hostile values in every field
and checks that none of them reach a generated file.

**Where `setup.sh` and `sbc.sh` messages go (#185).** configd runs start,
restart and reload as script actions, and a script action's output goes
nowhere. So each message is written twice by `say()`: to stderr, for
whoever ran the script by hand, and to syslog as `os-sbc` on local0, the
facility the SBC log (Services > SBC > Log) collects, as the Python helpers
already do. A refusal to start is logged at `err`, a notice such as the
missing carrier LAN address at `warning`, and the start line naming the
interfaces at `notice`, once per start. When `kamailio -c` fails, its first
five error lines are logged too. `logger` failing, as at boot before syslog
is up, never stops a start.

### 2.1 Upgrades and a stale running configuration (FR-SBC-SVC-0003)

An upgrade renders the templates again but restarts nothing (#111). After
an upgrade, the SBC restarts itself once no calls are up (ADR-SBC-0016).
Any other change the running SBC hasn't loaded is shown on the pages, and
the admin restarts it.

**What is running.** At every start, `setup.sh` runs `restart.py record`,
which writes `/var/run/sbc/running.sha256`: one SHA-256 over these, in a
fixed order. It runs at boot too, through the rc `_setup` hook.

- `kamailio.cfg`, `sbc.conf` and every file under `sbc-policy/`, the files
  in `+TARGETS`, by content;
- `/etc/localtime`, by content, because a running Kamailio keeps the time
  zone it started with (DES-SBC-0004 section 9, RES-SBC-0008 F-9);
- the `kamailio` and `rtpproxy` programs and Kamailio's modules, by size
  and modification time, so an upgrade of the dependencies shows too. Added
  while building #111: a Kamailio security fix changes no rendered file.

`/var/run` is emptied at boot, and the SBC starts fresh then.
`sbc.sh stop` removes the file.

**Stale.** The running configuration is stale when Kamailio is running and
either the hash of the files now differs from `running.sha256`, or
`running.sha256` is missing. It is missing on the first upgrade to this
version, because the old `setup.sh` didn't write it. When the SBC is
disabled or stopped, nothing is stale: the next start reads the new files.

**The helper.** `restart.py`, next to `live.py`, reuses its JSON-RPC and
rtpproxy code. The only JSON-RPC call it may send is
`stats.get_statistics dialog:`; to rtpproxy, only `I`. It has three
subcommands:

- `record` writes `running.sha256`, as above.
- `status` prints JSON for the pages: `running`, `stale`, `pending` (a
  restart is waiting for an idle moment), `since` (when the helper started
  waiting) and `calls`. A configd action, `sbc restart_status`, runs it. It
  takes no parameters, like the live actions. It isn't `restart.status`:
  configd keeps its actions in a tree split at dots, and `restart` is
  already an action. The API is `/api/sbc/live/restart_status`, inside the
  read-only live ACL.
- `wait` is the waiting loop below.

`pending` means `daemon(8)` holds the lock on
`/var/run/sbc/restart-wait.pid`, and `since` is that file's modification
time.

**After an upgrade.** `+POST_INSTALL.post` runs after OPNsense has
restarted configd and reloaded the templates. It starts the helper with
`daemon -f -p /var/run/sbc/restart-wait.pid restart.py wait`. The pid file
lock keeps a single helper running. The script doesn't use `configctl` to
start it, because configd has only just restarted.

**The wait loop.** Once a minute:

1. If the SBC is disabled or Kamailio isn't running, exit: the next start
   reads the new files.
2. If the configuration isn't stale, exit. Someone pressed Apply or
   Restart.
3. Read `dialog:active_dialogs` and `dialog:early_dialogs` from Kamailio
   over JSON-RPC, and the active sessions from rtpproxy (`I`). Any value
   above 0 means busy. A value that can't be read means busy too. There's
   one exception: if Kamailio doesn't answer JSON-RPC at all (a build from
   before alpha.2), rtpproxy decides alone. Every call has a relay session
   (ADR-SBC-0003), so the two counts aren't added: the larger one is the
   number of calls the pages show (#119).
4. Idle: wait 5 seconds and read again. If it's still idle, check the new
   configuration with `kamailio -c`, as `sbc.sh` does. If Kamailio refuses
   it, log `os-sbc ALERT restart-pending: the upgraded configuration fails
   Kamailio's check, ...` and exit: the old configuration keeps running,
   and the pages still show it as stale. `sbc.sh restart` stops before it
   checks, so an unattended restart on a bad file would leave the SBC
   down. Otherwise log `os-sbc: restarting the SBC to load the upgraded
   configuration`, run `configctl sbc restart`, and exit.
5. After 24 hours pending, log `os-sbc ALERT restart-pending: <hours> h`
   once, and again every 24 hours. It goes to syslog under program `os-sbc`, so it
   reaches `/var/log/sbc/` and Monit (DES-SBC-0004 section 7, RB-SBC-0005).

There's no deadline, and no 503 drain: a call that starts in the second or
so between the second read and the restart is dropped (ADR-SBC-0016).

**The pages.** The settings and live pages include one partial,
`restart.volt`. It reads `/api/sbc/live/restart_status` every 30 seconds
while the page is visible, and shows a notice while the configuration is
stale:

- pending: "The SBC was upgraded. It restarts on its own when no calls are
  up. Calls up now: N."
- stale, not pending: "The SBC is running an older configuration. Restart
  it to load the new one."

**Restart now** asks first, saying how many calls drop, then calls the
existing `/api/sbc/service/restart`. It shows only to users whose ACL
reaches that endpoint (`canRestart`, checked as `canBlock` is). The live page's read-only users see
the notice without the button. When Kamailio answers but has no `sbcctl`
table, the kill-switch partial says "restart the SBC to use the kill
switch" instead of "state unknown while the SBC is not running".

**HA** is out of scope. On a CARP pair the backup should restart first.
That belongs to #108.

**Verified in the lab with I-SVC-4 (2026-12-23, 1.0.0_155 to 1.0.0_162):**

1. A process that `daemon(8)` starts from `+POST_INSTALL.post` survives the
   end of a System > Firmware upgrade. The helper lived 63 seconds past the
   end of the firmware job, then restarted the SBC.
2. `pkg upgrade` doesn't run the old package's `+POST_DEINSTALL` in a way
   that stops the SBC. The old Kamailio kept the same PIDs through the
   package swap, until the helper restarted it.

### 2.2 Stopping with calls up (#120)

A stop or restart throws away Kamailio's calls and rtpproxy's relay
sessions. Until #120 it told neither side, so the phone, the PBX and the
carrier sat in a silent call until one gave up, holding a PBX channel and
a billed carrier channel (lab I-SVC-5). Now `sbc.sh stop` ends every call
first. **Restart now**, Apply, the service restart and the unattended
restart (section 2.1) all go through it, so they all behave the same
(Kevin, 2026-12-23). Spike #125 checked each step in the lab
(RES-SBC-0009).

**The helper.** `hangup.py`, next to `live.py`, reuses its JSON-RPC
client. `sbc.sh stop` runs it while Kamailio is running, before it stops
Kamailio and rtpproxy:

1. Read `dlg.list`.
2. Answered calls (states 3 and 4): `dlg.end_dlg <h_entry> <h_id>`. The
   dialog module sends a BYE to both sides.
3. Ringing calls (states 1 and 2): `tm.cancel <call-id> <cseq>`, the CSeq
   number alone, sent as a string. tm cancels the callee's branch and
   passes its 487 on to the caller. `dlg.end_dlg` can't end a ringing
   call: it logs "transaction not longer available" and sends nothing
   (RES-SBC-0009 F-9, F-10).
4. Skip anything else. A state-5 record is a call already ending, such as
   an INVITE the PBX challenged (F-12).
5. Read `dlg.list` again every 100 ms until no call in states 1 to 4 is
   left, for at most 2 seconds. In the lab every reply took under 13 ms
   (F-11). Then return; `sbc.sh` stops the daemons whatever happened.
6. Log `os-sbc: ended N calls before stopping the SBC` under program
   `os-sbc` when N is above 0.

If Kamailio doesn't answer, the helper does nothing and the stop goes on,
as before #120. Its JSON-RPC commands are fixed in the code, like
`live.py`'s (THR-SBC-0018). The only values from a call are the numbers
`h_entry`, `h_id` and the CSeq, which must be digits, and the Call-ID,
which must be at most 255 printable characters. Everything goes in JSON
strings or numbers, never into a command line.

**Phones behind NAT.** A BYE the dialog module sends doesn't run the
script, and `$du` set in `event_route[tm:local-request]` is ignored
(F-1). The module does restore our `alias=` parameter from the Contact it
stored, when that leg has no route set (F-2). So `route[FROM_WAN]` calls
`set_contact_alias()` before `route(DLG_START)` for a phone's INVITE,
not after, and the call record keeps the phone's real address (F-3, F-4).
Calls from the PBX to a phone already work: `onreply_route[MANAGE_REPLY]`
adds the alias before the module stores the answer's Contact (F-5).
Carriers and the PBX have reachable Contacts (F-6, F-13).

**Relay sessions.** Kamailio's own BYE skips `route[MEDIA]`, so
`event_route[tm:local-request]` calls `unforce_rtp_proxy()` for it (F-7),
once per call: on the BYE that doesn't go to the PBX, since every call has
the PBX on one side.
Today `sbc.sh` stops rtpproxy anyway, but a remote relay (#109) would keep
the session until its idle timeout.

**The pages.** The Restart now prompt says the calls are ended, not
dropped.

## 3. Listeners

```
listen=udp:SBC_EXT_IP:5060 advertise SBC_EXT_ADV:5060
listen=tcp:SBC_EXT_IP:5060 advertise SBC_EXT_ADV:5060
listen=udp:SBC_INT_IP:5060
listen=tcp:SBC_INT_IP:5060
listen=udp:SBC_CARRIER:5060   # the carrier LAN address, when set (section 4.4)
listen=tcp:SBC_CARRIER:5060   # the same, for the TCP fallback (4.6.1)
udp_mtu=1300      # bigger requests to the PBX go over TCP (4.6.1)
tcp_reuse_port=no # new TCP connections take a random port (#172, ADR-SBC-0022)
mhomed=1          # pick the outgoing socket by route (but see 4.5: trunks)
auto_aliases=no
alias=SBC_EXT_ADV # so uri==myself matches the advertised address
```

`SBC_EXT_ADV` equals `SBC_EXT_IP` unless an advertised address is set
(FR-SBC-NET-0002, double NAT). `#!substdef` is used instead of `#!define` because the
values sit inside `listen=` strings and quoted comparisons. **Confirmed for
`listen=`** (2026-12-05, CI `kamailio -c` on the rendered config, #23) and
for quoted comparisons (2026-12-21, RES-SBC-0001).

**As built (#55):** TCP is always on, so the automatic firewall rule opens
SIP for TCP and UDP. The trunk-port socket only exists when the PBX trunk
port is set; the model refuses a trunk port equal to the SIP port, since
both would bind the same socket. Only UDP is relayed to the PBX for now.

**As built (#152):** requests to the PBX bigger than 1300 bytes go over
TCP (section 4.6.1).

**As built (#181, ADR-SBC-0022):** the trunk-port socket is gone.
`SBC_CARRIER` is the carrier LAN address (Services > SBC > Settings, PBX),
a virtual IP on the internal interface: an IP alias, or on an HA pair a
CARP VIP that fails over with the LAN VIP. The template writes it as a
literal; `setup.sh` checks it is on the internal interface and refuses to
start when it isn't, and takes the internal interface's first address
other than it as `SBC_INT_IP`. Every "arrived on the LAN side" test is
`$Ri == SBC_INT_IP || $Ri == SBC_CARRIER` (the Jinja variables `on_lan`
and `off_lan`). With trunks enabled and no carrier LAN address (an install
upgraded from the trunk port), there is no carrier listener, trunks are
still recognised by their networks so they are never screened as phones,
and every carrier call gets 503 (section 4.4); `setup.sh` logs one line
(in the SBC log since #185, section 2). The settings page and the trunk
dialog refuse to save an enabled trunk without the address. That check is
in `SettingsController::validate()`, not in the model: OPNsense saves the
model after its migrations with the model's own checks, and an upgraded
install has trunks and no address yet, so a model rule left the settings
on the old version (#186).
`tcp_reuse_port` is off: the PBX tells carrier calls from phone calls by
address, so a connection the SBC opens takes a random port, and the
TIME_WAIT of one it closed (60 s on OPNsense) never blocks the next one.
That is what made calls fail with 477 after a restart (#172, RES-SBC-0012).

### 3.1 TLS on the WAN (FR-SBC-SEC-0005, #105, ADR-SBC-0021)

**As built (#105).** TLS is an extra listener on the WAN only, turned
on in General settings, with a certificate from System > Trust. The
template renders this block only when TLS is on in the model. At start,
`setup.sh` adds `#!define SBC_TLS` to `sbc-local.cfg`, but only when
`tls.py setup` passed the certificate's checks:

```
tcp_connection_lifetime=3605    # always: outlives a one-hour registration
#!ifdef SBC_TLS
enable_tls=yes
tls_threads_mode=2
listen=tls:SBC_EXT_IP:<tls port> advertise SBC_EXT_ADV:<tls port>
loadmodule "tls.so"             # loaded first, before other OpenSSL users
modparam("tls", "config", "/usr/local/etc/kamailio/tls/tls.cfg")
modparam("tls", "xavp_cfg", "tls")
#!endif
```

```mermaid
flowchart LR
    phone["Remote phone"] -- "TLS 5061" --> wan
    carrier["TLS trunk"] <-- "TLS 5061<br/>chain + host name checked" --> wan
    udp["UDP/TCP phones<br/>and trunks"] -- "UDP/TCP 5060" --> wan
    subgraph sbc["SBC (Kamailio)"]
        wan["WAN sockets"] --> int["LAN socket"]
    end
    int -- "UDP (TCP if large)" --> pbx["PBX"]
    trust["System > Trust<br/>certificate"] -- "export + openssl checks<br/>(setup, sbc reload_tls)" --> tlscfg["tls.cfg and<br/>certificate files"]
    tlscfg -. "start, or tls.reload" .-> wan
```

- **Certificate.** `tls.py setup` reads the certificate, its chain
  (through `caref`) and its key from `/conf/config.xml` and writes them to
  `/usr/local/etc/kamailio/tls/` (`server.pem`, `server.key`; root:kamailio,
  0640, in a 0750 directory). It
  checks with `openssl` that they parse, that the key matches and that the
  certificate is valid now. A failed check leaves TLS off and logs one line
  naming the certificate and the reason. Plain SIP keeps working, because a
  bad certificate would otherwise stop Kamailio from starting.
- **Renewal.** The configd action `sbc reload_tls` (`tls.py reload`) re-exports and
  checks, then runs `tls.reload` if the files changed. Open connections and
  calls stay up. The ACME client's configd automation and an hourly cron job
  call it. Apply rebuilds cron (`configctl cron restart`), so the job is
  there only while TLS is on (#173).
- **`tls.cfg`.**
  - `[server:default]`: TLS 1.2 and later, Mozilla intermediate ciphers
    for TLS 1.2, no client certificate.
  - `[client:default]`: verify the chain and the name, so an unknown
    destination fails closed. The CAs are `ca_path = tls/ca/`, a hashed
    directory built from `/usr/local/etc/ssl/cert.pem` (the system bundle,
    which includes CAs added under System > Trust). `ca_list` with the whole
    bundle took about 40 MB of shared memory per profile.
  - One `[client:any]` per TLS trunk, with `server_id` = the trunk UUID and
    `server_name` = its address. When the trunk's check is off, its
    profile verifies nothing.
- **Host name.** `verify_server_name` comes from the upstream fix we carry
  until a Kamailio release has it (ADR-SBC-0021 D-8). `tls.py` adds those
  lines, and `#!define SBC_TLS_NAMECHECK`, only when `tls.so` has the
  option. Without it, a trunk with the check on gets `503 TLS certificate
  check unavailable` and is never called unchecked.
- **Phones** keep their TLS connection open. Calls to them reuse it, as for
  TCP (section 4.3). The PBX side stays UDP.
- **Trunks** with transport TLS (section 4.5) leave over a TLS connection
  that the SBC opens from the TLS listener.

## 4. Request routing

```mermaid
flowchart TD
    A[Request received] --> B[REQINIT<br/>bans, scanners, flood,<br/>allow-list, max-forwards,<br/>sanity]
    B -->|dropped| X[exit silently]
    B --> C{CANCEL?}
    C -->|yes| C1[media teardown, t_relay] --> Z[exit]
    C -->|no| D{has To-tag?}
    D -->|yes| W[WITHINDLG<br/>loose_route, alias fix,<br/>media, relay]
    D -->|no| E{REGISTER?}
    E -->|yes| R[REGISTER route]
    E -->|no| F{received on LAN?}
    F -->|yes, from PBX| G{R-URI has<br/>our alias?}
    G -->|yes: to a registered<br/>remote phone| G1[TO_PHONE:<br/>handle_ruri_alias,<br/>restore phone's Contact]
    G -->|no| G2[TO_TRUNK]
    F -->|no, from WAN| H{source is a trunk?}
    H -->|yes| H1[$du = PBX port,<br/>from the carrier LAN address]
    H -->|no: remote phone| H2[$du = PBX port,<br/>from the LAN address]
    G1 --> M[MEDIA, dlg_manage, RELAY]
    G2 --> M
    H1 --> M
    H2 --> M
```

### 4.1 REQINIT (all requests)

For traffic received on the WAN only, in this order (#103):

1. Drop sources in the ban table (`htable` `ipban`, auto-expiring).
2. Find out whether the source is a trunk (`route(TRUNK_SOURCE)`, section
   4.4). **Trunk sources skip steps 3 to 5.** A carrier is never dropped or
   banned by these checks, since that would stop inbound calls.
3. Drop known scanner user agents silently (section 4.1.3).
4. Flood check with `pike`, except for sources on the remote-phone
   allow-list. A source over the limit goes into `ipban` (section 4.1.2).
5. When the allow-list is set, drop sources outside it silently
   (section 4.1.4).

Silent means no reply at all: a scanner learns nothing, not even that a
SIP service is there. The flood check comes before the allow-list check,
so a source outside the list that floods is banned (and shows in the ban
list) instead of being dropped request by request.

For all traffic: `maxfwd` check (483), `sanity_check`, and answer
`OPTIONS` addressed to the SBC itself with 200 (trunk and phone
keepalives). The PBX's own OPTIONS to the SBC are answered in section 4.5,
item 0 (open item 10, RES-SBC-0014).

#### 4.1.1 Authentication-failure bans (FR-SBC-SEC-0006)

The PBX authenticates, but it only ever sees the SBC's address, so its own
bans (fail2ban, Asterisk's ACLs) cannot tell attackers apart (THR-SBC-0003).
The SBC counts the PBX's authentication failures per WAN source instead.

- **Where it is counted:** every request from the WAN arms the failure
  route, which runs when the PBX's final reply is 300 or higher. There `$si`
  is still the WAN source, and `$T_reply_code` is the PBX's reply.
- **What counts as a failure:**
  - a 401 or 407 to a request that **carried credentials**
    (`Authorization` or `Proxy-Authorization`). The first challenge of
    digest authentication is a 401 to a request without them, and every
    phone gets one, so it never counts;
  - except when the challenge says `stale=true`: the password was right
    but the nonce had expired;
  - a 403 to a REGISTER.
- **The PBX must exempt the SBC from its own bans.** Its fail2ban or
  intrusion detection only sees the SBC's address, so a guesser would get
  the SBC banned and stop all calls (#79). RB-SBC-0004 step 3 shows how.
- **Trunks are never banned.** A source that matches a trunk is logged and
  left alone: banning a carrier would stop inbound calls, and trunks do not
  usually authenticate.
- **Phones behind one NAT share a ban.** One phone with a wrong password
  bans the whole office's address. Allow-listed phone networks
  (FR-SBC-SEC-0003) are **not** exempt from these bans (decided
  2026-12-25, #103): password guessing from a listed network is still
  stopped. They are exempt from flood bans only (section 4.1.2). The fix
  for a banned office is to lift the ban (RB-SBC-0004) and correct the
  phone.
- **Counting:** `htable` `authfail`, keyed by source address. Its
  `autoexpire` is the window (M minutes) and `updateexpire=0`, so the
  window starts at the first failure and is not extended by later ones.
  Each failure is logged at notice level with the method, code and count.
- **Banning:** at the Nth failure the source goes into `htable` `ipban`,
  whose `autoexpire` is the ban time, and its count is cleared. The ban is
  logged once at alert level, for the alerts of FR-SBC-SEC-0013. From
  alpha.2 the ban's value is its start time (`$Ts`), not `1`, so the live
  view can show when it ends: `htable.dump` has no expiry
  (RES-SBC-0006 F-7, #90).
- **Effect:** REGISTER, INVITE or anything else from a banned WAN source is
  dropped silently in REQINIT, so neither the attacker nor the PBX sees it.
  Requests already in progress finish.
- **Settings:** Services > SBC > Settings > Security: failures allowed
  (N, default 5), window (M, default 10 minutes), ban time (default 60
  minutes). The defaults are fail2ban's, with a longer ban.
- **Admin view:** `kamcmd htable.dump ipban` lists bans;
  `kamcmd htable.delete ipban <address>` lifts one. Bans live in memory, so a
  restart or Apply clears them. A read-only ban list comes with the live view
  (alpha.2, DES-SBC-0003 section 5).
- **Why not CrowdSec:** os-crowdsec would need a Kamailio parser and
  scenario that the CrowdSec hub does not have (it has Asterisk ones), and
  a second plugin. Feeding these log lines to CrowdSec, or bans into a pf
  table, stays possible later (roadmap parking lot).
- **Tested** in CI (`check-service.sh`, test S-3): the stand-in PBX answers
  wrong passwords with 401, stale nonces with `stale=true` and a first
  REGISTER for user `challenge` with a 401 challenge. **In the lab**
  (2026-12-22) against FreePBX 17: the fifth wrong password banned the
  source, FreePBX saw no further attempts, a source sending only first
  REGISTERs was never banned, and a one-minute ban expired on time
  (TST-SBC-0001).

#### 4.1.2 Flood bans (FR-SBC-SEC-0001, #103)

- **What:** `pike` counts requests per WAN source address, including
  retransmissions and requests inside a dialog. `sampling_time_unit` is 2
  seconds, and `reqs_density_per_unit` is twice the setting, so the
  setting reads as requests per second. It is approximate: pike's docs
  put the real trip point for IPv4 between one and three times the
  density, lower for an address it already holds (`remove_latency`, 120
  seconds by default). When `pike_check_req()` fails (-2 on first
  detection, -1 after), the
  source goes into `ipban` with `$Ts`, like an authentication ban. One
  ban time covers both kinds, and both show in the live ban list
  (DES-SBC-0003 section 5).
- **Who is checked:** WAN sources that are neither a trunk nor on the
  remote-phone allow-list. A listed office is exempt (decided 2026-12-25):
  fifty phones re-registering after a power cut, each challenged once,
  would trip any limit low enough to matter. Requests from the LAN are
  never checked.
- **Logging and alerts:** the ban is logged once, at alert level
  (`os-sbc: banned <address> for N minutes after a flood of more than R
  requests a second`), and counts towards the ban-burst alert
  (DES-SBC-0004 section 7). `pike_log_level` stays at Kamailio's default
  of warning, so pike's own line is logged too.
- **Setting:** Services > SBC > Settings > Security > Flood limit (requests
  per second from one address, default 20, from 1 to 1000). One phone
  sends a few at most, so 20 leaves room for a small office behind one
  NAT and still bans a scanner, which sends hundreds a second.
- **Limits:** this is not volumetric DDoS protection: the packets still
  reach the firewall and Kamailio, and a flood spread over many
  addresses stays under the limit for each one (THR-SBC-0004, #51). UDP
  sources can be forged, so an attacker can get a third party's address
  banned. Trunks and listed networks cannot be banned this way, and
  other bans only cost the forged address's own phones, for the ban
  time.

#### 4.1.3 Scanner user agents (FR-SBC-SEC-0002, #103)

- **What:** a request whose `User-Agent` contains one of the listed
  strings, in any letter case, is dropped without a reply. Matching is
  on part of the header: `sipvicious` matches `sipvicious 0.3.4`.
- **Default list:** `friendly-scanner`, `sipvicious`, `sipcli`,
  `sip-scan`, `iWar`, `sundayddr`, `VaxSIPUserAgent`, `SIVuS`, `pplsip`.
  Kamailio's sample config drops the first two, `sipcli` and
  `VaxSIPUserAgent`. The rest are well-known SIP scanning tools. The list
  is editable. **Drop SIP scanners** (on by default) turns the check off.
  The list can't be emptied to do that, because OPNsense's model lint only
  allows a default on a required field.
- **Not a ban:** the source is not banned, because a forged packet with
  such a User-Agent would otherwise ban its forged address. Dropping
  each request is cheap.
- **Logging:** one line at info level per source every 10 minutes
  (`htable` `dropped`, keyed by kind and address). Scanners send a great
  many requests, and a line for each would flood the log.
- **Rendering:** each string must match `^[A-Za-z0-9 ._/-]{2,64}$` or it
  is left out (NFR-SBC-0007). The template lowercases it and writes `.`
  as `[.]`, so no other character in it is special to the regular
  expression. Kamailio compares it with `$(ua{s.tolower})`.
- **Limits:** a scanner that changes its User-Agent is not caught here.
  The flood limit and authentication bans still apply to it.

#### 4.1.4 Remote-phone allow-list (FR-SBC-SEC-0003, #103)

- **What:** an optional list of networks that remote phones may use.
  When it is set, any WAN request from a source that is neither a trunk
  nor in the list is dropped silently: REGISTER, INVITE, OPTIONS and
  requests inside a dialog alike. An empty list (the default) lets
  phones in from anywhere, as before.
- **Silent drop** (decided 2026-12-25), the same as for banned sources
  and scanners: a 403 would tell a scanner that a SIP service is there.
  A phone outside the list sees only a timeout, so the drop is logged
  (`os-sbc: dropped <method> from <address>, not on the remote-phone
  allow-list`) once per source every 10 minutes, the same way as
  scanners.
- **Its own list, not OPNsense aliases** (decided 2026-12-25). The list
  is a NetworkField on Services > SBC > Settings > Security, like a
  trunk's inbound networks. Host and Network aliases would only be
  expanded when the SBC is applied, so editing an alias later would
  silently leave the SBC on the old list. URL-table and GeoIP aliases
  can't be expanded into a config file at all. Alias support is in the
  roadmap's parking lot.
- **Effect on bans:** listed sources are exempt from flood bans (section
  4.1.2), but not from authentication bans (section 4.1.1).
- **With the automatic firewall rules:** pf still lets SIP in from
  anywhere. Admins who want pf to refuse unlisted sources turn the
  automatic rules off and write their own (section 8).

### 4.2 Within-dialog requests (To-tag present)

- `loose_route()`. If it succeeds and the request came from the LAN with an
  `alias` in the R-URI: `handle_ruri_alias()` (sends it to the remote phone's
  real address). Then MEDIA for INVITE/UPDATE/ACK/BYE, then RELAY.
- From the WAN, the next hop after `loose_route()` must be the PBX
  (THR-SBC-0001, THR-SBC-0008). Anything else gets 403, except an ACK: the
  SBC never answers an ACK. An ACK goes to `t_check_trans()`, which absorbs
  the ACK for a negative reply, such as the PBX's 401, by its Via branch.
  An ACK that matches nothing is dropped and logged. This matters for
  phones with an outbound proxy set (MicroSIP's Proxy, a desk phone's
  outbound proxy): they put `Route: <sip:SBC;lr>` on that ACK too, so
  `loose_route()` succeeds and leaves the original request URI, such as
  `sip:*43@<the phone's account domain>`, as the next hop. Until #122 the
  SBC answered that ACK with 403 and kept retransmitting the 401.
- ACK without a route: relay only if it matches a transaction.
- Otherwise 404 and stop.
- **Planned (#49):** a REFER from the PBX whose next hop is a trunk gets
  403, so the carrier never places a transfer call the destination policy
  didn't see ([DES-SBC-0004](DES-SBC-0004-toll-fraud.md) section 5).

### 4.3 REGISTER (FR-SBC-REG-0001)

- Only accepted on the WAN side. A REGISTER received on the LAN gets 403.
- Optional allow-list of phone source networks (FR-SBC-SEC-0003): checked
  in REQINIT for every WAN request (section 4.1.4).
- **Contact rewrite** (ADR-SBC-0008, confirmed in RES-SBC-0002). Each
  Contact becomes
  `<sip:USER@SBC_INT_IP:PORT;alias=SRC_IP~SRC_PORT~PROTO;sbco=HOST~PORT;ORIGINAL_URI_PARAMS>;ORIGINAL_HEADER_PARAMS`:
  - `alias` is the REGISTER's source (nathelper's format, read by
    `handle_ruri_alias()`);
  - `sbco` is the host and port the phone wrote, so the phone gets its own
    Contact back.

  The production code must also handle:
  - several Contacts in one REGISTER;
  - `Contact: *`;
  - Contacts without a port;
  - IPv6;
  - TCP and TLS (the alias PROTO).
- **As built (#56):**
  - Contacts are read one by one with `$hfl(Contact)`, which splits
    comma-separated Contacts too. Display names are dropped.
  - `Contact: *` and a REGISTER without a Contact pass unchanged.
  - A Contact without a port gets `sbco=HOST~`; without a user part, the
    rewritten one has none either.
  - The alias PROTO is 1 for UDP and 2 for TCP. The PBX always talks UDP to
    the SBC, so a `transport=` parameter is moved to `sbct=` and put back
    (at the end of the parameters) in the 200 OK and when the PBX sends to
    the phone.
  - A Contact with no parameters, or with `transport=` alone, is handled
    without Kamailio errors (#131): `re.subst` fails on an empty string, so
    the parameter strip always works on `x;` plus the parameters and drops
    the `x` after.
  - A `sips:` Contact is refused with 400 until TLS (FR-SBC-SEC-0005). IPv6
    is out of scope for 1.0.
  - **As built (#105, ADR-SBC-0021 D-6):**
    - the alias PROTO is 3 for TLS, and `transport=tls` moves to `sbct=`
      as for TCP;
    - a `sips:` Contact is accepted when the REGISTER came over TLS. The
      PBX sees `sip:` with `sbcs=1`, and the scheme is put back in the 200
      OK and toward the phone;
    - a `sips:` Contact over UDP or TCP is still refused with 400;
    - a `sips:` R-URI from the WAN is accepted over TLS only, and goes on
      as `sip:`. Over UDP or TCP it gets `416 sips: needs TLS`
      (RFC 5630).
  - Lab and CI evidence: os-SBC #56.
- No Path. With `mhomed=1` the REGISTER leaves from the LAN socket by itself.
- `$du` = the PBX, then relay. The PBX authenticates (401/407 pass back to the
  phone unchanged).
- **On the 200 OK:** turn every Contact that carries our `alias` and `sbco`
  back into the phone's original. The PBX lists every contact of the AoR, so
  all Contact headers are rewritten.
- The registration-failure counter from the threat model (THR-SBC-0003) hooks the
  replies here.

### 4.4 Initial requests from the WAN

1. **Trunk check:** the source IP matches one of an enabled trunk's inbound
   networks, or its address when that address is an IP (`ipops`
   `is_in_subnet`). Trunks given as hostnames must list their inbound
   networks; see "Trunk hostnames" below.
2. **From a trunk:** `$du` = PBX at its SIP port, sent from the carrier LAN
   address (`route[PBX_SOCKET]` forces `udp:SBC_CARRIER:SIP_PORT`, or TCP
   on the same address), so the PBX can tell carrier calls from phone
   calls. Asterisk identifies by **source**, so the socket matters, not the
   destination port (confirmed 2026-12-21); since ADR-SBC-0022 it matches
   the address alone (`match=SBC_CARRIER`), any port (RES-SBC-0013). With
   trunks enabled and no carrier LAN address, the call gets 503 and a log
   line before it becomes a dialog (ADR-SBC-0022 point 7). *Before #181:*
   a second socket on the trunk port, `SBC_INT_IP:<trunk port>`, which
   needed `tcp_reuse_port` (#172).
3. **Not a trunk** (a remote phone): allow-list check, `$du` = PBX at the
   phone port. The PBX challenges the INVITE. (#55 sends these to the PBX;
   the allow-list check, #103, runs earlier, in REQINIT: section 4.1.4.)
   An initial INVITE must also fit under the per-source call limit, 10
   calls at once by default, or it gets 503 before it becomes a dialog
   (#106, DES-SBC-0004 section 11).
4. Strip any `Route` headers the caller pre-loaded. WAN requests are never
   source-routed.

**Trunk hostnames** (decided 2026-12-21, open item 5):
- **Outbound:** a trunk's address may be a hostname. Kamailio resolves it
  when it sends (SRV and A records, normal DNS TTLs), so a carrier's DNS
  changes are picked up without a re-render.
- **Inbound:** trust comes only from the trunk's **inbound networks**, never
  from DNS.
  - If the address is an IP and the list is empty, that IP is the list.
  - If the address is a hostname, the GUI refuses to save the trunk until at
    least one inbound network is given.
  - The GUI may offer a "fill from DNS" button that resolves the hostname
    once and pre-fills the list for the user to check.
- **Why not resolve at template time:**
  - the addresses go stale silently when the carrier changes DNS, and calls
    fail with nothing in the logs that points at DNS;
  - it lets whoever controls the DNS answer decide which sources reach the
    PBX as the carrier (THR-SBC-0002).

  Carriers publish their signalling ranges for exactly this purpose.

### 4.5 Initial requests from the LAN (the PBX)

0. **OPTIONS to the SBC itself** (the PBX's qualify of its trunk, which
   points at the carrier LAN address or the LAN address), with no `alias`
   in the R-URI: answered with 200 at the SBC, before Record-Route (#187,
   RES-SBC-0014). The PBX's qualify then reflects the SBC, not a carrier:
   a carrier that ignores OPTIONS can no longer make the PBX refuse every
   outbound call. Carrier health is the SBC's job (section 4.8, #188).
   **As built (#188):** with *PBX qualify follows trunk health* on, and
   every trunk probed, the OPTIONS get no answer (or 503, if chosen) while
   `ds_is_active("1")` is false. OPTIONS to a phone's Contact (item 1) and
   to a trunk's own address (item 2) are still forwarded.
1. **R-URI carries our `alias`** (anything addressed to a Contact the PBX
   stored: INVITE, qualify OPTIONS, NOTIFY): TO_PHONE. **As built (#181,
   ADR-SBC-0022 point 5):** one that arrived on the carrier LAN address is
   refused with `403 Not a carrier destination` and a log line: the PBX
   is misconfigured (THR-SBC-0033). Initial requests only; in-dialog
   requests are not checked, since the carrier's own in-dialog requests
   reach the PBX from the LAN address (RES-SBC-0013 F-5).
   - `handle_ruri_alias()` sets `$du` to the phone's real address and removes
     the alias.
   - The `sbco` value puts the phone's own host and port back in the R-URI,
     then the parameter is removed.
   - The request leaves from the WAN socket.
2. **No alias:** TO_TRUNK.
   - If the R-URI host is a configured trunk address, send it there.
   - If the R-URI host is the SBC's LAN address or carrier LAN address, use
     the first enabled trunk (the default trunk) and rewrite the host to it.
     The PBX should send carrier calls to the carrier LAN address
     (RB-SBC-0004 step 1); its Contact from topos is then on that address,
     so the PBX's in-dialog requests go there too (RES-SBC-0013 F-4). Calls
     to the LAN address are still accepted.
   - Trunks enabled and no carrier LAN address: `503 No carrier LAN address
     set`, with a log line (ADR-SBC-0022 point 7).
   - No trunk: 404.
   - **The request leaves from the WAN socket** (`route[WAN_SOCKET]`,
     `force_send_socket(udp:SBC_EXT_IP:SIP_PORT)`), not by route. So do the
     PBX's in-dialog requests in a trunk call (`$dlg_var(sbc_dir)`
     `trunk-in` or `trunk-out`). With `mhomed` alone, Kamailio falls back to
     another socket when the kernel's source address isn't one it listens
     on. CI's loopback carrier got every request from the LAN socket that
     way, with the LAN address in Via and Contact (#104). A CARP VIP would
     do the same. Kevin chose this on 2026-12-26. A carrier reachable only
     through the LAN isn't supported: trunks are trusted from the WAN only.
     Phones stay on `mhomed`, which also handles their TCP connections.
   - **Planned (#49):** every INVITE and MESSAGE to a trunk goes through the
     toll-fraud checks in `route[TRUNK_OUT]` before it becomes a dialog:
     emergency numbers, kill switch, destination policy, then the trunk's
     concurrent and hourly limits ([DES-SBC-0004](DES-SBC-0004-toll-fraud.md)).
   - **As built (#105, ADR-SBC-0021 D-7):**
     - each trunk has a transport, UDP (the default), TCP or TLS. `$du`
       gets `;transport=tcp` or `;transport=tls`, and `route[WAN_SOCKET]`
       leaves those to their own connection;
     - an empty port means 5060, or 5061 for TLS;
     - a TLS trunk sets `$xavp(tls[0]=>server_id)` = the trunk's UUID and
       `$xavp(tls=>server_name)` = its address, so SNI is sent and the
       chain and the name are checked unless the trunk's check is off
       (section 3.1). With TLS off, the call gets `503 TLS unavailable`;
     - inbound trunk calls are still recognised by source address, over
       any transport.
3. **As built (#55):** only the PBX's address may send on the LAN side;
   anything else is dropped and logged (FR-SBC-SEC-0007). A REGISTER from
   the PBX gets 403. Step 1 (TO_PHONE) comes with #56; until then, an
   in-dialog request from the PBX that carries an alias is already handled.

### 4.6 RELAY

Arms `t_on_reply("MANAGE_REPLY")` and, for INVITE, `t_on_failure("MANAGE_FAILURE")`,
then `t_relay()`; on failure `sl_reply_error()`.

#### 4.6.1 TCP toward the PBX for large requests (FR-SBC-PBX-0002, #152)

The SBC makes requests bigger: it adds a Via and Record-Route headers, and
rewrites Contacts and SDP. A large INVITE or a REGISTER with several
Contacts can then go past the path MTU and be sent as fragmented UDP. Some
networks drop fragments without telling anyone, so the call or the
registration just fails (RFC 3261 section 18.1.1, RES-SBC-0011 F-6). Kevin
decided on 2026-12-27 (#148, #152) that this is fixed on the PBX side only,
for phone calls and carrier calls. Carriers and phones stay on UDP.

```mermaid
flowchart LR
    W["request from the WAN<br/>(carrier or phone), UDP"] --> S["route[PBX_SOCKET]<br/>force SBC_CARRIER (carrier)<br/>or SBC_LAN (phone)<br/>udp_mtu_try_proto(TCP)"]
    S --> Q{"bigger than<br/>udp_mtu = 1300?"}
    Q -- no --> U["UDP from that<br/>address, SIP port"]
    Q -- yes --> T["TCP from the same<br/>address, any port<br/>(tcp_reuse_port off)"]
    U --> P["PBX"]
    T --> P
    P -. "replies on the same<br/>connection or socket" .-> S
```

- **One switch, per message.** `udp_mtu=1300` is global, but
  `udp_mtu_try_proto` is not set globally. `route[PBX_SOCKET]` calls the
  function `udp_mtu_try_proto(TCP)` for the one message, so only requests
  to the PBX can switch. The size is checked after all of the SBC's
  changes, when Kamailio builds the message to send.
- **The LAN socket is forced.** `route[PBX_SOCKET]` forces
  `udp:SBC_CARRIER:<SIP port>` for a carrier call and
  `udp:SBC_INT_IP:<SIP port>` otherwise. On a switch, Kamailio looks for the TCP listener
  with the same address and port. Without a forced socket it would send the
  TCP from its first TCP listener, the WAN one (`get_send_socket2()` in
  Kamailio 6.0).
- **Carrier calls keep their address, not a port.** The PBX tells a
  carrier call from a phone call by source address, `SBC_CARRIER` (section
  4.4, RB-SBC-0004). With `tcp_reuse_port` off, a TCP connection keeps the
  forced socket's address and takes a random port (`msg_send_buffer()` in
  Kamailio's `forward.h`), so a closed connection's TIME_WAIT never blocks
  the next one after a restart (#172). CI checks both on FreeBSD (I-PBX-1,
  I-TRK-7). *Before #181:* the trunk port with `tcp_reuse_port=yes`, which
  gave 477 for 60 s after a restart. If the address were ever lost, the
  PBX would challenge the carrier's call and the call would fail, which is
  safe.
- **Inside a dialog.** In-dialog requests from the WAN go through
  `route[PBX_SOCKET]` too, after the check that they go to the PBX
  (section 4.2), from the SIP port as before. When the PBX answered over
  TCP, its Contact says `transport=tcp`, so the ACK, BYE and re-INVITEs go
  over TCP and reuse the connection. A CANCEL follows its INVITE's
  transport (tm).
- **The other way.** topos builds the Contact the PBX sees from the SBC's
  Record-Route, which Kamailio writes before the switch, so it has no
  `transport=`. The PBX's own requests to the SBC stay UDP, the PBX's
  choice, as before. Replies follow their request (RFC 3261 18.2.2), so a
  large reply from a carrier still reaches the PBX over UDP.
- **What the PBX needs.** A TCP listener on its SIP port, on the PBX
  address (RB-SBC-0004 step 1). Without it, a
  large request fails and small ones are not affected. On FreeBSD the
  connection is made asynchronously, so tm sees no send error: the caller
  gets 408 after about 20 seconds, and the log has `connect ... failed`.
  Locally on Linux the connect fails at once and the caller gets 477.
- **Firewall.** No new rule. The SBC opens the connection, and OPNsense
  lets the firewall's own traffic out with state. The WAN rule is
  unchanged (section 8).

Checked locally with Kamailio 6.0.1 on 2026-12-27: a 1.6 KB INVITE from a
carrier reached the stand-in PBX over TCP from the trunk port, and the
call's ACK and BYE went over TCP. CI repeats it on FreeBSD (I-PBX-1).

**Lab run** (2026-12-28, os-sbc 1.0.0_226, FreePBX 17): large carrier calls
reached FreePBX over TCP from `192.168.202.1:5062` and were answered as
carrier calls. Large phone calls and REGISTERs went over TCP from
`192.168.202.1:5060`, digest challenge included. Unpadded calls stayed on
UDP. FreePBX took the new TCP transports with a PJSIP reload, without an
Asterisk restart. Before they existed, a large carrier call got 408 after
about 20 seconds; its relay session and dialog records cleared by
themselves within about a minute. Results on #152.

### 4.7 Topology hiding (FR-SBC-SEC-0004, #104, ADR-SBC-0018)

Nothing from the LAN may reach the WAN side. The leaks a lab capture found
on 2026-12-26 are listed on #104 and in ADR-SBC-0018. Spike #140 tried this
design on the lab firewall. RES-SBC-0010 has the findings (F-n below), and
with them no internal address reached the WAN in any test.

**Routing headers (`topos`, `topos_htable`):**
- `modparam("topos", "storage", "htable")`. `topos_htable` holds two tables,
  dialogs and transactions, with `topos_htable_base64` set to 1 as its docs
  recommend.
- **Both sides are stripped** (Kevin, 2026-12-26). Skipping the PBX side
  doesn't work. topos makes its record when a request is sent, so a skipped
  INVITE to the PBX leaves nothing to strip the PBX's reply with, and the
  carrier got the LAN Record-Route and the PBX's Contact (F-2). With both
  sides stripped, the PBX sees Contacts such as `sip:atpsh-...@SBC_INT_IP`
  instead of the carrier's or the phone's. Its in-dialog requests come back
  through them, and topos restores the real ones (F-9). The
  `topos:msg-outgoing`/`msg-incoming` event routes aren't used.
- Contact: with double Record-Route, topos uses each side's own half:
  `SBC_EXT_ADV` and the SIP port toward the WAN, `SBC_INT_IP` toward the
  PBX (F-14). `contact_host` isn't set. The lab has no double NAT, so CI
  checks the advertised address with `listen ... advertise` (F-14).
- Which requests: every initial request but REGISTER gets `record_route()`,
  from the WAN and from the PBX, because topos needs it for non-INVITE
  requests. The PBX's qualify OPTIONS and NOTIFY to a phone then carry only
  the SBC's Via and a topos Contact (F-10).
- **Expiry.** `topos_htable` never deletes a record. Records leave only by
  expiry, and three settings decide it (F-5 to F-8):
  - `branch_expire` 180 and `dialog_expire` 180. Both must outlast
    ringing, and tm cancels an unanswered INVITE after `fr_inv_timeout`
    (120 seconds). With 30, a 200 OK after 70 seconds of ringing was
    dropped (F-8). `dialog_expire` also bounds the record of each relayed
    out-of-dialog request, about one per phone per qualify. At 25200 they
    pile up for 7 hours (F-5).
  - The dialog table's `autoexpire` 25200 (7 hours), more than the dialog
    module's `default_timeout` of 21600. An answered call lasts as long as
    this, not `dialog_expire` (F-7). A call whose record has expired can't
    be ended through the SBC: in-dialog requests get 404, and the PBX's leg
    and its relay session stay up.
  - The transaction table's `autoexpire` stays at 7200; its records get
    `branch_expire` each.
- Confirmed with topos on (F-11 to F-13):
  - the BYEs the SBC sends itself (`dlg.end_dlg`, section 2.2), to the
    carrier and to a phone behind NAT. The stored Contact keeps its
    `alias=`;
  - a BYE from the PBX to a phone;
  - CANCEL from the PBX;
  - re-INVITE, UPDATE and hold;
  - the ACK for the PBX's 401 (#122);
  - calls to registered phones and the trunk socket (section 4.4; since
    #181 the carrier LAN address, whose Contact topos then gives the PBX,
    RES-SBC-0013 F-4);
  - the live view's dialog variables (DES-SBC-0003).
- REGISTER is skipped by topos. Its Contact handling stays as in section
  4.3.

**From and To hosts (`uac`):**
- On an **initial request from the PBX** going to the WAN (`FROM_PBX`, both
  to trunks and to phones), the host of From, and separately of To, is
  replaced with `SBC_EXT_ADV` when it is:
  - a private (RFC 1918), loopback, CGNAT (100.64.0.0/10) or link-local
    IPv4 address; or
  - an internal name: no dot, or ending in `.local`, `.lan`, `.internal`
    or `.home.arpa`.

  A public domain the PBX was told to use (a carrier that wants its own
  domain in From) is left alone.
- Only the host changes, and only through `uac_replace_from()` and
  `uac_replace_to()` with `restore_mode` `auto`. That needs
  `modparam("rr", "append_fromtag", 1)`, which isn't on today (F-1). `uac`
  then restores the original in replies and in-dialog requests (F-11). The
  user part, display name, tags and URI parameters stay, except To's
  `alias`, `sbco` and `sbct` parameters on requests to a phone. Those hold
  the SBC's own Contact format and are dropped from To. MicroSIP accepts
  that; the Poly is untested (F-10).
- The From/To host rewrite deviates from RFC 3261 §16.6 on purpose. It
  is D-1 in ADR-SBC-0019, which lists every deliberate deviation.
- Remote-Party-ID, Diversion and History-Info are never touched: carriers
  need them for caller ID and forwarding. A PBX that writes a private host
  into those is a PBX setting (RB-SBC-0004).
- Each `uac_replace_*` runs at most once per request: one route, called
  once per initial request from the PBX, and retransmissions stop at
  `t_check_trans()`.

**Identity headers** (ADR-SBC-0019, amending ADR-SBC-0018; built in #146).
On every request and reply from the PBX toward the WAN, initial or
in-dialog:
- **to a remote phone** (`route[IDENTITY_TO_PHONE]`): every
  `P-Asserted-Identity` and `P-Preferred-Identity` is removed (RFC 3325
  §5). The phone shows the caller from From;
- **to a trunk** (`route[IDENTITY_TO_TRUNK]`): a host in a `sip:` or
  `sips:` URI in either header that `route[INTERNAL_HOST]` calls internal
  becomes `SBC_EXT_ADV`, and its port goes, as in From. The scheme, number,
  display name, URI parameters and any `tel:` entry stay, and a header
  whose hosts are all public isn't rebuilt. Nothing is restored: the
  headers take no part in dialog matching.

Where a message goes:
- **Requests from the PBX.** Initial: an R-URI with `alias` is a phone
  (`FROM_PBX`), anything `TO_TRUNK` sends is a trunk. In-dialog: `alias`
  is a phone, a dialog marked `trunk-in` or `trunk-out` is a trunk, and
  anything else (a phone that needed no alias, a dialog the SBC doesn't
  track, such as a SUBSCRIBE) is treated as a phone, the stricter rule.
  CANCEL follows its INVITE's R-URI.
- **Replies from the PBX.** They go back to where the request came from.
  `route[RELAY]` runs `route[TRUNK_SOURCE]` on every request from the WAN
  and sets flag `FLT_FROM_TRUNK` when a trunk sent it; tm keeps the flag
  with the transaction. Every request from the WAN arms an onreply route
  (`MANAGE_REPLY` for INVITE and UPDATE, `REG_REPLY` for REGISTER,
  `PBX_REPLY` for the rest), and each starts with `route[REPLY_IDENTITY]`.
  That route knows the PBX by its source address (`$si`), as
  `reply_route` does, not by the socket the reply arrived on.

```mermaid
flowchart TD
    R["Request from the PBX"] --> A{"R-URI has alias?"}
    A -->|yes| P["Phone: remove PAI and PPI"]
    A -->|no| B{"Initial request<br/>(TO_TRUNK), or a<br/>trunk-in/trunk-out dialog?"}
    B -->|yes| T["Trunk: internal hosts<br/>become SBC_EXT_ADV"]
    B -->|no| P
    W["Request from the WAN"] --> S{"route[TRUNK_SOURCE]<br/>matches $si?"}
    S -->|yes| F["setflag(FLT_FROM_TRUNK)"]
    S -->|no| N["no flag"]
    F --> X["PBX's reply: REPLY_IDENTITY"]
    N --> X
    X --> Q{"FLT_FROM_TRUNK?"}
    Q -->|yes| T
    Q -->|no| P
```

How a header is taken apart (`route[IDENTITY_HOSTS]`, `IDENTITY_URI`):
each header's body can hold several values separated by commas, and a
quoted display name can hold commas and `<` too (`"Smith, <J>"`). The URI
of a name-addr is found between `<` and `>`; double quotes are counted, so
a `<` inside a display name isn't taken for one. A body without any `<`
holds bare URIs (addr-spec), each ending at `;` or `,`. Kamailio has no
value-list parser for these headers (`tobody` reads only the first value)
and stops any `while` loop after 100 rounds (`max_while_loops`), so the
loops work a delimiter at a time and are capped at 10. A message with more
than 10 of either header, or a header with more than 10 URIs, loses that
header, with a WARNING line: no real PBX sends one, and removing it is
safer than letting a host through.

PAI and PPI from the WAN reach the PBX unchanged. `Privacy: id` isn't
acted on yet (RES-SBC-0011 F-3, 1.0).

**Product headers** (F-4). The PBX's product name appears on replies to
every method and on its in-dialog requests, so:
- every request from the PBX, initial or in-dialog: `User-Agent` removed,
  `User-Agent: os-sbc` added;
- every reply from the PBX, in `reply_route`: `Server` and `User-Agent`
  replaced with `os-sbc`. The SBC's own replies already say `os-sbc`.

**SDP session line** (F-3, ADR-SBC-0018 decision 4). In every request and
reply from the PBX toward the WAN that has an SDP body, the `s=` line
becomes `s=-` with `textops` `subst_body`. It runs on the same messages as
`rtpproxy_manage`, which changes `o=` and `c=` only, so the two edits
never overlap. The regex is `^s=[^[:cntrl:]]*` with no flags. Kamailio
compiles subst expressions with `REG_NEWLINE`, so `^` matches at each line,
and the match stops before the line's CR LF. The `s` flag would turn
`REG_NEWLINE` off: with it, the first CI run left `s=Asterisk` alone.
[verify] in CI (I-SEC-2): only the `s=` line changes, and with
`rtpproxy_manage` on the same message the Content-Length is still right.

**Not changed:**
- The PBX's digest realm (`realm="asterisk"`), since changing it would
  break authentication. RB-SBC-0004 shows how to set it on the PBX.
- Call-ID: Asterisk's are random. Masking it needs `topoh` (`mask_callid`)
  and stays out until a PBX is found that puts addresses in it.
- Other PBX-specific headers (`X-...`): none came from FreePBX in the
  capture. A list to strip is in the roadmap's parking lot.

**Tested:** in CI, the stand-in PBX sends requests and replies with private
Via, Contact, From and To hosts, and its own User-Agent and Server,
including a qualify OPTIONS to a phone and a BYE it sends itself, and
`s=` naming itself in its SDP offers and answers. The
stand-in carrier and phone must receive none of them (I-SEC-2), with an
advertised address that differs from the WAN address. #146 adds PAI and
PPI with internal hosts, on the PBX's requests and on its replies, one
with a quoted display name holding a comma and `<` and a `tel:` entry, one
a bare URI. The carrier gets the SBC's address with the same number,
display name, parameters and `tel:` entry, and the phone gets neither
header, on the PBX's qualify and on its replies to a phone's INVITE and
MESSAGE. In the lab, the #104
capture is repeated on the built package: inbound, outbound, a remote
phone calling, the PBX calling a phone and the PBX's qualify, each with no
internal address on the WAN side, plus re-INVITE, hold and the SBC's own
BYEs (RES-SBC-0010 method).

### 4.8 Trunk health (FR-SBC-TRK-0004, #188, ADR-SBC-0024)

The SBC checks each carrier itself with OPTIONS pings, through Kamailio's
`dispatcher` module, and keeps an up or down state per trunk. Nothing in
call routing reads that state: a call goes to its trunk whatever the state
(ADR-SBC-0024 point 9). Only the alerts, the live view and the optional
qualify gating use it.

```mermaid
flowchart LR
    D[dispatcher timer] -- "OPTIONS every N s, from the WAN socket" --> C[Carrier]
    C -- "2xx, 3xx, 4xx (not 408 or 477), 6xx: reply" --> D
    C -. "nothing, 408, 477 or 5xx: miss" .-> D
    D -- "state change" --> E["event_route dispatcher:dst-down / dst-up"]
    E --> A["route ALERT: os-sbc ALERT trunk-down / trunk-up"]
    D -- "dispatcher.list" --> L[live.py: Live > Trunks, Health]
    P[PBX qualify OPTIONS] --> G{"gating on and<br/>every trunk probed?"}
    G -- no --> OK[200 OK]
    G -- yes --> S{"ds_is_active(1)"}
    S -- true --> OK
    S -- false --> X[no answer, or 503]
```

- **The list.** `dispatcher-list` writes `/usr/local/etc/kamailio/dispatcher.list`,
  set 1, one line per enabled UDP or TCP trunk with **Probe** on, with the
  same checks as `kamailio.cfg`:

  ```
  1 sip:198.51.100.5:5060 0 0 duid=<trunk UUID>;sockname=sbc_wan_udp
  1 sip:198.51.100.6:5060;transport=tcp 0 0 duid=<trunk UUID>;sockname=sbc_wan_tcp
  ```

  `kamailio.cfg` loads `dispatcher` only when at least one trunk is listed
  and a PBX is set. `setup.sh` makes the file `root:kamailio 0640`:
  Kamailio won't start when it can't read the list. `restart.py` counts it
  as a generated file, so a change asks for a restart.
- **From the public identity.** The external UDP and TCP listeners are
  named `sbc_wan_udp` and `sbc_wan_tcp`, and each line names its socket.
  `ds_ping_from` is `sip:os-sbc@SBC_EXT_ADV`, filled in by `setup.sh`'s
  `#!substdef`. Via and Contact carry the advertised address, and the
  User-Agent is `os-sbc`. CI checks that no LAN address reaches the
  carrier (I-TRK-8).
- **What counts as a reply.** `ds_ping_reply_codes` lists `class=3`,
  every common 4xx code except 408, 477 and 478 one by one, and `class=6`;
  2xx always counts. Kamailio makes its own 408 when a ping times out and
  its own failure reply when the ping can't be sent, and `dispatcher` can't
  tell them from the carrier's (ADR-SBC-0024 point 2). A carrier's 503 is a
  miss. Checked on Kamailio 6.0.1 on 2027-01-02: 403 and 604 keep a
  trunk up; a timeout, a refused TCP connection and a 503 bring it down.
- **Timing.** `ds_probing_mode=1` pings every trunk all the time.
  `ds_ping_interval` is *Ping interval* (30 s), `ds_probing_threshold`
  *Missed pings before down* (3), `ds_inactive_threshold` *Replies before
  up* (1). A UDP ping counts as missed only when its transaction times out,
  about 32 s later (tm's `fr_timer`), so with the defaults a dead UDP
  carrier is down after about 90 to 120 s. TCP fails at once on a refused
  connection.
- **TLS trunks are never probed.** A script can set the TLS profile and SNI
  of a relayed request (`$xavp(tls)`), but not of a ping: set in
  `event_route[tm:local-request]`, which does run for pings, it had no
  effect (lab, 2027-01-02: no SNI sent). The ping would use the default
  client profile, a weaker check than the trunk's calls get, so TLS trunks
  stay out of the list (ADR-SBC-0024 point 4). Each logs one notice at
  start: `os-sbc: TLS trunk ADDRESS is not probed: a ping can't use the
  trunk's TLS settings`.
- **Hostnames** are resolved when Kamailio starts (`ds_dns_mode` default).
  A trunk whose name doesn't resolve then is left out of the list, with a
  `dispatcher` error in the log, and shows **Not probed** until the next
  start; Kamailio still starts. A carrier that changes its IP is pinged at
  the new one after the next start.
- **Alerts.** `event_route[dispatcher:dst-down]` and `[dst-up]` go through
  `route[ALERT]` (DES-SBC-0004 section 7) as kinds `trunk-down` and
  `trunk-up`, keyed by the trunk's address and port:

  ```
  os-sbc ALERT trunk-down: trunk 198.51.100.5:5060 is down: 3 pings in a row got no answer, a timeout or a 5xx
  os-sbc ALERT trunk-up: trunk 198.51.100.5:5060 is up again: it answers the SBC's pings
  ```

  The trunk is read from `$ru` with `{uri.host}` and `{uri.port}`:
  `$rd` and `$rp` can still hold the previous event's trunk, because the
  event's message is reused without its R-URI being parsed again (seen on
  Kamailio 6.0.1, 2027-01-02: with two trunks, the second trunk's event
  named the first one, so its alert was taken for a repeat and lost). A
  repeat within 5 minutes is logged without the word ALERT, as for every
  alert kind.
- **Live view.** `live.py trunks` also asks `dispatcher.list` and adds
  `health` to each trunk: `up` (flags `A` or `T`), `down` (`I` or `D`),
  or `not probed` (not in the list, or `dispatcher` not loaded). The
  trunk is matched by its UUID, the list's `duid` (DES-SBC-0003 section 2).
- **Qualify gating** (section 4.5 item 0): only when the setting is on and
  every enabled trunk is probed, since a trunk that isn't probed always
  counts as up. While no trunk is up the PBX's OPTIONS are dropped, the
  only answer Asterisk counts as down (RES-SBC-0014 F-2), or get
  `503 No trunk is answering` when that is chosen.
- **HA** (ADR-SBC-0023): only the CARP master runs Kamailio, so only it
  pings. After a failover the new master starts with every trunk up.

## 5. Media handling (FR-SBC-MEDIA-0001)

**SRTP-only offers (as built, #105, ADR-SBC-0021 D-10).**
In `route[SRTP_ONLY]`, called from the request route before the relay is
asked for a session, an INVITE, re-INVITE or UPDATE
from either side whose audio is only `RTP/SAVP`, `RTP/SAVPF` or
`UDP/TLS/RTP/SAVP(F)` gets `488 SRTP not supported`. An offer with
`RTP/AVP` audio passes, including best-effort SRTP that offers `RTP/AVP`
with crypto attributes. SRTP stays in the parking lot.

rtpproxy runs in bridge mode with **the LAN address first and the WAN address
second**: `-l LAN/WAN -A LAN/WAN_ADV`. Kamailio's direction flags follow
rtpproxy's interface order (`i` = first, `e` = second). The flags follow the
direction of the message being handled, in replies as well as requests
(confirmed 2026-12-21: each side saw only the SBC's address on its own side).

| Message received on | Sent towards | rtpproxy flags | rtpengine (remote) flags |
|---|---|---|---|
| WAN, from a trunk | LAN | `eir` | `direction=external direction=internal` |
| WAN, anything else (remote phones) | LAN | `ei` | `direction=external direction=internal` |
| LAN | WAN | `ie` | `direction=internal direction=external` |

**Trunk SDP is trusted (`r`, FR-SBC-TRK-0003).** A carrier's media servers
need not be its signalling server, and media can move at the 183, the 200
and a re-INVITE. Without `r`, Kamailio gives rtpproxy the SIP source address
in place of the SDP's, and calls from such carriers have no audio
(RES-SBC-0004). `route[WAN_MEDIA]` picks the flags. It is used by WAN requests
and WAN replies, and it finds the trunk with `route[TRUNK_SOURCE]` (section
4.4).

**No symmetric latching.** In bridge mode rtpproxy is asymmetric unless it is
told otherwise:
- it sends to the address in the latest SDP;
- it accepts RTP only from that host.

The `w` flag (symmetric) would also accept a carrier whose RTP doesn't match
its SDP. But in the lab it let an attacker who reached the port first take
the call's audio (RES-SBC-0004 F-5). CI fails if a `w` flag appears
outside the carrier media relay below.

**Carrier media relay for trunks with media networks (FR-SBC-SEC-0009,
ADR-SBC-0020, #107).** A trunk whose RTP comes
from a host its SDP doesn't name (I-TRK-6) lists its **media networks**.
Its calls use a second rtpproxy with its own port range (default 21000 to
21999, control socket `udp:127.0.0.1:7723`). That relay runs only when such
a trunk exists. pf opens its range only to the trunks' media networks
(section 8), so the carrier's stream can latch symmetrically without an
outsider winning the race:

| Message | Relay (rtpproxy set) | Flags |
|---|---|---|
| SDP from a trunk with media networks | 1 | `eirw` |
| SDP from the PBX, on such a trunk's call | 1 | `ie` (the LAN side stays asymmetric) |
| Anything else | 0 (the default) | as in the table above |

```mermaid
flowchart LR
    C["Carrier media hosts<br/>(in the trunk's media networks)"]
    X["Any other host"]
    P["Remote phones,<br/>other trunks"]
    subgraph FW["OPNsense"]
        PF1{"pf: relay range<br/>10000-20000<br/>any source"}
        PF2{"pf: carrier media range<br/>21000-21999<br/>media networks only"}
        R1["rtpproxy set 0<br/>asymmetric (ei / eir)"]
        R2["rtpproxy set 1<br/>symmetric for the carrier (eirw)"]
    end
    PBX["PBX (LAN)"]
    P --> PF1 --> R1 --> PBX
    C --> PF2 --> R2 --> PBX
    X -. dropped .-> PF2
```

The set is chosen once per call in `route[DLG_START]`, from
`$var(trunk_media)`:
- inbound, set by `route[TRUNK_SOURCE]`;
- outbound, set by `route[TRUNK_PARAMS]` for the trunk the call is routed
  to.

It is kept in `$dlg_var(sbc_relay)` for later requests and in
`$avp(sbc_relay)` for the transaction, so `MANAGE_REPLY` and
`MANAGE_FAILURE` know it without a dialog lookup. `route[RELAY_PICK]` calls
`set_rtp_proxy_set()` with 0 or 1 before every rtpproxy call, never
relying on the default: the module keeps a selected set for the rest of the
message only. A CANCEL is its own transaction and doesn't carry the call's
set, so `route[MEDIA]` deletes its session on both relays. A BYE the SBC
sends itself (`event_route[tm:local-request]`) does the same. Without media
networks none of this is rendered, and the configuration is as before. A latched stream
follows a new SDP address only for 10 seconds after each update. The risk
left is a host inside a media network (ADR-SBC-0020).

Where it is called:

| Point | Call |
|---|---|
| INVITE, re-INVITE, UPDATE, ACK with SDP | `rtpproxy_manage("<flags>")`: offer or answer |
| Replies with SDP (183, 200) | `rtpproxy_manage("<flags>")` in `MANAGE_REPLY` |
| BYE, CANCEL | `rtpproxy_manage()`: deletes the session |
| Negative final reply to a new INVITE (no To-tag) | `rtpproxy_destroy()` in `MANAGE_FAILURE` |
| Negative final reply to a re-INVITE (491 glare, 488, 408) | nothing: the call is still up, so its session stays; the call's BYE deletes it (#178) |
| New INVITE Kamailio could not send (477) | `rtpproxy_destroy()` in `route[RELAY]`: `MANAGE_FAILURE` does not run for an error `t_relay()` returns at once (#172) |
| Lost BYE / dead call | rtpproxy media timeout frees the ports by itself |

rtpproxy's control socket is UDP on 127.0.0.1:7722 rather than a Unix socket,
to avoid file permission problems between the `rtpproxy` and `kamailio` users.

## 6. NAT handling for remote phones (FR-SBC-REG-0002)

- `force_rport()` on WAN requests.
- `nat_uac_test("19")` (private Contact, Via received ≠ source, port
  mismatch). If true on an initial request or a reply from the WAN,
  `set_contact_alias()` adds the real address to the Contact, so in-dialog
  requests from the PBX reach the phone. `handle_ruri_alias()` undoes it on
  the way out (4.2).
- **Registered phones are reached through the rewritten Contact** (4.3,
  4.5). Everything the PBX sends to that Contact arrives at the SBC,
  qualify OPTIONS included. So the PBX's qualify keeps the phone's NAT
  binding open and shows whether the phone can be reached (RES-SBC-0002).
  Path is not used. Asterisk ignored it for qualify (RES-SBC-0001), and not
  every PBX supports it.
- **What the PBX needs, for any PBX:**
  - Store the Contact as given. On Asterisk that is `rewrite_contact=no` for
    phones behind the SBC; turn off any similar "rewrite contact to the
    source address" NAT option on other PBXes.
  - Ring every contact of a multi-device extension. On Asterisk that is
    `PJSIP_DIAL_CONTACTS()`; FreePBX's dialplan already does it.
  - Replace old contacts when a phone's NAT port changes:
    `remove_existing=yes` (FreePBX's default). The alias holds the source
    port, so a new port is a new contact.
- Trunk providers have public addresses, so the NAT test is false and nothing
  is rewritten.
- **Remote-phone media is asymmetric (`ei`), and that has a limit.** The
  relay sends a phone's audio to its SIP source address and the port in its
  SDP, and accepts audio only from that address. A NAT that changes the RTP
  port therefore leaves the phone with no audio. Carrier-grade NAT on mobile
  networks does this. A NAT that keeps ports works, as most home and office
  routers do (#67, RES-SBC-0004 F-12). Symmetric latching would fix it, but
  it let an attacker take a phone call's audio in the lab (RES-SBC-0005
  F-4), and rtpproxy has no mode in between. **Decided 2026-12-22:** keep
  `ei` and document the limit. We asked rtpproxy upstream for latching
  restricted to the signalled host (sippy/rtpproxy#216), and #84 adopts it
  when it ships (review on 2027-03-22). Meanwhile phones on mobile data
  can use a VPN (#85). A pf-restricted symmetric latch is being spiked
  (#86).

## 7. Dialog tracking and live data (FR-SBC-MON-0001/0002)

- `dlg_manage()` on initial INVITE. The dialog module counts active calls and
  exposes `dlg.list`.
- Initial INVITEs go through `route(DLG_START)`, which calls `dlg_manage()`
  and sets `$dlg_var(sbc_dir)` (`trunk-in`, `trunk-out`, `phone-in`,
  `phone-out`), `$dlg_var(sbc_trunk)` (the trunk's model UUID, never its
  free-text name; THR-SBC-0015) and, for phones, `$dlg_var(sbc_peer)` (the
  phone's address). It runs after `t_check_trans()`, so a retransmitted
  INVITE never makes a second dialog.
- `jsonrpcs` on a FIFO only, `/var/run/kamailio/kamailio_rpc.fifo`
  (mode 0600, in the kamailio-only directory). A Unix datagram socket can't carry a call list on
  FreeBSD (RES-SBC-0006, update). A small Python helper run by configd sends
  a fixed list of read-only commands and adds rtpproxy's session counts from
  its control socket. The `ctl` binrpc socket stays for `kamcmd`.
- The helper, API, pages, widget, logs and read-only ACL are in
  [DES-SBC-0003](DES-SBC-0003-monitoring.md) (#90).
- Dialog default timeout: 6 hours, so a call that never sees a BYE does not
  stay in the live view forever.
- The PBX's 401 or 407 to an INVITE ends a dialog, which `dialog` counts as
  failed even when the retried call succeeds. The failure route counts these
  with `update_stat("sbc:challenged_invites", "+1")` (`statistics` module,
  reported as `script:sbc:challenged_invites`), so the live view can leave
  them out of failed calls (RES-SBC-0006 F-6).

## 8. Firewall rules (FR-SBC-MEDIA-0002)

Registered through the plugin's `sbc_firewall()` hook on the external
interface, while the SBC is enabled and **Automatic firewall rules** is on
(the default; #54). The rule list comes from `sbc_firewall_rules()`, a plain
function of the settings, so it is tested without OPNsense (T-FW-1).
Priority 500000 places the rules after the admin's own interface rules, the
same as core's IPsec rules, so a block rule written by hand still wins.
Applying the SBC settings reloads the firewall (`invokeFirewallReload()`).
The SIP rule is UDP only until Kamailio listens on TCP (#55).

- pass UDP and TCP to (self) on the SIP port, from any source. The
  remote-phone allow-list is checked by Kamailio (section 4.1.4), not pf
  (#103). Limiting this rule to the allow-list plus the trunk networks
  needs a generated pf table and is in the roadmap's parking lot;
- pass UDP to (self) on the relay range, from any source;
- only when TLS is on (#105, ADR-SBC-0021 D-9): pass TCP to
  (self) on the TLS port, from any source;
- only when an enabled trunk has media networks: pass UDP to (self) on the
  carrier media range, from those networks only (ADR-SBC-0020, #107).
  OPNsense makes one pf rule per network. Nothing else may reach that
  range, because its relay latches
  symmetrically.

No rules for the PBX side. The TCP fallback (4.6.1) needs none either: the
SBC opens those connections itself. OPNsense's original LAN interface allows the
PBX by default, but an extra interface (OPT1, a VLAN) starts with no pass
rules, so a PBX there needs one written by hand (RB-SBC-0004, #74). Only the
PBX is answered from that side anyway: Kamailio checks it (#64).

Fields confirmed on OPNsense 26.7 (2026-12-21), for the relay range:

```php
$fw->registerFilterRule(500000, [
    'interface' => 'wan', 'direction' => 'in', 'ipprotocol' => 'inet',
    'protocol' => 'udp', 'to' => '(self)', 'to_port' => '10000:20000',
    'statetype' => 'keep', 'quick' => true,
    '#ref' => 'ui/sbc/settings', 'descr' => 'os-sbc: media relay range',
]);
```

This produces `pass in quick on <if> inet proto udp from any to (self) port 10000:20000 keep state`.
Without it no RTP reaches the relay.

## 9. Call flows

### 9.1 Remote phone registers

```mermaid
sequenceDiagram
    participant P as Remote phone (NAT)
    participant S as SBC (Kamailio)
    participant X as PBX
    P->>S: REGISTER (Contact: private IP)
    S->>X: REGISTER (Contact: LAN_IP;alias=public~port;sbco=private)
    X-->>S: 401 Unauthorized
    S-->>P: 401
    P->>S: REGISTER + Authorization
    S->>X: REGISTER (Contact rewritten again)
    X-->>S: 200 OK (Contact: LAN_IP;alias=...)
    S-->>P: 200 OK (Contact: the phone's own, restored)
    X->>S: OPTIONS (qualify) to LAN_IP;alias=...
    S->>P: OPTIONS to the phone's public address
```

### 9.2 Inbound carrier call to a LAN extension

```mermaid
sequenceDiagram
    participant T as Trunk (Flowroute)
    participant S as SBC
    participant R as rtpproxy
    participant X as PBX
    T->>S: INVITE (SDP: carrier media)
    S->>R: offer, flags ei
    R-->>S: LAN relay port
    S->>X: INVITE from the carrier LAN address (SDP: SBC LAN address)
    X-->>S: 200 OK (SDP: PBX media)
    S->>R: answer, flags ie
    R-->>S: WAN relay port
    S-->>T: 200 OK (SDP: SBC WAN address)
    Note over T,X: RTP: carrier ⇄ rtpproxy WAN ⇄ rtpproxy LAN ⇄ PBX
    T->>S: BYE
    S->>R: delete session (ports freed)
    S->>X: BYE
```

### 9.3 PBX calls a registered remote phone

The PBX sends the INVITE to the stored Contact,
`sip:USER@LAN_IP;alias=...;sbco=...`. Kamailio:
- sends it to the phone's public address with the phone's own Contact as the
  R-URI;
- record-routes it;
- adds an alias to the phone's 200 OK Contact, so the ACK and BYE come back
  through the SBC as well;
- relays media with `ie` on the request and `ei` on the reply.

## 10. Open items before implementation

Items 1–4, 6 and 7 were confirmed in the lab on 2026-12-21. The evidence,
versions and findings are in RES-SBC-0001 (spike #9).

1. ~~`#!substdef` inside `listen=`~~ **confirmed** 2026-12-05 (#23, CI `kamailio -c`).
   ~~Inside quoted comparisons (`$Ri == "SBC_INT_IP"`)~~ **confirmed** 2026-12-21.
2. ~~rtpproxy bridge flag semantics in replies~~ **confirmed** 2026-12-21: the
   flags follow the arrival interface of the message being handled, request
   or reply (section 5).
3. ~~`registerFilterRule()` fields on OPNsense 26.7~~ **confirmed** 2026-12-21 (section 8).
4. ~~`add_path_received()` uses the LAN socket with `mhomed=1`~~ **confirmed**
   2026-12-21, without `force_send_socket`. With Path, the SBC also had to add
   `Supported: path`; Path has since been dropped (item 8).
5. ~~Trunk hostnames resolved at template time, or require IPs/networks~~
   **decided** 2026-12-21: hostnames are allowed for sending, and inbound trust
   comes only from the inbound networks list (section 4.4).
6. ~~Separate PBX port for trunk traffic~~ **confirmed** 2026-12-21, as a
   separate **source** socket (section 4.4). **Superseded** by a separate
   source address, the carrier LAN address (ADR-SBC-0022, #181).
7. ~~Asterisk PJSIP settings for Path~~ **confirmed** 2026-12-21:
   `support_path=yes` exists on the AoR only, and phone endpoints need
   `rewrite_contact=no` (section 6). Path is no longer used (item 8).

New items from spike #9:

8. ~~Decide how the Contact the PBX stores is made to point at the SBC~~
   **decided and confirmed** 2026-12-21. The SBC rewrites the Contact with an
   alias, and Path is dropped (ADR-SBC-0008 option C; lab evidence in
   RES-SBC-0002; sections 4.3, 4.5, 6).
9. **Designed** 2026-12-26 (section 4.7, ADR-SBC-0018, #104) and tried in
   the lab (spike #140, RES-SBC-0010); the code is next. Add topology hiding (`topos`): the PBX's Contact and its management
   address in From/P-Asserted-Identity reach the WAN side. Seen again in the
   #55 lab run: the carrier got `Contact: <sip:asterisk@192.168.202.20:5062>`
   and sent its ACK and BYE to that R-URI; calls worked only because the
   Record-Route set keeps the SBC in the path.
10. ~~Only answer OPTIONS for `myself` when they arrive on the WAN side~~
    **done** in #55: the PBX's OPTIONS to the SBC go on to the default trunk,
    so the PBX's qualify reflects the carrier. **Reversed in #187
    (RES-SBC-0014):** a carrier that ignores OPTIONS then blocked every
    outbound call, and only the first trunk was ever checked. The SBC now
    answers the PBX's OPTIONS itself (section 4.5, item 0); carrier
    monitoring with alerts is section 4.8 (#188, ADR-SBC-0024).
11. ~~Set `modparam("tm", "reparse_on_dns_failover", 0)`~~ **done** in #55.
    Kamailio warns about it with `mhomed=1`. It is a `tm` parameter, not a
    core one (RES-SBC-0002).
