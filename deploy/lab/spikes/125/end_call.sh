#!/bin/sh
# spike 125: end one call in the given dialog state (default 4) with dlg.end_dlg; capture WAN, LAN, management.
kamcmd dlg.list > /root/spike125/list.txt
pick=$(awk -v want=${1:-4} '/h_entry:/ {e=$2} /h_id:/ {i=$2} /state:/ && $2==want {print e, i; exit}' /root/spike125/list.txt)
he=${pick% *}
hi=${pick#* }
grep -E "state:|contact:|sbc_" /root/spike125/list.txt | head -12
[ -n "$he" ] || { echo "no dialog"; exit 1; }
echo "relay before: $(configctl sbc live stats | sed -n 's/.*"relay_sessions": \([0-9]*\).*/\1/p')"
tcpdump -i vtnet0 -nn -s0 -A -c 20 'port 5060' > /root/spike125/wan.txt 2>/dev/null &
tw=$!
tcpdump -i vtnet1 -nn -s0 -A -c 20 'port 5060 or port 5062' > /root/spike125/lan.txt 2>/dev/null &
tl=$!
tcpdump -i vtnet2 -nn -s0 -A -c 20 'port 5060 or port 52859' > /root/spike125/mgmt.txt 2>/dev/null &
tm=$!
sleep 1
date -u
t0=$(date +%s)
kamcmd dlg.end_dlg "$he" "$hi"
sleep 4
kill $tw $tl $tm 2>/dev/null
for f in wan lan mgmt; do echo "== $f"; grep -aE " IP |^(BYE|SIP/2.0) " /root/spike125/$f.txt | head -12; done
echo "relay after: $(configctl sbc live stats | sed -n 's/.*"relay_sessions": \([0-9]*\).*/\1/p')"
echo "dialogs: $(kamcmd dlg.list | grep -c h_entry)"
grep -h spike125 /var/log/sbc/latest.log | tail -8 | sed 's/.*<script>: //'
