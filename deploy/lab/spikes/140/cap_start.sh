#!/bin/sh
# spike 140: capture SIP on the WAN and LAN sides until cap_stop.sh.
D=/root/spike140
nohup tcpdump -U -i vtnet0 -nn -s0 -w $D/phone-wan.pcap 'port 5060' > /dev/null 2>&1 &
echo $! > $D/cap.pids
nohup tcpdump -U -i vtnet1 -nn -s0 -w $D/phone-lan.pcap 'port 5060 or port 5062' > /dev/null 2>&1 &
echo $! >> $D/cap.pids
