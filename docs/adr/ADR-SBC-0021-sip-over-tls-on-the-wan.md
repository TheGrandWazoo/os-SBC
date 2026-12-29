---
id: ADR-SBC-0021
title: "Offer SIP over TLS on the WAN, with checked carrier certificates and SRTP-only offers refused"
kind: adr
status: accepted
date: 2026-12-28
deciders: [Kevin Adams]
supersedes: []
related: [FR-SBC-SEC-0005, FR-SBC-NET-0002, THR-SBC-0009, RES-SBC-0011, ADR-SBC-0008, ADR-SBC-0016, ADR-SBC-0018, DES-SBC-0001]
---

# ADR-SBC-0021: Offer SIP over TLS on the WAN, with checked carrier certificates and SRTP-only offers refused

> **In short:** The SBC gets an optional TLS listener on the WAN (default
> port 5061), with its certificate picked from System > Trust. Phones can
> register and call over TLS next to plain SIP. Each trunk gets a transport
> setting (UDP, TCP or TLS). A TLS trunk's certificate is checked against the
> system CA bundle and the trunk's host name by default, with an off switch
> per trunk. Kamailio's released versions can't check host names, so we
> carry the fix upstream has merged until a release has it. TLS 1.2 is the
> minimum. The PBX side stays plain UDP. An offer that has only SRTP audio
> is refused with 488, because SRTP is still out of scope.

**Accepted 2026-12-28** with Kevin's decisions on #105, on merging the
design (#170). The implementation differs in five places, and the decisions
below say so:

- the carrier CA bundle is a hashed directory (`ca_path`), not `ca_list`
  (D-3);
- the certificate is read from config.xml by `tls.py` (D-4);
- the trunk profile is chosen with `$xavp(tls[0]=>server_id)` (D-7);
- a `sips:` request over UDP or TCP gets 416 (D-6);
- a TLS trunk with the check on gets 503 while Kamailio has no name check
  (D-8).

## Context

Today, all signalling on the WAN is plain UDP or TCP. Remote phones send
their digest responses, numbers and SDP in clear text over the internet,
and so do carriers (THR-SBC-0009, residual high). The design review asked
for TLS in 1.0 (RES-SBC-0011 F-11). Kevin decided the details on #105
(2026-12-28).

Facts that shape the decision, checked by a research minion and, for the
key claims, by main Claude against the sources:

- **The deps build already has the `tls` module** (`deps/build.conf`), on
  OpenSSL from OPNsense's packages. OPNsense 26.7.11's port builds Kamailio
  **6.1.3** and already patches `tls_bio.c`.
- **Kamailio checks only the certificate chain, not the host name.** The
  6.0 and 6.1 tls docs list this under Known Limitations: verification
  "ignores the certificate name, Subject Altname and IP extensions". Any
  valid public certificate, for any domain, would pass as the carrier.
- **Upstream has merged the fix.** Commit
  kamailio/kamailio@f9ef0ddd2305 (2026-10-24) adds the profile attribute
  `verify_server_name`. It uses OpenSSL's `SSL_set1_host()` with no
  partial wildcards, and matches an IP address against the certificate's IP
  entries. It is on master, not on the 6.0 or 6.1 branches. A test
  cherry-pick onto 6.1.3, with the port's patches applied, conflicted only
  in surrounding lines: option-table entries that exist only on master,
  `tls_openssl.h` that 6.1 doesn't have, and an include. It needs a small
  hand-adapted backport.
- **Profiles per destination.** `tls.cfg` can hold `[client:any]`
  profiles chosen by `server_id`, set per request with
  `tls_set_connect_server_id()`, and `$xavp(tls=>server_name)` sets SNI
  and the name to check. An unmatched id falls back to `[client:default]`
  without a warning, so the default profile must be strict.
- **With `method = TLSv1.2+`, `cipher_list` sets only the TLS 1.2
  ciphers.** TLS 1.3 uses OpenSSL's default suites, which are all strong.
- **`tls.reload`** re-reads `tls.cfg` and the certificate files and keeps
  established connections on the old ones. If loading fails, it returns
  fault 500 and keeps the old configuration.
- **A missing, unreadable or mismatched certificate or key stops Kamailio
  from starting**, in a child process after `kamailio -c` has passed. An
  expired certificate loads, and only peers refuse it. A bad certificate
  would therefore take plain SIP down with it unless the plugin checks it
  first.
- **OPNsense has no "certificate changed" event for plugins.**
  `\OPNsense\Trust\Store::getCertificate($refid)` returns the certificate,
  key and CA chain (os-haproxy exports the same way). The system CA bundle
  is written to `/usr/local/etc/ssl/cert.pem`. The ACME client renews a
  certificate in place (same refid) and then runs its automations. One
  automation type runs any configd action that has a description.

Kevin's decisions (#105, 2026-12-28):

1. Trunk transport: UDP (default), TCP or TLS.
2. A carrier's certificate is checked against the CA bundle and the host
   name by default. An off switch per trunk, with a warning.
3. TLS 1.2 minimum, TLS 1.3 also allowed, with Mozilla "intermediate"
   ciphers.
4. Plain SIP on the WAN stays. No TLS-only switch in #105.
5. Backport f9ef0dd for the host-name check.
6. Refuse SRTP-only offers with 488 (RES-SBC-0011 F-11).

## Decision

**TLS is an optional WAN listener and a per-trunk transport. Certificates
come from the trust store and are checked before Kamailio sees them.
Carrier certificates are checked for chain and host name. SRTP-only offers
are refused.** The items are D-1 to D-10, in order.

1. **General settings.**
   - `tls_enabled`, off by default.
   - `tls_port`, default 5061. Validation refuses the SIP port, the trunk
     port and both relay ranges.
   - `tls_certificate`, a certificate from System > Trust. It is required
     when TLS is on and must have a private key.
2. **Listener.** One more socket, on the WAN only:
   `listen=tls:SBC_EXT_IP:TLS_PORT advertise SBC_EXT_ADV:TLS_PORT`.
   - The PBX side stays UDP (with TCP for large requests, #152). The PBX
     sees no difference between a TLS phone and a UDP phone.
   - The tls module and `enable_tls=yes` are loaded only when the listener
     is on, so a site without TLS runs the same configuration as today.
   - `tls_threads_mode=2` is set explicitly; the docs ask for it with
     OpenSSL 3.
3. **`tls.cfg`** is written by setup from the model and from the exported
   files:
   - `[server:default]`:
     - the certificate, with its chain, and the key;
     - `method = TLSv1.2+`, and `cipher_list` set to Mozilla intermediate
       for TLS 1.2 (ECDHE with AES-GCM or ChaCha20-Poly1305);
     - no client certificate asked for: phones authenticate to the PBX
       with digest, as today;
     - renegotiation stays off (the module default).
   - `[client:default]`:
     - `method = TLSv1.2+`;
     - `verify_certificate`, `require_certificate` and
       `verify_server_name` all on;
     - `ca_list = /usr/local/etc/ssl/cert.pem`.

       *As built:* `ca_path` points to `tls/ca/`, a hashed directory that
       `tls.py` builds from that bundle (one file per CA, named by subject
       hash). Loading the bundle with `ca_list` took about 40 MB of shared
       memory per profile, so Kamailio's default 64 MB ran out at two or
       three profiles. With `ca_path`, 21 profiles used 23 MB. `tls.py`
       keeps a digest of the bundle and rebuilds the directory only when
       the bundle changes.

     A connection that matches no trunk profile therefore fails closed.
   - **One `[client:any]` per TLS trunk:** `server_id` is the trunk's model
     UUID and `server_name` its address. With the trunk's check off,
     `verify_certificate`, `require_certificate` and `verify_server_name`
     are all `no`.
4. **Certificate export and checks.** A setup step exports the chosen
   certificate with `Store::getCertificate()` into
   `/usr/local/etc/kamailio/tls/`: the directory is mode 0750 and the key
   0640, owned root:kamailio, written under umask 027. Before Kamailio
   starts or reloads, `openssl` checks that:
   - the certificate and key parse;
   - the key matches the certificate;
   - the certificate is valid now (not expired, not yet valid).

   If a check fails, the setup step logs one line, for example:
   `os-sbc: TLS certificate "<description>" expired 2027-01-05; TLS
   listener off, plain SIP still up`. It then leaves `SBC_TLS` out of
   `sbc-local.cfg`, and the listener and module stay off. Plain SIP and
   calls keep working. A certificate that expires within 14 days logs a
   warning once a day.

   *As built:* `tls.py` reads the certificate, its key and its CA chain
   (through `caref`) straight from `/conf/config.xml`, where System > Trust
   keeps them base64-encoded. This is the data `Store::getCertificate()`
   reads, without starting PHP at every start. It writes `server.pem`
   (certificate, then chain), `server.key` and `tls.cfg`.
5. **Renewal without dropping calls.** A configd action, `sbc reload_tls`
   (described as "Reload SBC TLS certificate"), re-exports and checks the
   certificate, and runs `tls.reload` only if the files changed.
   - Established connections and calls stay up. New connections get the
     new certificate.
   - If `tls.reload` fails, the old certificate stays in use and the log
     says so.
   - The ACME client's "configd" automation can call the action, and
     RB-SBC-0006 explains how to set that up.
   - An hourly cron job, registered by the plugin, runs the same action,
     so a certificate replaced by hand is picked up too.
     *As built (#173):* OPNsense reads plugin cron jobs only when cron is
     rebuilt, so the plugin's Apply runs `cron restart` after it applies
     the settings. Turning TLS on adds the job; turning it off removes it.
   - TLS that was off because of a bad certificate needs a new listener,
     so a good certificate then sets the restart-pending flag
     (ADR-SBC-0016) instead of reloading.
6. **Phones over TLS.**
   - REGISTER handling (DES-SBC-0001 4.3) gets alias PROTO 3 for TLS. A
     `transport=tls` Contact parameter is moved to `sbct=` as TCP's is
     today.
   - A `sips:` Contact is now accepted when the REGISTER arrived over
     TLS. The PBX sees a `sip:` Contact with `sbcs=1`, and the scheme is
     restored in the 200 OK and on the way to the phone. A `sips:`
     Contact over UDP or TCP is still refused with 400.
   - Calls to the phone reuse its open TLS connection, as for TCP. The SBC
     can't open a TLS connection to a phone behind NAT, so a phone whose
     connection has closed is unreachable until it registers again (480).
   - `tcp_connection_lifetime` goes from 120 s to 3605 s, longer than the
     usual one-hour registration. Phones' CRLF keepalives keep the
     connection open behind NAT.
   - `enable_double_rr` (already on) records both sockets, so the
     transport change from TLS to UDP is routed correctly within the
     dialog.
   - *As built:* a request whose R-URI is `sips:` is accepted only over
     TLS, and goes to the PBX as `sip:`. Over UDP or TCP it gets `416 sips:
     needs TLS` (RFC 5630 says a `sips:` request must not leave TLS).
7. **Trunk transport.** Two new trunk fields:
   - `transport`: UDP (default), TCP or TLS;
   - `tls_verify`, default on, shown only for TLS. The page warns when it
     is off.

   An empty port means 5060 for UDP and TCP, and 5061 for TLS. A TLS trunk
   needs TLS turned on, and validation says so. Outbound
   (`route[TO_TRUNK]`):
   - `$du` gets `;transport=tcp` or `;transport=tls`;
   - a TLS trunk calls `tls_set_connect_server_id("<uuid>")` and sets
     `$xavp(tls=>server_name)` to the trunk's address, so SNI is sent and
     the host name is checked;
   - `route[WAN_SOCKET]` already leaves TCP and TLS next hops to their own
     connection.

   Inbound trunk calls are still identified by source address (inbound
   networks). Carriers aren't asked for a client certificate.

   Two TLS trunks on the same address and port would share one connection
   and one check, so validation refuses them.

   *As built:* the trunk's profile is chosen with
   `$xavp(tls[0]=>server_id)` (the module's `xavp_cfg`), next to
   `$xavp(tls=>server_name)`, rather than `tls_set_connect_server_id()`.
   This has the same effect, and both values are set in one place.
8. **Host-name check: carry the upstream fix.**
   - The deps build adds f9ef0dd, adapted to the port's Kamailio, as an
     extra patch on `net/kamailio`. The published source (GPL) includes the
     patch.
   - The deps build fails if the built `tls.so` lacks
     `verify_server_name`.
   - The patch is dropped when OPNsense's port moves to a Kamailio release
     that has it. ROADMAP tracks this.
   - This follows the #63 rule: a patch only for a fix upstream has
     merged, kept until it is released.
   - A trunk given by IP address is checked against the certificate's IP
     entries. Carriers usually issue certificates for names only, so the
     help text says to give a TLS trunk by host name.
   - *As built:* the patch is `deps/patches/net/kamailio/patch-sbc-tls-verify-server-name`,
     copied into the port's `files/` by the deps build, which adds 100 to
     `PORTREVISION`. `tls.py` looks for `verify_server_name` in `tls.so`.
     Without it (a stock Kamailio), the TLS listener and trunks with the
     check off still work. A trunk with the check on is refused with
     `503 TLS certificate check unavailable`, and logged, so it is never
     called unchecked.
9. **Firewall.** With automatic rules on and TLS on,
   `sbc_firewall_rules()` adds a pass rule on the external interface: TCP
   to `tls_port`.
10. **SRTP-only offers get 488.**
    - An INVITE, re-INVITE or UPDATE whose SDP has audio only as
      `RTP/SAVP`, `RTP/SAVPF` or `UDP/TLS/RTP/SAVP(F)` (and no
      `RTP/AVP` audio) is refused with `488 SRTP not supported`. This
      applies from either side, before the relay is asked for a session.
    - Offers with plain RTP audio pass as today, including best-effort SRTP
      that offers `RTP/AVP` with crypto attributes.
    - The 488 goes back to the side that offered. The log line names the
      direction and the trunk or phone.

## Alternatives considered

- **Chain check only for 1.0.** No patch, but any valid public
  certificate passes as any carrier, so the check adds little. Rejected by
  Kevin.
- **Check the name in the configuration**, by comparing the peer's SAN in
  `event_route[tls:connection-out]`. It is unconfirmed whether the peer
  values can be read there, and only one SAN is easy to compare. Rejected.
- **Wait for a Kamailio release with the fix.** No release date, and
  OPNsense's port moves on its own schedule. Rejected; the patch is
  dropped once a release has it.
- **A TLS terminator in front (stunnel).** Hides the client address from
  Kamailio, which breaks bans, limits and NAT handling. Rejected.
- **TLS to the PBX too.** The PBX is on the trusted LAN (B3 in the threat
  model), and FreePBX would need a certificate for it. Out of scope; a
  parking-lot line.
- **Client certificates for phones.** Strong, but every phone would need a
  certificate from a CA the SBC trusts. Digest at the PBX stays. Parking
  lot.
- **TLS 1.3 only.** Older phone firmware and some carriers would fail.
  Rejected by Kevin.
- **A TLS-only switch for phones.** Deferred (Kevin). Parking lot.
- **Relay SRTP offers unchanged.** The call is set up but has no audio,
  and nothing says why. Rejected (RES-SBC-0011 F-11).

## Consequences

- **Easier:**
  - Remote phones and carriers can keep their signalling and digest
    responses private on the internet.
  - THR-SBC-0009's residual drops from high to medium for sites that use
    TLS. Media stays in clear until SRTP, which is in the parking lot.
- **Harder:**
  - A patch to maintain on Kamailio, re-checked at every port update. The
    deps build fails loudly if it no longer applies.
  - Each TLS connection costs memory and a handshake. The defaults
    (`tls_max_connections` 2048) are far above a small site's needs.
  - Calls to a TLS phone depend on its connection staying open. Phones with
    long registration intervals and no keepalives become unreachable
    behind NAT. RB-SBC-0004 gets a troubleshooting callout.
- **New failure modes, made visible:**
  - an expired or bad certificate turns TLS off with a log line rather
    than stopping the SBC;
  - a carrier certificate that fails the check fails the call, and
    Kamailio logs the TLS error (`certificate verify failed`). In local
    runs the PBX got no reply at once; its INVITE timed out with 408 after
    about 32 seconds. The lab checks this against a real carrier;
  - a TLS trunk while TLS is off gets `503 TLS unavailable`;
  - an SRTP-only offer gets a 488 with a reason.
- **HA (#108):** config sync carries the trust store and settings. Each
  node exports its own copy at start.
- **Follow-on:** I-SEC-3 (register and call over TLS), and new cases for
  renewal without dropping calls, an expired certificate, a carrier with
  the wrong name, a TLS trunk, and the 488. CI covers what it can without a
  lab (generated `tls.cfg`, the 488 with SIPp over UDP, the listener on a
  self-signed certificate). The lab covers real phones and the ACME path.

## References

- #105, with Kevin's decisions (2026-12-28 comments)
- Kamailio tls module docs, 6.0.x and 6.1.x (Known Limitations,
  `tls_set_connect_server_id`, `tls.reload`)
- kamailio/kamailio@f9ef0ddd23059be69ce0df3be6fdc3dde673b657
  (`verify_server_name`)
- opnsense/ports tag 26.7.11, `net/kamailio` (6.1.3)
- opnsense/core `OPNsense/Trust/Store.php`, `system_trust_configure()`;
  opnsense/plugins `security/acme-client` (automations)
- Mozilla server-side TLS guidelines (intermediate)
- RFC 3261 §26, RFC 5630 (`sips:`), RFC 6125, RFC 3711
- RES-SBC-0011 F-11, DES-SBC-0001 sections 3, 4.3, 4.5, 5, 8
