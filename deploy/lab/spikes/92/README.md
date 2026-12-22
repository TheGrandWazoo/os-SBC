# Spike #92: confirm the monitoring design in the lab

> **In short:** A throwaway Kamailio config, two probe scripts and a syslog
> filter. Together they checked DES-SBC-0003's [verify] items on the Proxmox
> lab (DES-SBC-0002) on 2026-12-22. The findings are in RES-SBC-0006, and
> the replies recorded here became the fixtures in `tests/fixtures/live/`.
> Nothing here ships in the plugin.

## Files

| File | Where it goes | What it is |
|---|---|---|
| `kamailio-spike92.cfg` | Lab firewall, `/root/spike92/` | The plugin's rendered config plus `dialog`, `jsonrpcs` (datagram only), `statistics`, the dialog variables, a challenged-INVITE counter and bans stored as their start time |
| `rpc_probe.py` | Lab firewall, `/root/spike92/` | Sends one JSON-RPC command to Kamailio's datagram socket and prints the reply |
| `rtpp_probe.py` | Lab firewall, `/root/spike92/` | Sends one command (default `I`) to rtpproxy's control socket |
| `sample.sh` | Lab firewall, `/root/spike92/` | Records `dlg.list` and rtpproxy `I`/`Ib` every 2 seconds |
| `stats.sh` | Lab firewall, `/root/spike92/` | Records statistics, `htable.stats` and the ban list |
| `sbc.conf` | Lab firewall, `/usr/local/opnsense/service/templates/OPNsense/Syslog/local/` | The syslog-ng filter that puts SBC lines in their own log |

`kamailio-spike92.cfg` holds the lab trunk's model UUID and the lab's
addresses. Re-render the plugin's config and redo the edits if the lab
changes.

## How to rerun

You need the lab from RB-SBC-0003 with the SBC enabled, and the carrier
simulator on the SIP host and FreePBX (`deploy/lab/carriers/README.md`).
The root shell is tcsh, so run these from `sh`, or send them with
`ssh root@192.168.70.40 /bin/sh -s`.

1. **Run the spike config** in place of the plugin's, as the `kamailio`
   user (leave out `-E` to log to syslog):

   ```sh
   kamailio -c -f /root/spike92/kamailio-spike92.cfg
   service kamailio onestop
   kamailio -u kamailio -g kamailio -DD -E -f /root/spike92/kamailio-spike92.cfg > /root/spike92/kamailio.log 2>&1 &
   ```

2. **Probe.** The reply socket must belong to `kamailio` (RES-SBC-0006
   F-2), which `CHOWN=1` does:

   ```sh
   cd /root/spike92
   CHOWN=1 BASE=/var/run/kamailio python3 -I rpc_probe.py core.version
   python3 -I rtpp_probe.py I
   ```

3. **Calls while sampling.** Start `sh sample.sh samples.txt 20` on the
   firewall. Then run an outbound call with early media, plus an inbound
   trunk call on a second port of the trunk address:

   ```sh
   python3 carrier_sim.py carrier-answer --listen 198.51.100.10:5060 --early 198.51.100.10 --answer 198.51.100.10 --phase 6 --timeout 60
   python3 carrier_sim.py pbx-call --listen 192.168.202.20:5090 --sbc 192.168.202.1:5060 --duration 30
   python3 carrier_sim.py carrier-call --listen 198.51.100.10:5070 --sbc 198.51.100.1:5060 --sdp 198.51.100.10 --media-port 32000 --phase 8
   ```

   The first command runs on the SIP host, the second on FreePBX ten seconds
   later, and the third on the SIP host.

4. **A remote phone call and a ban.** From `198.51.100.11`, run
   `carrier-call --user 1001 --secret-file ~/spike9/1001.secret --to '*43'`.
   Repeat it from `198.51.100.13` with a wrong secret until the source is
   banned. Run `sh stats.sh` before and after.

5. **Syslog.** Copy `sbc.conf` into place, then
   `configctl template reload OPNsense/Syslog` and `configctl syslog restart`.
   Lines go to `/var/log/sbc/`. Read them back with
   `/usr/local/opnsense/scripts/syslog/queryLog.py --module core --filename sbc --limit 5`.

## Putting the lab back

```sh
kamcmd -s unix:/var/run/kamailio/kamailio_ctl htable.delete ipban 198.51.100.13
pkill -f kamailio-spike92.cfg
rm /usr/local/opnsense/service/templates/OPNsense/Syslog/local/sbc.conf
configctl template reload OPNsense/Syslog
configctl syslog restart
configctl sbc restart
```

`setup.sh` rewrites `/etc/rc.conf.d/rtpproxy` on every start, so a hand
edit to `rtpproxy_flags` does not survive a restart.
