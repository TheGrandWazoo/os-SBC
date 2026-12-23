---
id: RES-SBC-0008
title: "Time-of-day outbound policy checked in the lab: tmrec rules, time zones, bad input, cost"
kind: research
status: concluded
date: 2026-12-23
owners: [Kevin Adams]
issue: 112
informs: [DES-SBC-0004]
environment: {opnsense: 26.7.11p3, freebsd: 15.1-RELEASE-p8, os-sbc: 1.0.0_150, kamailio: 6.1.3, kamailio_local: "6.0.1 (Debian, for the time-zone matrix)"}
artifacts: "deploy/lab/spikes/112/"
related: [DES-SBC-0004, FR-SBC-SEC-0015, THR-SBC-0026, THR-SBC-0015]
---

# RES-SBC-0008: Time-of-day outbound policy checked in the lab

> **In short:** We checked DES-SBC-0004 section 9 on the lab firewall and
> on a local Kamailio (#112). `tmrec_match()` fits: it expresses business
> hours exactly, down to the minute, follows the firewall's time zone
> across daylight saving, and costs about 12 µs a call. Four things shape
> the build:
> - a window can't cross midnight;
> - the rule's start date must lie in the past;
> - some malformed rules match everything, so only validated values may
>   reach the config;
> - a running Kamailio keeps the time zone it started with, so changing
>   the firewall's time zone needs an SBC restart.
>
> `time_period_match()` is not a fit: garbage matches everything, and it
> can't express 08:30.

## Question

DES-SBC-0004 section 9 marks one [verify] item: can `tmrec` decide
whether an outbound call falls inside a trunk's business hours? Spike
#112 broke that into six questions:
1. Is `tmrec` in our build?
2. Which rule expresses business hours?
3. Whose clock does it use, and does it follow daylight saving and a time
   zone change?
4. What do malformed rules do?
5. What does a match cost?
6. Where does the check go?

## Method

- **Spike config:** `deploy/lab/spikes/112/kamailio-spike112.cfg` is a
  Kamailio config on its own, not the plugin's. It answers OPTIONS with
  200 "match" or 404 "nomatch". The rule comes from an `X-Rule` header
  (`tmrec_match`) or an `X-Period` header (`time_period_match`), and the
  time from `X-T` (Unix time). The reply also says how this Kamailio's
  local zone reads that time. An `X-Bench: N` header runs N matches and
  reports the microseconds taken.
- **Probe:** `tod_probe.py` sends the cases in `cases-utc.tsv` and
  `cases-newyork.tsv` and flags any verdict that differs from the
  expectation.
- **Where it ran:**
  - locally, on Debian's Kamailio 6.0.1, as two instances: one with
    `TZ=UTC`, one with `TZ=America/New_York`;
  - on the lab firewall (Kamailio 6.1.3, FreeBSD 15.1), on
    127.0.0.1:5099 next to the running SBC.
- **Time-zone change:** `tz.sh` copied a zoneinfo file over
  `/etc/localtime`, as OPNsense's `system.inc` does when the time zone is
  changed. It probed the running Kamailio, restarted it, probed again,
  then restored `/etc/localtime`.
- **Cost:** `bench.py` ran 1,000 and 100,000 matches on the lab firewall
  (Xeon D-1518).

The rule below means "Monday to Friday, 08:00 to 18:00":
`20200106T080000|PT10H|weekly|||MO,TU,WE,TH,FR`. 2020-01-06 is a Monday.

## Findings

- **F-1, module:** `tmrec.so` is in the lab's Kamailio 6.1.3 and in
  Debian's 6.0.1. It loads on its own and needs no other module. It is not
  yet on the build's required list in `deps/build.conf`.
- **F-2, business hours:** the weekday rule matches Monday to Friday from
  08:00. The start is included and the end is not:
  - 07:59 → no match;
  - 08:00 and 17:59 → match;
  - 18:00 → no match;
  - Saturday and Sunday → no match.

  Minutes work: `083000` with `PT8H45M` matches from 08:30 up to, but not
  including, 17:15. `daily` with `byday` gives the same result as
  `weekly`, and a start date on a Sunday doesn't matter.
- **F-3, midnight:** a window that runs past midnight stops at midnight.
  Monday 22:00 for 8 hours matches Monday 23:00, but not Tuesday 05:00. A
  whole day is `000000` with `PT24H`: it matches 23:59 but not 00:00 the
  next day.
- **F-4, start date:** a start date in the future never matches, so the
  rendered rule must use a fixed date in the past (2020-01-06).
- **F-5, `Z` suffix:** a start date ending in `Z` (UTC) never matches, and
  nothing is logged. Rules are in local time only.
- **F-6, malformed rules:** results differ by error, and some fail open.
  | Rule | Result |
  |---|---|
  | `garbage` | no match |
  | duration `10h` (not `PT10H`) | no match |
  | `|||||` (empty fields) | **match** |
  | day `XX` | **match**: the bad day is ignored, so the rule covers every day |
- **F-7, `time_period_match`:**
  - `wd {mon-fri} hr {8-17}` matches 08:00 to 17:59;
  - `min {30-59}` means minutes 30 to 59 of every hour, so it can't say
    "from 08:30";
  - `zz {x}` (garbage) **matches**.
- **F-8, time zone and daylight saving:** the match uses the Kamailio
  process's local time zone, with daylight saving.
  - With `TZ=America/New_York`, the weekday rule matches 13:00 to 22:59
    UTC in winter (EST) and 12:00 to 21:59 UTC in summer (EDT), including
    the first Monday after the March change.
  - On the firewall, Kamailio runs with no `TZ` variable, so it reads
    `/etc/localtime`. That is OPNsense's time zone setting, set under
    System > Settings > General.
- **F-9, time zone change:** after `/etc/localtime` changed from UTC to
  New York, the running Kamailio still read every time as UTC; all 4
  boundary cases came out wrong. After a restart it read New York time,
  with no `TZ` variable needed.
- **F-10, cost:** a match costs about 12 µs on the lab firewall:
  - 1,000 matches took 11.7 ms;
  - 100,000 matches took 1.22 s and 1.31 s.

  That includes Kamailio's script loop, so the match itself costs less.
  With one match per outbound INVITE, at 60 calls an hour by default, the
  cost doesn't matter.
- **F-11, side finding:** Kamailio caps a `while` loop at 100 rounds
  (`max_while_loops`). The plugin's 12-bucket loop in `FRAUD_LIMITS` stays
  well under the cap.

## What changes

- **Build:** add `tmrec` to `KAMAILIO_MODULES` in `deps/build.conf`, so a
  build that drops it fails.
- **Rendering:** each window becomes
  `20200106T<HHMM>00|PT<h>H<m>M|weekly|||<days>`. The days come from a
  fixed list (MO to SU), and the times are checked as `HH:MM` with the end
  later than the start (F-3, F-4, F-5).
  - A window that passes midnight is refused in validation. It could
    instead be rendered as two rules, if a site needs night hours.
  - Invalid values never reach the config, because some malformed rules
    fail open (F-6). The template checks them again, like the other
    toll-fraud values (THR-SBC-0015). A hostile-value fixture proves it.
- **Function:** use `tmrec_match`, not `time_period_match` (F-7).
- **Time zone:**
  - The settings page should show which time zone the hours are in: the
    firewall's own (F-8).
  - Changing the time zone needs an SBC restart (F-9). Until #111 brings a
    restart-needed notice or a restart once calls end, the setting's help
    text and the README must say so.
  - Optional: the live view could compare Kamailio's start time with
    `/etc/localtime`'s change time and warn.
- **Check placement:** in `FRAUD_POLICY`, after the kill switch and the
  emergency numbers, as DES-SBC-0004 places it. Then:
  - `alert`: the call passes, and an `os-sbc ALERT after-hours` line is
    logged once per trunk every 5 minutes;
  - `refuse`: 403 "Outside business hours", counted as refused.

  The spike didn't run this in the plugin's config; the build's CI test
  will.
- **For Kevin to decide in design:**
  - Is one window per trunk enough? A split day (closed at lunch) needs
    two. **Decided 2026-12-23: one window, set per trunk** (DES-SBC-0004
    section 9).
  - Should holidays be in 1.0? `tmrec` can express fixed dates, but
    entering them is UI work.

## Machine-readable

```yaml
findings:
  - id: F-1
    claim: "tmrec is available in the lab's Kamailio 6.1.3 build"
    result: confirmed
    note: "not yet listed in deps/build.conf KAMAILIO_MODULES"
    affects: [DES-SBC-0004]
  - id: F-2
    claim: "A weekly rule with byday MO-FR, start HHMM and duration PTnHnM matches business hours to the minute, start included, end excluded"
    result: confirmed
    affects: [FR-SBC-SEC-0015, DES-SBC-0004]
  - id: F-3
    claim: "A window that crosses midnight matches into the next day"
    result: refuted
    note: "matching stops at midnight; PT24H from 000000 covers a whole day"
    affects: [DES-SBC-0004]
  - id: F-4
    claim: "A start date in the future still matches recurring windows"
    result: refuted
    note: "render a fixed past start date, 20200106 (a Monday)"
    affects: [DES-SBC-0004]
  - id: F-5
    claim: "A start date with a Z suffix is read as UTC"
    result: refuted
    note: "never matches, nothing logged; rules are local time only"
    affects: [DES-SBC-0004]
  - id: F-6
    claim: "Malformed tmrec rules never match"
    result: refuted
    note: "empty fields and an unknown day code match everything; garbage and a bad duration match nothing"
    affects: [DES-SBC-0004, THR-SBC-0015, THR-SBC-0026]
  - id: F-7
    claim: "time_period_match is a safe alternative"
    result: refuted
    note: "garbage matches everything, and it cannot express a start at 08:30"
    affects: [DES-SBC-0004]
  - id: F-8
    claim: "tmrec uses the process's local time zone, with daylight saving; on OPNsense that is /etc/localtime"
    result: confirmed
    affects: [DES-SBC-0004, FR-SBC-SEC-0015]
  - id: F-9
    claim: "A running Kamailio follows a change of /etc/localtime"
    result: refuted
    note: "keeps the zone it started with until restarted (FreeBSD 15.1)"
    affects: [DES-SBC-0004]
  - id: F-10
    claim: "A match per outbound INVITE is cheap"
    result: confirmed
    note: "about 12 us per match on a Xeon D-1518, script loop included"
    affects: [DES-SBC-0004]
  - id: F-11
    claim: "Kamailio script while loops are capped"
    result: confirmed
    note: "max_while_loops defaults to 100; FRAUD_LIMITS loops 12 times"
    affects: [DES-SBC-0004]
rule_form: "20200106T<HHMM>00|PT<h>H<m>M|weekly|||<MO,TU,...>"
```
