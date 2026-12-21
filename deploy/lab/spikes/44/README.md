# Spike #44: Contact rewriting instead of Path

> **In short:** A throwaway Kamailio config, one FreePBX override, a SIPp
> register scenario and a small phone stub. Together they tested ADR-SBC-0008
> option C on the Proxmox lab (DES-SBC-0002, RB-SBC-0003) on 2026-12-21:
> the SBC rewrites each phone's Contact to an address on the SBC and drops
> Path. The findings, evidence and versions are in RES-SBC-0002. This folder
> holds what you need to rerun it. Nothing here ships in the plugin.

## Files

| File | Where it goes |
|---|---|
| `kamailio-spike44.cfg` | Lab firewall, `/root/spike44/` |
| `freepbx/pjsip.aor_custom_post.conf` | FreePBX, `/etc/asterisk/` (replaces spike #9's) |
| `freepbx/extensions_custom.conf` | FreePBX, `/etc/asterisk/`; spike #9's, ringing every contact |
| `sipp/phone_register_nat.xml` | SIP test host, `~/spike44/` |
| `phone_stub.py` | SIP test host, `~/spike44/` |

Spike #9's `pjsip_custom.conf` (carrier trunk) and
`pjsip.endpoint_custom_post.conf` (`rewrite_contact=no`) stay in place.
The answering scenario `phone_answer.xml` and `carrier_call.xml` come from
`deploy/lab/spikes/9/sipp/`.

## How to rerun

You need the lab from RB-SBC-0003, with SBC enabled in the GUI, spike #9's
FreePBX setup, and extension 1001's secret in `~/spike9/1001.secret` on the
SIP host.

1. **FreePBX:** copy the two files to `/etc/asterisk/`, then
   `fwconsole reload`. Check with
   `asterisk -rx "pjsip show aor 1001"`: you should see `support_path: false`,
   `max_contacts: 2`, `qualify_frequency: 15`.
2. **Firewall:** run the spike config in place of the plugin's:

   ```sh
   kamailio -c -f /root/spike44/kamailio-spike44.cfg
   service kamailio stop
   kamailio -DD -E -f /root/spike44/kamailio-spike44.cfg > /root/spike44/kamailio.log 2>&1 &
   ```

3. **SIP host:** register two "phones behind NAT" for 1001:

   ```sh
   sipp 198.51.100.1:5060 -sf phone_register_nat.xml -i 198.51.100.11 -p 5070 -key contact_host 10.0.0.5 -au 1001 -ap "$(cat ~/spike9/1001.secret)" -m 1 -trace_msg
   sipp 198.51.100.1:5060 -sf phone_register_nat.xml -i 198.51.100.12 -p 5070 -key contact_host 10.0.0.6 -au 1001 -ap "$(cat ~/spike9/1001.secret)" -m 1 -trace_msg
   ```

   The 200 OK in the message log should list `10.0.0.5` and `10.0.0.6`, not
   the SBC. On FreePBX, `pjsip show contacts` shows both pointing at
   `192.168.202.1:5060;alias=...`.

4. **Qualify:** start the stub on .12 (`python3 phone_stub.py 198.51.100.12 5070 &`)
   and wait about 30 s. That contact turns `Avail`.
5. **Call:** set `qualify_frequency=0` on FreePBX and reload; SIPp's UAS
   counts a qualify OPTIONS as its one call. Then:

   ```sh
   sipp -sf phone_answer.xml -i 198.51.100.11 -p 5070 -m 1 -aa -rtp_echo -trace_msg -bg
   sudo sipp 198.51.100.1:5060 -sf carrier_call.xml -i 198.51.100.10 -p 5060 -s 1001 -m 1 -trace_msg
   ```

   Both contacts ring. The stub answers 486 and SIPp answers 200, and the
   ACK and BYE reach .11.

**Clean up afterwards:**
- stop the spike Kamailio with `pkill -f kamailio-spike44.cfg` on the
  firewall, then `service kamailio start`;
- on the SIP host, stop the stub and SIPp with `pkill -x`, not `pkill -f`.
  `-f` can match the SSH command running it.

## Tooling notes

- **SIPp `-aa` doesn't answer OPTIONS before a call is up,** and a UAS with
  `-m 1` treats an OPTIONS as its one call. That's why `phone_stub.py` exists.
- **`Dial(PJSIP/1001)` rings only one contact.** Use
  `PJSIP_DIAL_CONTACTS(1001)`.
- **The alias carries the source port,** so a REGISTER from a new port is a
  new contact. With `max_contacts` already used and `remove_existing=no`, the
  PBX refuses it with 403.
