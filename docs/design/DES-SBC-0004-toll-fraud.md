---
id: DES-SBC-0004
title: "Toll-fraud controls: outbound limits, destination policy, alerts and the kill switch"
kind: design
status: draft
date: 2026-12-22
owners: [Kevin Adams]
delivers: [FR-SBC-SEC-0011, FR-SBC-SEC-0012, FR-SBC-SEC-0013, FR-SBC-SEC-0014, FR-SBC-SEC-0015, FR-SBC-SEC-0016, FR-SBC-SEC-0008]
related: [DES-SBC-0001, DES-SBC-0003, ARC-SBC-0001, TM-SBC-0001, TST-SBC-0001, PRD-SBC-0001, RES-SBC-0007, RES-SBC-0008, RES-SBC-0011]
---

# DES-SBC-0004: Toll-fraud controls

> **In short:** Every call the PBX sends to a carrier passes one Kamailio
> route, `TRUNK_OUT`, and that is where the SBC checks it (#49). In order:
> emergency numbers always pass; the kill switch blocks everything else;
> the dialled number must be a plain number; the trunk's destination policy
> must allow it; and the trunk's concurrent and hourly limits must have room.
> International and premium-rate numbers are refused until the admin allows
> them. The carrier is also stopped from placing calls on the SBC's behalf
> (REFER and redirects). Every refusal is logged, and alerts go out as
> syslog lines that OPNsense's Monit or remote syslog can pass on. We use
> Kamailio's own modules (`dialog` profiles, `htable`, `mtree`), not code of
> our own. The lab confirmed the design on 2026-12-22 (#97, RES-SBC-0007),
> with changes to the number rules, the policy files and alert delivery.
> Sections 1 to 5, 7 and 8 were built in alpha.2 (#49). The kill switch
> (section 6) and the time-of-day policy (section 9) were built in beta.1
> (#102). Section 11, a limit on calls at once from one internet address,
> was added in beta.1 (#106). Where
> the build differs from the first plan, the section says so under
> **As built**.

Related reading: [DES-SBC-0001](DES-SBC-0001-kamailio-routing.md) (routing),
[DES-SBC-0003](DES-SBC-0003-monitoring.md) (live view and logs),
[threat model](../security/threat-model.md) (THR-SBC-0026, 0028 to 0030).

## Principles

1. **The SBC is the last check before the carrier.** The PBX's own controls
   come first, but a compromised PBX or phone account must still hit the
   SBC's limits (THR-SBC-0026).
2. **Fail closed.** A number the policy doesn't recognise is refused. So is
   anything that isn't a plain number: letters, `*`, `#`, `%` escapes, a
   `tel:` URI. Being too strict costs a support call; being too loose costs
   a phone bill.
3. **Emergency calls are never refused.** Emergency numbers match exactly,
   never by prefix, so `911` passes and `9115551234` does not. Under the
   North American plan, `1` or `+1` in front is the same call, so `1911`
   and `+1911` pass too (#150, RES-SBC-0011 F-13). They skip the kill switch
   and the limits.
4. **Use what is already there.** Kamailio's `dialog`, `htable` and `mtree`
   modules do the counting and matching, and OPNsense's Monit and remote
   syslog deliver the alerts. We write configuration, not a notifier.
5. **Alerts must not become a weapon.** One alert per kind and trunk every
   five minutes; repeats are logged but don't send another email.

## 1. Where the checks run

All outbound trunk traffic goes through `route[TRUNK_OUT]` (DES-SBC-0001
section 4.5), which today only labels the dialog. The checks go there,
before `route(DLG_START)`, so a refused call never becomes a dialog.

```mermaid
flowchart TD
    A[INVITE from the PBX to a trunk] --> E{emergency number?<br/>911, 1911, +1911}
    E -->|yes| AL[alert: emergency-call<br/>unless turned off]
    AL --> OK[pass: no kill switch,<br/>no limits]
    E -->|no| K{kill switch on?}
    K -->|yes| R1[403 Outbound calls blocked]
    K -->|no| N{plain number?}
    N -->|no| R2[403 Destination not allowed]
    N -->|yes| P{destination policy<br/>allows it?}
    P -->|no| R2
    P -->|yes| C{concurrent calls<br/>on this trunk below limit?}
    C -->|no| R3[503 Outbound call limit reached]
    C -->|yes| H{new calls in the last hour<br/>below limit?}
    H -->|no| R3
    H -->|yes| G[count it, check the warning level,<br/>DLG_START, MEDIA, RELAY]
```

- The checks apply to **INVITE** and **MESSAGE**. A MESSAGE to a carrier can
  be an SMS, and premium SMS short codes are a known fraud. Only INVITE
  counts towards the limits. OPTIONS keepalives pass unchecked.
- Policy refusals get **403**, so the PBX doesn't retry. Limit refusals get
  **503**, so a PBX with a second route can try it, and that route is
  checked too.
- The reason phrase goes to the PBX only (LAN side). It never reaches the
  carrier.

## 2. The dialled number

The number is the Request-URI user part (`$rU`). Carriers route on the
Request-URI, not on To (RFC 3261 8.1.1.1). Flowroute's specification
confirms it; it doesn't say whether To is ever read (RES-SBC-0007 F-15).

1. **Scheme:** the Request-URI must be `sip:` or `sips:`. A `tel:` URI is
   refused. **As built:** a `tel:` URI has no host to match a trunk, so it
   gets 404 "No trunk for this destination" before the checks run (lab,
   2026-12-22). `TRUNK_OUT` still refuses any other scheme with 403.
2. **Emergency check** on the user part as sent, after removing the visual
   separators `-`, `.`, `(`, `)` and spaces (RFC 3966). It must exactly
   match an entry in **Emergency numbers**: a general setting, default
   `911, 933` (933 is the US test number). Under the North American plan,
   the entry with `1` or `+1` in front matches too: some PBXs send every
   call as 1 + number or in E.164, and a refused 911 call is the one
   failure the SBC must never cause (Kari's Law, 47 CFR 9.16; #150). Nothing
   may follow the number: `19115551234` is not an emergency call. The
   **other** plan keeps the exact match only, since `1` means nothing
   special outside North America.
   - **Alert:** each emergency INVITE logs `os-sbc ALERT emergency-call`
     (section 7), so the alert email tells someone on site that help was
     called. That helps the PBX with Kari's Law notification; the PBX stays
     responsible for it. The setting **Alert on every emergency call** is on
     by default. The alert is keyed on the Call-ID, so each call alerts once
     and retransmissions don't repeat it.
   - **Location:** the PBX's location (a `Geolocation` header, a PIDF-LO
     body) reaches the carrier unchanged. Topology hiding rewrites only
     `s=` lines of a body (DES-SBC-0001 4.7). Dispatchable location
     (RAY BAUM'S Act, 47 CFR 9.16(b)(3)) is the PBX's and the carrier's job,
     not the SBC's.
3. **Plain number:** after removing the separators, the user part must
   match `^\+?[0-9]{1,15}$` (E.164 allows at most 15 digits). Anything else
   is refused, including `*67` and `#31#` caller-ID prefixes: they would let
   `*6701144...` slip past a prefix rule. The PBX should send caller-ID
   privacy as a Privacy header instead.
   **As built:** `011` followed by up to 15 digits is also a plain number,
   because E.164's 15 digits don't count the `011`.
4. **Normalise** to E.164 with a leading `+`, according to the **Numbering
   plan** setting:

| Numbering plan | As dialled | Becomes |
|---|---|---|
| North American (NANP), the default | `NXXNXXXXXX` (10 digits) | `+1NXXNXXXXXX` |
| | `1NXXNXXXXXX` | `+1NXXNXXXXXX` |
| | `011` + number | `+` + number |
| | 11 to 15 digits not starting with `1` (country code and number, the form Flowroute expects) | `+` + number |
| | `+` + number | unchanged |
| | 3 digits (`N11`), `0`, `00`, `01…` other than 011 | unchanged; class "service" (section 3) |
| Other | anything | separators removed only; no classes, allow-list only (section 3) |

The normalised number is used only for checking. The Request-URI goes to
the carrier exactly as the PBX sent it, because carriers want different
formats. Flowroute, for example, wants `1NPANXXXXXX` and international
numbers as country code and number, with neither `+` nor `011`
(RES-SBC-0007 F-16).

A bare number of 11 to 15 digits is not otherwise valid in NANP dialling,
so reading it as international is unambiguous. Without this rule, every
allowed international call to such a carrier would be "unknown" and
refused.

## 3. Destination policy (FR-SBC-SEC-0012)

### Classes (NANP plan)

The numbering plan sorts each normalised number into one class:

| Class | Numbers | Default |
|---|---|---|
| domestic | `+1NXXNXXXXXX` in the US, Canada and the US territories | allowed |
| toll-free | `+1800`, `+1833`, `+1844`, `+1855`, `+1866`, `+1877`, `+1888` | allowed |
| international | `+` followed by anything but `1`, and the NANP area codes billed as international: the Caribbean and Bermuda (`+1242`, `+1246`, `+1264`, `+1268`, `+1284`, `+1345`, `+1441`, `+1473`, `+1649`, `+1658`, `+1664`, `+1721`, `+1758`, `+1767`, `+1784`, `+1809`, `+1829`, `+1849`, `+1868`, `+1869`, `+1876`) | **refused** |
| premium | `+1900`; any `+1NXX976XXXX`; `+1500` and the other personal-number codes; `+1700` | **refused** |
| service | `N11` except 911, operator `0` and `00`, any other short number | **refused** |
| unknown | anything else, such as `+1` with a bad area code or too few digits | **refused** |

- The Caribbean codes are the "one-ring" scam numbers: they look like US
  numbers but bill as international. The list ships as a data file in the
  package, with its NANPA source and date. **[verify]** the list against
  NANPA's current assignments when it is built, and recheck it at every
  release (RB-SBC-0001).
- `976` is an exchange code, not an area code, so a prefix tree can't catch
  it; a regular expression checks it.
- The **Other** plan has no classes. Only the trunk's **allowed prefixes**
  pass; everything else is refused. This is how os-SBC works for any
  country without us maintaining world numbering data.

### Per-trunk settings

| Setting | Default | Meaning |
|---|---|---|
| Allow international | off | the international class passes |
| Allow premium rate | off | the premium class passes |
| Allowed prefixes | empty | E.164 prefixes that pass, such as `+44` or `711` |
| Denied prefixes | empty | E.164 prefixes that are refused, such as `+1876` or a single number |

**Precedence:**
1. The longest matching prefix from either list wins.
2. The same prefix may not be in both lists (the GUI refuses it).
3. With no list match, the class decides.
4. Unknown is always refused.

Example: allow international, deny `+53`, `+252` and `+882` to block a few
high-risk countries and satellite ranges.

### How it is matched

| Option | Verdict |
|---|---|
| `mtree` with a `db_text` file per numbering plan and per trunk | **Chosen.** Longest-prefix match is what this module does. The trees are files rendered by the template from `config.xml`, read-only to Kamailio: configuration, not stored state. `mtree.reload` can reload them without a restart. Needs `mtree` and `db_text` added to `KAMAILIO_MODULES` in `deps/build.conf`; both are already in the lab build. |
| `secfilter` | **Rejected.** Its destination lists are global, not per trunk, and it has no allow-over-deny precedence. |
| `dialplan` | **Rejected.** Not in our build (needs PCRE), and it rewrites by regex rather than matching prefixes. |
| Regular expressions rendered into `kamailio.cfg` | **Fallback** if `mtree` fails the spike. Prefixes are digits only, so rendering them is safe, but long lists make slow and unreadable config. |

- Each tree's values are `allow` or `deny` for the per-trunk lists, and a
  class name for the plan tree.
- **Confirmed in the lab** (RES-SBC-0007 F-1 to F-7):
  - `char_list` is `0123456789+`, and `mt_match` mode 0 returns the longest
    match;
  - the `db_text` columns must be `id(int,auto) tprefix(string)
    tvalue(string)`. `str` makes `mtree` refuse to start;
  - the files sit in a directory under `/usr/local/etc/kamailio/` that the
    `kamailio` user can read, with a `version` table beside them;
  - `db_text` runs in `db_mode` 1, so `mtree.reload` picks up a changed
    file.
- **Errors show only at start-up.** `kamailio -c` doesn't load the tables,
  and `mtree.reload` answers `Ok` even for a broken or missing file. A
  missing file stops Kamailio starting, which fails closed. So:
  - the template renders only lines it has validated;
  - T-FRAUD-2 parses every rendered file;
  - Apply restarts Kamailio rather than relying on a reload, so a bad file
    shows as a failed start in the UI instead of being skipped
    silently.
- **As built:** a configd template writes exactly one file, so there is not
  a file per trunk. `sbc-policy/` holds three files, each from its own
  template:
  - `plan`: the numbering plan's classes, with the NANP data and its
    sources in the template's comment (checked against NANPA 2026-12-22);
  - `trunks`: every trunk's allowed and denied prefixes in one tree. Each
    key is the trunk's three-digit number in `kamailio.cfg` followed by the
    prefix, such as `002+44`. A lookup of `002` + the number finds only
    trunk 2's entries, and the longest one wins;
  - `version`: the `db_text` version table.

  `tests/check_policy.py` parses every rendered file in CI (T-FRAUD-2). A
  prefix in both lists is written as deny only.
- **As built, found in the lab:** configd writes new files `root:wheel`
  0640 in a 0750 directory, which the `kamailio` user can't read, so
  Kamailio refused to start. `setup.sh` runs as root before every start, and
  it now gives the directory and files the `kamailio` group, still unreadable
  to anyone else. CI copies the files with configd's modes, to check this.

## 4. Limits (FR-SBC-SEC-0011)

Per-trunk settings:

| Setting | Default | Range |
|---|---|---|
| Concurrent outbound calls | 10 | 1 to 1000 |
| New outbound calls per hour | 60 | 1 to 10000 |
| Warn at (percent of either limit) | 80 | 10 to 100 |

- **Concurrent:** a `dialog` profile with a value, `trunk_out` keyed by the
  trunk's UUID. `get_profile_size()` before `set_dlg_profile()`. Ringing
  calls count. Confirmed: the call counts from `set_dlg_profile()` in the
  request route, and leaves the profile after a BYE, CANCEL, 4xx or timeout
  (RES-SBC-0007 F-8).
- **Per hour:** a sliding window of twelve 5-minute buckets in an `htable`
  (`fraud`, autoexpire 65 minutes). The key is
  `out:<trunk uuid>:<$Ts / 300>`, and the sum of the last twelve buckets is
  the count. A fixed clock hour would let twice the limit through across the
  hour boundary.
- **Why not `pipelimit` or `ratelimit`:** they measure requests per short
  timer interval for overload protection, and one interval applies to every
  pipe. An hourly budget per trunk doesn't fit.
- Two INVITEs arriving at the same moment can both pass the last free slot.
  An overshoot of one call is accepted.
- **As built:**
  - when the carrier challenges the PBX's INVITE (401 or 407), the failure
    route takes the call off its hourly bucket again. The PBX's retry with
    credentials is the same call and counts once;
  - an emergency call joins the concurrent profile, so the live view counts
    it, but it is never refused and doesn't count towards the hourly limit.
- **Upgrades:** existing trunks get the defaults. A site running more than
  10 concurrent outbound calls must raise the limit after upgrading. This
  goes in the release notes and the README.
- **HA:** counters live in each node's memory and start from zero after a
  failover. That is accepted for 1.0; DMQ could share them (beta.1 HA).

## 5. Calls the carrier places for us (FR-SBC-SEC-0016)

The policy above only sees calls the PBX sends. A carrier can also be asked
to place a call itself (THR-SBC-0028):

- **REFER towards a trunk** (a blind transfer handed to the carrier): the
  carrier dials the Refer-To number and bills us. The SBC refuses any REFER
  from the PBX whose next hop is a trunk with **403**, so the PBX falls back
  to transferring the call itself. That second call then goes through the
  policy. A REFER from the carrier to the PBX is unaffected.
- **3xx redirect to a carrier's INVITE** (call forwarding by redirect): some
  carriers follow it and place the call. The failure route replaces a 3xx
  from the PBX on a `trunk-in` call with **480**. FreePBX forwards calls by
  placing a new outbound call, which goes through the policy.
- **Confirmed** (RES-SBC-0007 F-9, F-10):
  - the carrier gets only the 480, without the redirect's Contact;
  - a REFER from the PBX has the trunk's address as its next hop after
    `loose_route()`, so the check is `$nh(d)` against the trunk addresses;
  - refusing the REFER keeps the call up;
  - Flowroute doesn't support REFER anyway (F-17), but other carriers
    may.
- **As built:** a REFER from the PBX is refused when its dialog is a
  carrier call (`$dlg_var(sbc_dir)` is `trunk-in` or `trunk-out`), or when
  its next hop is a trunk's address or inside a trunk's inbound networks.
  A carrier's Contact is often not the trunk's own address, so the dialog
  check catches what the address check would miss.

## 6. Kill switch (FR-SBC-SEC-0014, beta.1)

- **What it does:** blocks every outbound trunk INVITE and MESSAGE except
  emergency numbers. Calls already up are left alone; ending them is a
  separate button (open item 3).
- **Where it lives:** a general setting, **Block outbound calls**, saved in
  `config.xml`, so it survives a reboot and syncs to the HA peer.
- **How it acts at once:** Kamailio reads an `htable` flag
  (`sbcctl=>outbound_block`), seeded from the setting at start. The
  settings page and the live calls page have a button that saves the setting
  and sets the flag through configd and JSON-RPC (`htable.seti`) without a
  restart.
- **Who can use it:** the configd action takes only `on` or `off`. It is
  under the full `Services: SBC` ACL, not the read-only one.
- **Logging:** turning it on or off logs an alert, and OPNsense's audit log
  records who did it.
- **As built** (#102):
  - **Setting:** `general.outbound_block` (model 1.5.0, off). It is not on
    the settings form: only `POST /api/sbc/settings/outbound_block` with
    `state=on|off` changes it, so every change is applied at once and
    logged. The endpoint saves the setting (audit message "SBC outbound
    kill switch turned on"), then runs configd `sbc outbound on|off`.
  - **Runtime:** `outbound.py` sets `sbcctl=>outbound_block` with
    `htable.seti` and reads it back with `htable.get`. The value goes as a
    number: jsonrpcs stores the text `"1"` as 0 (found on Kamailio 6.0).
    Kamailio seeds the flag from the setting in
    `event_route[htable:mod-init]`. If Kamailio is not running, the setting
    is saved and takes effect when it starts; the page says so.
  - **Check:** in `FRAUD_POLICY`, right after the emergency numbers, so a
    MESSAGE is blocked too. A refusal gets 403 "Outbound calls blocked" and
    counts as refused in the live view.
  - **Alerts:** `outbound.py` logs `os-sbc ALERT kill-switch: on, ...` or
    `off, ...` under the syslog program `os-sbc` (facility local0), which
    the SBC log filter and `sbc_syslog()` now include. Calls refused while
    the switch is on also raise `kill-switch`, once per trunk every 5
    minutes (`trunk <address>, INVITE refused while outbound calls are
    blocked, from <caller>`): calls that keep trying can be the attack
    going on. These lines carry no number, as it isn't checked yet.
  - **Buttons:** the settings page and the live calls page share
    `killswitch.volt`: a red banner while the switch is on, and a
    **Block outbound calls** / **Allow outbound calls** button with a
    confirmation. The live page shows the button only to users whose ACL
    reaches the endpoint; the read-only ACL doesn't. The state shown is
    Kamailio's, from `outbound_block` in `/api/sbc/live/trunks`.
  - **HA:** the setting is in `config.xml`; the runtime flag is per node.
    Until HA sync (#108), set it on each node.

## 7. Alerts (FR-SBC-SEC-0013)

Alerts are syslog lines in one fixed form, logged at `L_ALERT`, in the SBC
log (DES-SBC-0003 section 8):

```
os-sbc ALERT <kind>: <details>
```

| Kind | When | Details |
|---|---|---|
| `destination-denied` | policy refusal | trunk address, normalised number, class, PBX caller (From user) |
| `limit-concurrent`, `limit-hourly` | limit refusal | trunk address, count, limit |
| `limit-source` | a call refused by the per-source limit (section 11, #106) | source address, calls, limit |
| `outbound-warning` | a trunk passes its warning level for concurrent or hourly calls (the "outbound spike") | trunk address, count, limit |
| `refer-refused`, `redirect-refused` | section 5 | trunk address, the Refer-To or Contact user part |
| `ban-burst` | 5 or more bans in 10 minutes (setting) | count |
| `auth-burst` | 20 or more authentication failures in 10 minutes from all sources together (setting): a spread-out guessing attack that stays under each source's ban limit | count, distinct sources |
| `kill-switch` | turned on or off; a call refused while it is on (as built, #102) | on/off; or trunk address, method, PBX caller |
| `after-hours` | a call outside the trunk's business hours, refused or let through (section 9, #102) | trunk address, method, refused or let through, PBX caller |
| `emergency-call` | every emergency INVITE, unless **Alert on every emergency call** is off (section 2, #150). Keyed on the Call-ID, not the trunk, so each call alerts once | trunk address, the number as matched (digits and `+` only), PBX caller |
| `trunk-down`, `trunk-up` | a probed trunk went down or came back (DES-SBC-0001 section 4.8, ADR-SBC-0024, #188). Keyed on the trunk's address and port | trunk address and port, the number of missed pings |
| `restart-pending` | an upgrade is still waiting for an idle moment to restart the SBC, after 24 hours and every 24 hours after that. `restart.py` logs it at alert level under program `os-sbc`, not Kamailio (DES-SBC-0001 section 2.1, #111) | hours pending |

- **Suppression:** an `htable` key per kind and trunk, with a 5-minute
  autoexpire. The first event logs `ALERT`. Repeats inside the window log at
  notice without `ALERT`, so the log keeps every refusal and Monit sends one
  email.
- **What goes in the line:**
  - only the normalised number (digits and `+`), the trunk's address (a
    validated host name, not its free-text description; THR-SBC-0015) and
    counts;
  - the From user, cut to 32 characters and limited to `[A-Za-z0-9+._-]`.
    It helps find the compromised extension (THR-SBC-0029).
- **Refused calls carry the full dialled number.** Answered calls still get
  no log line (THR-SBC-0017). A refusal is a security event, and the
  carrier's fraud desk needs the number.
- **Delivery uses what OPNsense already has:**
  - **Log viewer:** Services > SBC > Log File, filtered on `ALERT`.
  - **Email:** a Monit service of type **File** on
    `/var/log/sbc/latest.log` with a **FileContent** test,
    `content = "os-sbc ALERT"`, action **Alert**. A new runbook will give
    the steps.
    - Monit raises one alert per check cycle for all the new alert lines,
      and follows `latest.log` to the next day's file.
    - OPNsense moves `latest.log` only when `log_archive` runs, at one
      minute past every hour. So an alert early in a new day can reach
      Monit up to about an hour late. It is never lost, and the log viewer
      shows it at once (RES-SBC-0007 F-11, F-12). This is accepted for
      1.0, and the runbook and the README say so.
  - **Remote syslog:** a System > Settings > Logging destination.
    - **The hook:** os-sbc adds `sbc_syslog()`, returning the facilities
      `kamailio` and `rtpproxy`. Without it the SBC isn't offered in the
      destination's Applications list (F-13).
    - **Alerts only:** pick "sbc (kamailio)" and level `alert`. Kamailio's
      `L_ALERT` lines arrive as severity Alert (F-14).
- The existing ban line (`os-sbc: banned ...`, already `L_ALERT`) keeps its
  wording. The alert lines are additional.
- **As built**, the lines read (`tests/check_fraud.sh` against Kamailio, with CI's addresses; the PBX's caller is `probe`):

  ```
  os-sbc ALERT destination-denied: trunk 198.51.100.5, INVITE to +442071234567, class international, from probe
  os-sbc ALERT limit-concurrent: trunk 198.51.100.5, concurrent calls 2, limit 2
  os-sbc ALERT limit-hourly: trunk 198.51.100.5, calls in the last hour 8, limit 8
  os-sbc ALERT outbound-warning: trunk 198.51.100.5, concurrent calls 1, limit 2
  os-sbc ALERT refer-refused: transfer to 18765550100 through the carrier refused
  os-sbc ALERT redirect-refused: trunk 198.51.100.5, the PBX's redirect to +18765550100 replaced with 480
  os-sbc ALERT ban-burst: 2 addresses banned in 10 minutes
  os-sbc ALERT auth-burst: 6 authentication failures in 10 minutes from 2 addresses
  os-sbc: destination-denied, alert already sent in the last 5 minutes: trunk 198.51.100.5, INVITE to +18765550100, class international, from probe
  ```

  A number that isn't a plain number is never printed: the line says "a
  number that is not a plain number, class not-a-number". The refer and
  redirect targets are cut to 16 characters of digits and `+`.

## 8. Live view

The live calls page (DES-SBC-0003) gains a **Trunks** table: per trunk, the
outbound calls now against the limit, the calls in the last hour against
the limit, and the number refused in the last hour. A banner shows when the
kill switch is on.

- The helper adds `htable.dump fraud` to its allow-list (DES-SBC-0003
  section 2). Concurrent counts come from `dlg.list`, which it already reads.
- **As built:** `live.py trunks`, configd `sbc live trunks` and
  `/api/sbc/live/trunks`, under the read-only ACL. The refused count adds up
  `ref:<trunk uuid>:<bucket>` counters, kept beside the hourly ones. The kill
  switch banner came with the kill switch (#102): `trunks` also returns
  `outbound_block` (true, false, or null when Kamailio doesn't answer).
- **Trunk health (#188, ADR-SBC-0024):** each trunk also has `health`, `up`,
  `down` or `not probed`, from `dispatcher.list`, shown as the table's
  second column (DES-SBC-0001 section 4.8).
- `trunk-out` calls are already labelled, which meets the "outbound calls
  flagged" part of FR-SBC-MON-0001.

## 9. Time-of-day policy (FR-SBC-SEC-0015, beta.1)

- **Setting:** per trunk, business hours (days and times), and what happens
  to outbound calls outside them: **alert** or **refuse**. Emergency numbers
  are exempt.
- **Matching:** `tmrec_match()` (iCalendar-style recurrences). Checked
  in the lab on 2026-12-23 (#112, RES-SBC-0008):
  - **Rule:** one window renders as
    `20200106T<HHMM>00|PT<h>H<m>M|weekly|||<days>`. The start is
    included and the end is not, to the minute (F-2). The start date is a
    fixed Monday in the past, because a future one never matches (F-4).
    No `Z` suffix: a `Z` makes the rule never match (F-5).
  - **Midnight:** a window can't run past midnight (F-3). Validation
    refuses an end time earlier than the start time.
  - **Bad input:** some malformed rules match everything (F-6). Only
    validated days (MO to SU) and `HH:MM` times reach the config, checked
    in the model and again in the template (THR-SBC-0015).
    `time_period_match()` is not used: garbage matches everything (F-7).
  - **Time zone:** the firewall's own time zone (System > Settings >
    General), daylight saving included (F-8). A running Kamailio keeps the
    time zone it started with, so a change of time zone needs an SBC
    restart (F-9). The help text and the README say so until #111.
  - **Cost:** about 12 µs a match (F-10).
  - **Place:** in `FRAUD_POLICY`, after the emergency numbers and the kill
    switch.
    - `alert`: the call passes and logs `os-sbc ALERT after-hours`, once
      per trunk every 5 minutes;
    - `refuse`: 403 "Outside business hours", counted as refused.
- **Decided** (Kevin, 2026-12-23): one business-hours window per trunk,
  set on the trunk: days, start time, end time, and outside them alert or
  refuse. A split day (closed at lunch) is not in 1.0.
- **Holidays:** later, not in 1.0 (Kevin, 2026-12-23); in the ROADMAP
  parking lot.
- **As built** (#102):
  - **Settings:** four trunk fields (model 1.6.0), `hours_action` (off,
    alert, refuse; off by default), `hours_days` (default Monday to
    Friday), `hours_start` (08:00) and `hours_end` (18:00, or 24:00 for
    the end of the day). The model refuses an end at or before the start.
  - **Template:** renders `$var(hours_action)` (0, 1, 2) and
    `$var(hours_rule)` per trunk, for example
    `20200106T083000|PT8H45M|weekly|||MO,WE`. Unknown days are dropped. If
    no day is left, or a time is invalid, or the end isn't after the start,
    the template falls back to Monday to Friday, 08:00 to 18:00, and keeps
    the action. A hostile value can never widen the window to every day
    (RES-SBC-0008 F-6).
  - **Check:** `tmrec_match("$var(hours_rule)")` in `FRAUD_POLICY`, after
    the kill switch, for INVITE and MESSAGE. `route[AFTER_HOURS]` raises
    `after-hours` and, for refuse, counts the call as refused and replies
    403 "Outside business hours". A call let through still meets the
    destination policy and the limits.
  - **Alert lines:**
    `os-sbc ALERT after-hours: trunk <address>, INVITE refused outside business hours, from <caller>`,
    or `... outside business hours let through, ...`.

## 10. Settings summary

Tabs of Services > SBC > Settings since #153 (RB-SBC-0006); *(advanced)*
fields show in advanced mode only.

| Where | Setting | Default |
|---|---|---|
| Dialling | Numbering plan | North American |
| Dialling | Emergency numbers | `911, 933` |
| Dialling | Alert on every emergency call | on |
| Buttons on Settings and Live calls | Block outbound calls (kill switch) | off |
| Security | Alert at this many bans in 10 minutes *(advanced)* | 5 |
| Security | Alert at this many wrong passwords in 10 minutes *(advanced)* | 20 |
| Security | Calls at once from one address (section 11) | 10 |
| Trunk | Concurrent outbound calls | 10 |
| Trunk | New outbound calls per hour | 60 |
| Trunk | Warn at this share of a limit (%) *(advanced)* | 80 |
| Trunk | Allow international | off |
| Trunk | Allow premium rate *(advanced)* | off |
| Trunk | Allowed prefixes / Denied prefixes | empty |
| Trunk | Outside business hours (off, alert, refuse) | off |
| Trunk | Business days / start / end | Monday to Friday, 08:00 to 18:00 |

**Validation:**
- Prefixes match `^\+?[0-9]{1,15}$`.
- Emergency numbers match `^[0-9]{2,6}$`.
- Only digits reach the generated files, so nothing an admin types can
  change the config's structure (THR-SBC-0015).

## 11. Per-source call limit (FR-SBC-SEC-0008, beta.1)

One internet address must not hold more than a set number of calls at once
(#106, THR-SBC-0011). Examples are a phone with a stolen password, or a
scanner that guessed one. Each call holds two relay ports and a place in
the PBX, so an address with no limit could fill them. Decided by Kevin on
2026-12-28:

- **Which calls count:** INVITEs that start a call, from any WAN address that
  isn't a trunk (`phone-in` in the live view). Addresses on the remote-phone
  allow-list count too. Trunks are exempt: they send many inbound calls
  from one address, and their outbound calls already have the section 4
  limits. Calls from the PBX to a phone (`phone-out`) don't count: the PBX
  starts them.
- **How they are counted:** a second `dialog` profile with a value,
  `phone_src`, keyed by the source address (`$si`). It works like
  `trunk_out` in section 4: `get_profile_size()` is called before
  `set_dlg_profile()`, ringing calls count, and a call leaves the profile
  however it ends (RES-SBC-0007 F-8).
- **Where it runs:** in `route[FROM_WAN]`, after the WAN screening (bans,
  scanners, the allow-list and the flood check, DES-SBC-0001 4.1) and before
  `route(DLG_START)`. A refused call never becomes a dialog, never reaches
  the PBX, and gets no relay ports. Blocking those ports is the point of the
  limit.
- **Password challenges:** a phone's first INVITE gets 401 from the PBX.
  That dialog fails and leaves the profile, so the retry with credentials
  counts once, not twice.
- **Over the limit:** **503** "Call limit reached", logged. A
  `limit-source` alert goes out once per address every 5 minutes (section
  7), and repeats are logged without `ALERT`. It does **not** count towards
  a ban: a busy office behind one NAT address can reach the limit, and a ban
  would cut off its calls already up.
- **Refused count:** each refusal adds one to `ref:sources:<$Ts / 300>` in
  the `fraud` table, so the live view can show the last hour's refusals
  from the same twelve buckets as section 4.
- **Not counted:** requests inside a dialog (re-INVITE, BYE), REGISTER,
  OPTIONS, MESSAGE and SUBSCRIBE. None of them takes relay ports.
- **Same limits as section 4:** if two INVITEs arrive at the same moment,
  both can take the last free place, an overshoot of one call. Counters
  live in each node's memory and start from zero after a failover. They
  also restart after any Kamailio restart, Apply included: the lab saw the
  refused count go back to 0 (#106). The dialogs end with the restart
  anyway (DES-SBC-0001 2.2), so the calls-now count is unaffected.

| Where | Setting | Default | Range |
|---|---|---|---|
| Security | Calls at once from one address | 10 | 1 to 1000 |

Ten fits a small remote office behind NAT, where every phone shares one
address. It holds one address to a tenth of the 100-call target
(NFR-SBC-0002). The setting is not advanced: an admin with a bigger remote
office has to find it. **Upgrades:** the default migration adds the
setting at 10. A site with more than 10 calls at once from one remote
office must raise it after upgrading (release notes, README).

**Live view** (section 8): a new read-only command, `live.py sources`
(configd `sbc live sources`, `/api/sbc/live/sources`). It returns:

- the limit;
- the refusals in the last hour;
- the number of addresses with calls up;
- the ten busiest addresses with their current calls, counted from
  `dlg.list`'s `phone-in` dialogs by `sbc_peer`, which holds the same
  `$si`.

It uses only the RPCs the helper already allows (`dlg.list`, `htable.dump
fraud`). Live calls shows the limit and the refused count under Load, and a
**Busiest remote-phone sources** table with each address's calls against
the limit.

```mermaid
flowchart TD
    A[initial INVITE from the WAN] --> S[WAN screening:<br/>ban, scanner, allow-list, flood]
    S --> T{from a trunk?}
    T -->|yes| D[DLG_START, MEDIA, RELAY to the PBX]
    T -->|no| C{calls from this address<br/>below the limit?}
    C -->|no| R[503 Call limit reached<br/>alert: limit-source<br/>count refused]
    C -->|yes| P[set_dlg_profile phone_src = source address]
    P --> D
```

## Open items before implementation

1. ~~Lab spike for the [verify] items~~ **done** 2026-12-22 (#97,
   RES-SBC-0007). Changes:
   - bare international numbers (section 2);
   - policy file format and error handling (section 3);
   - Monit's late alerts and the `sbc_syslog()` hook (section 7).
2. ~~Defaults~~ **confirmed** by Kevin 2026-12-22: 10 concurrent and 60 per
   hour per trunk, warn at 80%, ban burst 5, authentication burst 20.
3. Decide later: a button to end the active outbound calls on a trunk
   (`dlg.end_dlg`), with the kill switch or on its own.
4. ~~Alert for every emergency call~~ **decided** by Kevin 2026-12-27
   (RES-SBC-0011 F-13), built in #150: on by default (section 2).
5. ~~Build order~~ **done** 2026-12-22: sections 1 to 5, 7 and 8 built in
   alpha.2 (#49). Sections 6 and 9 stay on beta.1. Section 6 built in
   #102.

## Machine-readable

```yaml
design: DES-SBC-0004
hook: route[TRUNK_OUT] in kamailio.cfg, before DLG_START
methods_checked: [INVITE, MESSAGE]
methods_counted: [INVITE]
order: [emergency, kill_switch, plain_number, destination_policy, concurrent_limit, hourly_limit]
emergency: {match: exact, nanp_forms: ["1", "+1"], default: ["911", "933"], skips: [kill_switch, limits], alert: {kind: emergency-call, default: on, key: call-id}}
number:
  source: $rU
  schemes_allowed: [sip, sips]
  separators_removed: ["-", ".", "(", ")", " "]
  plain_number_regex: '^\+?[0-9]{1,15}$ or ^011[0-9]{1,15}$'
  normalised_to: E.164 with leading +
  numbering_plans: [nanp, other]
  nanp_bare_international: "11 to 15 digits not starting with 1 -> +digits"
policy:
  module: mtree (db_text files rendered from config.xml)
  files: {dir: /usr/local/etc/kamailio/sbc-policy, tables: [plan, trunks, version], trunk_key: "three-digit trunk number + prefix", header: "id(int,auto) tprefix(string) tvalue(string)", db_mode: 1, char_list: "0123456789+", version_table: true, checked_by: tests/check_policy.py}
  errors: "seen only at start-up; Apply restarts Kamailio; T-FRAUD-2 parses every rendered file"
  fallback: regex in kamailio.cfg
  nanp_classes: {domestic: allow, toll-free: allow, international: deny, premium: deny, service: deny, unknown: deny}
  per_trunk: [allow_international, allow_premium, allowed_prefixes, denied_prefixes]
  precedence: [longest list prefix, class, deny]
limits:
  concurrent: {module: dialog profile trunk_out (with value), default: 10}
  hourly: {module: htable fraud, window: "12 x 5 min buckets", default: 60}
  warn_percent: 80
  challenged_invite: "taken off the hourly bucket in the failure route"
  emergency: "in the concurrent profile, never refused, not counted hourly"
replies: {policy: 403, kill_switch: 403, limit: 503, refer_to_trunk: 403, redirect_from_pbx_on_trunk_in: 480}
alerts:
  form: "os-sbc ALERT <kind>: <details>"
  level: L_ALERT
  kinds: [destination-denied, limit-concurrent, limit-hourly, outbound-warning, refer-refused, redirect-refused, ban-burst, auth-burst, kill-switch, after-hours, restart-pending, limit-source, trunk-down, trunk-up]
  suppression_s: 300
  delivery: [log viewer, Monit FileContent on /var/log/sbc/latest.log, remote syslog]
  syslog_hook: "sbc_syslog() returns facilities kamailio, rtpproxy (remote syslog Applications list)"
  monit_delay_after_midnight: "up to about 1 hour (latest.log moved by log_archive at minute 1)"
kill_switch:
  setting: general.outbound_block
  model_version: 1.5.0
  api: "POST /api/sbc/settings/outbound_block state=on|off"
  configd: "sbc outbound on|off -> outbound.py"
  runtime: "htable sbcctl=>outbound_block via htable.seti (integer), seeded in event_route[htable:mod-init]"
  check: "FRAUD_POLICY, after the emergency numbers"
  reply: 403 Outbound calls blocked
  alerts: ["os-sbc ALERT kill-switch: on|off (program os-sbc)", "os-sbc ALERT kill-switch: trunk ..., refused (per trunk, 5 min)"]
  acl: page-services-sbc
  milestone: 1.0.0-beta.1
  issue: 102
  tests: [T-FRAUD-4, I-SEC-8]
build_conf_modules_added: [mtree, db_text, tmrec]
time_of_day:
  function: tmrec_match
  rule: "20200106T<HHMM>00|PT<h>H<m>M|weekly|||<days>"
  zone: "firewall's /etc/localtime at Kamailio start; restart after a change (RES-SBC-0008 F-9)"
  midnight: "not crossed; validation refuses end <= start"
  actions: {alert: "pass + ALERT after-hours", refuse: "403 Outside business hours"}
  windows_per_trunk: 1
  scope: per trunk
  holidays: later (parking lot)
  settings: {model_version: 1.6.0, fields: [hours_action, hours_days, hours_start, hours_end], defaults: [off, "MO-FR", "08:00", "18:00"]}
  invalid_values: "fall back to MO-FR 08:00-18:00, action kept"
  tests: [T-FRAUD-5, I-SEC-9]
  issue: 102
  research: RES-SBC-0008
source_limit:
  requirement: FR-SBC-SEC-0008
  threat: THR-SBC-0011
  counts: "initial INVITE from a WAN source that is not a trunk (phone-in), allow-listed sources included"
  exempt: [trunks, phone-out, in-dialog requests, REGISTER, OPTIONS, MESSAGE, SUBSCRIBE]
  module: dialog profile phone_src (with value), key $si
  hook: "route[FROM_WAN], after WAN_SCREEN, before DLG_START"
  setting: {field: security.source_concurrent, default: 10, range: [1, 1000], advanced: false, model_version: 1.9.0}
  reply: 503 Call limit reached
  alert: {kind: limit-source, key: source address, suppression_s: 300}
  ban: false
  refused_counter: "htable fraud ref:sources:<$Ts / 300>, 12 buckets"
  live: {command: "live.py sources", configd: "sbc live sources", api: /api/sbc/live/sources, busiest: 10}
  tests: [T-FRAUD-6, S-4]
  issue: 106
tests: [T-FRAUD-1, T-FRAUD-2, T-FRAUD-3, T-FRAUD-4, T-FRAUD-5, T-FRAUD-6, S-4, I-SEC-5, I-SEC-6, I-SEC-7, I-SEC-8, I-SEC-9, I-SEC-10]
```
