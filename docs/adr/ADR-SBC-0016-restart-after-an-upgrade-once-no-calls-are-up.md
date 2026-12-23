---
id: ADR-SBC-0016
title: "Restart the SBC after an upgrade once no calls are up"
kind: adr
status: accepted
date: 2026-12-23
decided: 2026-12-23
deciders: [Kevin Adams]
supersedes: []
related: [DES-SBC-0001, FR-SBC-SVC-0003, FR-SBC-PKG-0001, NFR-SBC-0003, THR-SBC-0031]
---

# ADR-SBC-0016: Restart the SBC after an upgrade once no calls are up

> **In short:** An upgrade of os-sbc renders the new configuration but
> doesn't restart Kamailio or rtpproxy, so the SBC keeps running the old
> configuration. From now on, the SBC restarts itself after an upgrade as
> soon as no calls are up. It waits as long as that takes. Meanwhile the
> pages show "restart pending" with a **Restart now** button, and after
> 24 hours it raises an alert.

## Context

OPNsense's plugin install script reloads the plugin's templates, so an
upgrade rewrites `kamailio.cfg` and the other generated files. Nothing
restarts Kamailio or rtpproxy. The running SBC keeps the old
configuration until someone presses Apply or restarts the service.

The lab found this on 2026-12-23 (#102, #111). After the upgrade from
os-sbc 1.0.0_145 to 1.0.0_150, the running Kamailio had no `sbcctl`
table, so the new kill switch couldn't act at runtime. The page said "state
unknown while the SBC is not running" although the SBC was running. A
restart fixed it.

The forces:

- **A stale configuration fails silently.** New features are missing, and
  so are fixes, including security fixes.
- **A restart drops call state.** rtpproxy restarts with Kamailio, so calls
  that are up lose their audio. Kamailio loses its dialog state (live view,
  limit counters). Kamailio can't reload its routing script in place.
- **Upgrades happen when the admin chooses**, often in working hours, from
  System > Firmware. The admin may not know that the SBC needs a restart.

## Decision

**After an upgrade, the SBC restarts itself as soon as no calls are up.**

- **Pending.** After an upgrade, the restart is pending while the SBC is
  enabled and running, and its running configuration differs from the
  rendered one. The plugin's install script starts a small helper that
  waits for an idle moment.
- **Idle.** The helper checks once a minute. Kamailio must report no
  active and no ringing calls, and rtpproxy no sessions. The helper reads
  this twice, 5 seconds apart, then restarts the SBC at once.
- **No deadline.** The helper waits as long as it takes. It never restarts
  with calls up.
- **Visible.** While a restart is pending, the settings and live pages show
  it, with a **Restart now** button for admins who may change the
  settings. Any other change the running SBC hasn't picked up shows the
  same notice without restarting on its own. A changed time zone is one.
- **Alert.** After 24 hours pending, the helper logs
  `os-sbc ALERT restart-pending: <hours> h` (DES-SBC-0004 section 7).
  Monit can email it (RB-SBC-0005). It repeats every 24 hours.
- **The race is accepted.** A call that starts in the moment between the
  second read and the restart is dropped. The caller usually retransmits
  the INVITE, which the restarted SBC handles as a new call.
- **HA is out of scope.** The order of restarts on a CARP pair belongs to
  #108.

The details are in DES-SBC-0001 section 2.1.

## Alternatives considered

- **Restart in the install script whenever the SBC is enabled.** It's
  simple and always current, but every call that is up drops at the moment
  of the upgrade. Rejected: an admin would only upgrade out of hours.
- **Only show "restart needed".** It never drops a call, but it relies on
  the admin seeing the notice. The kill switch would stay broken until
  then. Rejected as the only measure, and kept as the notice.
- **Restart after a deadline (for example 24 hours) even with calls up.**
  It bounds how long an old configuration runs, but on a busy site the
  forced restart drops calls at a time nobody chose. Rejected: the 24-hour
  alert asks the admin instead.
- **Refuse new calls with 503 while restarting.** It closes the race, but
  the running configuration must already know the drain flag, so it would
  only work from the upgrade after this one ships. Rejected for 1.0: the
  race is about a second, and a retransmitted INVITE usually recovers the
  call.

## Consequences

- Upgrades bring the running SBC up to date without the admin's help,
  usually within minutes.
- An upgrade during a call drops nothing. On a site that is never idle,
  the old configuration keeps running until the admin restarts. The notice
  and the alert make that visible (THR-SBC-0031).
- A restart still loses Kamailio's dialog state and the limit counters, as
  Apply does today (NFR-SBC-0003).
- Release notes must say when a release fixes a security issue, so the
  admin presses **Restart now** rather than waiting (RB-SBC-0001).
- New code: a helper, its tests and a notice on two pages. The helper runs
  as root. It sends only fixed, read-only commands to Kamailio and
  rtpproxy, and its only action is `configctl sbc restart`.

## References

- os-SBC #111 (this decision, with Kevin's sketch and answers), #102 (where
  the lab found it), #108 (HA).
- DES-SBC-0001 section 2.1 (design), DES-SBC-0003 (live view, the same
  JSON-RPC reads).
- OPNsense plugins `Mk/plugins.mk`: the generated `+POST_INSTALL` restarts
  configd, runs the model migrations and `rc.configure_plugins`, reloads
  the templates, then appends the plugin's `+POST_INSTALL.post`.
