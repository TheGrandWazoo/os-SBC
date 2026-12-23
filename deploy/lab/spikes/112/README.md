# Spike #112: check the time-of-day policy in the lab

> **In short:** This is a throwaway Kamailio config and a few scripts. They
> checked DES-SBC-0004 section 9 (`tmrec` business hours) on 2026-12-23,
> locally and on the lab firewall (DES-SBC-0002). The findings are in
> RES-SBC-0008. Nothing here ships in the plugin.

## Files

| File | What it is |
|---|---|
| `kamailio-spike112.cfg` | A small Kamailio of its own, not the plugin's, on `SPIKE_IP:5099` (`MODPATH` is the module directory). OPTIONS with `X-Rule` (tmrec) or `X-Period` (Time::Period) and `X-T` (Unix time) gets 200 "match" or 404 "nomatch", and `X-Local` shows the time as its local zone reads it. `X-Bench: N` times N matches |
| `tod_probe.py` | Sends the cases in a `.tsv` file and flags verdicts that differ from the expectation |
| `cases-utc.tsv` | Business hours, minutes, midnight, start dates, bad input, `time_period_match`; for a Kamailio on UTC |
| `cases-newyork.tsv` | The weekday rule in winter, in summer and around the daylight-saving change; for a Kamailio on `America/New_York` |
| `start.sh` | On the firewall: starts the spike Kamailio from `/root/spike112/`, with an optional `TZ` |
| `tz.sh` | On the firewall: copies `America/New_York` over `/etc/localtime`, probes the running and the restarted Kamailio, then restores `/etc/localtime` |
| `bench.py` | On the firewall: times 1,000 or 100,000 matches |

## How to rerun

The firewall's root shell is tcsh. Copy the scripts over with `scp` and
run them with `sh`; heredocs over `ssh` break.

1. Render the config:

   ```
   sed -e 's#MODPATH#/usr/local/lib/kamailio/modules/#' -e 's/SPIKE_IP/127.0.0.1/' \
       kamailio-spike112.cfg > kamailio.cfg
   ```

   Then copy `kamailio.cfg` and the scripts to `/root/spike112/` on the
   lab firewall.
2. `sh start.sh`, then `python3 tod_probe.py 127.0.0.1 cases-utc.tsv`.
   Every line without `FAIL` matches its expectation. `any` marks the
   cases whose answer we wanted to learn.
3. `sh tz.sh` for the time-zone change (F-9). It restores
   `/etc/localtime`. Check that afterwards with
   `cmp /etc/localtime /usr/share/zoneinfo/Etc/UTC`, or your own zone.
4. `python3 bench.py 100000` for the cost.
5. Stop it: `kill $(cat /root/spike112/k.pid)`. Delete `/root/spike112`
   when done.

Locally, with any Kamailio that has `tmrec.so`, run two instances with
`TZ=UTC` and `TZ=America/New_York` on two loopback addresses (`-Y` for a
writable runtime directory) and use the two case files.
