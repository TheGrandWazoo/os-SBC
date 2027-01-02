---
id: RB-SBC-0005
title: "Send os-sbc alerts by email or to a remote syslog server"
kind: runbook
status: draft
date: 2026-12-22
owners: [Kevin Adams]
related: [DES-SBC-0004, DES-SBC-0003, RES-SBC-0007, FR-SBC-SEC-0013, THR-SBC-0030]
---

# RB-SBC-0005: Send os-sbc alerts by email or to a remote syslog server

> **In short:** os-sbc writes its toll-fraud and attack alerts as log lines
> starting `os-sbc ALERT`. It doesn't send email itself. This runbook makes
> OPNsense's own Monit email you when such a line appears, or sends the
> alert lines to a remote syslog server, or both. Set it up once per
> firewall. On an HA pair, set it up on both nodes.

## Before you start

- os-sbc 1.0.0-alpha.2 or later, enabled.
- For email: an SMTP server the firewall can reach, and the address to
  send to.
- For remote syslog: the server's address, port and transport.
- What the alerts are (DES-SBC-0004 section 7):

| Kind | When |
|---|---|
| `destination-denied` | an outbound call or MESSAGE to a number the trunk's policy refuses |
| `limit-concurrent`, `limit-hourly` | an outbound call refused by a trunk's limit |
| `outbound-warning` | a trunk passes its warning level (default 80% of a limit) |
| `refer-refused`, `redirect-refused` | the PBX tried to have the carrier place a call (transfer or redirect) |
| `ban-burst` | 5 or more addresses banned within 10 minutes (setting) |
| `auth-burst` | 20 or more wrong passwords within 10 minutes from all addresses together (setting) |
| `kill-switch` | the outbound kill switch was turned on or off, or a call was refused while it is on (1.0.0-beta.1, #102) |
| `after-hours` | an outbound call outside a trunk's business hours, refused or let through (1.0.0-beta.1, #102) |
| `trunk-down`, `trunk-up` | a trunk with **Probe** on stopped answering the SBC's OPTIONS pings (by default 3 in a row), or answers again. Keyed by the trunk's address and port (1.0.0, #188) |
| `emergency-call` | the PBX called an emergency number (911, 933, also as 1911 or +1911). One line for every call, not one per 5 minutes (1.0.0-beta.1, #150; turn off with **Alert on every emergency call**) |

  Each kind sends at most one `ALERT` line per trunk every 5 minutes,
  except `emergency-call`, which alerts for each call.
  Repeats are still logged, without the word `ALERT`, so one attack sends
  one email, not hundreds.

## Steps

### Email through Monit

1. **Services > Monit > Settings > General Settings**: tick **Enable
   Monit**, and fill in the mail server (**Mail Server Address**, port,
   user name, password and TLS as your server needs). Leave the polling
   interval at 120 seconds or lower. Click **Save**.
2. **Alert Settings**: add an alert with your address as **Recipient**,
   leave **Events** empty (all events) and tick **Enabled**. Save.
3. **Service Tests Settings**: add a test:
   - **Name**: `os-sbc alert`
   - **Condition**: `content = "os-sbc ALERT"` (Monit then knows this is a
     file content test)
   - **Action**: Alert

   Save.
4. **Service Settings**: add a service:
   - **Name**: `sbc_alerts`
   - **Type**: File
   - **Path**: `/var/log/sbc/latest.log`
   - **Tests**: `os-sbc alert`

   Save, then **Apply**.
5. **Check it.** Under **Services > Monit > Status** the service
   `sbc_alerts` shows as OK. To see an alert arrive, let the PBX call a
   denied number, such as a Caribbean number with the defaults, which gets
   403 and logs a `destination-denied` alert. Use a test trunk or the lab,
   never a real carrier for numbers you don't want to pay for.

### Remote syslog

1. **System > Settings > Logging > Remote**: add a destination.
2. **Applications**: choose **sbc (kamailio)**, and from 1.0.0-beta.1 on
   also **sbc (os-sbc)**, which carries the kill switch's on and off
   alerts (#102). os-sbc offers sbc (kamailio) from 1.0.0-alpha.2 on
   (RES-SBC-0007 F-13).
3. **Levels**: choose **alert** to send only the alert lines (and the
   `os-sbc: banned ...` lines, also at level alert). Leave **Levels** empty
   to send everything Kamailio logs.
4. Fill in **Transport**, **Hostname** and **Port** for your server. Save
   and **Apply**.

## If something goes wrong

- **No email.** On **Services > Monit > Status**, `sbc_alerts` must exist
  and be OK. Check the mail settings with another Monit alert, such as a
  test on a file you create. **Services > SBC > Log File**, searched for
  `ALERT`, shows whether os-sbc logged an alert at all.
- **The email comes late, around midnight.** OPNsense points
  `/var/log/sbc/latest.log` at the new day's file only when its hourly log
  job runs, at one minute past the hour. An alert early in a new day can
  reach Monit up to about an hour late. It is never lost, and the SBC log
  shows it at once (RES-SBC-0007 F-11, F-12). Remote syslog has no such
  delay.
- **"sbc" is missing from the Applications list.** The installed os-sbc is
  older than 1.0.0-alpha.2. Update it.
- **Too many emails.** Monit sends one per check cycle for all new alert
  lines, and os-sbc sends one alert per kind and trunk every 5 minutes. If
  that is still too many, raise the warning level or the burst settings
  rather than turning Monit off.

## Afterwards

- Note in your own records who gets the alerts. A `destination-denied` or
  `limit-*` alert usually means a stolen phone account or PBX password:
  check the PBX and the caller named in the alert's `from` field at once.
- Your carrier's fraud desk will want the numbers in the alerts.
