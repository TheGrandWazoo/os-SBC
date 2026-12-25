---
id: ADR-SBC-0017
title: "Offer os-sbc, Kamailio and rtpproxy to OPNsense's own repository"
kind: adr
status: draft
date: 2026-12-25
deciders: [Kevin Adams]
supersedes: []
related: [ADR-SBC-0006, ADR-SBC-0009, ADR-SBC-0010, ADR-SBC-0014, ADR-SBC-0002, THR-SBC-0025]
---

# ADR-SBC-0017: Offer os-sbc, Kamailio and rtpproxy to OPNsense's own repository

> **In short:** A draft, on hold. OPNsense could build Kamailio and
> rtpproxy for us: both ports are already in its ports tree, but it doesn't
> build them. The route would be a plugin pull request to opnsense/plugins
> plus two lines in opnsense/tools. Kevin decided on 2026-12-25 to wait:
> nothing is filed until OPNsense or users show interest. Until then the KSA
> repository stays as it is (ADR-SBC-0006, ADR-SBC-0010).

## Context

Today we build Kamailio and rtpproxy ourselves, against OPNsense's own
packages (ADR-SBC-0010), and publish them with os-sbc from the KSA
repository (ADR-SBC-0006, ADR-SBC-0009). That works, but it costs us:

- A builder VM, a `deps` workflow, and a rebuild whenever OPNsense
  changes a shared library. #34 showed what happens when we fall behind:
  our openssl35 dependency broke an OPNsense update.
- Users must add a third-party repository by hand, and OPNsense treats its
  packages as second class. For example, Reinstall can't reinstall them
  (#121, opnsense/core#11521).
- Few people find os-sbc. OPNsense's plugin list would put it in front of
  every OPNsense user.

What we found on 2026-12-25 (opnsense/ports and opnsense/tools, master):

- **The ports already exist.** opnsense/ports has `net/kamailio` 6.1.3 and
  `net/rtpproxy` 3.1.1, the versions we build. All 29 Kamailio modules in
  our `deps/build.conf` are in the port's package list.
- **OPNsense doesn't build them.** opnsense/tools `config/26.7/ports.conf`
  lists the ports OPNsense builds for its mirror. Its only SIP software is
  `net/siproxd`, which exists for the `os-siproxd` plugin
  (`PLUGIN_DEPENDS= siproxd`, community-maintained).
- **The plugin would qualify.** opnsense/plugins accepts community plugins
  under BSD-2-clause, and os-sbc's licence is BSD-2-clause. A plugin may only
  depend on packages OPNsense builds, so the plugin and the two ports go in
  together.
- **rtpproxy's FreeBSD port has no maintainer** (`ports@FreeBSD.org`,
  THR-SBC-0025). OPNsense may not want to build an orphaned port. Sippy
  maintains rtpproxy itself.
- **The port's default options are wider than ours.** It builds with
  MYSQL, PRESENCE, RADIUS, SQLITE and TLS. We build only the modules we
  use. OPNsense's build would bring in more libraries and more code that
  isn't needed.

## Decision

Not decided. Kevin's direction (2026-12-25): **wait**. Don't file anything
with OPNsense yet. Keep building and hosting the dependencies ourselves.
Revisit when one of these happens:

- An OPNsense maintainer responds to opnsense/core#11521 or another of our
  reports in a way that invites a plugin.
- Users ask for os-sbc in the OPNsense forum or on GitHub, or the repository
  gains a following.
- 1.0 ships and the plugin is stable enough to hand a maintained copy
  upstream.

If we go ahead, the proposal would be:

1. A pull request to opnsense/tools adding `net/kamailio` and
   `net/rtpproxy` to `ports.conf`, with any options OPNsense agrees to.
2. A pull request to opnsense/plugins adding os-sbc at `net/sbc`, with
   `PLUGIN_DEPENDS= kamailio rtpproxy`. We would be its maintainer.
3. Offer to maintain the FreeBSD `net/rtpproxy` port too (ROADMAP parking
   lot, THR-SBC-0025).
4. Once OPNsense ships them, retire the KSA builds of Kamailio and
   rtpproxy. A new ADR would then supersede the hosting parts of
   ADR-SBC-0006 and ADR-SBC-0010.

## Alternatives considered

- **Keep everything in the KSA repository** (today). Full control of
  versions, modules and release timing. We keep the build cost and stay
  hard to find. This stays in force while this ADR is a draft.
- **Ask OPNsense to build only the two ports, and keep os-sbc in the KSA
  repository.** Less to ask of them, but they build ports for their own
  plugins, not for third-party ones. Unlikely to be accepted on its own.
- **Upstream the plugin and keep our own dependency builds.** Not
  possible: an opnsense/plugins plugin may only depend on packages that
  OPNsense builds.

## Consequences

If we go ahead:

- **Easier:** no builder VM and no `deps` workflow. Kamailio and
  rtpproxy always match OPNsense's libraries, so #34-style breakage goes
  away. Users install from System > Firmware > Plugins without adding a
  repository, and Reinstall works.
- **Harder:**
  - OPNsense's release cadence decides when a new Kamailio or rtpproxy
    reaches users. A security fix in either would wait for their build.
  - A module we need later (as `mtree`, `db_text` and `tmrec` were in
    #49 and #102) has to be in their build.
  - Plugin changes go through OPNsense's review and stable-branch
    cherry-picks, not our own releases (ADR-SBC-0004, ADR-SBC-0015).
- **Licence and source:** Kamailio is GPLv2. Once OPNsense distributes the
  binaries, publishing their source is OPNsense's duty, not ours (#61).
- **Paid editions (ADR-SBC-0014, draft):** an upstream plugin must stay
  BSD-2-clause. That fits the draft's recommendation: the free plugin
  stays fully open, and any paid add-on is separate code in a private
  repository. OPNsense won't carry that repository.
- **Testing:** our CI would have to follow OPNsense's builds rather than
  pin our own (ADR-SBC-0007).

## References

- opnsense/tools `config/26.7/ports.conf`: the ports OPNsense builds.
- opnsense/ports `net/kamailio` (6.1.3, `OPTIONS_DEFAULT`, `pkg-plist`) and
  `net/rtpproxy` (3.1.1, maintainer `ports@FreeBSD.org`).
- opnsense/plugins `net/siproxd/Makefile`: an example community SIP plugin
  and its `PLUGIN_DEPENDS`.
- opnsense/core#11521: our upstream report, which links os-SBC.
- os-SBC #34 (dependency breakage), #61 (GPL source), #121 (Reinstall).
- ADR-SBC-0006 "Alternatives considered": upstreaming was "worth doing
  later", not something to depend on for 1.0.
