#!/bin/sh
# The #172 case end to end (RES-SBC-0012 F-7): a call, a Kamailio restart
# (so the TIME_WAIT is on Kamailio's side), then the same call without and
# with set_forward_any_port(). Run inside a private network namespace, as
# a normal user:  unshare -rn sh timewait.sh /path/to/kamailio
# Linux recycles a TIME_WAIT pair for an explicitly bound port when TCP
# timestamps are on; turning them and tcp_tw_reuse off in the namespace
# makes it behave like FreeBSD. k.cfg's MODULES/ must point at the build.
set -u
KAM="$1"
RUN="$(mktemp -d)"
ip link set lo up
echo 0 > /proc/sys/net/ipv4/tcp_tw_reuse
echo 0 > /proc/sys/net/ipv4/tcp_timestamps
start() { "${KAM}" -f k.cfg -Y "${RUN}" -P "${RUN}/k.pid" -E > "${RUN}/kam-$1.log" 2>&1; sleep 1; }
stop() { kill "$(cat "${RUN}/k.pid")"; sleep 1; }
python3 sink.py --reply > "${RUN}/sink.log" 2>&1 &
SINK=$!
sleep 0.5
start 1
python3 send.py P1 --wait
stop
ss -tan | grep 5099 | grep TIME-WAIT
start 2
python3 send.py P2-plain --wait
python3 send.py A1-any-port --wait X-Any-Port:1
python3 send.py A2-any-port --wait X-Any-Port:1
stop
kill "${SINK}"
cat "${RUN}/sink.log"
