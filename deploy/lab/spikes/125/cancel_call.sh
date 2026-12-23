#!/bin/sh
# spike 125: cancel the ringing call with tm.cancel (Call-ID, CSeq number as a string).
kamcmd dlg.list > /root/spike125/list5.txt
ci=$(awk '/call-id:/ {print $2; exit}' /root/spike125/list5.txt)
cs=$(awk '/cseq:/ {print $2; exit}' /root/spike125/list5.txt)
grep -E "state|call-id|cseq" /root/spike125/list5.txt | head -6
[ -n "$ci" ] || { echo "no dialog"; exit 1; }
tcpdump -i vtnet0 -nn -s0 -A -c 10 'port 5060' > /root/spike125/wan5.txt 2>/dev/null &
tw=$!
tcpdump -i vtnet1 -nn -s0 -A -c 10 'port 5060 or port 5062' > /root/spike125/lan5.txt 2>/dev/null &
tl=$!
sleep 1
date -u
kamcmd tm.cancel "$ci" "s:$cs"
sleep 3
kill $tw $tl 2>/dev/null
for f in wan5 lan5; do echo "== $f"; grep -aE " IP |^(CANCEL|ACK|SIP/2.0) " /root/spike125/$f.txt | head -12; done
echo "dialogs: $(kamcmd dlg.list | grep -c h_entry)"
