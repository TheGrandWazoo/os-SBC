---
id: RES-SBC-0006
title: "Monitoring design checked in the lab: JSON-RPC, dialog list, rtpproxy, widgets, syslog"
kind: research
status: concluded
date: 2026-12-22
owners: [Kevin Adams]
issue: 92
informs: [DES-SBC-0003, DES-SBC-0001, TM-SBC-0001]
environment: {opnsense: 26.7.11p3, freebsd: 15.1-RELEASE-p8, os-sbc: 1.0.0_117, kamailio: 6.1.3, rtpproxy: 3.1.1, python: 3.13.18, freepbx: 17}
artifacts: "deploy/lab/spikes/92/"
related: [DES-SBC-0003, DES-SBC-0002, RES-SBC-0007, THR-SBC-0017, THR-SBC-0018, FR-SBC-MON-0001, FR-SBC-MON-0002, FR-SBC-MON-0003, FR-SBC-MON-0004, FR-SBC-SEC-0006]
---

# RES-SBC-0006: Monitoring design checked in the lab

> **In short:** All five [verify] items in DES-SBC-0003 were checked on the lab firewall (#92). The design holds, with five changes:
> - the helper's reply socket must belong to the `kamailio` user;
> - "failed calls" has to leave out password challenges, because every challenged INVITE counts as a failed dialog;
> - bans should store their start time, so the ban list can show when each ends;
> - rtpproxy's log level can't be set from the plugin, and at INFO it writes lines per call, so the syslog filter keeps only its warnings and errors;
> - Kamailio's INFO lines, which OPNsense's system log drops today, are kept in the SBC log.
>
> The recorded replies are the fixtures for T-MON-1 and T-MON-2.

## Question

DES-SBC-0003 (#90) depends on five things we had not seen work:
- Kamailio's JSON-RPC over a Unix datagram socket;
- the fields `dlg.list` returns;
- rtpproxy's `I` reply and its logging;
- the 26.7 dashboard widget format;
- OPNsense's per-service syslog filters.

The helper, page, widget and tests would all be built on them.

## Method

On the lab firewall, the plugin's own rendered `kamailio.cfg` was run with
the spike's additions (`deploy/lab/spikes/92/kamailio-spike92.cfg`):
`dialog`, `jsonrpcs` with `transport 4`, `statistics`, and the dialog
variables from DES-SBC-0001 section 7. Probe scripts asked Kamailio and
rtpproxy for their state every 2 seconds while the carrier simulator ran
these calls:
- an outbound call with 183 early media;
- an inbound trunk call at the same time;
- a remote phone call (1001 to `*43`) that the PBX challenged;
- bad-password calls from `198.51.100.13` until it was banned.

The syslog filter was installed by hand and read back with OPNsense's own
log reader. The widget format was read from 26.7's `DashboardController`
and a core widget. Then the lab was restored to the plugin's config, and a
baseline trunk call passed. The steps to rerun it are in the artifacts
README.

## Findings

**JSON-RPC (F-1, F-2).** `transport 4` gives the datagram socket only: no
FIFO, no HTTP. The socket comes up as `root:kamailio 0600`. A root client
whose reply socket sits in a root-only temp directory never gets an answer:
Kamailio's workers run as `kamailio` and get `EACCES`. It works when the
private (0700) directory and the reply socket (0600) are handed to
`kamailio`, in `/tmp` or `/var/run/kamailio`, and nothing is left behind.
A world-writable reply socket also works, but it is too loose.

**The dialog list (F-3 to F-5).**
- **States:** 2 while ringing, 4 once answered, and 5 after the BYE.
  A state-5 entry stays in the list for about 4 to 6 seconds.
- **Times:** `start_ts` is 0 until answer, and `init_ts` is when the call
  was created. There is a ready-made `duration`.
- **Our labels:** `sbc_dir` and `sbc_trunk` come back under `variables`,
  as a list of one-key objects.
- **Fields to drop:** the entry also carries the Call-ID, both Contacts,
  the tags and the sockets.
- **Statistics:** these come back as `"group:name = value"` strings. A
  custom counter from the `statistics` module is in the `script:` group
  (`script:sbc:challenged_invites`).

**Failed calls overcount (F-6).** A phone call that succeeds after the
PBX's password challenge adds one to `dialog:failed_dialogs`, because the
challenged INVITE is a dialog that failed. A counter that the failure route
bumps on 401 and 407 for INVITE grows one for one with those failures. So
failed calls = `failed_dialogs` minus `script:sbc:challenged_invites`.

**Bans (F-7, F-8).** `htable.dump ipban` lists the addresses but not when
each ban ends. `htable.get` gives that per key, but the helper would have
to call it once per ban. Storing the ban's start time (`$Ts`) as the value
instead of `1` gives `"value": 1797959319` in the dump. That plus the ban
time is the end. `htable.stats` gives the number of bans (`all`).

**rtpproxy (F-9 to F-11).**
- **Status reply:** `I` answers in plain text with sessions created, active
  sessions, active streams and packet counters. In 3.1.1 it has no
  per-session lines, and `Ib` returns the same text.
- **Log level:** the plugin can't set it. The port's rc script appends
  `-d INFO` after `rtpproxy_flags`, and the last `-d` wins.
  `setup.sh` also rewrites `rtpproxy_flags` at each start.
- **Per-call lines:** at INFO, rtpproxy writes several lines per call
  (Call-ID, ports, packet counts when the session ends). That is the
  per-call history DES-SBC-0003 rules out (THR-SBC-0017).

**Syslog (F-12, F-13).**
- **Today:** OPNsense's general system log keeps only `notice` and above.
  So Kamailio's INFO lines, such as malformed requests dropped, are lost.
- **Our own filter:** per-service filters have no level limit. A filter
  named `f_local_sbc` sends lines to `/var/log/sbc/sbc_YYYYMMDD.log`, and
  the system log stops getting them.
- **Program name:** Kamailio's is the full path `/usr/local/sbin/kamailio`,
  and `program("kamailio")` still matches it.
- **Filtering rtpproxy:** `program("rtpproxy") and level(notice..emerg)`
  keeps its warnings and drops its per-call INFO lines. The dropped lines
  don't reach the system log either.
- **Log viewer:** OPNsense's reader (`queryLog.py --module core --filename sbc`)
  reads the file, so the page is `/ui/diagnostics/log/core/sbc`.

**Widget (F-14).** A plugin ships `www/js/widgets/Metadata/<Name>.xml`,
with root `<metadata>` and one element per widget holding `filename`,
optional `link`, `endpoints` and `translations`. The dashboard leaves out
any widget whose endpoints the user's ACL doesn't reach, and blanks a link
the user can't open. Widgets tick every 10 seconds by default
(`BaseWidget.tickTimeout`). This was read from code. A user with only the
read-only ACL is I-MON-4's job.

**An observation (F-15).** In the first batch, six bad-password calls from
one source counted only two authentication failures. Each later call counted
exactly one, and the ban fired at five. The first batch is unexplained.

## What changes

- **DES-SBC-0003:**
  - every [verify] item is marked confirmed or changed;
  - the helper hands its reply socket to `kamailio`;
  - rtpproxy's level is set in the syslog filter, not with `-d`;
  - failed calls leave out challenges;
  - ended calls (state 5) show as "ending";
  - the log viewer ACL patterns follow core's form.
- **DES-SBC-0001:**
  - 4.1.1: a ban stores its start time (`$Ts`);
  - section 7: the challenge counter, and the `statistics` module.
- **TM-SBC-0001:** THR-SBC-0018 names the reply socket's ownership.
  THR-SBC-0017 notes that rtpproxy's per-call INFO lines are filtered out.
- **Fixtures:** `tests/fixtures/live/` holds the recorded replies:
  - `dlg.list` with no calls, ringing, two calls, a call ending, and a
    phone call;
  - the statistics, `htable.stats` and a ban dump;
  - rtpproxy `I` with 0 and 2 calls.

  They contain only lab extensions, documentation addresses and the
  fictional number 15550100.

## Update 2026-12-22: the datagram transport can't carry a call list

While implementing #90, a test with a growing table showed that Kamailio
can't send a JSON-RPC reply bigger than about 8 KB over the Unix datagram
socket. The reply for 10 items (1 KB) arrived. For 100 items (about 10 KB)
and more, the helper timed out, and Kamailio logged `failed to send the
response ... err: 40 - Message too long`. FreeBSD caps a Unix datagram at
`net.local.dgram.maxdgram`, 8192 bytes by default. One `dlg.list` entry is
about 690 bytes, so that is about 11 calls (F-16). F-1 still holds, but the
transport doesn't fit the job.

The same test over jsonrpcs's **FIFO** transport (`transport 2`, FIFO
mode 0600, replies in `/var/run/kamailio`) returned every size
whole, up to 114 KB for 1,000 items, in 5 ms or less (F-17). Two details:
- jsonrpcs refuses a reply name with `-` or `.` ("Forbidden reply fifo
  filename"); `sbc_live_` plus hex digits works (F-18);
- a reader that opens the reply FIFO in blocking mode hangs when Kamailio
  refuses the name, so the helper opens it without blocking and keeps a
  deadline.

The recorded phone call also showed that the INVITE the PBX challenged is
listed for a few seconds as state 5, with `start_ts` 0 and no dialog
variables (F-19). The helper leaves such entries out: they are failed call
setups, not calls ending.

The FIFO is `root:kamailio` when root starts Kamailio with `-u`, as in the
spike, and `kamailio:kamailio` when the rc script starts it. With the
implementation installed by hand on the lab firewall, `configctl sbc live
calls` showed an outbound trunk call with its trunk's name, ringing then
answered, and a remote phone's call with the phone's address. `failed_calls`
stayed 0 although the phone's INVITE was challenged, and no reply FIFO was
left behind.

DES-SBC-0003 now uses the FIFO. The probe is
`deploy/lab/spikes/92/fifo_probe.py`. The lab was restored afterwards, and
the probe's files were removed.

## Update 2026-12-22: F-15 was the simulator

The toll-fraud spike (#97, RES-SBC-0007) reproduced F-15: six back-to-back
bad-password runs counted two failures. A capture on the LAN side showed
that in the uncounted runs the simulator never sent its INVITE with
credentials. It took a retransmitted copy of the first 401, still queued,
as the reply to the retry, and gave up. The SBC counted every failure that
reached it.

`carrier_sim.py` now matches replies by CSeq, and four back-to-back runs
count four failures. `tests/test_carrier_sim.py` has a regression test
(RES-SBC-0007 F-18). F-15 stays as recorded; F-20 below closes it.

## Machine-readable

```yaml
findings:
  - id: F-1
    claim: "jsonrpcs transport 4 opens only a Unix datagram socket (no FIFO, no HTTP); kamailio -c passes"
    result: confirmed
    affects: [DES-SBC-0003, THR-SBC-0018]
  - id: F-2
    claim: "A root client gets JSON-RPC replies on a reply socket in a root-only mkdtemp() directory"
    result: refuted
    note: "EACCES from Kamailio's workers (user kamailio); works when the 0700 directory and 0600 socket are chowned to kamailio"
    affects: [DES-SBC-0003, THR-SBC-0018]
  - id: F-3
    claim: "dlg.list reports state 2 while ringing, 4 when answered, 5 after BYE; start_ts 0 until answer; init_ts and duration present; dialog variables listed"
    result: confirmed
    affects: [FR-SBC-MON-0001]
  - id: F-4
    claim: "dlg.list states 1 (unconfirmed) and 3 (answered, not yet ACKed) appear in practice"
    result: untested
    reason: "Too short-lived to catch with 2-second sampling; the helper maps them from Kamailio's dialog state constants"
    affects: [FR-SBC-MON-0001]
  - id: F-5
    claim: "stats.get_statistics returns 'group:name = value' strings for core, dialog, shmem, sl and script groups"
    result: confirmed
    affects: [FR-SBC-MON-0002]
  - id: F-6
    claim: "dialog:failed_dialogs counts only calls that failed"
    result: refuted
    note: "Every INVITE challenged with 401/407 counts; a script counter in the failure route tracks them one for one"
    affects: [FR-SBC-MON-0002, DES-SBC-0003]
  - id: F-7
    claim: "htable.dump shows when each ban ends"
    result: refuted
    note: "No expiry in the dump; storing $Ts as the ban value gives the start time"
    affects: [DES-SBC-0003, DES-SBC-0001, FR-SBC-SEC-0006]
  - id: F-8
    claim: "htable.stats gives the number of items per table"
    result: confirmed
    affects: [FR-SBC-MON-0002]
  - id: F-9
    claim: "rtpproxy 3.1.1 answers 'cookie I' with sessions created, active sessions, active streams and packet counters"
    result: confirmed
    affects: [FR-SBC-MON-0002]
  - id: F-10
    claim: "rtpproxy's log level and facility can be set with -d in rtpproxy_flags"
    result: refuted
    note: "The port's rc script appends -d INFO after the flags and the last -d wins; setup.sh rewrites the flags at each start"
    affects: [DES-SBC-0003, FR-SBC-MON-0004]
  - id: F-11
    claim: "rtpproxy at INFO writes per-call lines (Call-ID, ports, packet counts)"
    result: new
    affects: [THR-SBC-0017, DES-SBC-0003]
  - id: F-12
    claim: "OPNsense's system log keeps only notice..emerg, while per-service local filters have no level limit"
    result: new
    affects: [FR-SBC-MON-0004]
  - id: F-13
    claim: "A local syslog-ng filter f_local_sbc with program('kamailio') moves Kamailio and rtpproxy lines to /var/log/sbc/, out of the system log, readable by the log viewer as core/sbc"
    result: confirmed
    affects: [FR-SBC-MON-0004, DES-SBC-0003]
  - id: F-14
    claim: "26.7 plugin widgets use Metadata/<Name>.xml with filename, link, endpoints and translations; widgets whose endpoints the user cannot reach are hidden"
    result: confirmed
    note: "Read from DashboardController and core widgets; not yet run with a read-only user (I-MON-4)"
    affects: [FR-SBC-MON-0003, FR-SBC-SEC-0010]
  - id: F-15
    claim: "Every bad-password INVITE from a WAN source counts one authentication failure"
    result: partial
    note: "Later runs counted one each and banned at five; an earlier batch of six counted two, unexplained"
    affects: [FR-SBC-SEC-0006]
  - id: F-16
    claim: "jsonrpcs over a Unix datagram socket carries a dlg.list reply for 100 calls on FreeBSD 15.1"
    result: refuted
    note: "Added 2026-12-22. Replies over net.local.dgram.maxdgram (8192 bytes) fail with EMSGSIZE; about 11 calls"
    affects: [DES-SBC-0003, FR-SBC-MON-0001]
  - id: F-17
    claim: "jsonrpcs over a FIFO returns replies of any size to a root reader, with the reply FIFO in /var/run/kamailio owned by kamailio"
    result: confirmed
    note: "Added 2026-12-22. Up to 114 KB (1,000 items) in 5 ms; nothing left behind"
    affects: [DES-SBC-0003, THR-SBC-0018]
  - id: F-18
    claim: "jsonrpcs accepts any file name as a reply FIFO"
    result: refuted
    note: "Added 2026-12-22. '-' and '.' are refused; letters, digits and '_' work"
    affects: [DES-SBC-0003]
  - id: F-19
    claim: "dlg.list lists only calls that were set up"
    result: refuted
    note: "Added 2026-12-22. A challenged INVITE's dialog shows for seconds as state 5 with start_ts 0 and no variables"
    affects: [FR-SBC-MON-0001, DES-SBC-0003]
  - id: F-20
    claim: "The F-15 undercount is in the SBC's authentication-failure counting"
    result: refuted
    note: "Added 2026-12-22 from RES-SBC-0007 F-18: the lab simulator never sent its retry with credentials; fixed in carrier_sim.py"
    affects: [FR-SBC-SEC-0006]
```
