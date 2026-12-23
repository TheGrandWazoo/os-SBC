#!/bin/sh
# Spike #112: does a running Kamailio follow a change of /etc/localtime, as
# OPNsense makes it (copy of a zoneinfo file)? Restores /etc/localtime after.
cd /root/spike112 || exit 1
cp -p /etc/localtime localtime.backup
sh start.sh
echo "--- before the change (system zone):"
python3 tod_probe.py 127.0.0.1 cases-newyork.tsv | head -3
cp /usr/share/zoneinfo/America/New_York /etc/localtime
sleep 2
echo "--- after copying America/New_York over /etc/localtime, same process:"
python3 tod_probe.py 127.0.0.1 cases-newyork.tsv > tz-running.out; echo "exit $?"; cut -c1-80 tz-running.out
echo "--- after restarting the spike Kamailio:"
sh start.sh
python3 tod_probe.py 127.0.0.1 cases-newyork.tsv > tz-restart.out; echo "exit $?"; cut -c1-80 tz-restart.out | head -4
cp -p localtime.backup /etc/localtime
cmp -s localtime.backup /usr/share/zoneinfo/Etc/UTC && echo "restored: /etc/localtime is Etc/UTC again"
date
