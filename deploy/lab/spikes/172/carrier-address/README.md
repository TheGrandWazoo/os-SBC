# Spike: a carrier LAN address instead of a trunk port (ADR-SBC-0022)

Artifacts for [RES-SBC-0013](../../../../../docs/research/RES-SBC-0013-carrier-lan-address-lab-spike.md).
They try ADR-SBC-0022 by hand on the lab before it is built: the SBC sends
carrier traffic to the PBX from a second LAN address, 192.168.202.2, and
`tcp_reuse_port` is off.

Lab: firewall 1.0.0_262 (LAN 192.168.202.1 on vtnet1, WAN 198.51.100.1),
FreePBX at 192.168.202.20, carrier and phone simulators on the SIP host
(198.51.100.10 to .19).

| File | What it does |
|---|---|
| `kamailio-carrier-address.patch` | The changes to the rendered `kamailio.cfg`: `tcp_reuse_port=no`, listeners on 192.168.202.2:5060 instead of the trunk port 5062, the LAN-side checks accept either LAN address, carrier calls go to the PBX's 5060 from the new socket. |
| `fw-apply.sh` / `fw-restore.sh` | Add or remove the runtime alias and swap the config. Restore renders the plugin's config again; it does not use the backup. |
| `pbx-apply.sh` / `pbx-restore.sh` | Match FreePBX's carrier trunk on 192.168.202.2 by IP only, and restore. |

## Run it

1. On the firewall, copy the live config to `/root/spike172/`, apply
   `kamailio-carrier-address.patch` to make `kamailio.cfg.spike`, then
   `ssh root@<firewall> sh -s < fw-apply.sh`. The root shell is tcsh, so
   send scripts to `sh -s`.
2. `ssh <user>@<freepbx> sh -s < pbx-apply.sh`.
3. Run the calls listed in RES-SBC-0013 Method with
   `deploy/lab/carriers/carrier_sim.py` (`carrier-call`, `carrier-answer`, `--pad
   1400`) and an Asterisk `channel originate` for outbound calls.
4. Restore: `pbx-restore.sh`, then `fw-restore.sh`. Check that
   `pjsip show identifies` shows `192.168.202.1:5062/32` again, the firewall
   has no 192.168.202.2 and `tcp_reuse_port=yes` is back.

Never edit `/conf/config.xml` for this; a test trunk is added and removed
through the model.
