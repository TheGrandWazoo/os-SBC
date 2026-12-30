---
id: RES-SBC-0012
title: "New TCP and TLS carrier connections from any local port (#172)"
kind: research
status: concluded
date: 2026-12-29
owners: [Kevin Adams]
issue: 172
informs: [ADR-SBC-0022]
environment: {kamailio: "6.1.3 (port), master feb7f09 (patched)", freebsd: "15.1 (CI)", linux: "Debian 13 (WSL, local test)"}
artifacts: "deploy/lab/spikes/172/"
related: [ADR-SBC-0021, DES-SBC-0001, RB-SBC-0004, RES-SBC-0011]
---

# RES-SBC-0012: New TCP and TLS carrier connections from any local port (#172)

> **In short:** After the SBC closes its connection to a TCP or TLS carrier,
> calls to that carrier fail with 477 for 60 seconds, because Kamailio
> opens the new connection from the same listener port and the old one is
> still in TIME_WAIT. Kamailio has no setting that changes the source port
> for one destination only, and #152 needs the fixed port toward the PBX.
> A small core change, `set_forward_any_port()`, works in a local test,
> including the #172 case itself: after a restart, 477 without it and a
> connected call with it. But a review found two bugs in that draft (F-9),
> and the lab showed the SBC-to-PBX leg fails the same way (F-8), which no
> per-send function can fix while #152 needs a fixed source port. The patch
> is on hold, and the fix is now a design decision. **Concluded
> 2026-12-30:** ADR-SBC-0022 (accepted) fixes both legs with a carrier LAN
> address and `tcp_reuse_port` off, built in #181; the patch is dropped.

## Question

#172, found in the #105 lab run: after a restart, an Apply that restarts,
or the SBC closing an idle connection (`tcp_connection_lifetime`, 3605 s),
the PBX's next call to a TCP or TLS trunk gets 477 for about 60 seconds.
Which change makes those calls connect at once, without breaking #152 (the
PBX tells carrier calls from phone calls by the trunk port, over TCP too)
or #104 (carrier traffic leaves from the external socket)?

## Method

- Read Kamailio 6.1 and master: `core/forward.h` (`msg_send_buffer`),
  `core/tcp_main.c` (`tcpconn_connect`, `tcp_do_connect`, `_tcpconn_find`,
  the connection aliases), `core/forward.c` (`get_send_socket2`) and
  `core/main.c` (how the default TCP and TLS sockets are chosen).
- Reproduced #172 in CI on FreeBSD 15.1 (I-TRK-7, PR #177): a call to the
  TCP trunk, `sbc restart`, then the same call at once, with
  `net.inet.tcp.msl_local` raised to 30 s because CI's carriers are
  loopback aliases.
- Wrote the change against Kamailio master, built it in WSL and ran the
  local test in `deploy/lab/spikes/172/` (README there).

## Findings

**F-1. Cause.** With `tcp_reuse_port=yes` and a forced send socket,
`msg_send_buffer()` binds every new TCP or TLS connection to the forced
socket's address and port (6.1 and master alike). The SBC sets both: the
port for #152, the forced socket in `route[WAN_SOCKET]` for #104. When the
SBC closes the connection first, the TIME_WAIT is on its side, and the
next `connect()` with the same four addresses and ports fails with
`EADDRINUSE` until it ends. CI shows it:
`127.0.0.1.5070 198.51.100.6.5060 TIME_WAIT`, then `477`.

**F-2. No setting does it today.** `reuse_port` is one global value. The
script can't change it for a single send. `tcp_source_ipv4` applies only
when no socket is forced.

**F-3. The config-only alternative is fragile.** If `route[WAN_SOCKET]`
stopped forcing the socket for TCP and TLS and `tcp_source_ipv4` were set
to the external address, Kamailio would choose the Via socket as its
"main" TCP or TLS address. That is the first listener that is not
loopback. In production that is the external listener. On CI's loopback
addresses it is the last one, the internal side. It would also partly
undo #104. Rejected.

**F-4. A per-send flag works.** The change adds a send flag that
`forward.h` honours: a new connection binds to the forced socket's
address with port 0, so the kernel picks a free port. A script function,
`set_forward_any_port()`, sets it, alongside `set_forward_no_connect()` and
`set_forward_close()`. Existing connections are still found: Kamailio
indexes every connection by (peer, local address, any port) too, so a
lookup without a local port finds connections the carrier opened to the
listener as well. Local test (Kamailio master + the change, Linux):

| Request | Source of the connection the sink saw |
|---|---|
| C1, with the function | 127.0.1.30:35921 (new, random port) |
| C2, with the function | 127.0.1.30:35921 (reused) |
| C3, without | 127.0.1.30:5090 (the listener's port, unchanged) |

**F-5. Limits.**
- Requests that tm builds itself (`uac.c`, for example a BYE the
  dialog module sends when it ends a call) don't carry script flags. They
  still use the listener port when they need a new connection. Usually
  they find the call's connection open.
- The TLS branch has the same one-line change but was not run locally
  (the build had no TLS). The FreeBSD CI case will cover TLS once the
  patch is carried.
- Not yet run on FreeBSD or with the SBC's own config. F-7 shows the
  fix end to end on Linux.

**F-7. The fix, end to end.** `local-test/timewait.sh` runs the #172 case
against the patched Kamailio in a private Linux network namespace:
a call, a Kamailio restart, then the same call without and with the
function. Inside the namespace, `tcp_tw_reuse` and TCP timestamps are off,
because Linux otherwise recycles a TIME_WAIT pair for a bound port, which
FreeBSD doesn't. A first run with timestamps on connected without the
function too, so it proved nothing.

| Request | Result |
|---|---|
| P1, before the restart | 486 from the sink, over 127.0.1.30:5090 |
| after the restart | `TIME-WAIT 127.0.1.30:5090 127.0.1.40:5099` on Kamailio's side |
| P2, without the function | **477**, `connect ... failed Cannot assign requested address` (the #172 failure) |
| A1, with the function | **486** from the sink, over a new connection from 127.0.1.30:41735 |
| A2, with the function | 486, the same connection reused |

**F-6. A side bug, fixed.** Each 477 left its relay session in rtpproxy,
because `failure_route` doesn't run for an error `t_relay()` returns at
once. Fixed in PR #177 (`route[RELAY]`, new calls only). Reading that code
found #178: a rejected re-INVITE may end the media of a call that is up.

**F-8. The PBX leg fails the same way (lab, 2026-12-29).** On os-sbc
1.0.0_262 with FreePBX 17, a carrier call padded to 1400 bytes reached the
PBX over TCP from `192.168.202.1:5062`. After `configctl sbc restart`, both
connections to the PBX were in TIME_WAIT on the firewall's side, and the
same padded call got 477 (`connect 192.168.202.20:5062: (48) Address
already in use`). An unpadded call (UDP) worked during the window, and the
padded call worked again once TIME_WAIT had expired. Details on #172.
#152 needs the trunk port as the source toward the PBX, so
`set_forward_any_port()` can't help there.

**F-9. Review of the draft patch (minions, 2026-12-29).**
- `SND_F_ANY_PORT = (1 << 3)` collides with master's `SND_F_FORCE_PROTO`.
  The free bits were checked in 6.1, which has fewer flags. F-4 and F-7
  were measured with the collision, so they show the source port changing
  but not the final code.
- Every any-port connect logs `could not find corresponding listening
  socket ... using default` (it is in our own test logs). `tcp_do_connect()`
  must not match the ephemeral port when the flag is set.
- The WS hunk and wording are wrong: Kamailio never opens WS connections
  itself.
- Core `tcp_close_rst` (RST on close, so no TIME_WAIT) exists and was
  missed under F-2. It covers the idle close only; a restart closes
  connections through `tcpconn_destroy_all()`, which ignores it.
- Upstream kamailio/kamailio#5112 (open) and #5111 (withdrawn) are about
  the same global `tcp_reuse_port` limit.
- Classifying by TCP source port is unusual: clients normally connect from
  ephemeral ports. A design that gives carrier traffic its own LAN address,
  with `tcp_reuse_port` off, fixes both legs without a patch.

## What changes

- **On hold (Kevin, 2026-12-29):** nothing goes upstream until the
  design is decided. ADR-SBC-0022 (draft) proposes a carrier LAN address
  with `tcp_reuse_port` off, which fixes both legs without the patch. If the patch is
  still wanted, it first needs the F-9 fixes, a TLS run and a fresh test.
- Upstream, if still wanted: Kevin opens the PR to kamailio/kamailio
  (patches 0001 and 0002) and the docs PR to kamailio/kamailio-wiki (0003). Their
  contribution guide wants AI use declared in the PR template, not in
  commit trailers, so the commits have no `Co-Authored-By` line.
- Once merged: a backport to 6.1 goes in
  `deps/patches/net/kamailio/` with the #63 rule cited, as ADR-SBC-0021
  D-8 does for `verify_server_name`. `route[WAN_SOCKET]` calls
  `set_forward_any_port()` for TCP and TLS. I-TRK-7 then expects the
  call to connect, and RB-SBC-0004's 477 entry goes. This note is then
  concluded, and those documents cite it.
- Until then, the RB-SBC-0004 entry describes the 60-second window.
- **Concluded (2026-12-30):** Kevin accepted ADR-SBC-0022, so the patch
  is dropped and nothing goes upstream. #181 builds the carrier LAN
  address with `tcp_reuse_port` off; I-TRK-7 and I-PBX-1 now expect the
  call to connect right after a restart, and RB-SBC-0004's 477 entry says
  how to get the fix.

## Machine-readable

```yaml
findings:
  - id: F-1
    claim: "tcp_reuse_port plus a forced socket binds new TCP/TLS connections to the listener port, so TIME_WAIT on the SBC's side blocks the next connection with EADDRINUSE"
    result: confirmed
    affects: [ADR-SBC-0021, DES-SBC-0001]
  - id: F-2
    claim: "Kamailio 6.1 and master offer no per-send way to drop the listener port"
    result: confirmed
    affects: []
  - id: F-3
    claim: "no forced socket plus tcp_source_ipv4 is a safe config-only fix"
    result: refuted
    affects: [DES-SBC-0001]
  - id: F-4
    claim: "a send flag set by set_forward_any_port() gives new connections a random port and still reuses existing ones"
    result: partial
    reason: "measured with the flag-bit collision of F-9; the final code needs a retest"
    affects: [DES-SBC-0001]
  - id: F-5
    claim: "the TLS branch of the change behaves like the TCP branch"
    result: untested
    reason: "the local build had no TLS module; covered by FreeBSD CI once the patch is carried"
    affects: [ADR-SBC-0021]
  - id: F-7
    claim: "with set_forward_any_port(), a call right after a restart connects while the old connection is in TIME_WAIT on Kamailio's side; without it, 477"
    result: partial
    reason: "measured with the flag-bit collision of F-9; the final code needs a retest"
    affects: [DES-SBC-0001, RB-SBC-0004]
  - id: F-8
    claim: "the SBC-to-PBX TCP leg (#152) fails with 477 for 60 s after an SBC restart too"
    result: confirmed
    affects: [DES-SBC-0001, FR-SBC-PBX-0002]
  - id: F-9
    claim: "the draft upstream patch is correct as written"
    result: refuted
    affects: []
  - id: F-6
    claim: "a 477 from t_relay() leaves its relay session"
    result: confirmed
    affects: [DES-SBC-0001]
```
