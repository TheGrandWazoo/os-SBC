# Spike #140: topology hiding with topos, topos_htable and uac

> **In short:** A patch to the rendered Kamailio config and four scripts.
> On 2026-12-26 they checked, on the lab firewall (DES-SBC-0002), the
> topology-hiding design of DES-SBC-0001 section 4.7 (ADR-SBC-0018, #104):
> `topos` with in-memory `topos_htable` storage, `uac` host rewrites in
> From and To, and `os-sbc` as Server and User-Agent. The findings are in
> RES-SBC-0010. Nothing here ships in the plugin.

## Files

| File | What it is |
|---|---|
| `kamailio-spike140.patch` | Against the `kamailio.cfg` that os-sbc 1.0.0_193 renders in the lab. It loads `uac`, `topos` and `topos_htable`. It turns on `append_fromtag`, sets the topos expiries, and calls `record_route()` for every initial request. It adds `event_route[topos:msg-outgoing]` and `msg-incoming`, which only log (`spike140 tps-...`) and strip on both sides. It adds `route[SPK_HOSTS]` (From/To host rewrite with `uac`), `route[SPK_UA]` (User-Agent on every request from the PBX) and a `reply_route` (Server and User-Agent on every reply from the PBX) |
| `capture.sh` | On the SIP host: a WAN capture of an outbound call (Asterisk to the simulated carrier) and an inbound carrier call to 7000, each with a re-INVITE |
| `cap_start.sh` | On the firewall: starts WAN and LAN captures for the phone tests. Stop them with `kill $(cat /root/spike140/cap.pids)` |
| `during_call.sh` | On the firewall, while one call is up: reads the topos tables, `dlg.list` and the live view, then ends the call with `dlg.end_dlg` |

## How to rerun

The firewall's root shell is tcsh. Copy the files over with `scp` and run
the scripts with `sh`. Wrap any command that redirects stderr in
`sh -c '...'`: tcsh reads `2>` as an argument.

1. Back up and patch the rendered config, check it, and restart Kamailio
   alone:

   ```
   mkdir -p /root/spike140
   cp -p /usr/local/etc/kamailio/kamailio.cfg /root/spike140/kamailio.cfg.orig
   patch /usr/local/etc/kamailio/kamailio.cfg < /root/spike140/kamailio-spike140.patch
   kamailio -c -f /usr/local/etc/kamailio/kamailio.cfg
   /usr/local/etc/rc.d/kamailio restart
   ```

   The patch carries the lab's PBX address (`192.168.202.20`). Change it
   for another lab.
2. Trunk calls: copy `carrier_sim.py` (from `deploy/lab/carriers/`) and
   `capture.sh` to `/tmp/sbc140/` on the SIP host and run
   `sh /tmp/sbc140/capture.sh run1`. When it prints `originate now`, place
   the outbound call on FreePBX:
   `asterisk -rx "channel originate PJSIP/12025550123@carrier application Echo"`.
   The number is a fictional 555-01xx number.
3. A call that rings for a long time: the CLI `originate` gives up after
   30 seconds, so use a call file with `WaitTime: 120` and
   `Channel: PJSIP/12025550123@carrier` in `/var/spool/asterisk/outgoing/`,
   with `carrier_sim.py carrier-answer --early ... --phase 70` answering.
4. Phone tests (MicroSIP registered through the SBC):
   `sh /root/spike140/cap_start.sh`, then:
   - `*43` from the phone, with hold and resume;
   - the PBX calls the phone (a call file with `Channel: PJSIP/1001` and
     `Application: Echo`), answered on the phone;
   - `*43`, then hang up from Asterisk
     (`channel request hangup PJSIP/1001-...`);
   - `*43`, then `dlg.end_dlg` (as in `during_call.sh`).
5. After every failed test call, check `core show channels` on FreePBX
   and `relay_sessions` in `configctl sbc live stats`. A call whose topos
   record is gone stays up at the PBX and keeps its relay session
   (RES-SBC-0010 F-7).
6. Restore: `configctl template reload OPNsense/SBC`, then
   `configctl sbc restart`. Check that
   `diff /usr/local/etc/kamailio/kamailio.cfg /root/spike140/kamailio.cfg.orig`
   prints nothing.

