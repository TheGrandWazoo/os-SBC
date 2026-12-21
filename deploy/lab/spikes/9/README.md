# Spike #9: verify DES-SBC-0001 routing in the lab

> **In short:** A throwaway Kamailio config, FreePBX files and three SIPp
> scenarios that tested DES-SBC-0001's routing on the Proxmox lab
> (DES-SBC-0002, RB-SBC-0003) on 2026-12-21. The findings, evidence and
> versions are in RES-SBC-0001; this folder holds what you need to rerun it.
> Nothing here ships in the plugin.

## Files

| File | Where it goes |
|---|---|
| `kamailio-spike9.cfg` | Lab firewall, `/root/spike9/` |
| `sbcspike9.inc` | Lab firewall, `/usr/local/etc/inc/plugins.inc.d/` (only while testing) |
| `freepbx/*.conf` | FreePBX, `/etc/asterisk/` (replaces the comment-only originals) |
| `sipp/*.xml` | SIP test host, `~/spike9/` |

## How to rerun

You need the lab from RB-SBC-0003, with SBC enabled in the GUI (it writes
`sbc-local.cfg` and starts rtpproxy), and a FreePBX extension 1001 whose
secret you keep outside the repo.

1. **FreePBX:** copy `freepbx/*.conf` to `/etc/asterisk/`, then
   `fwconsole reload`. Extension 1001 can be created with
   `fwconsole bulkimport --type=extensions --replace <csv>` (without
   `--replace` it crashes).
2. **Firewall:** copy `sbcspike9.inc` into `plugins.inc.d/` and run
   `configctl filter reload`. Copy the config to `/root/spike9/`, stop the
   plugin's Kamailio and run the spike one in the foreground:

   ```sh
   service kamailio stop
   kamailio -DD -E -f /root/spike9/kamailio-spike9.cfg
   ```

3. **SIP host**, the phone registers and waits for a call:

   ```sh
   sipp 198.51.100.1:5060 -sf phone_register.xml -i 198.51.100.11 -p 5070 -au 1001 -ap "$(cat 1001.secret)" -m 1
   sipp -sf phone_answer.xml -i 198.51.100.11 -p 5070 -m 1 -aa -rtp_echo
   ```

4. **SIP host**, the carrier calls the PBX (root for the pcap audio):

   ```sh
   sudo sipp 198.51.100.1:5060 -sf carrier_call.xml -i 198.51.100.10 -p 5060 -s 1001 -m 1
   ```

5. Watch with `tcpdump -U -ni <if> udp` on each hop and rtpproxy's `I`
   command on `udp:127.0.0.1:7722`.

Clean up afterwards: remove `sbcspike9.inc`, `configctl filter reload`, stop
the spike Kamailio and `service kamailio start`.

SIPp notes: use `-aa` or a stray NOTIFY ends the scenario; SIPp's built-in
UAS does not copy Record-Route, hence `phone_answer.xml`; `rrs="true"` on the
200 or the ACK has no route; `pkill -x sipp`, not `pkill -f`.
