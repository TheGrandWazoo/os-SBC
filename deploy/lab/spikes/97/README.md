# Spike #97: confirm the toll-fraud design in the lab

> **In short:** This is a throwaway Kamailio config, a prefix-tree file, a
> SIP probe and a Monit control file. Together they checked DES-SBC-0004's
> [verify] items on the Proxmox lab (DES-SBC-0002) on 2026-12-22. The
> findings are in RES-SBC-0007. Nothing here ships in the plugin.

## Files

| File | Where it goes | What it is |
|---|---|---|
| `kamailio-spike97.cfg` | Lab firewall, `/root/spike97/` | The plugin's rendered config plus `db_text` and `mtree` (policy lookup in `TRUNK_OUT`, `403` on `deny`), the `trunk_out` dialog profile, a REFER check in `WITHINDLG`, and a 3xx-to-480 rewrite in the failure route. Carrier calls go to port 5096 on the PBX host, where the probe answers instead of Asterisk |
| `db/version`, `db/pol` | Lab firewall, `/usr/local/etc/kamailio/spike97db/`, owned by `kamailio` | The `db_text` table the `pol` tree loads. Columns must be `string`, not `str` (RES-SBC-0007 F-1) |
| `sip_probe.py` | SIP host and FreePBX, next to `carrier_sim.py` | `answer` replies with any code (200, 302, 486 or none) after a ring; `call` places a call or MESSAGE that can be cancelled or can send a REFER |
| `monitrc` | Lab firewall, `/root/spike97/monit/` | A separate Monit instance with a content test on a stand-in `latest.log`, so OPNsense's Monit settings stay untouched |

`kamailio-spike97.cfg` holds the lab trunk's model UUID and the lab's
addresses. If the lab changes, render the plugin's config again and redo
the edits.

## How to rerun

You need the lab from RB-SBC-0003 with the SBC enabled, and `carrier_sim.py`
and `sip_probe.py` on the SIP host and FreePBX. The root shell is tcsh, so
send commands with `ssh root@192.168.70.40 /bin/sh -s`. Don't use
`pkill -f sip_probe.py` from a remote shell: it matches, and kills, the
shell itself.

1. **Policy tree.**
   - Copy `db/` to `/usr/local/etc/kamailio/spike97db/` and `chown -R kamailio:kamailio` it.
   - `kamailio -c -f /root/spike97/kamailio-spike97.cfg`. This doesn't load the tables (F-3).
   - `service kamailio onestop`, then start the spike as in spike #92:
     `kamailio -u kamailio -g kamailio -DD -E -f /root/spike97/kamailio-spike97.cfg > /root/spike97/kamailio.log 2>&1 &`
   - Look up prefixes with `kamcmd mtree.match pol s:+18765550100 0`. The `s:` keeps kamcmd from sending the number as an integer.
   - Edit `pol`, then run `kamcmd mtree.reload pol`.
2. **Policy on calls.**
   - On the SIP host, run `sip_probe.py answer --listen 198.51.100.10:5060 --code 200`.
   - On FreePBX, run `sip_probe.py call --listen 192.168.202.20:5090 --sbc 192.168.202.1:5060 --to +18765550100`, then repeat with `+442071234567` and with `--method MESSAGE`.
3. **Profile counts.** While a call is up, run
   `kamcmd dlg.profile_get_size trunk_out s:<trunk uuid>`. Try each way a call can end:
   - the call is answered and then hung up;
   - `--cancel-after 3`, with the answer probe set to `--ring 15`;
   - `--code 486` on the answer probe;
   - nothing answering.
4. **3xx.**
   - On FreePBX, run `sip_probe.py answer --listen 192.168.202.20:5096 --code 302`.
   - On the SIP host, run `sip_probe.py call --listen 198.51.100.10:5070 --sbc 198.51.100.1:5060 --to 7000`.
   - The carrier side should get 480 with no Contact.
5. **REFER.** Run `call ... --to +442071234567 --refer +18765550100` against an answering carrier probe. The REFER should get 403, and the probe on the carrier side should never see it.
6. **Monit.** Use `monitrc` with a stand-in `logs/latest.log` link. Append alert lines, add a new day's file, then re-point the link as `log_archive` does (RES-SBC-0007 F-11, F-12).

## Putting the lab back

```sh
pkill -f kamailio-spike97.cfg
configctl sbc restart
rm -r /usr/local/etc/kamailio/spike97db /root/spike97
kamcmd -s unix:/var/run/kamailio/kamailio_ctl htable.delete ipban 198.51.100.13
kamcmd -s unix:/var/run/kamailio/kamailio_ctl htable.delete authfail 198.51.100.13
```
