# Spike #172: new carrier connections from any local port

> **In short:** The change we offer Kamailio upstream (a core function
> `set_forward_any_port()`), and the local test that shows what it does. On
> 2026-12-29 it ran in WSL against Kamailio master built from source. The
> findings are in RES-SBC-0012. Nothing here ships in the plugin: under the
> #63 rule we carry a Kamailio patch only once upstream has merged it.

## Files

| File | What it is |
|---|---|
| `upstream/0001-core-added-set_forward_any_port-function.patch` | The core change, against Kamailio master (feb7f09): a send flag `SND_F_ANY_PORT`, honoured in `forward.h` (TCP, TLS) and `tcp_main.c` (WS), the native function and its KEMI export |
| `upstream/0002-debugger-added-name-for-set_forward_any_port-action.patch` | The action's name for the debugger module, a separate commit because Kamailio wants one commit per component |
| `upstream/0003-core-docs-for-set_forward_any_port.patch` | The docs, against kamailio/kamailio-wiki (`docs/cookbooks/devel/core.md`) |
| `local-test/k.cfg` | Kamailio with `tcp_reuse_port=yes` that forwards every request from UDP over TCP from a forced socket, and calls `set_forward_any_port()` when the request has an `X-Any-Port` header |
| `local-test/sink.py` | TCP sink on 127.0.1.40:5099: prints each connection's source address and the Call-IDs on it |
| `local-test/send.py` | Sends one OPTIONS to the test Kamailio |

## How to rerun

In WSL (Debian 13), without root:

1. Get the build tools into a scratch folder: `apt-get download bison flex
   m4 libfl2 libfl-dev`, unpack each with `dpkg-deb -x`, and put their
   `usr/bin` on `PATH`, with `M4` and `BISON_PKGDATADIR` pointing into the
   unpacked tree. `uv tool install cmake` provides cmake.
2. Clone Kamailio master, `git am upstream/000[12]-*.patch`, then build
   only what the test needs:

   ```sh
   cmake -B build -DMODULE_GROUP_NAME="" -DINCLUDE_MODULES="sl tm pv xlog ctl kex corex"
   cmake --build build -j8
   ```

3. In `local-test/k.cfg`, replace `MODULES/` with the build's
   `build/src/modules/` path. Start `python3 sink.py`, then Kamailio with
   `kamailio -f k.cfg -Y <rundir> -P <rundir>/k.pid -E`, and send:

   ```sh
   python3 send.py C1 X-Any-Port:1
   python3 send.py C2 X-Any-Port:1
   python3 send.py C3
   ```

Expected: C1 opens a connection from 127.0.1.30 with a random port, C2
reuses it, and C3 (without the function) opens one from 127.0.1.30:5090,
the listener's port, as before.

The 127.0.1.x addresses keep clear of 127.0.0.x:5070, where earlier local
runs left a Kamailio bound.
