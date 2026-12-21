# Spike #9: verify DES-SBC-0001 routing in the lab

> **In short:** A throwaway Kamailio config, a FreePBX setup and three SIPp
> scenarios that answered the **[verify]** items in DES-SBC-0001 on the
> Proxmox lab (DES-SBC-0002, RB-SBC-0003). All of them were confirmed on
> 2026-12-21. A full carrier → PBX → remote phone call worked, with audio
> relayed both ways. One finding changes the design: Asterisk does not always
> route through the stored Path, so phones behind the SBC also need their
> Contact rewritten (see Findings 7). Nothing here ships in the plugin.

## Findings (2026-12-21)

Lab: OPNsense 26.7.11p3, os-sbc 1.0.0_54, kamailio 6.1.3_1, rtpproxy 3.1.1_1,
FreePBX 17 / Asterisk 22. Carrier = SIP host 198.51.100.10, remote phone =
SIP host 198.51.100.11:5070, PBX = 192.168.202.20.

| # | DES-SBC-0001 item | Result |
|---|---|---|
| 1 | `#!substdef` inside `$Ri == "SBC_INT_IP"` | **Confirmed.** `lan=1` for LAN traffic, `lan=0` for WAN. |
| 2 | rtpproxy bridge flags in replies | **Confirmed.** `ie`/`ei` chosen by the arrival interface of the message being handled, request or reply. The carrier and the phone both saw `c=198.51.100.1` (the SBC's WAN address); the PBX saw the LAN address. |
| 3 | `registerFilterRule()` fields on 26.7 | **Confirmed** (see "Firewall rule" below). Without the rule no RTP passes. |
| 4 | `add_path_received()` with `mhomed=1` | **Confirmed.** The REGISTER leaves from the LAN socket without forcing. `Path: <sip:192.168.202.1;lr;received=sip:198.51.100.11:5070>`. |
| 5 | Trunk hostnames | Not tested; a decision, recorded in DES-SBC-0001. |
| 6 | Separate PBX port for trunk traffic | **Confirmed, with a correction:** the SBC must *send from* a second LAN socket (192.168.202.1:5062), not just send *to* a second PBX port. Asterisk identifies by source (`match=192.168.202.1:5062`). |
| 7 | Asterisk Path settings | `support_path` exists on the **AoR only**, not the endpoint. Also needs `rewrite_contact=no` on phone endpoints. |

Other findings:

1. **`Supported: path` is required.** Asterisk answers `420 Bad Extension` to a
   REGISTER with Path unless it carries `Supported: path` (RFC 3327). Phones
   rarely send it, so the SBC appends it.
2. **`rewrite_contact=yes` breaks phones behind the SBC.** Asterisk then
   replaces the stored Contact with the SBC's address and loses the phone's.
   FreePBX turns it on by default for extensions.
3. **`loose_route()` returns -3** when the only Route header is our own, even
   though the path module has set `$du` from `received=`. Test `$du`, not the
   return value.
4. **The PBX's topology leaks to the WAN.** The PBX Contact
   (`asterisk@192.168.202.20`) and From/P-Asserted-Identity with the PBX's
   management address reach the carrier and the phone. Topology hiding
   (`topos`) is needed.
5. **Answering every OPTIONS for `myself` lies.** The PBX qualified the carrier
   through the SBC and got "Avail" from the SBC itself. Only answer OPTIONS
   that arrive on the WAN side, or relay the PBX's qualify to the trunk.
6. Kamailio warns that `reparse_on_dns_failover` should be 0 with `mhomed=1`.
7. **Asterisk does not route every request through Path.**
   - INVITE and BYE to the phone follow the Path/Record-Route. Good.
   - Qualify OPTIONS carry the Route header but are **sent straight to the
     Contact address** (out of the PBX's own default route, not the SBC).
   - An ACK goes straight to the Contact when the 200 had no Record-Route.

   So Path alone is not enough. The SBC should also rewrite the Contact the
   PBX stores so it points at the SBC (Contact alias, `set_contact_alias()` /
   `handle_ruri_alias()`, or `topos`), so that whatever Asterisk sends to the
   Contact still comes through the SBC. Which mechanism is for the
   ADR-SBC-0008 revisit; it was not tested here.
8. **rtpproxy media timeout works.** Sessions left by aborted calls were
   cleared on their own (the ADR-SBC-0003 safety net).
9. **rtpproxy keeps a finished call's sockets bound for 2+ minutes** after
   BYE. Sending 10 packets from the carrier to two of the leftover ports
   relayed **nothing** (rtpproxy counters unchanged, 0 packets on the PBX
   side), so THR-SBC-0025 holds. pf states for them expire after about 30 s.

Full call result: both legs completed; 236 RTP packets each way on all four
hops (carrier↔SBC, SBC↔PBX, PBX↔SBC, SBC↔phone); rtpproxy 2838 received /
2838 sent; 0 sessions after BYE.

### Firewall rule

Registered from a test `<plugin>_firewall()` hook (`sbcspike9.inc`):

```php
$fw->registerFilterRule(500000, [
    'interface' => 'wan', 'direction' => 'in', 'ipprotocol' => 'inet',
    'protocol' => 'udp', 'to' => '(self)', 'to_port' => '10000:20000',
    'statetype' => 'keep', 'quick' => true,
    '#ref' => 'ui/sbc/settings', 'descr' => 'os-sbc spike9: media relay range',
]);
```

Produced: `pass in quick on vtnet0 inet proto udp from any to (self) port 10000:20000 keep state`.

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
