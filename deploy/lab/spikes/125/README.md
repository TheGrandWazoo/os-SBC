# Spike #125: end calls before the SBC stops

> **In short:** A patch to the rendered Kamailio config and three scripts.
> They checked, on 2026-12-23 on the lab firewall (DES-SBC-0002), how the
> SBC can end its calls before a stop (#120): `dlg.end_dlg` for answered
> calls, `tm.cancel` for ringing ones, and phones behind NAT. The findings
> are in RES-SBC-0009. Nothing here ships in the plugin.

## Files

| File | What it is |
|---|---|
| `kamailio-spike125.patch` | Against the `kamailio.cfg` that os-sbc 1.0.0_168 renders in the lab. It moves `set_contact_alias()` before `route(DLG_START)` for a phone's INVITE, logs each call's direction and the phone's real address (`spike125 start:`), and adds `event_route[tm:local-request]`, which logs every request Kamailio sends itself and calls `unforce_rtp_proxy()` for its BYEs (`spike125 local:`) |
| `end_call.sh` | On the firewall: ends one call in the given `dlg.list` state (default 4, answered) with `dlg.end_dlg`, captures SIP on the WAN, LAN and management interfaces, and prints the captures, the relay session count and the `spike125` log lines |
| `cancel_call.sh` | On the firewall: cancels the ringing call with `kamcmd tm.cancel "<call-id>" "s:<cseq>"` and prints the captures |
| `end_all.sh` | On the firewall: ends every call the SBC holds, as the stop helper will: `dlg.end_dlg` for states 3 and 4, `tm.cancel` for 1 and 2, nothing for 5 |

## How to rerun

The firewall's root shell is tcsh. Copy the files over with `scp` and run
the scripts with `sh`; heredocs over `ssh` break.

1. Back up and patch the rendered config, check it, and restart Kamailio
   alone. `configctl sbc restart` would also work, but `sbc.sh` doesn't
   render the template, so the patch stays either way:

   ```
   mkdir -p /root/spike125
   cp -p /usr/local/etc/kamailio/kamailio.cfg /root/spike125/kamailio.cfg.orig
   patch /usr/local/etc/kamailio/kamailio.cfg < /root/spike125/kamailio-spike125.patch
   kamailio -c -f /usr/local/etc/kamailio/kamailio.cfg
   /usr/local/etc/rc.d/kamailio restart
   ```

   The patch carries the lab's PBX address (`192.168.202.20`); change it
   for another lab.
2. Put calls up, then run a script:
   - from a phone: dial `*43`, then `sh /root/spike125/end_call.sh`;
   - from the PBX to a phone: on FreePBX,
     `asterisk -rx "channel originate PJSIP/1001 application Echo"`,
     answer, then `end_call.sh`;
   - a carrier call: on the SIP host,
     `carrier_sim.py carrier-call --listen 198.51.100.10:5060 --sbc 198.51.100.1:5060 --to 7000 --sdp 198.51.100.10 --phase 60`,
     then `end_call.sh`; `--to` any other number rings 1001 through the
     PBX, for `end_all.sh`;
   - a ringing call: originate as above, don't answer, then
     `cancel_call.sh`.

   The LAN capture doesn't show packets to the PBX's trunk port 5062; turn
   on `pjsip set logger on` in Asterisk to see that leg.
3. Restore: `configctl template reload OPNsense/SBC`, then
   `configctl sbc restart`. Check that
   `diff /usr/local/etc/kamailio/kamailio.cfg /root/spike125/kamailio.cfg.orig`
   prints nothing.
