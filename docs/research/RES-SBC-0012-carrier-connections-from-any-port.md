---
id: RES-SBC-0012
title: "New TCP and TLS carrier connections from any local port (#172)"
kind: research
status: in-progress
date: 2026-12-29
owners: [Kevin Adams]
issue: 172
informs: []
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
> A 45-line core change, `set_forward_any_port()`, fixes it and works in a
> local test, including the #172 case itself: after a restart, 477 without
> it and a connected call with it. Under the #63 rule we offer it upstream first and carry it
> only once Kamailio has merged it.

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

## What changes

- Upstream: Kevin opens the PR to kamailio/kamailio (patches 0001 and
  0002) and the docs PR to kamailio/kamailio-wiki (0003). Their
  contribution guide wants AI use declared in the PR template, not in
  commit trailers, so the commits have no `Co-Authored-By` line.
- Once merged: a backport to 6.1 goes in
  `deps/patches/net/kamailio/` with the #63 rule cited, as ADR-SBC-0021
  D-8 does for `verify_server_name`. `route[WAN_SOCKET]` calls
  `set_forward_any_port()` for TCP and TLS. I-TRK-7 then expects the
  call to connect, and RB-SBC-0004's 477 entry goes. This note is then
  concluded, and those documents cite it.
- Until then, the RB-SBC-0004 entry describes the 60-second window.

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
    result: confirmed
    affects: [DES-SBC-0001]
  - id: F-5
    claim: "the TLS branch of the change behaves like the TCP branch"
    result: untested
    reason: "the local build had no TLS module; covered by FreeBSD CI once the patch is carried"
    affects: [ADR-SBC-0021]
  - id: F-7
    claim: "with set_forward_any_port(), a call right after a restart connects while the old connection is in TIME_WAIT on Kamailio's side; without it, 477"
    result: confirmed
    affects: [DES-SBC-0001, RB-SBC-0004]
  - id: F-6
    claim: "a 477 from t_relay() leaves its relay session"
    result: confirmed
    affects: [DES-SBC-0001]
```
