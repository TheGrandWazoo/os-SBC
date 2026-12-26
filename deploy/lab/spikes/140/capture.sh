#!/bin/sh
# Spike #140: WAN capture of an outbound and an inbound call, each with a
# re-INVITE. Runs on the SIP host: sh capture.sh <run-name>. The SIP host
# can't reach FreePBX, so the outbound call is placed from elsewhere when
# "originate now" prints (README, step 2).
set -u
D=/tmp/sbc140
SIM="$D/carrier_sim.py"
sudo -n tcpdump -i eth1 -s0 -w "$D/wan-$1.pcap" udp port 5060 > "$D/tcpdump.log" 2>&1 &
TD=$!
sleep 2
# Outbound: Asterisk -> SBC -> the simulated carrier answers, then re-INVITEs.
"$SIM" carrier-answer --listen 198.51.100.10:5060 --answer 198.51.100.10 \
    --reinvite 198.51.100.10 --phase 4 --timeout 20 -v > "$D/out.log" 2>&1 &
SA=$!
sleep 1
echo "originate now"
wait $SA
sleep 2
# Inbound: the carrier calls 7000 (echo), then re-INVITEs.
"$SIM" carrier-call --listen 198.51.100.10:5060 --sbc 198.51.100.1:5060 \
    --to 7000 --sdp 198.51.100.10 --reinvite 198.51.100.10 --phase 4 -v > "$D/in.log" 2>&1
sleep 2
sudo -n kill $TD
sleep 1
tail -4 "$D/out.log"; echo ---; tail -4 "$D/in.log"
