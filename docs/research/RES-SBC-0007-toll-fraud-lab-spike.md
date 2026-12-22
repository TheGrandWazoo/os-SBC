---
id: RES-SBC-0007
title: "Toll-fraud design checked in the lab: mtree policy, dialog profiles, REFER, 3xx, Monit, remote syslog"
kind: research
status: concluded
date: 2026-12-22
owners: [Kevin Adams]
issue: 97
informs: [DES-SBC-0004, RES-SBC-0006]
environment: {opnsense: 26.7.11p3, freebsd: 15.1-RELEASE-p8, os-sbc: 1.0.0_138, kamailio: 6.1.3, monit: 6.1.0, freepbx: 17}
artifacts: "deploy/lab/spikes/97/"
related: [DES-SBC-0004, DES-SBC-0002, THR-SBC-0026, THR-SBC-0028, THR-SBC-0030, FR-SBC-SEC-0011, FR-SBC-SEC-0012, FR-SBC-SEC-0013, FR-SBC-SEC-0016, FR-SBC-SEC-0006]
---

# RES-SBC-0007: Toll-fraud design checked in the lab

> **In short:** We checked DES-SBC-0004's [verify] items on the lab firewall
> (#97), and all of them hold.
> - **Policy:** `mtree` with `db_text` gives the longest-prefix policy match
>   with `+` in the prefixes. A missing policy file stops Kamailio starting,
>   so it fails closed.
> - **Limits and carrier-placed calls:** dialog profiles count ringing and
>   answered calls and drop them however the call ends. A 302 from the PBX
>   reaches the carrier as 480. A REFER towards the trunk is refused, and
>   the call stays up.
> - **Alerts:** Monit catches every alert line.
>
> Five things change the build:
> - the table columns must be `string`;
> - `kamailio -c` doesn't check the tables, and a reload hides errors;
> - after midnight, alerts can arrive up to an hour late;
> - remote syslog needs a `sbc_syslog()` hook;
> - Flowroute expects international numbers as bare digits, without `011`
>   or `+`, which the NANP rules have to accept.
>
> The unexplained undercount in RES-SBC-0006 (F-15) was a bug in the lab
> simulator, not the SBC.

## Question

DES-SBC-0004 (#49) relies on six things we hadn't seen work:
- `mtree` with `db_text` as the prefix tree for the destination policy;
- dialog profiles counting early dialogs and dropping every ended call;
- `t_reply()` replacing a 3xx in the failure route, and what a REFER from
  the PBX looks like in Kamailio;
- Monit following the SBC log after `latest.log` moves to the next day's
  file;
- choosing the SBC's lines for remote syslog;
- Flowroute routing on the Request-URI.

## Method

Everything ran on the Proxmox lab (DES-SBC-0002):
- the lab firewall on os-sbc 1.0.0_138;
- the SIP host as the carrier (198.51.100.10);
- the FreePBX host as the PBX (192.168.202.20).

The firewall was standalone: it had no CARP interfaces.

1. **The spike config.** It is the plugin's rendered config plus the
   policy lookup, the `trunk_out` profile, a REFER check and a
   3xx-to-480 rewrite. It ran in place of the plugin's Kamailio
   (`deploy/lab/spikes/97/`).
2. **Calls.** A new probe, `sip_probe.py`, built on `carrier_sim.py`,
   played both sides. It answers with any code after a ring, and it places
   INVITEs or MESSAGEs that can be cancelled or send a REFER.
3. **Monit.** A separate Monit 6.1.0 instance, with its own control file,
   watched a stand-in `latest.log` link. Alert lines were appended, a new
   day's file was started, and the link was moved the way `log_archive`
   moves it.
4. **Remote syslog.** The core code was read, and a `sbc_syslog()` hook was
   added to the installed `sbc.inc` for one test, then removed.
   `pkg check -s` was clean afterwards. A ban was triggered against the
   plugin's own Kamailio to read the severity of its `L_ALERT` line.
5. **Flowroute.** Its documentation was read. No test calls were made to
   denied numbers on the real trunk.

## Findings

**The policy tree works, with one surprise in the file format.**
- **Column types:** `mtree` refused the `db_text` table until its columns
  were declared `string`. With `str` it logged `wrong column types in db
  table (4 / 4)`, and module init failed (F-1).
- **Matching:** with `char_list` set to `0123456789+`, `mt_match` mode 0
  returned the longest prefix. `+18765550100` matched `+1876`, `+1900…`
  matched `+1900`, and `+1212…` fell back to `+1`. A number with no
  matching prefix returns -1, which the design treats as unknown and
  refuses (F-2).
- **On calls:** in `TRUNK_OUT` the tree refused INVITE and MESSAGE to
  `+1876…` with 403 before a dialog existed, and let `+44…` through (F-7).
- **Reload:** with `db_text` in `db_mode` 1, an edited file reloaded with
  `mtree.reload`, with no restart (F-5).

**A bad policy file is caught at start-up only.**
- **`kamailio -c`:** it passed with a missing table and with the wrong
  column types, because it doesn't load tables (F-3).
- **Start-up:** a missing file stopped Kamailio starting. An empty table
  started, and nothing matched (F-4).
- **Reload:** `mtree.reload` always answered `Ok`, with nothing in the log.
  A garbage line was skipped, and a missing file left the old tree in
  place (F-6). So the plugin has to produce correct files and check them
  itself. A reload won't report an error.

**Dialog profiles count the way the limits need.**
- **While a call is up:** after `set_dlg_profile()` in the request route,
  `get_profile_size()` already counted the new call, and the count stayed 1
  while it rang and while it was answered.
- **After every ending:** the count went back to 0 after a BYE, a CANCEL
  (487), a 486 from the carrier and a timeout (408) (F-8).

**Carrier-placed calls can be stopped.**
- **3xx:** the PBX's 302 to a carrier's INVITE reached the carrier as 480
  from `t_reply()` in the failure route, without the redirect's Contact.
  `$dlg_var(sbc_dir)` was readable there (F-9).
- **REFER:** an in-dialog REFER from the PBX has the trunk's address as its
  next hop (`$nh(d)`, `$rd`) after `loose_route()`, and `$dlg_var` is
  readable without `is_known_dlg()`. Refusing it with 403 left the call up.
  The carrier never saw the REFER, and the call ended normally (F-10).

**Monit catches every alert, but late after midnight.**
- **Content test:** on `latest.log`, Monit raised one event per check
  cycle, holding all the new matching lines. Two lines written together
  gave one alert, which suits alert floods.
- **When the link moves:** Monit read the new target from its start, so a
  line written to the new day's file before the move still raised an
  alert, only later (F-11).
- **The delay:** OPNsense moves `latest.log` only in `log_archive`, which
  cron runs at one minute past every hour. A new day's file starts with
  its first line, so alerts in the first part of a new day can wait up to
  about an hour. The log viewer shows them at once (F-12).

**Remote syslog needs a hook from us.**
- **Why the SBC isn't offered:** the Applications list for a remote
  destination comes from each plugin's `<plugin>_syslog()` function, and
  os-sbc has none. With a `sbc_syslog()` returning the facilities
  `kamailio` and `rtpproxy`, the list showed "sbc (kamailio)" and
  "sbc (rtpproxy)". The destination template turns that choice into a
  `program()` filter (F-13).
- **Severities:** Kamailio's levels arrive as syslog severities. The ban
  line (`L_ALERT`) is stored as Alert, and the counting lines (`L_NOTICE`)
  as Notice. So a level filter of `alert` picks out the alerts (F-14).

**Flowroute.** From Flowroute's technical specification (now hosted by BCM
One):
- **Routing:** it routes on the Request-URI user part. The To header isn't
  mentioned (F-15).
- **Number format:** numbers go in E.164 form without the `+`: domestic as
  `1NPANXXXXXX`, and international as the country code and number, with no
  `011` (F-16). DES-SBC-0004's NANP rules sorted a bare 12-digit
  international number into "unknown", which would have refused every
  allowed international call.
- **REFER:** Flowroute lists it as unsupported (F-17).
- **Its own fraud controls:** international calling is off by default,
  there's automatic blocking after volume spikes, and there's a
  cost-per-minute cap. They add to the SBC's checks; the SBC doesn't rely
  on them, because other carriers may have none.
- **Untested:** whether Flowroute follows a 3xx from the customer. Our
  rewrite makes the answer moot.

**RES-SBC-0006 F-15 explained.**
- **The bug:** in back-to-back wrong-password runs, the simulator often
  never sent its INVITE with credentials. It took a retransmitted copy of
  the first 401, still queued, as the reply to the retry and gave up. A LAN
  capture showed only `CSeq: 1 INVITE` for those runs.
- **The SBC:** it counted every failure that really happened.
- **The fix:** `carrier_sim.py` now matches replies by CSeq and sends the
  retry at once. With the fix, four back-to-back runs counted four failures
  (F-18). `tests/test_carrier_sim.py` has a regression test that fails
  without the fix.

## What changes

- **DES-SBC-0004:**
  - section 2: bare 11 to 15 digit numbers that don't start with 1 count
    as international (F-16);
  - section 3: the `string` columns, the files readable by `kamailio`,
    `db_mode` 1, and a render-time check of the files, because
    `kamailio -c` and reloads won't catch errors (F-1, F-3 to F-6);
  - sections 4 and 5: confirmed (F-8 to F-10);
  - section 7: Monit's late alerts after midnight, the `sbc_syslog()`
    hook, and remote syslog by program or by level `alert`
    (F-11 to F-14);
  - open items 1 and 2 closed.
- **RES-SBC-0006:** a dated update says F-14 was the simulator (F-18).
- **Lab tools:** the simulator fix and its regression test; `sip_probe.py`
  for the I-SEC-5 to I-SEC-10 lab runs.

## Machine-readable

```yaml
findings:
  - id: F-1
    claim: "mtree loads a db_text table declared tprefix(str) tvalue(str)"
    result: refuted
    note: "mod_init fails with 'wrong column types in db table (4 / 4)'; the columns must be string"
    affects: [DES-SBC-0004, FR-SBC-SEC-0012]
  - id: F-2
    claim: "With char_list 0123456789+, mt_match mode 0 returns the longest matching prefix, '+' included; no match returns -1"
    result: confirmed
    affects: [DES-SBC-0004, FR-SBC-SEC-0012]
  - id: F-3
    claim: "kamailio -c catches a missing or malformed mtree table"
    result: refuted
    note: "-c does not load the tables; the error appears only when Kamailio starts"
    affects: [DES-SBC-0004]
  - id: F-4
    claim: "A missing table file stops Kamailio starting (fail closed); an empty table starts and matches nothing"
    result: confirmed
    affects: [DES-SBC-0004, THR-SBC-0026]
  - id: F-5
    claim: "With db_text db_mode 1, mtree.reload picks up an edited file without a restart"
    result: confirmed
    affects: [DES-SBC-0004]
  - id: F-6
    claim: "mtree.reload reports a broken or missing file"
    result: refuted
    note: "It answers Ok with nothing logged; a garbage line is skipped and a missing file keeps the old tree"
    affects: [DES-SBC-0004]
  - id: F-7
    claim: "The policy in TRUNK_OUT refuses INVITE and MESSAGE to a denied prefix with 403 before a dialog exists, and passes an allowed one"
    result: confirmed
    affects: [FR-SBC-SEC-0012]
  - id: F-8
    claim: "A trunk_out dialog profile counts a call from set_dlg_profile() in the request route, through ringing and answer, and drops it after BYE, CANCEL, a 4xx and a timeout"
    result: confirmed
    affects: [FR-SBC-SEC-0011, DES-SBC-0004]
  - id: F-9
    claim: "t_reply('480') in failure_route replaces the PBX's 302 on a trunk-in call; the carrier sees no Contact; $dlg_var is readable there"
    result: confirmed
    affects: [FR-SBC-SEC-0016, THR-SBC-0028]
  - id: F-10
    claim: "An in-dialog REFER from the PBX has the trunk as next hop after loose_route; $dlg_var is readable; a 403 keeps the call up and the carrier never sees the REFER"
    result: confirmed
    affects: [FR-SBC-SEC-0016, THR-SBC-0028]
  - id: F-11
    claim: "A Monit FileContent test on latest.log raises one event per cycle of new matching lines and follows the link to a new target from its start"
    result: confirmed
    affects: [FR-SBC-SEC-0013, THR-SBC-0030]
  - id: F-12
    claim: "latest.log moves to the new day's file at midnight"
    result: refuted
    note: "log_archive moves it, from cron at minute 1 of every hour; alerts early in a new day can reach Monit up to about an hour late"
    affects: [DES-SBC-0004, FR-SBC-SEC-0013]
  - id: F-13
    claim: "The SBC's lines can be chosen for a remote syslog destination"
    result: partial
    note: "Only after os-sbc adds sbc_syslog() (facilities kamailio, rtpproxy); shown in the Applications list in the lab. Delivery to a remote listener not run: the destination template is core syslog-ng"
    affects: [DES-SBC-0004, FR-SBC-SEC-0013]
  - id: F-14
    claim: "Kamailio's L_ALERT lines carry syslog severity Alert, L_NOTICE Notice"
    result: confirmed
    affects: [DES-SBC-0004]
  - id: F-15
    claim: "Flowroute routes outbound calls on the Request-URI user part"
    result: partial
    note: "From Flowroute's technical specification; whether it ever reads To is not documented"
    affects: [DES-SBC-0004]
  - id: F-16
    claim: "The NANP normalisation in DES-SBC-0004 accepts the numbers Flowroute expects"
    result: refuted
    note: "Flowroute wants E.164 without '+': 1NPANXXXXXX, and international as country code and number without 011; bare international numbers would have been unknown"
    affects: [DES-SBC-0004, FR-SBC-SEC-0012]
  - id: F-17
    claim: "Flowroute supports REFER from the customer"
    result: refuted
    note: "Listed as unsupported in its technical specification"
    affects: [THR-SBC-0028]
  - id: F-18
    claim: "RES-SBC-0006 F-15 (bad-password runs undercounted) is an SBC bug"
    result: refuted
    note: "The simulator took a retransmitted 401 as the reply to its retry and never sent credentials; fixed by CSeq matching, regression test added"
    affects: [FR-SBC-SEC-0006, RES-SBC-0006]
  - id: F-19
    claim: "Flowroute follows a 3xx sent by the customer in reply to an inbound call"
    result: untested
    reason: "Needs calls on the real trunk; the SBC rewrites 3xx to 480 on trunk calls, so the answer does not change the design"
    affects: [THR-SBC-0028]
```
