# os-SBC roadmap

Agile, not waterfall: milestones are sprints tied to a version. Scope is set
by [PRD-SBC-0001](docs/prd/PRD-SBC-0001-os-sbc-1.0.md); decisions are in
[docs/adr](docs/adr/README.md). New ideas go in the **Parking lot** first and
become issues when we pick them up.

Hierarchy: GitHub milestone → feature issues (`enhancement`). Work spanning
several milestones gets an `epic` issue.

## Milestones

### 0 — Foundation (no release)
- Governance docs: ADR-SBC-0001 to ADR-SBC-0008, PRD-SBC-0001, this roadmap, CONTRIBUTING, templates
- Draft and review: architecture overview, DES-SBC-0001 (Kamailio routing),
  test plan, threat model; ~~resolve the design's [verify] items in the lab~~ (done 2026-12-21, #9)
- Branch cutover and protection (ADR-SBC-0004)
- Labels and milestones on GitHub
- CI `lint`, `test` and `build` jobs (ADR-SBC-0007)
- Package repository and `os-ksa-repo` bootstrap (ADR-SBC-0006)
- ~~Lab: OPNsense 26.7 test VM, FreePBX VM, SIP test host on pve01-hq, Terraform + Ansible (ADR-SBC-0012, DES-SBC-0002, `deploy/lab`)~~ done 2026-12-21 (#6)
- Real-world test bed: the HA backup firewall plus the Flowroute test trunk
  and number (PRD-SBC-0001 "Test environment", RB-SBC-0002)
- Shared package repo `TheGrandWazoo/opnsense-repo` (ADR-SBC-0006, ADR-SBC-0009) — live

### 1.0.0-alpha.1 — Calls pass through (released 2026-12-22 as `v1.0.0-alpha.1`)
- Remove the Asterisk model, forms and templates from `next`
- Model, settings UI and API: general, interfaces, PBX, trunks
- Kamailio and rtpproxy services, configd actions, boot setup, config check
- ~~Automatic pf rule for SIP and the relay range~~ (#54)
- ~~Inbound and outbound trunk calls with media relay~~ (#55); ~~remote phone registration and calls~~ (#56)
- Kamailio and rtpproxy built and published to the devel track
- ~~Source for every package we host published next to the binaries (Kamailio is GPLv2)~~ (#61)
- ~~Ban password guessers the PBX can't see~~ (#57); ~~only the PBX may talk to the SBC from the LAN~~ (#64); ~~hostile-input template tests~~ (#57)
- ~~Carriers with separate media servers (AT&T style): media follows the SDP, including media that moves at 183, 200 and re-INVITE~~ (#48, RES-SBC-0004)
- ~~Spike: rtpproxy latching and RTP bleed~~ (#10, RES-SBC-0004)
- ~~Lab carrier profiles that run as regression tests: baseline and split media~~ (#58)
- FR-SBC-SVC-0001/0002, FR-SBC-NET-0001/0002/0003, FR-SBC-PBX-0001, FR-SBC-TRK-0001/0002/0003, FR-SBC-REG-0001/0002, FR-SBC-MEDIA-0001/0002, FR-SBC-PKG-0001, FR-SBC-SEC-0006/0007, NFR-SBC-0007, NFR-SBC-0010

### 1.0.0-alpha.2 — See what's happening, stop what shouldn't (released 2026-12-22 as `v1.0.0-alpha.2`)
- ~~Live calls page and load statistics (Kamailio JSON-RPC, rtpproxy stats); dashboard widget; log viewer integration; read-only live view; read-only ban list~~ (#90, DES-SBC-0003, RES-SBC-0006)
- ~~Toll-fraud controls: outbound limits per trunk, destination policy (emergency always allowed), alerts, no carrier-placed calls through REFER or redirects~~ (#49, DES-SBC-0004, RES-SBC-0007, RB-SBC-0005)
- FR-SBC-MON-0001..0004, FR-SBC-SEC-0010/0011/0012/0013/0016

### 1.0.0-beta.1 — Harden and HA
- Flood protection and bans, scanner drop, allow-lists, ~~topology hiding~~ (#104, ADR-SBC-0018), TLS on the WAN with per-trunk transport, checked carrier certificates and SRTP-only offers refused with 488 (#105, ADR-SBC-0021)
- Remote rtpengine option
- HA config sync and CARP VIP listening
- ~~Per-source call limits~~ (#106); ~~audio locked to the negotiated peer (RTP bleed)~~ (#107, RES-SBC-0004 F-6, F-9)
- ~~Per-trunk media networks, so carriers whose RTP comes from a host their SDP doesn't name are accepted: a second relay range with symmetric latching that pf opens only to those networks~~ (#107, ADR-SBC-0020; I-TRK-6, RES-SBC-0004 F-13)
- ~~Outbound kill switch~~ (#102); ~~time-of-day outbound policy~~ (#102, RES-SBC-0008)
- ~~Restart the SBC after an upgrade once no calls are up, with a "restart pending" notice~~ (#111, ADR-SBC-0016, DES-SBC-0001 section 2.1)
- ~~A stop or restart ends calls cleanly (BYE, or CANCEL while ringing) instead of leaving them silent~~ (#120, DES-SBC-0001 section 2.2, RES-SBC-0009)
- ~~Requests to the PBX too big for UDP go over TCP, from the same LAN address and port~~ (#152, DES-SBC-0001 4.6.1, RES-SBC-0011 F-6)
- ~~Settings page in setup order: General, Trunks, Security and Dialling tabs, a Trunks menu entry, advanced mode for the rarely changed fields, short help~~ (#153, RB-SBC-0006, RES-SBC-0011 F-23 to F-28)
- Upstream bug policy (we file Kamailio/rtpproxy bugs upstream, no fork) and required issue forms with `needs-info` (#63, ADR to write)
- FR-SBC-SEC-0001..0005, FR-SBC-SEC-0008/0009/0014/0015, FR-SBC-SVC-0003, FR-SBC-MEDIA-0003, FR-SBC-HA-0001/0002

### 1.0.0 — Release
- ~~Trunk health: the SBC pings each carrier and alerts when one goes down (#188)~~ Done (see Resolved)
- Interoperability: FreeSWITCH in the lab, a second carrier in the real world, a PBX and carrier settings matrix in the docs (#50, NFR-SBC-0009)
- Cut `release/1.x`, release candidates, integration suite green, docs complete

## Parking lot (ideas, not yet scheduled)

- Document, or soften: right after an SBC restart, the PBX's OPTIONS and NOTIFY to a phone registered over TLS get 477 until the phone reconnects (the restart closes its TLS connection, and the SBC can't open one to a phone behind NAT). Recovered within a minute in the lab (#181 run, 2026-12-31). A troubleshooting line in RB-SBC-0006, or a shorter phone re-register interval in the TLS runbook
- An optional carrier LAN address per trunk, so a PBX can tell carriers apart by IP (RES-SBC-0014 F-6). Today every carrier shares one address; PBXs route inbound carrier calls by the number dialled. Only if someone needs it
- Drop the carried Kamailio `verify_server_name` patch (kamailio/kamailio@f9ef0dd) once OPNsense's `net/kamailio` port moves to a release that has it (ADR-SBC-0021 D-8)
- ~~#172: TCP and TLS trunk calls, and requests to the PBX over 1300 bytes, can fail with 477 for 60 s after the SBC closes the connection~~ Fixed by the carrier LAN address, ADR-SBC-0022, #181 (see Resolved)
- TLS follow-ons, deferred from #105 (ADR-SBC-0021): a TLS-only switch for remote phones; client certificates for phones; TLS between the SBC and the PBX
- TLS: point Kamailio's `ca_path` straight at OPNsense's hashed `/etc/ssl/certs` (kept by `system_trust_configure()` and `certctl rehash`) instead of the copy `tls.py` builds from `/usr/local/etc/ssl/cert.pem`. Same CAs, less code. Check on a firewall that the kamailio user can read it (question from Kevin, 2026-12-28, #105)
- ~~TLS runbook: a carrier with a private or self-signed CA is trusted by adding that CA under System > Trust > Authorities, and an intermediate the carrier doesn't send needs "Store intermediate certificates" in System > Trust > Settings. Phones need the CA of a privately issued SBC certificate (from Kevin's question, 2026-12-28; goes in RB-SBC-0006 with #105)~~ Done in #105: RB-SBC-0006 step 5, *Certificates for TLS*

- Remote phones behind port-changing NATs: adopt host-restricted latching once rtpproxy has it (#84, sippy/rtpproxy#216; review on 2027-03-22)
- Runbook: connect remote phones on mobile data or CGNAT over a VPN (WireGuard or OpenVPN on OPNsense) (#85)
- Spike: symmetric latching for phones, restricted by a pf table of registered addresses (#86)
- Call state replication across HA peers (Kamailio `dmq` + dialog sync)
- HA: demote CARP when Kamailio dies on the master, so an SBC fault fails over too, not only a firewall fault (ADR-SBC-0023, alternatives)
- HA: shorten the SBC start on a new master, about 2 s after the CARP move in the lab (lock, template render, `kamailio -c`); a call that starts in that gap can go unanswered (DES-SBC-0005 lab results)
- Lab: automate the HA clone's own FreeBSD hostid in `deploy/lab/terraform/ha.tf` for the next rebuild. Before the clone, remove the source's `/etc/hostid` and shut it down (a `terraform_data` with a local-exec over SSH plus the Proxmox API); each VM then builds its hostid from its own SMBIOS UUID at boot. Today it is a manual `service hostid reset` (lab README, HA pair). Hygiene only: it was not the stuck demotion's cause (#108 lab)
- Log page after midnight: on the lab, `/var/log/sbc/latest.log` still pointed at the previous day's file while the day's lines went to `sbc_<date>.log`. Check whether Services > SBC > Log shows them, and whether it is OPNsense's behaviour (#108 lab)
- Trunk health: probe TLS trunks. A dispatcher ping can't carry the trunk's TLS profile or SNI (`$xavp(tls)` in `tm:local-request` has no effect), so TLS trunks are never probed. Needs TLS attributes per dispatcher destination, upstream, or another way to send the ping (ADR-SBC-0024 point 4, #188)
- Trunk health: mark a trunk down from failed calls (`ds_mark_dst`), with trunk failover, which needs calls routed through dispatcher (ADR-SBC-0024 point 8, #188)
- Trunk health: refresh hostname trunks' addresses without a restart (`ds_dns_mode` timer bit). Today a name is resolved when Kamailio starts, and one that doesn't resolve then stays Not probed until the next start (DES-SBC-0001 section 4.8, #188)
- Upstream (ask Kevin before filing): in `event_route[dispatcher:dst-down]` and `dst-up`, `$rd` and `$rp` can still hold the previous event's destination while `$ru` is right (Kamailio 6.0.1, two destinations, local run 2027-01-02). os-sbc reads `$(ru{uri.host})` instead. Check 6.1 and the `master` branch first (#188)
- Restrict the relay range to active peers with a pf table (ADR-SBC-0003 follow-up)
- Media port range per trunk: one rtpproxy per range, chosen with Kamailio's rtpproxy sets (`set_rtpproxy_set()`), firewall rule per range; for carriers that send media only to fixed ports, or to open a range to one carrier's media networks only (question from Kevin, 2026-12-22; candidate for a paid edition, which needs an open-core decision first: the plugin is BSD-2)
- CDRs (Kamailio `acc`), CSV/syslog export
- Per-trunk statistics and health checks (OPTIONS pings), trunk failover
- Prometheus exporter / OPNsense monitoring integration
- Live calls page pushed instead of polled: a "Live" checkbox switches the page from its 5-second poll to server-sent events, from a configd stream action fed by Kamailio dialog events (as OPNsense's firewall Live View streams its log); one held connection per open page, read-only users see only what they see today (idea from Kevin, 2026-12-23, not needed yet)
- "Report a problem" widget in the GUI: gathers what the #63 issue form requires (os-sbc, OPNsense, Kamailio and rtpproxy versions, HA state, a short SIP trace with credentials and numbers removed) so a report never lands as `needs-info` (low priority, Kevin 2026-12-21)
- Pre-empt (end) an ordinary call when emergency calls fill a trunk's reserved channels, as AudioCodes does; needs a liability decision and state MLTS laws read first (Kevin, 2026-12-27: reserve only for now, #154)
- Auto-ban attackers into a pf table (fail2ban style), fed by the SBC's own auth-failure bans (#57)
- Remote-phone allow-list from OPNsense aliases, kept in step when an alias changes (Kevin, 2026-12-25: own network list for beta.1, #103, DES-SBC-0001 4.1.4)
- Limit the automatic SIP pass rule to the remote-phone allow-list plus the trunk networks with a generated pf table, so pf drops unlisted sources before Kamailio (#103, DES-SBC-0001 section 8)
- Show why each source was banned (wrong passwords or flood) in the live ban list; today only the log says (#103)
- Shorter label for the Security tab's "Alert at this many wrong passwords in 10 minutes": it wraps onto two lines in the label column (cosmetic, seen in the #153 lab check, 2026-12-28)
- Topology hiding extras: a list of PBX-specific headers (`X-...`) to strip toward the WAN, and Call-ID masking (`topoh` `mask_callid`) for PBXes that put addresses in it (#104, DES-SBC-0001 4.7)
- ~~Pin the socket toward the PBX~~ (done in #152 for every request the SBC routes to the PBX; the BYEs the SBC sends itself on a stop still leave by `mhomed`): requests to the PBX should leave from `SBC_INT_IP`, as route[WAN_SOCKET] does for carriers. With `mhomed` alone, a kernel source address that isn't a listen socket (a CARP VIP on the LAN, loopback aliases) sends them from the WAN socket; the PBX's replies then arrive there, and `onreply_route[MANAGE_REPLY]`, which tests `$Ri`, skips the SDP session-name rewrite. Seen in a local run of #146, not in the lab
- IPv6
- WebRTC and SRTP termination (remote rtpengine)
- Test and document more PBXes beyond 1.0's FreePBX/Asterisk and FreeSWITCH (3CX, ...) (#50)
- Holidays in the time-of-day policy: dates when a trunk is outside business hours all day (`tmrec` can express fixed dates; the work is the settings UI) (Kevin, 2026-12-23: after 1.0, #102)
- DDoS resilience beyond per-source bans: trunk traffic first, global rate cap, pf ban table, GeoIP, CrowdSec; document upstream scrubbing for volumetric floods (#51, low priority)
- SIP trace capture per call (HEP to Homer)
- SBOM and build provenance for published packages
- Submit the plugin to opnsense/plugins upstream, with `net/kamailio` and `net/rtpproxy` added to OPNsense's build list so they ship from OPNsense's mirror (ADR-SBC-0017, draft; Kevin, 2026-12-25: wait until OPNsense or users show interest)
- Adopt the orphaned FreeBSD ports (net/rtpproxy, audio/bcg729, audio/gsm) as maintainer, or carry them in our build (THR-SBC-0025)

## Resolved

| Date | Item | Where |
|---|---|---|
| 2026-11-25 | Engine is Kamailio + rtpproxy, not Asterisk | ADR-SBC-0002 |
| 2026-11-26 | Branching (`next` + `release/N.x`), versioning and channels accepted | ADR-SBC-0004, ADR-SBC-0005 |
| 2026-11-26 | Package repo: separate shared repo, GitHub Pages, freenas-proxmox style | ADR-SBC-0006 |
| 2026-11-26 | IDs carry the project slug; docs split into human and machine-readable parts, checked by `tools/check_docs.py` | ADR-SBC-0001 |
| 2026-11-26 | Carrier tests run on the HA backup firewall | RB-SBC-0002 |
| 2026-11-26 | CI `lint`, `test`, `build` on every PR; first `os-sbc-devel` package built | ADR-SBC-0007, #3 |
| 2026-11-27 | Signed package repo live at thegrandwazoo.github.io/opnsense-repo; os-ksa-repo bootstrap; os-SBC publishes releases it pulls | ADR-SBC-0009, #4 |
| 2026-11-27 | Kamailio 6.1.3 and rtpproxy 3.1.1 built against OPNsense 26.7.10 on hosted FreeBSD VMs; 7 packages hosted, no MySQL | ADR-SBC-0010, #5 |
| 2026-11-27 | First real install on OPNsense 26.7.10: bootstrap, repo and os-sbc-devel install cleanly, nothing replaced | #4 |
| 2026-11-27 | Development builds ship as plain os-sbc on an opt-in devel track | ADR-SBC-0011, #19 |
| 2026-12-21 | Integration lab on pve01-hq: lab OPNsense, FreePBX 17 and SIP test host, rebuildable with Terraform + Ansible, with snapshots | ADR-SBC-0012, DES-SBC-0002, RB-SBC-0003, #6 |
| 2026-12-21 | OPNsense 26.7.11's switch to `openssl` broke updates on firewalls with os-sbc; deps rebuilt against 26.7.11, CI now checks OPNsense's OpenSSL flavour and core coexistence, weekly deps run; verified in the lab | ADR-SBC-0010, #34, #35 |
| 2026-12-21 | DES-SBC-0001 [verify] items confirmed in the lab with a full carrier → PBX → remote phone call; Asterisk ignores Path for qualify and some ACKs, so ADR-SBC-0008 needs Contact rewriting too | DES-SBC-0001, ADR-SBC-0008, #9 |
| 2026-12-21 | Research notes added as a doc kind with checker support; spike #9 findings moved into RES-SBC-0001 | ADR-SBC-0013, RES-SBC-0001, #38 |
| 2026-12-21 | Trunk hostnames: allowed for sending (resolved by Kamailio at send time); inbound trust only from each trunk's inbound networks, never DNS | DES-SBC-0001, #9 |
| 2026-12-21 | Remote phones reached by Contact rewrite instead of Path: works with any PBX that stores the Contact it is given; qualify, calls and multi-device confirmed in the lab | ADR-SBC-0008, RES-SBC-0002, #44 |
| 2026-12-21 | WAN sources that keep failing the PBX's authentication are banned in Kamailio (first challenges, stale nonces and trunks never count; CrowdSec has no Kamailio parser); every templated value is checked again and sbc.conf is shell-quoted, proven by hostile-input fixtures in CI | DES-SBC-0001, #57 |
| 2026-12-21 | Carrier media follows the carrier's SDP (trunk flag `r`), so separate and moving media servers work; no symmetric latching, which let an early attacker take a call's audio; carriers whose RTP doesn't match their SDP move to beta.1 | RES-SBC-0004, #48, #10 |
| 2026-12-21 | GPL source: every deps build publishes the distfiles, port directories, ports framework and build settings of the packages we host, from the same build, on the same release; SOURCE.md says where | NFR-SBC-0010, #61 |
| 2026-12-21 | Lab carrier profiles: carriers stay addresses on the SIP host (a VM only when a profile needs one); each profile lists its cases with expected results, including known gaps, and `run_profile.py` runs and judges them; baseline `ip-auth-basic` added next to `split-media` | DES-SBC-0002, #58 |
| 2026-12-22 | Remote phones behind NAT: works when the NAT keeps ports (MicroSIP, real NAT); a port-changing NAT leaves the phone without audio. Symmetric latching would fix it but lets an early attacker take the call, so phone media stays asymmetric with the limit documented, and host-restricted latching is asked of rtpproxy upstream | DES-SBC-0001, RES-SBC-0005, #67, #84 |
| 2026-12-22 | Alpha and beta milestones are signed pre-release tags on `next`; packages stay on the devel track | ADR-SBC-0015, RB-SBC-0001, #87 |
| 2026-12-22 | 1.0.0-alpha.1 "Calls pass through" released: signed tag `v1.0.0-alpha.1` on a89f0f2, pre-release with package os-sbc-1.0.0_129; milestone closed | RB-SBC-0001, ADR-SBC-0015, #87 |
| 2026-12-22 | Toll-fraud controls on outbound calls: per-trunk concurrent and hourly limits, NANP destination classes and prefix lists in mtree trees, emergency exempt, REFER and 3xx to carriers refused, `os-sbc ALERT` lines for Monit and remote syslog, Trunks table on the live page | DES-SBC-0004, RB-SBC-0005, #49 |
| 2026-12-22 | 1.0.0-alpha.2 "See what's happening, stop what shouldn't" released: signed tag `v1.0.0-alpha.2` on 805a9f7, pre-release with package os-sbc-1.0.0_146 (devel track: 1.0.0_145, same commit); milestone closed | RB-SBC-0001, ADR-SBC-0015, #100 |
| 2026-12-23 | Outbound kill switch: one button on the settings and live pages blocks every outbound trunk call except emergency numbers at once, without a restart; saved in config.xml, audited, `os-sbc ALERT kill-switch` on change and on refused calls; banner for read-only users | DES-SBC-0004 section 6, #102 |
| 2026-12-23 | Time-of-day outbound policy: one business-hours window per trunk (days, start, end) in the firewall's time zone; outside it, outbound calls raise an `after-hours` alert or get 403, emergency numbers exempt; `tmrec`, validated so hostile hours fall back to the default window | DES-SBC-0004 section 9, RES-SBC-0008, #102 |
| 2026-12-23 | After an upgrade the SBC restarts itself once no calls are up, however long that takes; the pages show "restart pending" with Restart now, and `os-sbc ALERT restart-pending` after 24 hours. A call starting in the second before the restart is accepted as a loss; HA ordering goes to #108 | ADR-SBC-0016, DES-SBC-0001 section 2.1, #111 |
| 2026-12-23 | Stopping or restarting the SBC ends its calls first: answered calls get a BYE on both sides, ringing calls a CANCEL (the caller gets 487), at most 2 seconds' wait, then the stop goes on. Phones behind NAT get their BYE because the SBC stores the alias with the phone's Contact before the call record is made | DES-SBC-0001 section 2.2, RES-SBC-0009, #120, #125 |
| 2026-12-24 | Reinstall in System > Firmware cannot reinstall os-sbc or any KSA package: it runs `opnsense-revert`, which only fetches from OPNsense's own mirror, and doesn't report the failure. Not a KSA repository problem. Documented workaround: `pkg install -f -r KSA-devel os-sbc` (or `-r KSA`) | README Troubleshooting, #121 |
| 2026-12-26 | Topology hiding decided after the lab spike: `topos` with `topos_htable` on both sides, `uac` for private From/To hosts, `os-sbc` as Server/User-Agent, SDP `s=-`; the PBX's realm stays a PBX setting. Implementation in #104 | ADR-SBC-0018 (Accepted), RES-SBC-0010, DES-SBC-0001 section 4.7, #140 |
| 2026-12-26 | Topology hiding built: carriers and remote phones see only the SBC's advertised address in Via, Contact, Record-Route, From and To, and `os-sbc` instead of the PBX's product in headers and SDP. Calls the SBC forgets after 7 hours can only be hung up on the PBX | ADR-SBC-0018, DES-SBC-0001 section 4.7, README Troubleshooting, RB-SBC-0004 step 6, I-SEC-2, #104 |
| 2026-12-27 | Emergency numbers also match with 1 or +1 in front under the North American plan (1911, +1911), and every emergency call raises `os-sbc ALERT emergency-call` (on by default), after the design review found 1911 and +1911 refused | DES-SBC-0004 section 2, RES-SBC-0011 F-13, README, RB-SBC-0005, #150 |
| 2026-12-27 | The SBC's deliberate RFC deviations listed in one place (From/To host rewrite, Contact rewrite instead of Path, REFER and 3xx to carriers refused, Max-Forwards 10, `sip:` only, no RFC 5626, no SRTP). Identity headers decided: P-Asserted-Identity and P-Preferred-Identity removed toward phones, private host rewritten toward carriers; built in #146 | ADR-SBC-0019 (amends ADR-SBC-0018), RES-SBC-0011 F-1/F-2/F-12, DES-SBC-0001 section 4.7, THR-SBC-0006, #151 |
| 2026-12-27 | Identity headers from the PBX: P-Asserted-Identity and P-Preferred-Identity removed on every request and reply to a remote phone; toward carriers an internal host in them becomes the SBC's advertised address, number, display name and `tel:` entries kept. Replies follow where the request came from; a header the SBC can't take apart is removed with a warning | ADR-SBC-0019, DES-SBC-0001 section 4.7, THR-SBC-0006, RB-SBC-0004, README Troubleshooting, I-SEC-2, #146 |
| 2026-12-27 | Requests to the PBX over 1300 bytes go over TCP instead of fragmented UDP: phone traffic from the SIP port, carrier calls still from the trunk port (`tcp_reuse_port`). Carriers and phones stay on UDP. The PBX needs TCP listeners on both ports, or large requests fail (408 after about 20 seconds in the lab). Every request the SBC routes to the PBX now leaves from the LAN socket | DES-SBC-0001 section 4.6.1, FR-SBC-PBX-0002, I-PBX-1, RB-SBC-0004 step 1 and Troubleshooting, RES-SBC-0011 F-6, #152 |
| 2026-12-28 | Settings page reworked: tabs General (Enable, Network, PBX, Media relay), Trunks, Security and Dialling; **Services > SBC > Trunks** opens the Trunks tab and is hidden from read-only Live users; ports, the double-NAT address, the counting window, flood limit, scanner list and alert thresholds moved to advanced mode, firewall rules and emergency settings stay visible; help shortened, with every setting explained in a new runbook. Apply saves all three forms in one request. No migration | RB-SBC-0006, ARC-SBC-0001 *Settings UI*, DES-SBC-0004 section 10, T-UI-1, I-UI-1, RES-SBC-0011 F-23 to F-28, #153 |
| 2026-12-28 | Per-source call limit: one internet address other than a carrier may hold 10 calls at once by default (**Calls at once from one address**, Security tab). One more gets 503 "Call limit reached" and `os-sbc ALERT limit-source`, never a ban, and is refused before it reaches the PBX or takes relay ports. Live calls shows the busiest addresses against the limit and the last hour's refusals. Migration to model 1.9.0 | DES-SBC-0004 section 11, FR-SBC-SEC-0008, THR-SBC-0011, RB-SBC-0006, README, T-FRAUD-6, S-4, #106 |
| 2026-12-28 | Media networks per trunk, for carriers whose audio comes from servers their SDP doesn't name (advanced). Such a trunk's calls use a second relay, the **SBC carrier media relay** service, on the carrier media range (default 21000 to 21999, General tab, advanced). The firewall opens that range only to the listed networks, so the carrier's stream can latch to its first packet. Every other trunk and phone is unchanged, and nothing extra runs without media networks. A host inside the media networks could still take a call's audio, so they are limited to /16 or narrower. The LAN side resists RTP bleed on both relays. Migration to model 1.10.0 | ADR-SBC-0020, DES-SBC-0001 sections 5 and 8, FR-SBC-SEC-0009, THR-SBC-0010, RES-SBC-0004 F-9, F-13, F-14, RB-SBC-0006, RB-SBC-0004, T-MEDIA-1, I-MEDIA-1, I-TRK-6, S-5, #107 |
| 2026-12-30 | Carrier calls reach the PBX from a second address on the internal interface, the **carrier LAN address** (an IP alias, or a CARP VIP on an HA pair), and the PBX identifies the carrier trunk by that IP alone; the PBX trunk port is gone. `tcp_reuse_port` is off, so no more 477 for 60 s after a restart or idle close, toward the PBX or TCP/TLS carriers (#172). Required whenever a trunk is enabled: an upgraded install without it serves phones and refuses carrier calls (503, one log line). A phone call the PBX sends to the carrier address is refused. Migration to model 1.12.0; the PBX's trunk must change (RB-SBC-0004 step 1) | ADR-SBC-0022, RES-SBC-0012, RES-SBC-0013, DES-SBC-0001 sections 3, 4.4, 4.5, 4.6.1, THR-SBC-0033, RB-SBC-0004, RB-SBC-0006, README, T-CFG-4, I-PBX-1 to I-PBX-3, I-TRK-7, #181 |
| 2026-12-31 | The SBC answers the PBX's qualify OPTIONS to itself (its LAN and carrier LAN addresses) with 200, instead of passing them to the first carrier. A carrier that ignores OPTIONS made a FreePBX GUI trunk show as down and refuse every outbound call. Reverses DES-SBC-0001 open item 10 (#55). Carrier health with alerts follows in #188. No migration | RES-SBC-0014, DES-SBC-0001 sections 4.1, 4.5 and open item 10, RB-SBC-0004 step 1 and Troubleshooting, I-PBX-4, #187 |
| 2026-12-31 | `setup.sh` and `sbc.sh` messages reach the SBC log (syslog `os-sbc`, local0), not only stderr, which configd drops: every refusal to start says why in Services > SBC > Log, the missing carrier LAN address notice of ADR-SBC-0022 point 7 is logged, a failed `kamailio -c` logs its error lines, and each start logs its interfaces line once | DES-SBC-0001 section 2, README, T-SVC-4, I-SVC-8, #185 |
| 2026-12-31 | The settings migration to 1.12.0 saves on an upgraded install with trunks and no carrier LAN address: "an enabled trunk needs the address" moved from the model to the settings controller, so the settings form and the trunk dialog still refuse it but OPNsense's migration no longer does. No more `can't be saved, skip` error on every install | DES-SBC-0001 section 3, README, T-CFG-8, #186 |
| 2027-01-01 | HA: the SBC's settings sync to the backup (System > High Availability, "SBC (os-sbc)"), and on a CARP pair the SBC runs on the master only, on the External and LAN addresses chosen in its settings. CARP hooks start it on the new master and stop it on the old one; a backup refuses to start; rc no longer starts it at boot on a pair | ADR-SBC-0023, DES-SBC-0005, RB-SBC-0006 section 6, T-HA-1, T-CFG-9, I-HA-3, #108 |
| 2027-01-02 | Trunk health: the SBC pings every UDP and TCP trunk with Probe on (new per-trunk switch, on) with OPTIONS from its public identity, and logs `os-sbc ALERT trunk-down` / `trunk-up` when one stops answering or answers again. Any carrier reply counts except 408, 477 and 5xx, which Kamailio also makes itself. Live > Trunks shows Up, Down or Not probed. Calls are never refused by it. Opt-in: the PBX's qualify follows trunk health (no answer, or 503, while every trunk is down). TLS trunks are never probed. New General settings for the timing; migration to model 1.14.0 | ADR-SBC-0024, DES-SBC-0001 section 4.8, DES-SBC-0003 section 2, DES-SBC-0004 sections 7 and 8, RB-SBC-0004 step 1, RB-SBC-0005, RB-SBC-0006, THR-SBC-0034, FR-SBC-TRK-0004, T-TRK-1, T-MON-4, I-TRK-8, I-TRK-9, #188 |
