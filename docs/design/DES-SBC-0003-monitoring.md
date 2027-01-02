---
id: DES-SBC-0003
title: "Monitoring: live calls, load, dashboard widget, logs and the read-only view"
kind: design
status: draft
date: 2026-12-22
owners: [Kevin Adams]
delivers: [FR-SBC-MON-0001, FR-SBC-MON-0002, FR-SBC-MON-0003, FR-SBC-MON-0004, FR-SBC-SEC-0010]
related: [DES-SBC-0001, ARC-SBC-0001, TM-SBC-0001, TST-SBC-0001, PRD-SBC-0001, RES-SBC-0006]
---

# DES-SBC-0003: Monitoring

> **In short:** This design adds a live calls page, load figures, a dashboard widget and SIP and media logs in the OPNsense log viewer. It also adds a read-only view for people who should watch calls but not change anything (#90). A small helper run by configd asks Kamailio and rtpproxy for their current state and returns JSON. The helper sends a fixed set of commands, and nothing from the browser reaches Kamailio or rtpproxy. Nothing is stored: there is no call history and no per-call log line in 1.0. Everything a caller can put in a SIP header is treated as hostile on its way to the browser. The lab confirmed the design on 2026-12-22, with changes to failed-call counting, ban times and rtpproxy logging (RES-SBC-0006). Building it then showed that FreeBSD caps a Unix datagram at 8 KB, so Kamailio's JSON-RPC runs over a FIFO instead (RES-SBC-0006, update). Implemented in #90.

Related reading: [DES-SBC-0001 section 7](DES-SBC-0001-kamailio-routing.md) (the Kamailio side),
[architecture overview](../architecture.md), [threat model](../security/threat-model.md).

## Principles

1. **Live, not stored.** Every view comes from the running daemons when the
   page asks. No database, no call records, no per-call log lines
   (THR-SBC-0017). CDRs are a parking-lot item.
2. **A fixed set of read-only commands.** The helper sends only the commands
   listed in section 2. No request parameter is ever passed to Kamailio or
   rtpproxy, so the API cannot be turned into a remote control for the
   daemons (THR-SBC-0018).
3. **SIP content is hostile.** Caller and callee come from From and To
   headers that anyone on the internet can write. The helper trims them, the
   API passes them on as data, and the page shows them as text only, never
   as HTML (THR-SBC-0027).
4. **The read-only view is a separate ACL with its own URL prefix.** OPNsense
   ACLs match URL patterns, so the live data has its own controller instead
   of sitting under `service/`, where start and stop live.

## 1. How the data flows

```mermaid
flowchart LR
    B[Browser: live page or widget] -- "GET /api/sbc/live/*" --> C[LiveController]
    C -- "configd: sbc live calls|stats|bans" --> H[live.py helper]
    H -- "JSON-RPC, FIFO" --> K[Kamailio]
    H -- "UDP 127.0.0.1:7722, command I" --> R[rtpproxy]
```

1. The page polls the API every 5 seconds while it is visible (it pauses
   when the browser tab is hidden).
2. `LiveController` runs one of three configd actions, `sbc live calls`,
   `sbc live stats` or `sbc live bans`. None takes a parameter, so nothing
   from the request reaches the helper. They have no `message`, so the
   5-second polling doesn't fill configd's log.
3. `live.py` (Python 3.13, standard library only) sends the commands for
   that word, trims the replies, maps trunk UUIDs to trunk names from
   `/conf/config.xml`, and prints JSON with only the fields the page shows.
4. The controller decodes the JSON and returns it. If the helper gives no
   JSON, the controller returns an error status.

### Why JSON-RPC over a FIFO

| Option | Verdict |
|---|---|
| `ctl` binrpc socket (already loaded, used by `kamcmd`) | Binary protocol; `kamcmd`'s output is text meant for people, so it would be parsed by hand. Kept for the runbooks. |
| **`jsonrpcs` over a FIFO** | **Chosen.** JSON in and out, no network port, and a reply of any size: 114 KB (1,000 items) came back in 5 ms (RES-SBC-0006, update). Needs a reply FIFO per request; the helper removes it even on timeout. |
| `jsonrpcs` over a Unix datagram socket | The first choice. FreeBSD caps a Unix datagram at 8 KB (`net.local.dgram.maxdgram`), so Kamailio fails to send any longer reply ("Message too long"). That is about 11 calls of `dlg.list`. Rejected. |
| `jsonrpcs` over HTTP (`xhttp`) | Opens a TCP listener on the firewall. Rejected. |

Kamailio side (DES-SBC-0001 section 7):

```
loadmodule "jsonrpcs.so"
modparam("jsonrpcs", "transport", 2)        # FIFO only
modparam("jsonrpcs", "fifo_name", "/var/run/kamailio/kamailio_rpc.fifo")
modparam("jsonrpcs", "fifo_reply_dir", "/var/run/kamailio/")
modparam("jsonrpcs", "fifo_mode", 0600)
```

`/var/run/kamailio` is already `kamailio:kamailio 0750` (`setup.sh`).
Kamailio creates the FIFO with mode 0600: `kamailio:kamailio` when its rc
script starts it, `root:kamailio` when root starts it with `-u`. Either way
only Kamailio itself and root can send it a command, and the directory
keeps everyone else out. The helper runs as root under configd. For each request it:
- makes a reply FIFO in `/var/run/kamailio`, named `sbc_live_` plus 16 random
  hex digits (jsonrpcs takes only letters, digits and `_` in a reply name);
- hands it to `kamailio` (mode 0600), because Kamailio's workers run as
  `kamailio` and can't write to a FIFO only root can reach (RES-SBC-0006
  F-2);
- opens it for reading before sending the request, because Kamailio opens
  it without blocking;
- reads until Kamailio closes it, and removes it, even on timeout.

The directory itself keeps every other user out. Each RPC has a 2-second
timeout, and a reply is cut off at 8 MiB. If Kamailio does not answer, the
helper reports `"kamailio": "not responding"`, and the page shows that
instead of an empty list.

When a trunk lists media networks, setup.sh enables the carrier media relay
(ADR-SBC-0020), and `stats` also asks it (`I` on 127.0.0.1:7723). Its
sessions and streams are added to the relay figures, and the reply gains
`"carrier_relay": "running"` or `"not responding"`, which the status line
shows. Without media networks the key is absent and nothing extra is asked.

## 2. What the helper asks

| Word | Commands sent | Returned |
|---|---|---|
| `calls` | `dlg.list` | Up to 500 calls, plus the total count |
| `stats` | `stats.get_statistics` for the groups `core:`, `dialog:`, `shmem:`, `sl:`, `script:`; `htable.stats`; rtpproxy `I` | Counters and gauges (section 4) |
| `bans` | `htable.dump ipban` | Banned addresses and when each ban ends |

That is the whole list, together with the later words: `trunks` also sends
`htable.dump fraud` and `htable.get sbcctl outbound_block` (DES-SBC-0004
section 8), and `dispatcher.list`, with no parameters, for each trunk's
health (#188, DES-SBC-0001 section 4.8); `sources` reads `dlg.list` and
`htable.dump fraud`. `dispatcher.list` fails when no trunk is probed,
because `dispatcher` isn't loaded then, and every trunk shows `not probed`.
`live.py` holds the list as a constant, and T-MON-2 checks that no other
method can be sent.

## 3. Live calls (FR-SBC-MON-0001)

### What Kamailio records per call

DES-SBC-0001's routes add two dialog variables when they call
`dlg_manage()` on an initial INVITE:

| Variable | Values | Set in |
|---|---|---|
| `$dlg_var(sbc_dir)` | `trunk-in`, `trunk-out`, `phone-in` (phone to PBX), `phone-out` (PBX to phone) | 4.4, 4.5 |
| `$dlg_var(sbc_trunk)` | The trunk's model UUID, or empty for phone calls | 4.4, 4.5 |

| `$dlg_var(sbc_peer)` | For phone calls, the phone's address: the source of its INVITE, or where the PBX's INVITE goes after `handle_ruri_alias()` (`$dd`) | 4.4, 4.5 |

The template writes the UUID, not the trunk's name. Names are free text,
and free text never goes into `kamailio.cfg` (THR-SBC-0015). A UUID passes
the template's strict patterns, and one that doesn't is left out. The
helper maps it to the trunk's description from `/conf/config.xml`.

The same routes will later put outbound trunk calls in a dialog profile per
trunk. That profile is where #49's concurrent-call limit comes from. It is
part of #49, not this design.

### What the page shows

| Column | From | Notes |
|---|---|---|
| Direction | `sbc_dir` | Shown as an icon and a word |
| Trunk or phone | `sbc_trunk` mapped to the trunk name; "Phone" plus the phone's address for phone calls | |
| Caller | User part of the From URI | Hostile input: see below |
| Callee | User part of the To URI (R-URI user for outbound) | Hostile input |
| State | `state`: 1 and 2 ringing, 3 and 4 answered, 5 ending | 2, 4 and 5 seen in the lab; 5 stays about 4 to 6 seconds after the BYE (RES-SBC-0006 F-3, F-4). A dialog in state 5 that was never answered is left out: it is a failed or challenged setup, not a call ending, and Kamailio lists it for a few seconds with no labels |
| Duration | `duration` once answered (`start_ts` is 0 until then); ring time is now minus `init_ts` | Confirmed (F-3) |

Dialog variables come back as a list of one-key objects
(`[{"sbc_trunk": "..."}, {"sbc_dir": "trunk-in"}]`). The page leaves out
the Call-ID, Contacts, tags, sockets and every other field `dlg.list`
returns.
They are not needed, and every extra field is more hostile input and more
personal data.

### Hostile caller and callee strings

- `live.py` keeps the URI's user part only, cuts it at 64 characters and
  replaces anything outside printable ASCII with `?`.
- The controller returns it as a JSON string. The page writes every value
  with jQuery's `.text()`, never as HTML; a test fails if `live.volt` uses
  `.html(` or `innerHTML`.
- Kamailio's `variables` are checked too: a direction must be one of the
  four words, a phone address must parse as an IP address, and an unknown
  trunk UUID gives no name.
- The helper returns only the fields in the table above. The Call-ID,
  Contacts and tags never leave it.
- T-MON-2 feeds the helper `<script>`, line breaks, Unicode, control
  characters, over-long strings and odd types, and checks its output.

### Limits

Kamailio's dialog timeout is 6 hours (DES-SBC-0001 section 7), so a call
that never sees a BYE leaves the page eventually. The helper returns at
most 500 calls and the total. The PRD sizes 1.0 for 100 concurrent calls, so
the cap only matters during a flood, and it stops a flood from making the
page unusable.

## 4. Load (FR-SBC-MON-0002)

| Figure | Source | Type |
|---|---|---|
| Active calls | `dialog:active_dialogs` | gauge |
| Ringing calls | `dialog:early_dialogs` | gauge |
| Failed calls | `dialog:failed_dialogs` minus `script:sbc:challenged_invites` | counter |
| Active relay sessions | rtpproxy `I`: active sessions | gauge |
| SIP requests per second | `core:rcv_requests` | counter, rate on the page |
| Error replies | `sl:sent_err_replies` | counter |
| Banned sources | `htable.stats` for `ipban`: item count | gauge |
| Shared memory used | `shmem:real_used_size` / `shmem:total_size` | gauge |

Every INVITE the PBX challenges with 401 or 407 counts as a failed
dialog, even when the call then succeeds (RES-SBC-0006 F-6). So the failure
route counts challenged INVITEs (`update_stat("sbc:challenged_invites", "+1")`,
`statistics` module), and the page subtracts them.

Statistics come back as `"group:name = value"` strings; the helper turns
them into numbers and keeps only the names in this table.

The helper is stateless. The page works out rates from two samples
(difference over the time between them), so the API stays cacheable and
simple. Counters reset on a Kamailio restart, and the page treats a counter
that goes down as a restart, not a negative rate.

rtpproxy 3.1.1 answers `<cookie> I` in plain text: `sessions created`,
`active sessions`, `active streams`, `packets received`,
`packets transmitted`, one per line, after the cookie. `Ib` gives the same
text (RES-SBC-0006 F-9). The helper checks that the cookie comes back.

## 5. Bans

DES-SBC-0001 4.1.1 promised a ban page with the live view. The page lists
each address in `ipban` and when its ban ends. `htable.dump` gives no
expiry, so a ban stores its start time (`$Ts`) instead of `1`, and the end
is that plus the ban time from the settings (RES-SBC-0006 F-7). The ban
count comes from `htable.stats`. It is **read-only** in
alpha.2. Lifting a ban stays a `kamcmd htable.delete` (RB-SBC-0004) until
the GUI gets a write action, which would need its own ACL and CSRF-checked
POST.

## 6. API and pages

| URL | Method | Returns | ACL |
|---|---|---|---|
| `/api/sbc/live/calls` | GET | `{"status": "ok", "total": N, "calls": [...]}` | admin, read-only |
| `/api/sbc/live/stats` | GET | `{"status": "ok", "kamailio": "running", "rtpproxy": "running", "stats": {...}}` | admin, read-only |
| `/api/sbc/live/bans` | GET | `{"status": "ok", "ban_minutes": N, "total": N, "bans": [{"address", "since", "until"}]}` | admin, read-only |
| `/ui/sbc/live` | | Live calls, load and bans on one page | admin, read-only |

`status` is `"ok"`, or says what didn't answer (`"kamailio not
responding"`). In `stats`, each daemon is `"running"` or
`"not responding"`. `LiveController` extends `ApiControllerBase` and has
read-only actions only. The menu gets **Services > SBC > Live calls** and
**Log File** next to **Settings**.

This replaces the `/api/sbc/service/calls` URL in the architecture overview.
Under `service/` the read-only ACL would have to name single actions next
to start and stop, and one wrong wildcard there would give away control.

## 7. Dashboard widget (FR-SBC-MON-0003)

A widget for OPNsense's dashboard (the JavaScript widgets used since 24.7):

- `src/opnsense/www/js/widgets/SBC.js` and
  `src/opnsense/www/js/widgets/Metadata/SBC.xml`.
- It shows active calls, active relay sessions, banned sources, and whether
  Kamailio and rtpproxy are running. It links to the live page.
- Endpoint: `/api/sbc/live/stats` only, which already says whether each
  daemon answers. OPNsense hides a widget from users who cannot reach its
  endpoints, so the widget follows the same two ACLs.
- `BaseTableWidget` inserts cell values as HTML, so the widget shows only
  numbers and its own translated words, never text from SIP.
- It refreshes on the dashboard's own tick.

Confirmed against 26.7's `DashboardController` (RES-SBC-0006 F-14): the
metadata file has root `<metadata>` and one element per widget, with
`filename`, `link`, `endpoints` and `translations`. A `link` the user
can't open is blanked. The default tick is 10 seconds.

## 8. Logs in the log viewer (FR-SBC-MON-0004)

- Both daemons already log to syslog. rtpproxy's level can't be set from
  the plugin: the port's rc script appends `-d INFO` after
  `rtpproxy_flags`, and the last `-d` wins (RES-SBC-0006 F-10). The filter
  sets the level instead.
- A syslog-ng filter template,
  `src/opnsense/service/templates/OPNsense/Syslog/local/sbc.conf`:

  ```
  filter f_local_sbc {
      program("kamailio") or program("os-sbc") or (program("rtpproxy") and level(notice..emerg));
  };
  ```

  It sends the lines to `/var/log/sbc/sbc_YYYYMMDD.log`, which OPNsense
  rotates like its other logs, and the general system log stops getting
  them (F-13). Kamailio's program name is `/usr/local/sbin/kamailio`, and
  `program("kamailio")` matches it. `program("os-sbc")` was added in
  beta.1 for the kill switch's own alert lines (#102, DES-SBC-0004
  section 6).
- Kamailio's INFO lines are kept. Today they are lost, because the system
  log keeps only `notice` and above, while per-service filters have no level
  limit (F-12). rtpproxy's INFO lines are per call, so they are dropped
  (F-11).
- The menu gets **Services > SBC > Log File** at
  `/ui/diagnostics/log/core/sbc`. The admin ACL gets
  `ui/diagnostics/log/core/sbc/*` and `api/diagnostics/log/core/sbc/*`,
  the form core uses for its own logs.
- On install and upgrade, the plugin framework's own script renders
  `OPNsense/Syslog`, because the plugin ships a file there.
  `+POST_INSTALL.post` then restarts syslog-ng, so the filter applies
  without a reboot. `+POST_DEINSTALL.post` renders and restarts again
  without the filter.

**What is logged stays as it is:** start-up, config errors, refusals, bans
and warnings, which are the `xlog` lines DES-SBC-0001 already has. No line
per call, from Kamailio or from rtpproxy. A per-call line in a rotated file would be call history under
another name (THR-SBC-0017). #49 adds its alert lines to the same log.

## 9. Read-only ACL (FR-SBC-SEC-0010)

`ACL.xml` gets a second entry:

```xml
<page-services-sbc-live>
    <name>Services: SBC: Live calls (read-only)</name>
    <description>View live calls, load and bans. No settings, no service control.</description>
    <patterns>
        <pattern>ui/sbc/live</pattern>
        <pattern>ui/sbc/live/*</pattern>
        <pattern>api/sbc/live/*</pattern>
    </patterns>
</page-services-sbc-live>
```

- The existing `page-services-sbc` keeps `ui/sbc/*` and `api/sbc/*`, so
  admins see everything, the live page included. It also gets the SBC log's
  patterns.
- The widget needs only `/api/sbc/live/stats`, so the read-only ACL doesn't
  include `api/sbc/service/status`.
- The read-only ACL does not include the log viewer: logs carry addresses
  and refusal details that the live page does not.
- T-MON-3 parses `ACL.xml` in CI. It fails if the read-only entry has any
  pattern but the three above, or matches settings, service control
  (`service/start`, `service/reconfigure`, even `service/status`) or the
  log. It also checks that the widget's endpoint and link are within the
  read-only patterns. I-MON-4 checks the ACL on a real firewall.

## Open items before implementation

Items 1 to 5 were checked in the lab on 2026-12-22 (#92, RES-SBC-0006).

1. ~~`jsonrpcs` datagram transport~~ **confirmed** in the spike, with a
   change: the reply socket belongs to `kamailio` (F-1, F-2). Then
   **replaced** by the FIFO transport during implementation, because
   replies over 8 KB fail (RES-SBC-0006, update; section 1).
2. ~~`dlg.list` fields and states~~ **confirmed** (F-3 to F-5; section 3).
   New: challenged INVITEs count as failed dialogs (F-6; section 4), and
   bans store their start time (F-7; section 5).
3. ~~rtpproxy `I` output and `-d`~~ `I` **confirmed** (F-9); `-d`
   **refuted**, so the level is set in the syslog filter (F-10, F-11;
   section 8).
4. ~~26.7 widget metadata~~ **confirmed** from code (F-14; section 7).
   I-MON-4 checks it with a read-only user.
5. ~~syslog-ng local filter and log viewer URL~~ **confirmed** (F-12, F-13;
   section 8).
6. Decide later: a GUI action to lift a ban (needs a write ACL).

## Machine-readable

```yaml
design: DES-SBC-0003
api:
  - {path: /api/sbc/live/calls, method: GET, acl: [page-services-sbc, page-services-sbc-live]}
  - {path: /api/sbc/live/stats, method: GET, acl: [page-services-sbc, page-services-sbc-live]}
  - {path: /api/sbc/live/bans, method: GET, acl: [page-services-sbc, page-services-sbc-live]}
helper:
  path: src/opnsense/scripts/OPNsense/SBC/live.py
  rpc_allow_list: [dlg.list, stats.get_statistics, htable.stats, htable.dump]
  transport: {kamailio: "jsonrpcs FIFO /var/run/kamailio/kamailio_rpc.fifo (mode 0600, owned by kamailio)", reply: "FIFO sbc_live_<16 hex> in /var/run/kamailio, kamailio 0600"}
  reply_max_bytes: 8388608
  rtpproxy_commands: [I]
  max_calls: 500
  field_max_chars: 64
  rpc_timeout_s: 2
  config: /conf/config.xml (trunk names, ban time)
configd_actions: [live.calls, live.stats, live.bans]
stores_call_data: false
tests: [T-MON-1, T-MON-2, T-MON-3, I-MON-1, I-MON-2, I-MON-3, I-MON-4, I-MON-5]
```
