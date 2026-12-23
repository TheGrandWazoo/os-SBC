#!/bin/sh
# Spike #112: start the spike Kamailio on 127.0.0.1:5099 (TZ as given, or the system's).
cd /root/spike112 || exit 1
[ -f k.pid ] && kill "$(cat k.pid)" 2>/dev/null && sleep 1
if [ -n "$1" ]; then export TZ="$1"; else unset TZ; fi
/usr/local/sbin/kamailio -c -f kamailio.cfg -Y /root/spike112/run > check.log 2>&1 || { tail -5 check.log; exit 1; }
nohup /usr/local/sbin/kamailio -DD -E -f kamailio.cfg -Y /root/spike112/run > k.log 2>&1 &
echo $! > k.pid
sleep 2
kill -0 "$(cat k.pid)" && echo "spike kamailio $(cat k.pid) up, TZ=${TZ:-system}"
